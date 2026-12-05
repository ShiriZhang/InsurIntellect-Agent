"""Collect Strata answers through the isolated application's normal HTTP interface."""

import asyncio
from collections import Counter
import json
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from time import monotonic, sleep

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def failure_code(error):
    if isinstance(error, httpx.HTTPStatusError):
        return f"http_{error.response.status_code}"
    if isinstance(error, (TimeoutError, httpx.TimeoutException)):
        return "timeout"
    return getattr(error, "code", type(error).__name__)


def code_fingerprint():
    revision = (
        subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=PROJECT_ROOT).decode().strip()
    )
    files = subprocess.check_output(
        [
            "git",
            "ls-files",
            "-z",
            "--cached",
            "--others",
            "--exclude-standard",
            "--",
            "app",
            "scripts",
            "tests/ui_harness.py",
        ],
        cwd=PROJECT_ROOT,
    )
    digest = sha256()
    for name in sorted(set(files.decode("utf-8").split("\0")) - {""}):
        path = PROJECT_ROOT / name
        if path.suffix != ".py":
            continue
        digest.update(name.encode("utf-8") + b"\0")
        if path.is_file():
            digest.update(sha256(path.read_bytes()).digest())
    return {"code_revision": revision, "code_sha256": digest.hexdigest()}


def collect_document(client, path, timeout, expected_sha256=None):
    started = monotonic()
    stage = "upload"
    row = {}
    try:
        content = path.read_bytes()
        if expected_sha256 is not None and sha256(content).hexdigest() != expected_sha256:
            return {
                "status": "failed",
                "failure_stage": stage,
                "failure_code": "source_hash_changed",
                "seconds": monotonic() - started,
            }
        response = client.post(
            "/api/v1/documents",
            files={"file": (path.name, content, "application/pdf")},
            timeout=timeout,
        )
        response.raise_for_status()
        document_id = row["document_id"] = response.json()["document_id"]
        stage = "ingestion"
        while monotonic() - started < timeout:
            response = client.get(
                f"/api/v1/documents/{document_id}",
                timeout=max(0.001, timeout - (monotonic() - started)),
            )
            response.raise_for_status()
            actual = row["actual"] = response.json()
            status = actual["processing_status"]
            if status == "failed" or (status == "ready" and actual["ready"]):
                row["status"] = status
                if row["status"] == "failed":
                    row.update(
                        failure_stage=stage, failure_code=actual.get("error_code") or "failed"
                    )
                break
            sleep(0.1)
        else:
            raise TimeoutError
    except (OSError, httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        row.update(status="failed", failure_stage=stage, failure_code=failure_code(error))
    return {**row, "seconds": monotonic() - started}


def collect_answer(client, payload):
    started = monotonic()
    row = {
        "request": payload,
        "events": [],
        "actual": None,
        "first_token_seconds": None,
        "terminal_seconds": None,
    }
    try:
        with client.stream("POST", "/api/v1/queries/ask", json=payload) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line.startswith("data:"):
                    continue
                event = json.loads(line[5:])
                row["events"].append(event)
                if event["type"] == "token":
                    content = event.get("content")
                    if not isinstance(content, str):
                        return {
                            **row,
                            "status": "failed",
                            "failure_stage": "query",
                            "failure_code": "invalid_token",
                            "seconds": monotonic() - started,
                        }
                    if content.strip() and row["first_token_seconds"] is None:
                        row["first_token_seconds"] = monotonic() - started
                elif event["type"] == "end":
                    row["actual"] = event
                    row["terminal_seconds"] = monotonic() - started
        final = row["actual"]
        if final is None or final["answer_kind"] not in {
            "answer",
            "refusal",
            "advice",
            "clarification",
        }:
            row.update(
                status="failed",
                failure_stage="query",
                failure_code=final["answer_kind"] if final else "missing_end",
            )
        else:
            row["status"] = "completed"
    except (OSError, httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        row.update(status="failed", failure_stage="query", failure_code=failure_code(error))
    return {**row, "seconds": monotonic() - started}


def collect_questions(client, documents, cases, report, save, *, ingest_timeout, observation=None):
    """Upload mapped PDFs and collect one independent application stream per case."""
    from scripts.strata_observation import unexecuted_query_stages
    for identifier, path in documents.items():
        source = report["documents"].setdefault(identifier, {})
        source.update(collect_document(client, path, ingest_timeout, source.get("sha256")))
        save()
    for case in cases:
        row = {"case_id": case["id"], "group": case.get("group"), "scope": case["scope"]}
        required = case.get("required_documents", case["scope"])
        blocked = [doc for doc in required if report["documents"][doc]["status"] != "ready"]
        if blocked:
            row.update(
                status="blocked",
                failure_stage="ingestion",
                blocked_documents=blocked,
                **unexecuted_query_stages(),
            )
        else:
            payload = {
                "question": case["question"],
                "document_ids": [report["documents"][doc]["document_id"] for doc in case["scope"]],
                "query_mode": "qa",
                "answer_language": "en",
                "stream": True,
            }
            if observation is None:
                row.update(collect_answer(client, payload))
            else:
                with observation.watch(payload) as trace:
                    row.update(collect_answer(client, payload))
                    row.update(trace.record())
                if row["provider_finish_reason"] in {"length", "max_tokens"}:
                    row.update(
                        status="failed", failure_stage="generation", failure_code="truncated"
                    )
                elif row["status"] == "failed":
                    if error_code := row["generation"].get("error_code"):
                        row.update(failure_stage="generation", failure_code=error_code)
                    elif row["actual"] is not None and row["failure_code"] == "timeout":
                        if row["generation"]["status"] == "executed":
                            row["failure_stage"] = "generation"
                        elif row["retrieval"]["status"] == "started":
                            row["failure_stage"] = "retrieval"
                    elif row["retrieval"]["status"] == "started":
                        row["failure_stage"] = "retrieval"
            row["public_citations"] = (
                row["actual"].get("retrieved_chunks", []) if row["actual"] is not None else None
            )
        report["cases"].append(row)
        save()


def collect_suite(
    root,
    suite,
    validation,
    output_dir,
    *,
    ingest_timeout,
    embedding_factory=None,
    vectors=None,
    llm_factory=None,
    preflight_llm=None,
):
    """Run one fresh loopback instance and persist raw results and their provenance."""
    from app.core.config import settings
    from app.services import embedding_service as embedding_module
    from scripts.strata_comparison import collect_comparisons
    from scripts.strata_observation import (
        CollectionObservation,
        ObservedGeneration,
        generation_preflight,
        unexecuted_query_stages,
        uses_real_openai,
    )

    sys.path.insert(0, str(PROJECT_ROOT / "tests"))
    try:
        from ui_harness import serve_library
    finally:
        sys.path.pop(0)

    real_embedding_cls = embedding_module.EmbeddingService
    embedding_cls = embedding_factory or real_embedding_cls
    llm_cls = llm_factory or ObservedGeneration
    preflight_fn = preflight_llm or generation_preflight
    is_real_openai = uses_real_openai()
    is_real_embedding_setup = (
        embedding_cls is real_embedding_cls
        and getattr(real_embedding_cls, "__module__", "") == "app.services.embedding_service"
        and vectors is None
    )
    is_real_llm_setup = (
        llm_cls is ObservedGeneration
        and preflight_fn is generation_preflight
        and is_real_openai
    )
    run_mode = (
        "real_services" if (is_real_embedding_setup and is_real_llm_setup) else "test_doubles"
    )

    output_dir.mkdir(parents=True, exist_ok=False)
    report_path = output_dir / "collection.json"
    cases = [
        {
            "id": case.id,
            "question": case.question,
            "scope": case.scope,
            "group": group,
            "required_documents": case.scope
            + getattr(case, "out_of_scope_supporting_document_ids", []),
        }
        for group in ("positives", "no_evidence", "scope_control")
        for case in getattr(suite, group)
    ]
    source_paths = {doc_id: root / doc.path for doc_id, doc in suite.documents.items()}
    report = {
        "status": "running",
        "input_kind": validation.get("input_kind", "strata"),
        "run_mode": run_mode,
        "real_local_embedding": False,
        "real_generation_api": False,
        "suite_version": validation["suite_version"],
        "suite_sha256": validation["suite_sha256"],
        "source": validation["source"],
        "generation_model": settings.generation_model(),
        "generation_parameters": {
            "context_tokens": settings.GENERATION_CONTEXT_TOKENS,
            "prompt_reserve_tokens": settings.GENERATION_PROMPT_RESERVE_TOKENS,
            "max_tokens": settings.OPENAI_MAX_TOKENS,
            "temperature": settings.OPENAI_TEMPERATURE,
            "timeout_seconds": settings.OPENAI_TIMEOUT_SECS,
        },
        "retrieval_parameters": {
            "max_chunks": settings.MAX_RETRIEVED_CHUNKS,
            "similarity_threshold": settings.SIMILARITY_THRESHOLD,
            "context_timeout_seconds": settings.CONTEXT_BUILD_TIMEOUT_SECS,
        },
        "documents": {
            identifier: {**source, "status": "not_executed"}
            for identifier, source in validation["documents"].items()
        },
        "cases": [],
        "comparisons": [],
    }

    def save():
        staged = report_path.with_suffix(".tmp")
        staged.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        staged.replace(report_path)

    observation = CollectionObservation()
    processor = observation.processor(embedding_factory=embedding_cls, llm_factory=llm_cls)
    stage = "code_fingerprint"
    save()
    try:
        report.update(code_fingerprint())
        stage = "embedding_preflight"
        embedding_diag = report["embedding"] = processor.preflight()
        report["real_local_embedding"] = bool(
            is_real_embedding_setup
            and embedding_diag.get("status") == "ready"
            and embedding_diag.get("actual_revision")
            and embedding_diag.get("embedding_profile")
            and getattr(processor.embedding, "provider", None) == "huggingface"
        )
        stage = "generation_preflight"
        preflight = report["generation_preflight"] = asyncio.run(preflight_fn())
        if preflight["status"] != "available":
            from app.services.llm_service import GenerationAPIError

            raise GenerationAPIError(preflight["code"])
        stage = "library_startup"
        with serve_library(
            output_dir / "library",
            embedding_factory=embedding_cls,
            processor=processor,
            vectors=vectors,
        ) as (url, _, _):
            timeout = settings.CONTEXT_BUILD_TIMEOUT_SECS + settings.OPENAI_TIMEOUT_SECS + 15
            stage = "collection"
            with httpx.Client(base_url=url, timeout=timeout, trust_env=False) as client:
                collect_questions(
                    client,
                    source_paths,
                    cases,
                    report,
                    save,
                    ingest_timeout=ingest_timeout,
                    observation=observation,
                )
            stage = "comparisons"
            asyncio.run(
                collect_comparisons(root, suite, report, save, llm_factory=llm_cls)
            )
        report["real_generation_api"] = bool(
            is_real_llm_setup
            and preflight.get("status") == "available"
            and any(
                row.get("generation", {}).get("provider_calls", 0) > 0
                for row in report["cases"] + report["comparisons"]
            )
        )
        report["status"] = (
            "collected"
            if all(row["status"] == "completed" for row in report["cases"] + report["comparisons"])
            else "collected_with_failures"
        )
    except Exception as error:
        report.update(status="blocked", failure_stage=stage, failure_code=failure_code(error))
        recorded = {row["case_id"] for row in report["cases"]}
        report["cases"].extend(
            {
                "case_id": case["id"],
                "group": case["group"],
                "scope": case["scope"],
                "status": "blocked",
                "failure_stage": stage,
                "failure_code": report["failure_code"],
                **unexecuted_query_stages(),
            }
            for case in cases
            if case["id"] not in recorded
        )
        recorded_comparisons = {row["case_id"] for row in report["comparisons"]}
        report["comparisons"].extend(
            {
                "case_id": identifier,
                "status": "blocked",
                "failure_stage": stage,
                "failure_code": report["failure_code"],
                **unexecuted_query_stages(),
            }
            for identifier in suite.comparison_positive_ids
            if identifier not in recorded_comparisons
        )
    finally:
        report["case_status_counts"] = dict(Counter(row["status"] for row in report["cases"]))
        report["comparison_status_counts"] = dict(
            Counter(row["status"] for row in report["comparisons"])
        )
        save()
    return report_path, report["status"]
