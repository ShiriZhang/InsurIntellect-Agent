"""Check the source files and annotations for the Strata benchmark."""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Annotated, Literal

import pymupdf
from pydantic import BaseModel, Field, StringConstraints


REPOSITORY = "NikolaiSachok/strata-insurance-corpus"
REVISION = "ec660d409e7c296a343f286d3dad8f648ffc0fbd"
MANIFEST_SHA256 = "a8fa1cde57b86ebd30c5e4c6b61afd7b8b67bf6b34bf69152ec54180986cf2fb"
GOLDEN_SHA256 = "a8642bb252e2419d3db8632d4e50320a3cc37867fa797498215e1e67850dfc7c"
DEFAULT_ROOT = Path("data/acceptance/strata")
NonBlank = Annotated[str, StringConstraints(pattern=r"\S")]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class SourceRelease(BaseModel):
    repository: Literal[REPOSITORY]
    revision: Literal[REVISION]
    manifest_sha256: Sha256
    golden_sha256: Sha256


class DocumentSource(BaseModel):
    path: NonBlank
    sha256: Sha256


class Evidence(BaseModel):
    document_id: NonBlank
    page: Annotated[int, Field(strict=True, ge=1)]
    excerpt: NonBlank


class KeyValue(BaseModel):
    value: NonBlank
    unit: NonBlank | None = None


class Fact(BaseModel):
    statement: NonBlank
    conditions: list[NonBlank]
    values: list[KeyValue]
    evidence: Annotated[list[Evidence], Field(min_length=1)]


class HumanReview(BaseModel):
    reviewer: NonBlank
    conclusion: Literal["verified"]
    pdf_sha256: dict[NonBlank, Sha256]
    case_sha256: Sha256


class PositiveCase(BaseModel):
    id: NonBlank
    question: NonBlank
    scope: Annotated[list[NonBlank], Field(min_length=1)]
    expected_terminal: Literal["complete"]
    reference_answer: NonBlank
    facts: Annotated[list[Fact], Field(min_length=1)]
    review: HumanReview | None = None


class NegativeCase(BaseModel):
    id: NonBlank
    question: NonBlank
    scope: Annotated[list[NonBlank], Field(min_length=1)]
    expected_terminal: Literal["refusal"]
    review_reason: NonBlank
    review: HumanReview


class NoEvidenceCase(NegativeCase):
    requested_fact: NonBlank


class ScopeControlCase(NegativeCase):
    positive_id: NonBlank
    out_of_scope_supporting_document_ids: Annotated[list[NonBlank], Field(min_length=1)]


class Suite(BaseModel):
    suite_version: NonBlank
    source: SourceRelease
    documents: Annotated[dict[NonBlank, DocumentSource], Field(min_length=1)]
    positives: Annotated[list[PositiveCase], Field(min_length=1)]
    no_evidence: list[NoEvidenceCase] = Field(default_factory=list)
    scope_control: list[ScopeControlCase] = Field(default_factory=list)
    comparison_positive_ids: list[NonBlank] = Field(default_factory=list)


def read_file(path: Path, expected_sha256: str | None = None) -> bytes:
    try:
        data = path.read_bytes()
    except FileNotFoundError as exc:
        raise ValueError(f"Missing file: {path}") from exc
    if expected_sha256 is not None and hashlib.sha256(data).hexdigest() != expected_sha256:
        raise ValueError(f"SHA-256 mismatch: {path}")
    return data


def rows_by_id(rows, key: str, source_name: str) -> dict:
    indexed = {}
    for row in rows:
        identifier = row[key]
        if identifier in indexed:
            raise ValueError(f"Duplicate ID in {source_name}: {identifier}")
        indexed[identifier] = row
    return indexed


def read_pdf_pages(root: Path, source: DocumentSource) -> list[str]:
    if PurePosixPath(source.path).is_absolute() or PureWindowsPath(source.path).anchor:
        raise ValueError(f"Invalid relative PDF path: {source.path}")
    pdf = (root / source.path).resolve()
    if not pdf.is_relative_to(root) or pdf.suffix.lower() != ".pdf":
        raise ValueError(f"Invalid relative PDF path: {source.path}")
    pdf_bytes = read_file(pdf, source.sha256)
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
        pages = [" ".join(page.get_text().split()) for page in document]
    if not any(pages):
        raise ValueError(f"PDF has no extractable text: {source.path}")
    return pages


def check_scope_control(case: ScopeControlCase, positives: dict[str, PositiveCase]) -> set[str]:
    positive = positives.get(case.positive_id)
    if positive is None:
        raise ValueError(f"{case.id}: Unknown paired positive: {case.positive_id}")
    if case.question != positive.question:
        raise ValueError(f"{case.id}: Scope control question differs from {positive.id}")
    supporting = {evidence.document_id for fact in positive.facts for evidence in fact.evidence}
    excluded = case.out_of_scope_supporting_document_ids
    if set(excluded) != supporting or len(excluded) != len(supporting):
        raise ValueError(f"{case.id}: Excluded documents must match the paired positive's evidence")
    if supporting.intersection(case.scope):
        raise ValueError(f"{case.id}: Supporting documents must be outside the request scope")
    return supporting


def check_scope(case: PositiveCase | NegativeCase, suite: Suite) -> set[str]:
    scope = set(case.scope)
    if unknown := scope - suite.documents.keys():
        raise ValueError(f"{case.id}: Unknown document ID in scope: {', '.join(sorted(unknown))}")
    if len(scope) != len(case.scope):
        raise ValueError(f"{case.id}: Duplicate document ID in scope")
    return scope


def check_review(case: PositiveCase | NegativeCase, document_ids: set[str], suite: Suite) -> None:
    if case.review is None:
        raise ValueError(f"{case.id}: Supplemental annotation requires human verification")
    expected_hashes = {doc_id: suite.documents[doc_id].sha256 for doc_id in document_ids}
    if case.review.pdf_sha256 != expected_hashes:
        raise ValueError(
            f"{case.id}: Human review hashes must match the selected PDFs and any paired sources"
        )
    content = json.dumps(case.model_dump(exclude={"review"}), sort_keys=True, ensure_ascii=False)
    if hashlib.sha256(content.encode("utf-8")).hexdigest() != case.review.case_sha256:
        raise ValueError(f"{case.id}: Human review does not match the case content")


def check_positive(case: PositiveCase, suite: Suite, original: dict, pages: dict) -> None:
    if (
        original.get("modality") != "text"
        or case.question != original["question"]
        or case.reference_answer != original["answer"]
    ):
        raise ValueError(f"Positive differs from its upstream text question or answer: {case.id}")
    scope = check_scope(case, suite)
    relevant = set(original["relevant_doc_ids"])
    for fact in case.facts:
        for evidence in fact.evidence:
            doc_id, page = evidence.document_id, evidence.page
            if doc_id not in scope or doc_id not in relevant:
                raise ValueError(f"{case.id}: Invalid evidence document ID: {doc_id}")
            if page > len(pages[doc_id]):
                raise ValueError(f"{case.id}: Invalid PDF page {page} for {doc_id}")
            if " ".join(evidence.excerpt.split()) not in pages[doc_id][page - 1]:
                raise ValueError(f"{case.id}: Excerpt is absent from {doc_id} PDF page {page}")
    check_review(case, scope, suite)


def requires_multiple_documents(case: PositiveCase) -> bool:
    sources_by_fact = [{item.document_id for item in fact.evidence} for fact in case.facts]
    return not set.intersection(*sources_by_fact)


def check_suite(root: Path, suite_path: Path, *, sample: bool = False) -> dict:
    """Verify the frozen cases and source mapping against local originals."""
    root = root.resolve()
    suite_bytes = read_file(suite_path)
    suite_digest = hashlib.sha256(suite_bytes).hexdigest()
    if (
        not sample
        and read_file(suite_path.with_suffix(".sha256")).decode("ascii").strip() != suite_digest
    ):
        raise ValueError(f"Frozen suite SHA-256 mismatch: {suite_path}")
    suite = Suite.model_validate_json(suite_bytes)
    if not sample and (
        suite.source.manifest_sha256 != MANIFEST_SHA256
        or suite.source.golden_sha256 != GOLDEN_SHA256
    ):
        raise ValueError("Source metadata hashes do not match the pinned Strata revision")
    manifest_bytes = read_file(root / "manifest.json", suite.source.manifest_sha256)
    golden_bytes = read_file(root / "golden.jsonl", suite.source.golden_sha256)
    manifest = rows_by_id(json.loads(manifest_bytes)["documents"], "doc_id", "manifest.json")
    golden = rows_by_id(
        (json.loads(line) for line in golden_bytes.splitlines() if line.strip()),
        "id",
        "golden.jsonl",
    )
    pages = {}
    for doc_id, source in suite.documents.items():
        row = manifest.get(doc_id)
        if row is None:
            raise ValueError(f"Unknown document ID in Strata manifest: {doc_id}")
        if (
            row["format"] != "pdf"
            or row.get("is_scanned", False)
            or DocumentSource.model_validate(row) != source
        ):
            raise ValueError(f"Strata manifest PDF mapping mismatch: {doc_id}")
        pages[doc_id] = read_pdf_pages(root, source)
    positives = {}
    for case in suite.positives:
        if case.id in positives or case.id not in golden:
            raise ValueError(f"Unknown or duplicate upstream question ID: {case.id}")
        positives[case.id] = case
        check_positive(case, suite, golden[case.id], pages)
    seen = set(positives)
    for case in suite.no_evidence + suite.scope_control:
        if case.id in seen:
            raise ValueError(f"Duplicate case ID: {case.id}")
        seen.add(case.id)
        scope = check_scope(case, suite)
        if isinstance(case, ScopeControlCase):
            scope.update(check_scope_control(case, positives))
        check_review(case, scope, suite)
    comparison_ids = set(suite.comparison_positive_ids)
    if unknown := comparison_ids - positives.keys():
        raise ValueError(f"Unknown comparison positive ID: {', '.join(sorted(unknown))}")
    if len(comparison_ids) != len(suite.comparison_positive_ids):
        raise ValueError("Duplicate comparison positive ID")
    counts = {
        "verified_positive_count": len(positives),
        "verified_no_evidence_count": len(suite.no_evidence),
        "verified_scope_control_count": len(suite.scope_control),
        "comparison_count": len(comparison_ids),
    }
    if not sample:
        expected_counts = {
            "verified_positive_count": 30,
            "verified_no_evidence_count": 5,
            "verified_scope_control_count": 5,
            "comparison_count": 10,
        }
        if counts != expected_counts:
            raise ValueError(
                f"Expected 30 positives, 5 no-evidence, 5 scope controls, and 10 comparisons. Found {counts}"
            )
        if {requires_multiple_documents(positives[id_]) for id_ in comparison_ids} != {False, True}:
            raise ValueError(
                "Comparisons must include single-document and cross-document positives"
            )
    return {
        "input_kind": "sample" if sample else "strata",
        "suite_version": suite.suite_version,
        "suite_sha256": suite_digest,
        "source": suite.source.model_dump(),
        "documents": {doc_id: source.model_dump() for doc_id, source in suite.documents.items()},
        **counts,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="Validate local source files and annotations")
    check.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    check.add_argument(
        "--suite", type=Path, help="Path to the input JSON (default: ROOT/suite.json)"
    )
    check.add_argument("--sample", action="store_true", help="Allow a smaller validation fixture")
    collect = commands.add_parser(
        "collect", help="Collect raw answers with the configured services"
    )
    collect.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    collect.add_argument(
        "--suite", type=Path, help="Path to the frozen JSON (default: ROOT/suite.json)"
    )
    collect.add_argument(
        "--output-dir", type=Path, required=True, help="Path to a new run directory"
    )
    collect.add_argument("--ingest-timeout", type=float, default=3600)
    collect.add_argument("--sample", action="store_true", help="Allow a smaller validation fixture")
    calibration = commands.add_parser(
        "calibrate", help="Check a judge against human-reviewed examples"
    )
    calibration.add_argument("--judge-model")
    calibration.add_argument("--output", type=Path, required=True)
    score = commands.add_parser("score", help="Score a saved Strata collection")
    score.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    score.add_argument("--suite", type=Path)
    score.add_argument("--collection", type=Path, required=True)
    score.add_argument("--output-dir", type=Path, required=True)
    score.add_argument("--judge-model")
    score.add_argument(
        "--calibration", type=Path, help="A passed calibration for this judge configuration"
    )
    score.add_argument("--sample", action="store_true", help="Allow a smaller validation fixture")
    arguments = parser.parse_args()
    if arguments.command == "calibrate":
        import asyncio
        from scripts.strata_calibration import calibrate
        from scripts.strata_semantic import SemanticJudge

        async def run_calibration():
            judge = SemanticJudge(arguments.judge_model)
            try:
                return await calibrate(judge)
            finally:
                await judge.close()

        result = asyncio.run(run_calibration())
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        arguments.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(result["status"])
        if result["status"] != "passed":
            parser.exit(1)
        return
    suite_path = arguments.suite or arguments.root / "suite.json"
    try:
        result = check_suite(arguments.root, suite_path, sample=getattr(arguments, "sample", False))
        if arguments.command == "score":
            import asyncio
            from scripts.strata_report import markdown_report, score_collection
            from scripts.strata_semantic import SemanticJudge

            if not getattr(arguments, "sample", False) and not arguments.calibration:
                raise ValueError("Scoring a frozen suite requires --calibration")
            arguments.output_dir.mkdir(parents=True, exist_ok=False)
            suite = Suite.model_validate_json(read_file(suite_path, result["suite_sha256"]))

            async def score_run():
                judge = SemanticJudge(arguments.judge_model)
                try:
                    if arguments.calibration:
                        calibration_bytes = read_file(arguments.calibration)
                        calibration = json.loads(calibration_bytes)
                        if (
                            calibration.get("status") != "passed"
                            or calibration.get("configuration") != judge.configuration()
                        ):
                            raise ValueError(
                                "Calibration did not pass for the selected judge configuration"
                            )
                    scored = await score_collection(
                        arguments.root, suite, result, arguments.collection, judge
                    )
                    if arguments.calibration:
                        scored["calibration_sha256"] = hashlib.sha256(calibration_bytes).hexdigest()
                    return scored
                finally:
                    await judge.close()

            scored = asyncio.run(score_run())
            (arguments.output_dir / "scores.json").write_text(
                json.dumps(scored, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
            (arguments.output_dir / "summary.md").write_text(
                markdown_report(scored), encoding="utf-8"
            )
            return
        if arguments.command == "collect":
            from scripts.strata_collection import collect_suite

            if not 0 < arguments.ingest_timeout < float("inf"):
                raise ValueError("--ingest-timeout must be positive and finite")
            suite_bytes = read_file(suite_path, result["suite_sha256"])
            report_path, status = collect_suite(
                arguments.root,
                Suite.model_validate_json(suite_bytes),
                result,
                arguments.output_dir,
                ingest_timeout=arguments.ingest_timeout,
            )
            print(json.dumps({"status": status, "report": str(report_path)}))
            if status != "collected":
                parser.exit(1)
            return
    except (ValueError, KeyError, TypeError, OSError, pymupdf.FileDataError) as error:
        parser.exit(1, f"Strata validation failed: {error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
