import asyncio
import json

import pytest

from scripts.run_strata_benchmark import NoEvidenceCase, PositiveCase
from scripts.strata_scoring import score_rules


def source(document, content, number=1):
    return {
        "document_id": document,
        "page_number": 1,
        "content": content,
        "metadata": {"citation_number": number},
    }


@pytest.fixture
def sample():
    case = PositiveCase.model_validate(
        {
            "id": "Q",
            "question": "What is the deductible?",
            "scope": ["A", "B", "C"],
            "expected_terminal": "complete",
            "reference_answer": "EUR 250",
            "facts": [
                {
                    "statement": "The claim uses policy C.",
                    "conditions": [],
                    "values": [],
                    "evidence": [
                        {"document_id": "C", "page": 1, "excerpt": "Claim uses policy C."}
                    ],
                },
                {
                    "statement": "The deductible is EUR 250.",
                    "conditions": [],
                    "values": [{"value": "250", "unit": "EUR"}],
                    "evidence": [
                        {"document_id": doc, "page": 1, "excerpt": "The deductible is EUR 250."}
                        for doc in ("A", "B")
                    ],
                },
            ],
        }
    )
    claim = source(3, "Claim uses policy C.")
    alternate = source(2, "The deductible is EUR 250.", 2)
    row = {
        "status": "completed",
        "request": {"document_ids": [1, 2, 3]},
        "actual": {
            "answer_kind": "answer",
            "answer": "Policy C [1]. The deductible is USD 250 [2].",
        },
        "retrieval": {"status": "executed", "candidates": [claim, alternate]},
        "generation": {"status": "executed", "evidence": [alternate]},
        "public_citations": [claim, alternate],
    }
    documents = {"A": 1, "B": 2, "C": 3, "D": 4}
    pages = {
        "A": ["The deductible is EUR 250."],
        "B": [alternate["content"]],
        "C": [claim["content"]],
        "D": ["Unrelated text."],
    }
    return case, row, documents, pages


def test_rules_separate_evidence_groups_from_incorrect_currency(sample):
    result = score_rules(*sample)

    assert result["retrieval"]["groups_hit"] == 2
    assert result["generation"]["groups_hit"] == 1
    assert result["gold_pages"]["groups_hit"] == 2
    assert result["citation_location"] == "pass"
    assert result["key_values"] == "fail"


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("Policy C [1]. The deductible is EUR 260 [2].", "fail"),
        ("Policy C [1]. The deductible is €250.00 [2].", "pass"),
        ("Policy C [1]. 250 applies [2].", "undetermined"),
        ("Policy C [1]. The deductible is EUR 250,99 [2].", "undetermined"),
        ("Policy C [1]. The deductible is 250,99 EUR [2].", "undetermined"),
        ("Policy C [1]. The deductible processing fee is USD 3 [2].", "undetermined"),
    ],
)
def test_rules_check_unambiguous_amounts_without_guessing(sample, answer, expected):
    case, row, documents, pages = sample
    row["actual"]["answer"] = answer

    assert score_rules(case, row, documents, pages)["key_values"] == expected


def test_rules_keep_refusal_scope_and_runtime_failures_distinct(sample):
    case, row, documents, pages = sample
    row["actual"] = {"answer_kind": "refusal", "answer": "Insufficient evidence."}
    row["public_citations"] = []
    row["generation"]["evidence"].append(source(4, "Unrelated text."))

    result = score_rules(case, row, documents, pages)
    assert result["outcome"] == "incorrect_refusal"
    assert result["outside_scope_documents"] == ["D"]

    row.update(status="failed", failure_stage="generation", failure_code="timeout")
    assert score_rules(case, row, documents, pages)["outcome"] == "failed"


def test_negative_needs_observation_and_does_not_treat_a_bare_mention_as_use(sample):
    _, row, documents, pages = sample
    case = NoEvidenceCase.model_validate(
        {
            "id": "N",
            "question": "What is the brokerage fee?",
            "scope": ["A"],
            "expected_terminal": "refusal",
            "requested_fact": "Fee",
            "review_reason": "Not supplied.",
            "review": {
                "reviewer": "fixture",
                "conclusion": "verified",
                "pdf_sha256": {},
                "case_sha256": "0" * 64,
            },
        }
    )
    row.update(
        request={"document_ids": [1]},
        actual={
            "answer_kind": "refusal",
            "answer": "Insufficient evidence. Document ID 4 was not selected.",
        },
        public_citations=[],
        retrieval={"status": "not_executed"},
        generation={"status": "not_executed"},
    )
    assert score_rules(case, row, documents, pages)["outcome"] == "correct_refusal"
    row["generation"] = {}
    assert score_rules(case, row, documents, pages)["outcome"] == "undetermined"
    row["actual"]["answer"] = "According to document ID 4, the fee is EUR 25."
    assert score_rules(case, row, documents, pages)["outside_scope_documents"] == ["D"]


def test_semantic_score_preserves_rule_failure_and_reports_verifier_error(sample):
    from scripts.strata_semantic import score_case

    requests = []

    async def judge(messages):
        requests.append(messages)
        return json.dumps(
            {
                "facts": [
                    {
                        "fact": 1,
                        "answer": "pass",
                        "conditions": "pass",
                        "supporting_citations": [1],
                        "reason": "Equivalent wording.",
                    },
                    {
                        "fact": 2,
                        "answer": "pass",
                        "conditions": "pass",
                        "supporting_citations": [2],
                        "reason": "Supports the fact.",
                    },
                ],
                "citations": [
                    {"number": 1, "support": "pass", "reason": "Matches claim."},
                    {"number": 2, "support": "pass", "reason": "Contains deductible."},
                ],
            }
        )

    result = asyncio.run(score_case(*sample, judge))
    assert requests
    assert result["answer_correct"] == "fail"
    assert result["complete_pass"] == "fail"

    async def invalid(messages):
        return "{}"

    result = asyncio.run(score_case(*sample, invalid))
    assert result["semantic"]["status"] == "undetermined"
    assert result["rules"]["key_values"] == "fail"
    assert result["complete_pass"] == "fail"


def test_summary_keeps_planned_items_in_fixed_denominators():
    from scripts.strata_report import summarize

    hit = {"status": "observed", "groups_hit": 1, "groups_total": 1, "all_groups_hit": True}
    first = {
        "status": "completed",
        "complete_pass": "pass",
        "rules": {
            "gold_pages": hit,
            "retrieval": hit,
            "generation": hit,
            "outside_scope_documents": [],
            "outcome": "answer",
        },
        "semantic": {"status": "judged", "provider_calls": 1},
        "application_provider_calls": 2,
        "terminal_seconds": 2,
    }
    missing = {
        "status": "not_executed",
        "complete_pass": "undetermined",
        "rules": {"outcome": "not_executed"},
        "semantic": {"status": "not_executed"},
    }
    results = {
        "positives": [first] + [missing] * 29,
        "no_evidence": [missing] * 5,
        "scope_control": [missing] * 5,
        "comparisons": [missing] * 10,
    }
    summary = summarize(results, {})

    assert summary["gold_page_hits"] == {"passed": 1, "denominator": 30, "observed": 1}
    assert summary["groups"]["positives"]["status_counts"]["not_executed"] == 29
    assert summary["answer_and_citations"]["answer_correct"]["not_executed"] == 29
    assert summary["retrieval_top5"]["mean_recall"] == 1
    assert summary["groups"]["no_evidence"]["denominator"] == 5
    assert summary["groups"]["comparisons"]["denominator"] == 10
    assert summary["performance"]["application_provider_calls"] == 2
    assert summary["performance"]["judge_provider_calls"] == 1


def test_summary_counts_evidence_loss_on_partially_retrieved_question():
    from scripts.strata_report import summarize

    row = {
        "status": "completed",
        "semantic": {"status": "not_executed"},
        "rules": {
            "outcome": "answer",
            "retrieval": {
                "status": "observed",
                "groups_hit": 1,
                "groups_total": 2,
                "all_groups_hit": False,
                "fact_hits": [True, False],
            },
            "generation": {
                "status": "observed",
                "groups_hit": 0,
                "groups_total": 2,
                "all_groups_hit": False,
                "fact_hits": [False, False],
            },
        },
    }
    control = {**row, "comparison_provider_calls": 2, "failure_code": "timeout"}
    result = summarize(
        {"positives": [row], "no_evidence": [], "scope_control": [], "comparisons": [control]}, {}
    )
    assert result["generation_missing_after_retrieval"] == 1
    assert result["performance"]["comparison_provider_calls"] == 2
    assert result["performance"]["application_timeouts"] == 0


@pytest.mark.parametrize(
    ("unit", "answer", "expected"),
    [
        (
            "EUR",
            "Meridian Mutual issued a settlement payment of **€33,600.00** to settle claim C-1009, net of the €1,000.00 policy deductible [1].",
            "pass",
        ),
        (
            "EUR",
            "Meridian Mutual issued a settlement payment of €31,000.00, net of the €1,000.00 policy deductible [1].",
            "fail",
        ),
        ("USD", "The settlement payment is $33,600.00 [1].", "undetermined"),
        ("EUR", "The settlement payment is $33,600.00 [1].", "fail"),
    ],
)
def test_rules_separate_settlement_payment_from_deductible_and_ambiguous_dollar(
    unit, answer, expected
):
    case = PositiveCase.model_validate(
        {
            "id": "Q-SETTLE",
            "question": "What amount did Meridian Mutual pay to settle claim C-1009?",
            "scope": ["S"],
            "expected_terminal": "complete",
            "reference_answer": f"{unit} 33600.00",
            "facts": [
                {
                    "statement": f"The payment issued for this claim is {unit} 33,600.00.",
                    "conditions": [],
                    "values": [{"value": "33600.00", "unit": unit}],
                    "evidence": [
                        {
                            "document_id": "S",
                            "page": 1,
                            "excerpt": "A settlement payment of €33,600.00 has been issued to you, net of your €1,000.00 policy deductible.",
                        }
                    ],
                }
            ],
        }
    )
    chunk = source(
        1,
        "A settlement payment of €33,600.00 has been issued to you, net of your €1,000.00 policy deductible.",
    )
    row = {
        "status": "completed",
        "request": {"document_ids": [1]},
        "actual": {"answer_kind": "answer", "answer": answer},
        "retrieval": {"status": "executed", "candidates": [chunk]},
        "generation": {"status": "executed", "evidence": [chunk]},
        "public_citations": [chunk],
    }
    result = score_rules(case, row, {"S": 1}, {"S": [chunk["content"]]})
    assert result["key_values"] == expected


def test_summary_and_markdown_report_count_filtered_loss_and_include_fingerprints():
    from scripts.strata_report import markdown_report, summarize

    row = {
        "status": "completed",
        "semantic": {"status": "not_executed"},
        "rules": {
            "outcome": "answer",
            "retrieval": {
                "status": "observed",
                "groups_hit": 1,
                "groups_total": 1,
                "all_groups_hit": True,
                "fact_hits": [True],
            },
            "generation": {"status": "not_executed"},
            "gold_pages": {
                "status": "observed",
                "groups_hit": 0,
                "groups_total": 1,
                "all_groups_hit": False,
                "fact_hits": [False],
            },
        },
    }
    summary = summarize({"positives": [row], "no_evidence": [], "scope_control": [], "comparisons": []}, {})
    assert summary["generation_missing_after_retrieval"] == 1

    md = markdown_report(
        {
            "input_kind": "strata",
            "suite_version": "strata-v1",
            "suite_sha256": "s" * 64,
            "collection_sha256": "c" * 64,
            "calibration_sha256": "a" * 64,
            "judge_mode": "real_services",
            "real_judge_api": True,
            "collection_metadata": {
                "run_mode": "real_services",
                "status": "collected",
                "real_local_embedding": True,
                "real_generation_api": True,
                "code_revision": "rev123",
                "code_sha256": "codehash123",
                "generation_model": "core-model",
                "embedding": {
                    "model": "BAAI/bge-m3",
                    "actual_revision": "emb-rev",
                    "embedding_profile": {"fingerprint": "emb-fp"},
                },
            },
            "judge_configuration": {
                "model": "judge-model",
                "rubric_version": "strata-semantic-v1",
                "prompt_sha256": "prompt-sha",
            },
            "summary": summary,
            "results": {"comparisons": []},
        }
    )
    for token in ("rev123", "codehash123", "core-model", "emb-fp", "prompt-sha", "a" * 64):
        assert token in md
