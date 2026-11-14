"""Run pinned real-service QA in an isolated library; never infer semantic pass.

Expected answers remain scoring material and are never sent to the application.
Only raw actual outputs are collected; independent review is required to accept them.
"""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from contextlib import aclosing
from hashlib import sha256
import json
from pathlib import Path
import os
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--pdf-dir", type=Path, default=ROOT / "data/acceptance/official-v1")
    parser.add_argument("--dataset", type=Path, default=ROOT / "docs/evaluation/bilingual-qa-v1.json")
    parser.add_argument("--reuse-isolated-baseline", type=Path,
                        help="Reuse the validated disposable library named in an earlier run report")
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=1)
    parser.add_argument("--resume", action="store_true", help="Finish missing cases in the same isolated baseline run")
    parser.add_argument("--partition", choices=("calibration", "acceptance", "all"), default="calibration")
    parser.add_argument("--ingest-timeout", type=float, default=3600)
    args = parser.parse_args()
    import httpx
    import psutil
    from app.core.config import settings
    from scripts.check_qa_dataset import check_dataset
    from scripts.official_corpus import MANIFEST, load_manifest
    from ui_harness import serve_library

    dataset_bytes = args.dataset.read_bytes()
    dataset = json.loads(dataset_bytes)
    manifest = load_manifest(MANIFEST)
    baseline = None
    if args.reuse_isolated_baseline:
        from scripts.diagnose_qa_runtime import baseline_library

        baseline = json.loads(args.reuse_isolated_baseline.read_text(encoding="utf-8"))
        work = baseline_library(baseline).parent
        assert set(baseline["documents"]) == {d["id"] for d in manifest["documents"]}
        assert all(baseline["documents"][d["id"]]["source_sha256"] == d["sha256"] for d in manifest["documents"])
    else:
        work = Path(tempfile.mkdtemp(prefix="insur-batch10-real-"))
    report = {"status": "running", "semantic_acceptance": "not_reviewed",
              "partition": args.partition, "work_directory": str(work),
              "dataset_sha256": sha256(dataset_bytes).hexdigest(),
              "generation_model": settings.generation_model(),
              "generation_parameters": {"context_tokens": settings.GENERATION_CONTEXT_TOKENS,
                                        "output_tokens": settings.OPENAI_MAX_TOKENS,
                                        "temperature": settings.OPENAI_TEMPERATURE,
                                        "timeout_seconds": settings.OPENAI_TIMEOUT_SECS},
              "threshold": settings.SIMILARITY_THRESHOLD, "documents": {}, "cases": [],
              "reused_isolated_library": baseline is not None,
              "real_local_embedding": False, "real_generation_api": False}
    if args.resume:
        previous = json.loads(args.report.read_text(encoding="utf-8"))
        for key in ("partition", "work_directory", "dataset_sha256", "generation_model",
                    "generation_parameters", "threshold"):
            if report[key] != previous[key]:
                raise ValueError(f"Cannot resume a run with a different {key}")
        report["cases"] = previous["cases"]
        report["real_generation_api"] = previous["real_generation_api"]
        for row in report["cases"]:
            if "events" in row:
                row["event_counts"] = dict(Counter(e["type"] for e in row.pop("events")))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    def save():
        temporary = args.report.with_suffix(args.report.suffix + ".tmp")
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        for attempt in range(5):
            try:
                os.replace(temporary, args.report)
                return
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(.2)
    peak = [0]
    stop = threading.Event()
    def monitor():
        process = psutil.Process()
        while not stop.wait(.2):
            peak[0] = max(peak[0], process.memory_info().rss)
    thread = threading.Thread(target=monitor, daemon=True)
    thread.start()
    try:
        check_dataset(dataset, pdf_dir=args.pdf_dir)
        from app.services.scoped_query import ScopedQueryProcessor
        from app.services.llm_service import LLMService

        observed_finishes = {}

        class ObservedGeneration(LLMService):
            async def _stream_events(self, stream):
                async with aclosing(super()._stream_events(stream)) as events:
                    async for event in events:
                        choices = getattr(event, "choices", None)
                        if choices and (reason := getattr(choices[0], "finish_reason", None)):
                            self.observed_finish = reason
                        yield event

            async def agenerate_stream(self, query, context_chunks, **kwargs):
                self.observed_finish = None
                try:
                    async for fragment in super().agenerate_stream(query, context_chunks, **kwargs):
                        yield fragment
                finally:
                    observed_finishes[query] = self.observed_finish
                    if self.client:
                        await self.client.close()

        async def verify_generation():
            service = LLMService()
            try:
                result = await service.preflight()
                if result["status"] != "available":
                    raise RuntimeError("Generation preflight failed: " + result["code"])
                return result
            finally:
                if service.client:
                    await service.client.close()

        report["generation_preflight"] = asyncio.run(verify_generation())
        processor = ScopedQueryProcessor(llm_factory=ObservedGeneration)
        with serve_library(work / "library", processor=processor) as (url, ingestion, deletion):
            with httpx.Client(timeout=240, trust_env=False) as client:
                for source in manifest["documents"]:
                    identifier = source["id"]
                    if baseline is not None:
                        document_id = baseline["documents"][identifier]["document_id"]
                        response = client.get(url + f"/api/v1/documents/{document_id}")
                        response.raise_for_status()
                        assert response.json()["ready"]
                        report["documents"][identifier] = {"document_id": document_id, "source_sha256": source["sha256"],
                            "actual": response.json()}
                        save()
                        continue
                    path = args.pdf_dir / (identifier + ".pdf")
                    started = time.monotonic()
                    with path.open("rb") as file:
                        response = client.post(url + "/api/v1/documents", files={"file": (path.name, file, "application/pdf")})
                    response.raise_for_status()
                    document_id = response.json()["document_id"]
                    while True:
                        row = client.get(url + f"/api/v1/documents/{document_id}").json()
                        if row["processing_status"] in {"ready", "failed"}:
                            break
                        if time.monotonic() - started > args.ingest_timeout:
                            raise TimeoutError("ingestion deadline: " + identifier)
                        time.sleep(.5)
                    report["documents"][identifier] = {"document_id": document_id, "source_sha256": source["sha256"],
                        "seconds": time.monotonic() - started, "actual": row}
                    save()
                    print(identifier, row["processing_status"], flush=True)
                    if row["processing_status"] != "ready":
                        raise RuntimeError("formal source not ready: " + identifier)
                report["embedding"] = processor.preflight()
                if args.resume and previous["embedding"]["embedding_profile"] != report["embedding"]["embedding_profile"]:
                    raise ValueError("Cannot resume a run with a different embedding profile")
                report["real_local_embedding"] = True
                cases = (dataset["calibration"] + dataset["acceptance"] + dataset["negatives"]
                         if args.partition == "all" else dataset[args.partition] +
                         (dataset["negatives"] if args.partition == "acceptance" else []))
                from uuid import uuid4

                run_id = uuid4().hex
                completed = {row["case_id"] for row in report["cases"]}
                cases = [case for case in cases if case["id"] not in completed]

                def run_case(case):
                    payload = {key: case[key] for key in ("question", "answer_language", "query_mode")}
                    payload.update(document_ids=[report["documents"][s]["document_id"] for s in case["document_ids"]],
                                   stream=True, session_id="batch10-" + run_id + "-" + case["id"])
                    started = time.monotonic()
                    first_token = None
                    events = []
                    with client.stream("POST", url + "/api/v1/queries/ask", json=payload) as response:
                        response.raise_for_status()
                        for line in response.iter_lines():
                            if line.startswith("data:"):
                                event = json.loads(line[5:])
                                events.append(event)
                                if event.get("type") == "token" and first_token is None:
                                    first_token = time.monotonic() - started
                    final = next((e for e in reversed(events) if e.get("type") == "end"), None)
                    called = payload["question"] in observed_finishes
                    finish_reason = observed_finishes.pop(payload["question"], None)
                    return {"case_id": case["id"], "request": payload,
                        "first_token_seconds": first_token, "seconds": time.monotonic() - started,
                        "event_counts": dict(Counter(e["type"] for e in events)),
                        "provider_called": called, "provider_finish_reason": finish_reason,
                        "provider_completed": finish_reason == "stop",
                        "actual": final}

                with ThreadPoolExecutor(max_workers=args.workers) as pool:
                    for row in pool.map(run_case, cases):
                        final = row["actual"]
                        if final and final.get("answer_kind") == "answer":
                            report["real_generation_api"] = True
                        report["cases"].append(row)
                        save()
                        print(row["case_id"], final.get("answer_kind") if final else "missing_end", flush=True)
                report["terminal_counts"] = dict(Counter(c["actual"].get("answer_kind") if c["actual"] else "missing_end" for c in report["cases"]))
                report["status"] = "outputs_collected_requires_review"
    except Exception as exc:
        report["status"] = "failed"
        report["failure"] = type(exc).__name__  # No provider exception bodies/credentials.
        if hasattr(exc, "code"):
            report["failure_code"] = exc.code
        if hasattr(exc, "pages"):
            report["failure_pages"] = list(exc.pages)
        raise
    finally:
        stop.set()
        thread.join(1)
        report["process_peak_rss_bytes"] = peak[0]
        save()


if __name__ == "__main__":
    main()
