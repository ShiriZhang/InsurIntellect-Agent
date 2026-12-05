"""Collect paired answers with reviewed PDF evidence in place of retrieved excerpts."""

import asyncio
from contextlib import aclosing
from pathlib import Path
from time import monotonic

import pymupdf

from app.core.config import settings
from app.services.language_service import terminal
from app.services.response_shaping import to_retrieved_chunks
from app.services.scoped_query import exception_kind
from scripts.run_strata_benchmark import read_pdf_pages
from scripts.strata_observation import (
    ObservedGeneration,
    QueryObservation,
    error_code_for,
    unexecuted_query_stages,
)


def reference_chunks(case, root, documents, runtime_documents):
    chunks = []
    used = set()
    pages = {}
    for fact in case.facts:
        # One reviewed equivalent source is sufficient to cover each fact.
        anchor = fact.evidence[0]
        doc_id = anchor.document_id
        source = documents[doc_id]
        if doc_id not in pages:
            pages[doc_id] = read_pdf_pages(root, source)
        page_text = pages[doc_id][anchor.page - 1]
        excerpt = " ".join(anchor.excerpt.split())
        offset = page_text.find(excerpt)
        if offset < 0:
            raise ValueError(f"Reviewed excerpt is absent from {doc_id} page {anchor.page}")
        key = (doc_id, anchor.page, offset, len(excerpt))
        if key in used:
            continue
        used.add(key)
        record = runtime_documents[doc_id]
        chunks.append(
            {
                "chunk_id": f"{doc_id}:{anchor.page}:{offset}",
                "document_id": record["document_id"],
                "document_name": record["actual"].get("name") or Path(source.path).name,
                "page_number": anchor.page,
                "content": page_text[offset : offset + len(excerpt)],
                "metadata": {"citation_number": len(chunks) + 1},
            }
        )
    return chunks


async def collect_comparison(case, chunks, *, llm_factory=ObservedGeneration):
    started = monotonic()
    trace = QueryObservation()
    trace.entered = True
    service = llm_factory()
    service.answer_language = "en"
    service.require_evidence_status = True
    trace.bind_generation(service)
    row = {"first_token_seconds": None, "tokens": []}
    kind = "answer"
    if not service.has_credentials():
        kind = "llm_unavailable"
    else:
        try:
            async with aclosing(service.agenerate_stream(case.question, chunks)) as tokens:
                async with asyncio.timeout(settings.OPENAI_TIMEOUT_SECS):
                    async for token in tokens:
                        row["tokens"].append(token)
                        if token.strip() and row["first_token_seconds"] is None:
                            row["first_token_seconds"] = monotonic() - started
        except Exception as error:
            kind = exception_kind(error)
            if kind != "refusal":
                row["failure_code"] = error_code_for(error, kind)
    row.update(trace.record())
    if row["provider_finish_reason"] in {"length", "max_tokens"}:
        row["failure_code"] = "truncated"
        kind = "llm_unavailable"
    text = "".join(row["tokens"]) if kind == "answer" else terminal(kind, "en")
    citations = (
        [item.model_dump() for item in to_retrieved_chunks(chunks)] if kind == "answer" else []
    )
    row.update(
        actual={
            "answer_kind": kind,
            "answer_language": "en",
            "answer": text,
            "retrieved_chunks": citations,
        },
        public_citations=citations,
        seconds=monotonic() - started,
    )
    if kind in {"answer", "refusal"}:
        row["status"] = "completed"
    else:
        row.update(
            status="failed", failure_stage="generation", failure_code=row.get("failure_code", kind)
        )
    return row


async def collect_comparisons(root, suite, report, save, *, llm_factory=ObservedGeneration):
    root = root.resolve()
    positives = {case.id: case for case in suite.positives}
    for case_id in suite.comparison_positive_ids:
        case = positives[case_id]
        row = {"case_id": case_id, "question": case.question, "scope": case.scope}
        needed = dict.fromkeys(fact.evidence[0].document_id for fact in case.facts)
        blocked = [doc for doc in needed if report["documents"][doc]["status"] != "ready"]
        if blocked:
            row.update(status="blocked", failure_stage="ingestion", blocked_documents=blocked)
        else:
            try:
                chunks = reference_chunks(case, root, suite.documents, report["documents"])
            except (OSError, ValueError, IndexError, pymupdf.FileDataError) as error:
                row.update(
                    status="failed",
                    failure_stage="reference_evidence",
                    failure_code=type(error).__name__,
                )
            else:
                row.update(await collect_comparison(case, chunks, llm_factory=llm_factory))
        if "generation" not in row:
            row.update(unexecuted_query_stages())
        report["comparisons"].append(row)
        save()
