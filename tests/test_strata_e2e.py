import hashlib
import json
import sys
from types import SimpleNamespace

import pymupdf

from app.core.config import settings
from index_fakes import VectorStoreFake
from ingestion_fakes import LocalEncoderFake
from scripts import run_strata_benchmark
from scripts.strata_semantic import PROMPT as JUDGE_PROMPT


class SampleLocalEncoder(LocalEncoderFake):
    def embed_query(self, question):
        return [1.0, 0.5, 0.25]


def bind_review(case):
    content = {key: value for key, value in case.items() if key != "review"}
    payload = json.dumps(content, sort_keys=True, ensure_ascii=False).encode("utf-8")
    case["review"]["case_sha256"] = hashlib.sha256(payload).hexdigest()


def make_pdf(path, text):
    with pymupdf.open() as doc:
        doc.new_page().insert_text((60, 70), text)
        doc.save(path)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_sample_suite(root):
    doc_a_path = root / "policy-a.pdf"
    doc_b_path = root / "policy-b.pdf"
    excerpt_a = "The annual premium is EUR 250 if paid annually."
    excerpt_b = "The annual premium is EUR 600 if paid annually."
    sha_a = make_pdf(doc_a_path, f"Policy ALPHA-1. {excerpt_a}")
    sha_b = make_pdf(doc_b_path, f"Policy BETA-2. {excerpt_b}")

    manifest_rows = [
        {"doc_id": "DOC-A", "path": doc_a_path.name, "format": "pdf", "sha256": sha_a},
        {"doc_id": "DOC-B", "path": doc_b_path.name, "format": "pdf", "sha256": sha_b},
    ]
    question_p1 = "What is the annual premium for policy ALPHA-1?"
    golden_rows = [
        {
            "id": "P-1",
            "question": question_p1,
            "modality": "text",
            "answer": "SENTINEL_REF_ANSWER EUR 250 if paid annually.",
            "relevant_doc_ids": ["DOC-A"],
        }
    ]
    manifest = root / "manifest.json"
    golden = root / "golden.jsonl"
    manifest.write_text(json.dumps({"documents": manifest_rows}), encoding="utf-8")
    golden.write_text(
        "\n".join(json.dumps(row) for row in golden_rows) + "\n", encoding="utf-8"
    )

    suite = {
        "suite_version": "sample-e2e-v1",
        "source": {
            "repository": "NikolaiSachok/strata-insurance-corpus",
            "revision": "ec660d409e7c296a343f286d3dad8f648ffc0fbd",
            "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
            "golden_sha256": hashlib.sha256(golden.read_bytes()).hexdigest(),
        },
        "documents": {
            "DOC-A": {"path": doc_a_path.name, "sha256": sha_a},
            "DOC-B": {"path": doc_b_path.name, "sha256": sha_b},
        },
        "positives": [
            {
                "id": "P-1",
                "question": question_p1,
                "scope": ["DOC-A"],
                "expected_terminal": "complete",
                "reference_answer": "SENTINEL_REF_ANSWER EUR 250 if paid annually.",
                "facts": [
                    {
                        "statement": "SENTINEL_STATEMENT The annual premium is EUR 250.",
                        "conditions": ["SENTINEL_COND Must be paid annually."],
                        "values": [{"value": "250", "unit": "EUR"}],
                        "evidence": [
                            {"document_id": "DOC-A", "page": 1, "excerpt": excerpt_a}
                        ],
                    }
                ],
                "review": {
                    "reviewer": "Sample Tester",
                    "conclusion": "verified",
                    "pdf_sha256": {"DOC-A": sha_a},
                },
            }
        ],
        "no_evidence": [
            {
                "id": "N-1",
                "question": "What is the cancellation fee for policy BETA-2?",
                "scope": ["DOC-B"],
                "expected_terminal": "refusal",
                "requested_fact": "SENTINEL_REQ_FACT cancellation fee",
                "review_reason": "SENTINEL_REVIEW_REASON Policy BETA-2 does not list a fee.",
                "review": {
                    "reviewer": "Sample Tester",
                    "conclusion": "verified",
                    "pdf_sha256": {"DOC-B": sha_b},
                },
            }
        ],
        "scope_control": [
            {
                "id": "S-1",
                "positive_id": "P-1",
                "question": question_p1,
                "scope": ["DOC-B"],
                "expected_terminal": "refusal",
                "out_of_scope_supporting_document_ids": ["DOC-A"],
                "review_reason": "SENTINEL_SCOPE_REASON Supporting DOC-A is outside scope.",
                "review": {
                    "reviewer": "Sample Tester",
                    "conclusion": "verified",
                    "pdf_sha256": {"DOC-A": sha_a, "DOC-B": sha_b},
                },
            }
        ],
        "comparison_positive_ids": ["P-1"],
    }
    bind_review(suite["positives"][0])
    bind_review(suite["no_evidence"][0])
    bind_review(suite["scope_control"][0])
    suite_path = root / "suite.json"
    suite_path.write_text(json.dumps(suite), encoding="utf-8")
    return suite_path


def make_provider_stream(text):
    class Stream:
        async def __aiter__(self):
            yield SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(content=text),
                        finish_reason=None,
                    )
                ]
            )
            yield SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(content=None),
                        finish_reason="stop",
                    )
                ]
            )

        async def close(self):
            pass

    return Stream()


def test_sample_e2e_cli_chain_marks_test_doubles_and_isolates_inputs(
    tmp_path, monkeypatch
):
    suite_root = tmp_path / "suite"
    suite_root.mkdir()
    suite_path = build_sample_suite(suite_root)

    app_requests = []
    judge_requests = []

    async def create(**request):
        system_prompt = request["messages"][0]["content"]
        if system_prompt == JUDGE_PROMPT:
            judge_requests.append(request)
            verdict = {
                "facts": [
                    {
                        "fact": 1,
                        "answer": "pass",
                        "conditions": "pass",
                        "supporting_citations": [1],
                        "reason": "States EUR 250 and annual payment condition.",
                    }
                ],
                "citations": [
                    {
                        "number": 1,
                        "support": "pass",
                        "reason": "Excerpt supports premium and condition.",
                    }
                ],
            }
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content=json.dumps(verdict)),
                        finish_reason="stop",
                    )
                ]
            )

        app_requests.append(request)
        if not request.get("stream"):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content="OK"),
                        finish_reason="stop",
                    )
                ]
            )
        user_msg = request["messages"][1]["content"]
        if "EUR 250" in user_msg:
            return make_provider_stream(
                "EVIDENCE: SUPPORTED\nThe annual premium is EUR 250 if paid annually [1].\n"
            )
        return make_provider_stream("EVIDENCE: INSUFFICIENT\n")

    async def close_client():
        pass

    monkeypatch.setattr(
        "app.services.llm_service.AsyncOpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create)),
            close=close_client,
        ),
    )
    monkeypatch.setattr("app.services.embedding_service.EmbeddingService", SampleLocalEncoder)
    monkeypatch.setattr(settings, "GENERATION_API_KEY", "test-only")
    monkeypatch.setattr(settings, "GENERATION_API_BASE_URL", "http://127.0.0.1/v1")
    monkeypatch.setattr(settings, "GENERATION_MODEL", "test-core-model")
    monkeypatch.setattr(settings, "OPENAI_MODEL_LIGHT", "")
    monkeypatch.setattr(settings, "LLM_MAX_RETRIES", 1)

    collection_dir = tmp_path / "run-collect"
    score_dir = tmp_path / "run-score"

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_strata_benchmark",
            "collect",
            "--root",
            str(suite_root),
            "--suite",
            str(suite_path),
            "--output-dir",
            str(collection_dir),
            "--sample",
        ],
    )
    run_strata_benchmark.main()

    collection_path = collection_dir / "collection.json"
    collection = json.loads(collection_path.read_text(encoding="utf-8"))
    assert collection["input_kind"] == "sample"
    assert collection["run_mode"] == "test_doubles"
    assert collection["real_local_embedding"] is False
    assert collection["real_generation_api"] is False

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_strata_benchmark",
            "score",
            "--root",
            str(suite_root),
            "--suite",
            str(suite_path),
            "--collection",
            str(collection_path),
            "--output-dir",
            str(score_dir),
            "--sample",
        ],
    )
    run_strata_benchmark.main()

    scores = json.loads((score_dir / "scores.json").read_text(encoding="utf-8"))
    summary_md = (score_dir / "summary.md").read_text(encoding="utf-8")

    assert scores["input_kind"] == "sample"
    assert scores["judge_mode"] == "test_doubles"
    assert scores["real_judge_api"] is False
    assert scores["summary"]["groups"]["positives"]["complete_pass"]["pass"] == 1
    assert scores["summary"]["groups"]["no_evidence"]["complete_pass"]["pass"] == 1
    assert scores["summary"]["groups"]["scope_control"]["complete_pass"]["pass"] == 1
    assert scores["summary"]["groups"]["comparisons"]["complete_pass"]["pass"] == 1
    assert "sample" in summary_md
    assert "test_doubles" in summary_md
    assert "real_local_embedding=False" in summary_md or "False" in summary_md

    # Application and comparison provider calls must remain isolated from scoring material.
    serialized_app = json.dumps(app_requests, ensure_ascii=False)
    for sentinel in (
        "SENTINEL_REF_ANSWER",
        "SENTINEL_STATEMENT",
        "SENTINEL_COND",
        "SENTINEL_REQ_FACT",
        "SENTINEL_REVIEW_REASON",
        "SENTINEL_SCOPE_REASON",
        JUDGE_PROMPT,
    ):
        assert sentinel not in serialized_app
    for row in collection["cases"] + collection["comparisons"]:
        assert "SENTINEL_" not in json.dumps(row.get("request") or {}, ensure_ascii=False)
        assert "SENTINEL_" not in json.dumps(
            row.get("generation", {}).get("requests", []), ensure_ascii=False
        )

    assert len(judge_requests) == 2
    serialized_judge = json.dumps(judge_requests, ensure_ascii=False)
    assert "SENTINEL_REF_ANSWER" in serialized_judge
    assert "SENTINEL_STATEMENT" in serialized_judge
    assert "SENTINEL_COND" in serialized_judge


def test_scoring_failure_preserves_rules_and_reports_indeterminate_reasons(tmp_path):
    from scripts.run_strata_benchmark import Suite, check_suite
    from scripts.strata_collection import collect_suite
    from scripts.strata_observation import ObservedGeneration
    from scripts.strata_report import markdown_report, score_collection

    suite_root = tmp_path / "suite"
    suite_root.mkdir()
    suite_path = build_sample_suite(suite_root)
    validation = check_suite(suite_root, suite_path, sample=True)
    suite = Suite.model_validate_json(suite_path.read_bytes())

    class WrongAmountGeneration(ObservedGeneration):
        def has_credentials(self):
            return True

        async def _create_completion(self, **request):
            user_msg = request["messages"][1]["content"]
            if "EUR 250" in user_msg:
                return make_provider_stream(
                    "EVIDENCE: SUPPORTED\nThe annual premium is EUR 999 if paid annually [1].\n"
                )
            return make_provider_stream("EVIDENCE: INSUFFICIENT\n")

    async def ok_preflight():
        return {"status": "available", "model": "test-double"}

    collection_dir = tmp_path / "collect"
    report_path, status = collect_suite(
        suite_root,
        suite,
        validation,
        collection_dir,
        ingest_timeout=30,
        embedding_factory=SampleLocalEncoder,
        vectors=VectorStoreFake(),
        llm_factory=WrongAmountGeneration,
        preflight_llm=ok_preflight,
    )
    assert status == "collected"

    class FailingJudge:
        def configuration(self):
            return {
                "rubric_version": "strata-semantic-v1",
                "prompt_sha256": "fake",
                "model": "failing-judge-double",
                "temperature": 0,
                "max_tokens": 1600,
                "timeout_seconds": 90,
            }

        async def __call__(self, messages):
            from app.services.llm_service import GenerationAPIError

            raise GenerationAPIError("timeout")

    scored = __import__("asyncio").run(
        score_collection(suite_root, suite, validation, report_path, FailingJudge())
    )
    summary_md = markdown_report(scored)

    positive = scored["results"]["positives"][0]
    comparison = scored["results"]["comparisons"][0]
    assert positive["rules"]["key_values"] == "fail"
    assert positive["answer_correct"] == "fail"
    assert positive["complete_pass"] == "fail"
    assert positive["semantic"]["status"] == "undetermined"
    assert positive["semantic"]["reason"] == "timeout"
    assert comparison["semantic"]["status"] == "undetermined"
    assert scored["judge_mode"] == "test_doubles"
    assert scored["real_judge_api"] is False
    assert scored["summary"]["groups"]["positives"]["semantic_status_counts"] == {"undetermined": 1}
    assert scored["summary"]["groups"]["positives"]["semantic_failure_reasons"] == {"timeout": 1}
    assert scored["summary"]["answer_and_citations"]["conditions_complete"]["observed"] == 0
    assert scored["summary"]["answer_and_citations"]["conditions_complete"]["undetermined"] == 1
    assert "timeout" in summary_md
    assert "test_doubles" in summary_md


def test_blocked_real_services_marks_real_mode_and_scores_blocked_items(tmp_path, monkeypatch):
    from scripts.run_strata_benchmark import Suite, check_suite
    from scripts.strata_collection import collect_suite
    from scripts.strata_report import markdown_report, score_collection
    from scripts.strata_semantic import SemanticJudge

    suite_root = tmp_path / "suite"
    suite_root.mkdir()
    suite_path = build_sample_suite(suite_root)
    validation = check_suite(suite_root, suite_path, sample=True)
    suite = Suite.model_validate_json(suite_path.read_bytes())

    monkeypatch.setattr(settings, "LOCAL_EMBEDDING_REVISION", "")
    monkeypatch.setattr(settings, "GENERATION_API_KEY", "")

    collection_dir = tmp_path / "blocked-collect"
    report_path, status = collect_suite(
        suite_root,
        suite,
        validation,
        collection_dir,
        ingest_timeout=10,
    )
    assert status == "blocked"
    collection = json.loads(report_path.read_text(encoding="utf-8"))
    assert collection["input_kind"] == "sample"
    assert collection["run_mode"] == "real_services"
    assert collection["real_local_embedding"] is False
    assert collection["real_generation_api"] is False
    assert collection["failure_stage"] == "embedding_preflight"
    assert len(collection["cases"]) == 3
    assert len(collection["comparisons"]) == 1

    judge = SemanticJudge()
    scored = __import__("asyncio").run(
        score_collection(suite_root, suite, validation, report_path, judge)
    )
    summary_md = markdown_report(scored)

    assert scored["judge_mode"] == "real_services"
    assert scored["real_judge_api"] is False
    assert scored["summary"]["groups"]["positives"]["status_counts"] == {"blocked": 1}
    assert scored["summary"]["groups"]["positives"]["complete_pass"]["observed"] == 0
    assert scored["summary"]["groups"]["positives"]["complete_pass"]["blocked"] == 1
    assert "real_services, blocked" in summary_md
    assert "real_local_embedding=False" in summary_md


def test_observation_matches_unsorted_document_ids_and_normalizes_timeout(monkeypatch):
    import asyncio
    from scripts.strata_observation import CollectionObservation, ObservedGeneration

    observer = CollectionObservation()
    with observer.watch({"question": "Q", "document_ids": [2, 1]}) as trace:
        matched = observer.for_request(SimpleNamespace(question="Q", document_ids=[2, 1]))
        assert matched is trace

    async def fail_stream(self, query, context_chunks, **kwargs):
        raise asyncio.TimeoutError
        yield ""  # pragma: no cover

    monkeypatch.setattr("app.services.llm_service.LLMService.agenerate_stream", fail_stream)
    service = ObservedGeneration()
    trace = observer.active.get(("Q", (1, 2)))
    from scripts.strata_observation import QueryObservation

    trace = QueryObservation()
    trace.bind_generation(service)

    async def consume():
        try:
            async for _ in service.agenerate_stream("Q", []):
                pass
        except TimeoutError:
            pass

    asyncio.run(consume())
    assert trace.generation["error_code"] == "timeout"


def test_score_cli_requires_calibration_unless_sample(tmp_path, monkeypatch, capsys):
    import pytest

    monkeypatch.setattr(
        run_strata_benchmark,
        "check_suite",
        lambda *a, **kw: {"input_kind": "strata", "suite_version": "strata-v1", "suite_sha256": "0" * 64},
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_strata_benchmark",
            "score",
            "--collection",
            str(tmp_path / "collection.json"),
            "--output-dir",
            str(tmp_path / "out"),
        ],
    )
    with pytest.raises(SystemExit) as exc:
        run_strata_benchmark.main()
    assert exc.value.code != 0
    assert "--calibration" in capsys.readouterr().err


