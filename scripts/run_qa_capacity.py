"""Measure the real model and API with an isolated 50-document library."""
import argparse
from contextlib import ExitStack
from io import BytesIO
import json
from pathlib import Path
import statistics
import sys
import tempfile
import threading
import time

import fitz
import httpx
import psutil

from app.core.config import settings
from app.services.embedding_service import EmbeddingService
from app.services.llm_service import LLMService
from app.services.scoped_query import ScopedQueryProcessor


def pdf(number, pages):
    with fitz.open() as doc:
        for page_number in range(1, pages + 1):
            page = doc.new_page()
            page.insert_text((48, 65), f"Benchmark insurance policy {number}, page {page_number}\n"
                             f"Section 1 Waiting period: {30 + number} days from policy inception.\n"
                             "The waiting period does not apply to accidental injury.")
        return doc.tobytes()


def upload(client, number, pages):
    started = time.monotonic()
    response = client.post("/api/v1/documents", files={
        "file": (f"benchmark-{number}.pdf", BytesIO(pdf(number, pages)), "application/pdf")
    })
    response.raise_for_status()
    assert response.status_code == 202
    identifier = response.json()["document_id"]
    while time.monotonic() - started < 900:
        response = client.get(f"/api/v1/documents/{identifier}")
        response.raise_for_status()
        row = response.json()
        if row["processing_status"] in {"ready", "failed"}:
            return {"document_id": identifier, "pages_submitted": pages, "page_count": row["page_count"],
                    "status": row["processing_status"], "error": row["error_code"],
                    "seconds": time.monotonic() - started}
        time.sleep(.25)
    raise TimeoutError(f"document {identifier} did not finish")


def measure_query(client, document_ids, mode, provider_calls):
    question = ("Compare the waiting period and accident exception for each policy." if mode == "compare"
                else "What is the waiting period, and what is the accident exception?")
    before = len(provider_calls)
    started = time.monotonic()
    first = None
    final = None
    with client.stream("POST", "/api/v1/queries/ask", json={
        "question": question, "document_ids": document_ids, "query_mode": mode,
        "answer_language": "en", "stream": True,
    }) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if line.startswith("data:"):
                event = json.loads(line[5:])
                if event["type"] == "token" and first is None:
                    first = time.monotonic() - started
                if event["type"] == "end":
                    final = event
    return {"mode": mode, "first_token_seconds": first, "completion_seconds": time.monotonic() - started,
            "provider_calls": provider_calls[before:], "answer_kind": (final or {}).get("answer_kind"),
            "answer": (final or {}).get("answer"), "coverage": (final or {}).get("document_coverage")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
    from ui_harness import serve_library
    import torch

    root = Path(tempfile.mkdtemp(prefix="insur-qa-capacity-"))
    report = {"status": "running", "fixture": "one-page synthetic policies plus 200/201-page boundaries",
              "ingestion": [], "queries": [], "models": [], "generation_model": settings.generation_model(),
              "similarity_threshold": settings.SIMILARITY_THRESHOLD, "generation_context": settings.GENERATION_CONTEXT_TOKENS,
              "maximum_output": settings.OPENAI_MAX_TOKENS, "cuda_available": torch.cuda.is_available()}
    provider_calls = []
    process = psutil.Process()
    peak_rss = process.memory_info().rss
    stopped = threading.Event()

    def save():
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    def sample_memory():
        nonlocal peak_rss
        while not stopped.wait(.1):
            peak_rss = max(peak_rss, process.memory_info().rss)

    class MeasuredEmbedding(EmbeddingService):
        def __init__(self):
            started = time.monotonic()
            super().__init__()
            report["models"].append({"load_seconds": time.monotonic() - started, "device": self.device})

    class MeasuredLLM(LLMService):
        def __init__(self):
            super().__init__()
            if self.client:
                create = self.client.chat.completions.create

                async def count(*args, **kwargs):
                    call = {"stream": bool(kwargs.get("stream"))}
                    provider_calls.append(call)
                    try:
                        result = await create(*args, **kwargs)
                    except Exception as exc:
                        call["error_type"] = type(exc).__name__
                        raise
                    return result

                self.client.chat.completions.create = count

    sampler = threading.Thread(target=sample_memory, daemon=True)
    sampler.start()
    try:
        if torch.cuda.is_available():
            torch.cuda.reset_peak_memory_stats()
        processor = ScopedQueryProcessor(embedding_factory=MeasuredEmbedding, llm_factory=MeasuredLLM)
        with ExitStack() as stack:
            url, ingestion, _ = stack.enter_context(serve_library(
                root / "managed", embedding_factory=MeasuredEmbedding, processor=processor))
            client = stack.enter_context(httpx.Client(base_url=url, timeout=240, trust_env=False))
            for number in range(1, 51):
                row = upload(client, number, 200 if number == 50 else 1)
                report["ingestion"].append(row)
                save()
                print(f"ingestion {number}: {row['status']} {row['seconds']:.2f}s", flush=True)
                assert row["status"] == "ready"
            assert report["ingestion"][-1]["page_count"] == 200
            ids = [r["document_id"] for r in report["ingestion"]]
            before = client.get("/api/v1/documents").json()
            assert sum(row["ready"] for row in before["documents"]) == 50 and not before["capacity_warning"]
            for mode, scope in (("qa", ids), ("compare", ids[:5])):
                for _ in range(3):
                    report["queries"].append(measure_query(client, scope, mode, provider_calls))
                    save()
            report["embedding"] = ingestion.embedding.diagnostics()
            report["query_embedding"] = processor.embedding.diagnostics()
            extra = upload(client, 51, 1)
            report["beyond_capacity"] = extra
            listing = client.get("/api/v1/documents").json()
            report["capacity_warning"] = listing["capacity_warning"]
            assert extra["status"] == "ready" and report["capacity_warning"]
            report["above_page_limit"] = upload(client, 52, 201)
            assert report["above_page_limit"]["error"] == "page_limit_exceeded"
            report["observed_seconds"] = {
                mode: {field: {"median": statistics.median(samples), "max": max(samples)} if samples else None
                       for field in ("first_token_seconds", "completion_seconds")
                       for samples in [[r[field] for r in report["queries"]
                                        if r["mode"] == mode and r[field] is not None]]}
                for mode in ("qa", "compare")
            }
            report["status"] = ("measured" if all(r["answer_kind"] == "answer" and r["first_token_seconds"] is not None
                                                  for r in report["queries"]) else "generation_failure_observed")
    except Exception as exc:
        report.update(status="failed", failure=type(exc).__name__)
        raise
    finally:
        stopped.set()
        sampler.join(1)
        report["process_peak_rss_bytes"] = max(peak_rss, process.memory_info().rss)
        report["cuda_peak_allocated_bytes"] = torch.cuda.max_memory_allocated() if torch.cuda.is_available() else None
        save()


if __name__ == "__main__":
    main()
