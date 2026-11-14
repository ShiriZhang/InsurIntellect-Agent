"""Replay exposed QA inputs for operational diagnosis, never fresh quality acceptance.

Uses only the prior disposable library, real cached embeddings and real generation.
Provider telemetry records safe codes/timing, never keys, URLs or exception bodies.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))


def baseline_library(baseline):
    work = Path(baseline["work_directory"]).resolve()
    if work.parent != Path(tempfile.gettempdir()).resolve() or not work.name.startswith("insur-batch10-real-"):
        raise ValueError("baseline_must_be_our_disposable_library")
    library = work / "library"
    if not (library / "library.db").is_file():
        raise ValueError("disposable_baseline_library_missing")
    with sqlite3.connect(library / "library.db") as db:
        for source in baseline["documents"].values():
            row = db.execute("SELECT file_hash, processing_status, deletion_status FROM documents WHERE id=?",
                             (source["document_id"],)).fetchone()
            if row != (source["source_sha256"], "ready", "none"):
                raise ValueError("baseline_source_identity_or_readiness_changed")
    return library


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, default=ROOT / "docs/evaluation/runs/batch-10-first-real-run.json")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--case-id", action="append", help="Restrict diagnostic replay to named exposed cases")
    parser.add_argument("--repeat", type=int, choices=range(1, 6), default=1)
    parser.add_argument("--output-budget", type=int, help="Process-only output budget override; does not edit dotenv")
    parser.add_argument("--require-complete", action="store_true", help="Exit nonzero on missing/failed/truncated output")
    parser.add_argument("--all", action="store_true", help="Replay all 40 exposed positives")
    args = parser.parse_args()
    import httpx
    from app.core.config import settings
    from app.services.llm_service import LLMService, classify_generation_error
    from app.services.scoped_query import ScopedQueryProcessor
    from ui_harness import serve_library
    if args.output_budget is not None:
        if args.output_budget < 1:
            raise ValueError("output_budget_must_be_positive")
        settings.OPENAI_MAX_TOKENS = args.output_budget
    baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    library = baseline_library(baseline)
    selected = [c for c in baseline["cases"] if c["case_id"].startswith("acc.")]
    if args.case_id:
        selected = [c for c in selected if c["case_id"] in args.case_id]
        if len(selected) != len(set(args.case_id)):
            raise ValueError("unknown_case_id")
    elif not args.all:
        targets = {"acc.zh.medical.waiting.zh", "acc.zh.medical.start.en", "acc.en.life.grace.en"}
        selected = [c for c in selected if c["case_id"] in targets]
    if not selected:
        raise ValueError("no_exposed_cases_selected")
    selected = selected * args.repeat
    report = {"purpose": "operational_diagnosis_on_exposed_cases_not_independent_acceptance",
              "generation_model": settings.generation_model(),
              "context_budget": settings.GENERATION_CONTEXT_TOKENS,
              "output_budget": settings.OPENAI_MAX_TOKENS,
              "process_only_output_override": args.output_budget, "repeat": args.repeat,
              "configuration_changes": "provider/context/output loaded from current local configuration; see recorded values",
              "source_library": str(library), "requests": [], "provider_calls": [], "cases": [],
              "status": "running", "quality_acceptance_pass": False}
    active = {"case_id": "model_preflight"}
    class ObservedLLM(LLMService):
        def __init__(self):
            super().__init__()
            if self.client is not None:
                original = self.client.chat.completions.create
                async def create(*a, **kw):
                    row = {"case_id": active["case_id"], "stream": bool(kw.get("stream")),
                           "max_tokens": kw.get("max_tokens")}
                    report["provider_calls"].append(row)
                    started = time.monotonic()
                    try:
                        response = await original(*a, **kw)
                        row["status"] = "response_started" if kw.get("stream") else "response_received"
                        if not kw.get("stream"):
                            row["finish_reasons"] = [c.finish_reason for c in response.choices]
                            row["has_content"] = any(bool(c.message.content) for c in response.choices)
                            if response.usage:
                                row["usage"] = response.usage.model_dump()
                        return response
                    except Exception as exc:
                        row["status"] = "error"
                        row["code"] = classify_generation_error(exc).code
                        raise
                    finally:
                        row["seconds"] = time.monotonic() - started
                self.client.chat.completions.create = create
        async def _request(self, *a, **kw):
            row = {"case_id": active["case_id"]}
            report["requests"].append(row)
            try:
                result = await super()._request(*a, **kw)
                row["status"] = "response_started" if kw.get("stream") else "response_received"
                return result
            except Exception as exc:
                row.update(status="error", code=classify_generation_error(exc).code)
                raise
        async def _stream_events(self, upstream):
            row = {"case_id": active["case_id"], "phase": "stream", "finish_reasons": [],
                   "content_characters": 0, "reasoning_characters": 0}
            report["requests"].append(row)
            try:
                async for event in super()._stream_events(upstream):
                    for choice in event.choices or []:
                        if choice.finish_reason:
                            row["finish_reasons"].append(choice.finish_reason)
                        delta = choice.delta
                        row["content_characters"] += len(getattr(delta, "content", None) or "")
                        row["reasoning_characters"] += len(getattr(delta, "reasoning_content", None) or "")
                    yield event
                row["status"] = "stream_finished"
            except Exception as exc:
                row.update(status="error", code=classify_generation_error(exc).code)
                raise
    def save():
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    processor = ScopedQueryProcessor(llm_factory=ObservedLLM)
    try:
        started = time.monotonic()
        processor.preflight()
        report["embedding"] = processor.embedding.diagnostics()
        report["local_preflight_seconds"] = time.monotonic() - started
        with serve_library(library, processor=processor) as (url, ingestion, deletion):
            with httpx.Client(timeout=240, trust_env=False) as client:
                for case in selected:
                    active["case_id"] = case["case_id"]
                    payload = {**case["request"], "session_id": "diagnosis-" + uuid4().hex}
                    started = time.monotonic()
                    events = []
                    with client.stream("POST", url + "/api/v1/queries/ask", json=payload) as response:
                        response.raise_for_status()
                        for line in response.iter_lines():
                            if line.startswith("data:"):
                                events.append(json.loads(line[5:]))
                    final = next((e for e in reversed(events) if e.get("type") == "end"), None)
                    report["cases"].append({"case_id": case["case_id"], "before_kind": case["actual"]["answer_kind"],
                        "seconds": time.monotonic() - started, "actual": final})
                    save()
                    print(case["case_id"], final.get("answer_kind") if final else "missing_end", flush=True)
        report["terminal_counts"] = dict(Counter((c["actual"] or {}).get("answer_kind", "missing_end") for c in report["cases"]))
        report["error_codes"] = dict(Counter(r["code"] for r in report["requests"] if r.get("code")))
        streams = [r for r in report["requests"] if r.get("phase") == "stream"]
        report["operational_pass"] = (len(report["cases"]) == len(selected)
            and all((c["actual"] or {}).get("answer_kind") == "answer" for c in report["cases"])
            and len(streams) == len(selected)
            and all(r.get("finish_reasons") == ["stop"] and r.get("status") == "stream_finished" for r in streams)
            and not report["error_codes"])
        report["status"] = "diagnosis_collected_not_semantically_scored"
    except Exception as exc:
        report["status"] = "failed"
        report["failure_code"] = classify_generation_error(exc).code
        report["failure_type"] = type(exc).__name__
        raise
    finally:
        save()
    if args.require_complete and not report.get("operational_pass"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
