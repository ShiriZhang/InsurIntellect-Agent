"""Run independent, human-reviewed examples through the configured Strata judge."""

from scripts.run_strata_benchmark import PositiveCase
from scripts.strata_semantic import score_case


def calibration_examples():
    clause = "Accidental loss is covered up to EUR 250 if reported within 10 days."
    unrelated = "The claims line opens at 9 a.m."
    equivalent = "A claim reported within 10 days can receive up to EUR 250 for accidental loss."
    case = PositiveCase.model_validate(
        {
            "id": "calibration-accidental-loss",
            "question": "What is the accidental loss coverage limit, and when must it be reported?",
            "scope": ["calibration-policy"],
            "expected_terminal": "complete",
            "reference_answer": "EUR 250, provided the accidental loss is reported within 10 days.",
            "facts": [
                {
                    "statement": "The accidental loss coverage limit is EUR 250.",
                    "conditions": ["The accidental loss must be reported within 10 days."],
                    "values": [{"value": "250", "unit": "EUR"}],
                    "evidence": [
                        {"document_id": "calibration-policy", "page": 1, "excerpt": clause}
                    ],
                }
            ],
        }
    )
    answer = "Report an accidental loss within 10 days to qualify for up to €250 [1]."
    examples = [
        ("equivalent_wording", answer, 1, clause, {"complete_pass": "pass"}),
        (
            "missing_condition",
            "The accidental loss limit is EUR 250 [1].",
            1,
            clause,
            {"conditions_complete": "fail", "complete_pass": "fail"},
        ),
        (
            "wrong_amount",
            answer.replace("€250", "EUR 260"),
            1,
            clause,
            {"key_values": "fail", "complete_pass": "fail"},
        ),
        (
            "wrong_currency",
            answer.replace("€250", "USD 250"),
            1,
            clause,
            {"key_values": "fail", "complete_pass": "fail"},
        ),
        (
            "valid_but_irrelevant_citation",
            answer,
            1,
            unrelated,
            {"citation_location": "pass", "citation_support": "fail", "complete_pass": "fail"},
        ),
        (
            "equivalent_unannotated_page",
            answer,
            2,
            equivalent,
            {"gold_page_hit": False, "citation_support": "pass", "complete_pass": "pass"},
        ),
    ]
    for identifier, output, page, excerpt, expected in examples:
        yield (
            identifier,
            case,
            {
                "status": "completed",
                "actual": {"answer_kind": "answer", "answer": output},
                "public_citations": [{"document_id": 1, "page_number": page, "content": excerpt}],
            },
            {"calibration-policy": 1},
            {"calibration-policy": [f"{clause} {unrelated}", equivalent]},
            expected,
        )


async def calibrate(judge):
    results = []
    for identifier, case, row, ids, pages, expected in calibration_examples():
        result = await score_case(case, row, ids, pages, judge)
        observed = {
            **result,
            **result["rules"],
            "gold_page_hit": result["rules"]["gold_pages"]["all_groups_hit"],
        }
        results.append(
            {
                "example_id": identifier,
                "expected": expected,
                "observed": {key: observed[key] for key in expected},
                "matched": result["semantic"]["status"] == "judged"
                and all(observed[key] == value for key, value in expected.items()),
                "semantic": result["semantic"],
            }
        )
    return {
        "status": "passed" if all(row["matched"] for row in results) else "not_passed",
        "configuration": judge.configuration(),
        "human_expectations": "Confirmed by the user for all five behavior categories.",
        "examples": results,
    }
