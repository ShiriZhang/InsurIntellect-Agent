import asyncio
import json
from types import SimpleNamespace

import httpx
import pymupdf
import pytest

from app.core.config import settings
from app.services.scoped_query import ScopedQueryProcessor
from index_fakes import VectorStoreFake
from ingestion_fakes import LocalEncoderFake
from scripts.strata_collection import collect_questions
from test_scoped_query_api import Generator, QueryEncoder
from ui_harness import serve_library


def test_collection_asks_with_normal_fields_and_keeps_failed_cases(tmp_path):
    first = tmp_path / "first.pdf"
    second = tmp_path / "second.pdf"
    first.write_bytes(b"first PDF")
    second.write_bytes(b"second PDF")
    cases = [
        {"id": "Q-1", "question": "What is insured?", "scope": ["DOC-A"]},
        {"id": "Q-2", "question": "What is excluded?", "scope": ["DOC-B"]},
        {"id": "Q-3", "question": "What is the premium?", "scope": ["DOC-A"]},
        {"id": "Q-4", "question": "What is the deductible?", "scope": ["DOC-A"]},
    ]
    requests = []
    document_reads = []

    def handle(request):
        if request.url.path == "/api/v1/documents":
            if b"second.pdf" in request.content:
                return httpx.Response(503)
            return httpx.Response(202, json={"document_id": 17})
        if request.url.path == "/api/v1/documents/17":
            document_reads.append(request.url.path)
            status = "indexing" if len(document_reads) == 1 else "ready"
            return httpx.Response(200, json={"processing_status": status, "ready": True})
        assert request.url.path == "/api/v1/queries/ask"
        requests.append(json.loads(request.content))
        if len(requests) == 2:
            return httpx.Response(200, text='data: {"type":"token","content":123}\n\n')
        if len(requests) == 3:
            return httpx.Response(503)
        return httpx.Response(200, text='data: {"type":"end","answer_kind":"answer"}\n\n')

    report = {"documents": {}, "cases": []}
    with httpx.Client(base_url="http://127.0.0.1", transport=httpx.MockTransport(handle)) as client:
        collect_questions(
            client, {"DOC-A": first, "DOC-B": second}, cases, report, lambda: None, ingest_timeout=1
        )

    assert requests == [
        {
            "question": cases[i]["question"],
            "document_ids": [17],
            "query_mode": "qa",
            "answer_language": "en",
            "stream": True,
        }
        for i in (0, 2, 3)
    ]
    assert report["documents"]["DOC-A"]["document_id"] == 17
    _, blocked, invalid, unavailable = report["cases"]
    assert blocked["status"] == "blocked"
    assert blocked["retrieval"]["status"] == blocked["generation"]["status"] == "not_executed"
    assert invalid["failure_code"] == "invalid_token"
    assert unavailable["failure_code"] == "http_503"


def test_collection_uses_isolated_pdf_and_streaming_routes(tmp_path):
    path = tmp_path / "policy.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((60, 80), "The waiting period is 90 days except accidents.")
        pdf.save(path)
    cases = [{"id": "Q-1", "question": "What is the waiting period?", "scope": ["DOC-A"]}]
    report = {"documents": {}, "cases": []}
    processor = ScopedQueryProcessor(QueryEncoder, Generator)
    with serve_library(
        tmp_path / "library",
        embedding_factory=LocalEncoderFake,
        processor=processor,
        vectors=VectorStoreFake(),
    ) as (url, _, _):
        with httpx.Client(base_url=url, trust_env=False, timeout=10) as client:
            collect_questions(
                client, {"DOC-A": path}, cases, report, lambda: None, ingest_timeout=30
            )

    assert report["documents"]["DOC-A"]["status"] == "ready", report["documents"]
    (row,) = report["cases"]
    assert row["actual"]["answer_kind"] == "answer"
    assert row["actual"]["document_ids"] == [report["documents"]["DOC-A"]["document_id"]]
    assert (
        row["actual"]["retrieved_chunks"][0]["content"].strip()
        == "The waiting period is 90 days except accidents."
    )


@pytest.mark.parametrize(
    ("outcome", "finish", "status"),
    [
        ("answer", "stop", "completed"),
        ("filtered", None, "completed"),
        ("refusal", None, "completed"),
        ("timeout", None, "failed"),
        ("truncated", "length", "failed"),
    ],
)
def test_collection_records_actual_stages(tmp_path, monkeypatch, outcome, finish, status):
    from scripts.strata_observation import CollectionObservation

    calls = []

    class ProviderStream:
        async def __aiter__(self):
            yield SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(
                            content="EVIDENCE: SUPPORTED\nThe waiting period is 90 days [1].\n"
                        ),
                        finish_reason=None,
                    )
                ]
            )
            yield SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(content=None),
                        finish_reason=finish,
                    )
                ]
            )

        async def close(self):
            pass

    async def create(**request):
        calls.append(request)
        if outcome == "timeout":
            raise TimeoutError
        return ProviderStream()

    async def close_client():
        raise OSError("simulated client cleanup failure")

    monkeypatch.setattr(
        "app.services.llm_service.AsyncOpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create)), close=close_client
        ),
    )
    monkeypatch.setattr(settings, "GENERATION_API_KEY", "test-only")
    monkeypatch.setattr(settings, "GENERATION_API_BASE_URL", "http://127.0.0.1/v1")
    monkeypatch.setattr(settings, "GENERATION_MODEL", "test-model")
    monkeypatch.setattr(settings, "LLM_MAX_RETRIES", 1)
    if outcome == "filtered":
        monkeypatch.setattr(settings, "SIMILARITY_THRESHOLD", 2.0)

    path = tmp_path / "policy.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((60, 80), "The waiting period is 90 days except accidents.")
        pdf.save(path)
    question = (
        "Write a recipe for whole wheat bread."
        if outcome == "refusal"
        else "What is the waiting period?"
    )
    report = {"documents": {}, "cases": []}
    observer = CollectionObservation()
    processor = observer.processor(embedding_factory=QueryEncoder)
    with serve_library(
        tmp_path / "library",
        embedding_factory=LocalEncoderFake,
        processor=processor,
        vectors=VectorStoreFake(),
    ) as (url, _, _):
        with httpx.Client(base_url=url, trust_env=False, timeout=10) as client:
            collect_questions(
                client,
                {"D": path},
                [{"id": "Q", "question": question, "scope": ["D"]}],
                report,
                lambda: None,
                ingest_timeout=30,
                observation=observer,
            )

    (row,) = report["cases"]
    assert row["status"] == status, (row, report["documents"])
    assert row["provider_finish_reason"] == finish
    if outcome == "refusal":
        assert row["retrieval"]["status"] == "not_executed"
    else:
        assert "waiting period is 90 days" in row["retrieval"]["candidates"][0]["content"]
    if outcome in {"filtered", "refusal"}:
        assert not calls and row["generation"]["status"] == "not_executed"
        assert row["actual"]["answer_kind"] == "refusal"
        assert not row["public_citations"]
    else:
        assert len(calls) == 1 and row["generation"]["provider_calls"] == 1
        assert "waiting period is 90 days" in row["generation"]["evidence"][0]["content"]
    if outcome in {"timeout", "truncated"}:
        assert row["failure_code"] == outcome
        assert row["failure_stage"] == "generation"
    if outcome == "answer":
        from hashlib import sha256
        from scripts.run_strata_benchmark import DocumentSource, PositiveCase
        from scripts.strata_comparison import collect_comparisons

        source_hash = sha256(path.read_bytes()).hexdigest()
        gold = "The waiting period is 90 days"
        reviewed = PositiveCase.model_validate(
            {
                "id": "Q",
                "question": question,
                "scope": ["D"],
                "expected_terminal": "complete",
                "reference_answer": "REFERENCE ANSWER SENTINEL",
                "facts": [
                    {
                        "statement": "SCORING STATEMENT SENTINEL",
                        "conditions": ["SCORING RULE SENTINEL"],
                        "values": [],
                        "evidence": [{"document_id": "D", "page": 1, "excerpt": gold}],
                    }
                ],
            }
        )
        suite = SimpleNamespace(
            positives=[reviewed],
            comparison_positive_ids=["Q"],
            documents={"D": DocumentSource(path=path.name, sha256=source_hash)},
        )
        report["comparisons"] = []
        asyncio.run(collect_comparisons(tmp_path, suite, report, lambda: None))
        (paired,) = report["comparisons"]

        assert paired["case_id"] == row["case_id"]
        assert paired["actual"]["answer_kind"] == "answer"
        assert (
            paired["generation"]["answer_language"] == row["generation"]["answer_language"] == "en"
        )
        end_to_end, control = calls
        assert control["messages"][0] == end_to_end["messages"][0]
        assert control["messages"][1]["content"] == end_to_end["messages"][1]["content"].replace(
            row["generation"]["evidence"][0]["content"], gold
        )
        assert {k: v for k, v in control.items() if k != "messages"} == {
            k: v for k, v in end_to_end.items() if k != "messages"
        }
        assert "SENTINEL" not in json.dumps(control)
