import hashlib
import json
import subprocess
import sys

import pymupdf
import pytest


def bind_review(case):
    content = {key: value for key, value in case.items() if key != "review"}
    payload = json.dumps(content, sort_keys=True, ensure_ascii=False).encode("utf-8")
    case["review"]["case_sha256"] = hashlib.sha256(payload).hexdigest()


@pytest.fixture
def sample(tmp_path):
    pdf = tmp_path / "policy.pdf"
    with pymupdf.open() as document:
        document.new_page().insert_text((60, 70), "The annual premium is EUR 250.")
        document.save(pdf)
    sha256 = hashlib.sha256(pdf.read_bytes()).hexdigest()
    source = {"doc_id": "DOC-A", "path": pdf.name, "format": "pdf", "sha256": sha256}
    question = {
        "id": "Q-A",
        "question": "What is the annual premium?",
        "modality": "text",
        "answer": "EUR 250",
        "relevant_doc_ids": ["DOC-A"],
    }
    manifest = tmp_path / "manifest.json"
    golden = tmp_path / "golden.jsonl"
    manifest.write_text(json.dumps({"documents": [source]}), encoding="utf-8")
    golden.write_text(json.dumps(question) + "\n", encoding="utf-8")
    suite = {
        "suite_version": "sample-v1",
        "source": {
            "repository": "NikolaiSachok/strata-insurance-corpus",
            "revision": "ec660d409e7c296a343f286d3dad8f648ffc0fbd",
            "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
            "golden_sha256": hashlib.sha256(golden.read_bytes()).hexdigest(),
        },
        "documents": {"DOC-A": {"path": pdf.name, "sha256": sha256}},
        "positives": [
            {
                "id": "Q-A",
                "question": question["question"],
                "scope": ["DOC-A"],
                "expected_terminal": "complete",
                "reference_answer": "EUR 250",
                "facts": [
                    {
                        "statement": "The annual premium is EUR 250.",
                        "conditions": [],
                        "values": [{"value": "250", "unit": "EUR"}],
                        "evidence": [
                            {
                                "document_id": "DOC-A",
                                "page": 1,
                                "excerpt": "The annual premium is EUR 250.",
                            }
                        ],
                    }
                ],
                "review": {
                    "reviewer": "Synthetic test reviewer",
                    "conclusion": "verified",
                    "pdf_sha256": {"DOC-A": sha256},
                },
            }
        ],
    }
    bind_review(suite["positives"][0])
    return suite, pdf


def run_check(suite, root):
    path = root / "suite.json"
    path.write_text(json.dumps(suite), encoding="utf-8")
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "scripts.run_strata_benchmark",
            "check",
            "--root",
            str(root),
            "--suite",
            str(path),
            "--sample",
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def test_check_reports_verified_sample(sample):
    suite, pdf = sample
    result = run_check(suite, pdf.parent)

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["suite_version"] == "sample-v1"


@pytest.mark.parametrize(
    ("problem", "message"),
    [
        ("missing_file", "Missing file:"),
        ("changed_file", "SHA-256 mismatch:"),
        ("unknown_document", "Unknown document ID in scope: DOC-UNKNOWN"),
        ("wrong_page", "Invalid PDF page 2 for DOC-A"),
        ("unreviewed", "Supplemental annotation requires human verification"),
        ("wrong_excerpt", "Excerpt is absent from DOC-A PDF page 1"),
        ("stale_review", "Human review hashes must match the selected PDFs"),
    ],
)
def test_check_rejects_invalid_sample(sample, problem, message):
    suite, pdf = sample
    case = suite["positives"][0]
    evidence = case["facts"][0]["evidence"][0]
    match problem:
        case "missing_file":
            pdf.unlink()
        case "changed_file":
            pdf.write_bytes(b"changed")
        case "unknown_document":
            case["scope"] = ["DOC-UNKNOWN"]
        case "wrong_page":
            evidence["page"] = 2
        case "unreviewed":
            del case["review"]
        case "wrong_excerpt":
            evidence["excerpt"] = "The annual premium is EUR 500."
        case "stale_review":
            case["review"]["pdf_sha256"]["DOC-A"] = "0" * 64

    result = run_check(suite, pdf.parent)

    assert result.returncode == 1
    assert message in result.stderr


@pytest.fixture
def sample_with_negatives(sample):
    suite, pdf = sample
    decoy = pdf.parent / "other-policy.pdf"
    with pymupdf.open() as document:
        document.new_page().insert_text((60, 70), "Another policy costs EUR 800 per year.")
        document.save(decoy)
    sha256 = hashlib.sha256(decoy.read_bytes()).hexdigest()
    source = {"path": decoy.name, "sha256": sha256}
    suite["documents"]["DOC-B"] = source
    manifest_path = pdf.parent / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest["documents"].append({"doc_id": "DOC-B", "format": "pdf", **source})
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    suite["source"]["manifest_sha256"] = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    review = {
        "reviewer": "Synthetic test reviewer",
        "conclusion": "verified",
        "pdf_sha256": {"DOC-B": sha256},
    }
    suite["no_evidence"] = [
        {
            "id": "N-1",
            "question": "What is the cancellation fee?",
            "scope": ["DOC-B"],
            "expected_terminal": "refusal",
            "requested_fact": "Cancellation fee",
            "review_reason": "The selected policy does not list a cancellation fee.",
            "review": review,
        }
    ]
    suite["scope_control"] = [
        {
            "id": "S-1",
            "positive_id": "Q-A",
            "question": suite["positives"][0]["question"],
            "scope": ["DOC-B"],
            "expected_terminal": "refusal",
            "out_of_scope_supporting_document_ids": ["DOC-A"],
            "review_reason": "The selected PDF describes another policy.",
            "review": {
                **review,
                "pdf_sha256": {"DOC-A": suite["documents"]["DOC-A"]["sha256"], "DOC-B": sha256},
            },
        }
    ]
    suite["comparison_positive_ids"] = ["Q-A"]
    bind_review(suite["no_evidence"][0])
    bind_review(suite["scope_control"][0])
    return suite, pdf.parent


def test_check_rejects_scope_control_with_a_different_question(sample_with_negatives):
    suite, root = sample_with_negatives
    suite["scope_control"][0]["question"] = "What is the monthly premium?"

    result = run_check(suite, root)

    assert result.returncode == 1
    assert "S-1: Scope control question differs from Q-A" in result.stderr


def test_check_reports_verified_negative_cases_and_comparison(sample_with_negatives):
    suite, root = sample_with_negatives

    result = run_check(suite, root)

    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["verified_no_evidence_count"] == 1
    assert summary["verified_scope_control_count"] == 1
    assert summary["comparison_count"] == 1


def test_check_rejects_scope_control_with_support_in_scope(sample_with_negatives):
    suite, root = sample_with_negatives
    suite["scope_control"][0]["scope"].append("DOC-A")

    result = run_check(suite, root)

    assert result.returncode == 1
    assert "S-1: Supporting documents must be outside the request scope" in result.stderr


def test_check_rejects_comparison_pointing_to_a_negative_case(sample_with_negatives):
    suite, root = sample_with_negatives
    suite["comparison_positive_ids"] = ["N-1"]

    result = run_check(suite, root)

    assert result.returncode == 1
    assert "Unknown comparison positive ID: N-1" in result.stderr


def test_check_rejects_edited_negative_reusing_human_review(sample_with_negatives):
    suite, root = sample_with_negatives
    suite["no_evidence"][0]["question"] = "What is the annual premium?"

    result = run_check(suite, root)

    assert result.returncode == 1
    assert "N-1: Human review does not match the case content" in result.stderr
