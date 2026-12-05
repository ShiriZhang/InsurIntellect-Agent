"""Score saved Strata records and write reproducible per-case and summary reports."""

from collections import Counter
from hashlib import sha256
import json
from math import floor
from statistics import median

from scripts.run_strata_benchmark import read_pdf_pages, rows_by_id
from scripts.strata_semantic import score_case


GROUPS = ("positives", "no_evidence", "scope_control", "comparisons")


def latency(values):
    samples = sorted(value for value in values if value is not None)
    if not samples:
        return {"samples": 0, "median_seconds": None, "p95_seconds": None}
    position = (len(samples) - 1) * 0.95
    lower = floor(position)
    p95 = samples[lower] + (position - lower) * (
        samples[min(lower + 1, len(samples) - 1)] - samples[lower]
    )
    return {"samples": len(samples), "median_seconds": median(samples), "p95_seconds": p95}


def finding_counts(rows, field):
    values = [
        row["status"]
        if row["status"] != "completed"
        else row.get(field, row["rules"].get(field, "undetermined"))
        for row in rows
    ]
    counts = Counter(values)
    return {"denominator": len(rows), "observed": counts["pass"] + counts["fail"], **dict(counts)}


def coverage(rows, stage):
    entries = [row["rules"].get(stage, {"status": "not_executed"}) for row in rows]
    measured = [entry for entry in entries if entry["status"] == "observed"]
    return {
        "denominator": len(rows),
        "observed": len(measured),
        "mean_recall": (
            sum(entry["groups_hit"] / entry["groups_total"] for entry in measured) / len(measured)
        )
        if measured
        else None,
        "all_groups": sum(entry["all_groups_hit"] for entry in measured),
        "missing_groups": sum(not entry["all_groups_hit"] for entry in measured),
        "status_counts": dict(Counter(entry["status"] for entry in entries)),
    }


def _missing_after_retrieval(row):
    ret = row["rules"].get("retrieval", {})
    gen = row["rules"].get("generation", {})
    if ret.get("status") != "observed":
        return False
    ret_hits = ret.get("fact_hits", [])
    if gen.get("status") == "observed":
        gen_hits = gen.get("fact_hits", [])
    elif gen.get("status") == "not_executed":
        gen_hits = [False] * len(ret_hits)
    else:
        return False
    return any(retrieved and not sent for retrieved, sent in zip(ret_hits, gen_hits))


def summarize(results, documents):
    positives = results["positives"]
    all_rows = [row for group in GROUPS for row in results[group]]
    e2e = [row for group in GROUPS[:-1] for row in results[group]]
    gold = coverage(positives, "gold_pages")
    groups = {}
    for group, rows in results.items():
        groups[group] = {
            "denominator": len(rows),
            "complete_pass": finding_counts(rows, "complete_pass"),
            "status_counts": dict(Counter(row["status"] for row in rows)),
            "outcome_counts": dict(Counter(row["rules"]["outcome"] for row in rows)),
            "outside_scope": sum(bool(row["rules"].get("outside_scope_documents")) for row in rows),
            "semantic_coverage": sum(row["semantic"]["status"] == "judged" for row in rows),
            "semantic_status_counts": dict(Counter(row["semantic"]["status"] for row in rows)),
            "semantic_failure_reasons": dict(
                Counter(
                    row["semantic"]["reason"]
                    for row in rows
                    if row["semantic"].get("status") == "undetermined"
                    and row["semantic"].get("reason")
                )
            ),
            "failure_counts": dict(
                Counter(
                    f"{row.get('failure_stage') or 'unknown'}/{row['failure_code']}"
                    for row in rows
                    if row.get("failure_code")
                )
            ),
        }
    return {
        "ingestion": {
            "denominator": len(documents),
            "status_counts": dict(
                Counter(value.get("status", "not_executed") for value in documents.values())
            ),
            "documents": documents,
        },
        "groups": groups,
        "retrieval_top5": coverage(positives, "retrieval"),
        "generation_coverage": coverage(positives, "generation"),
        "generation_missing_after_retrieval": sum(
            _missing_after_retrieval(row) for row in positives
        ),
        "gold_page_hits": {
            "passed": gold["all_groups"],
            "denominator": len(positives),
            "observed": gold["observed"],
        },
        "answer_and_citations": {
            key: finding_counts(positives, key)
            for key in (
                "answer_correct",
                "conditions_complete",
                "key_values",
                "citation_location",
                "citation_support",
            )
        },
        "performance": {
            "first_visible": latency(row.get("first_token_seconds") for row in e2e),
            "terminal": latency(row.get("terminal_seconds") for row in e2e),
            "application_provider_calls": sum(
                row.get("application_provider_calls", 0) for row in e2e
            ),
            "application_timeouts": sum(row.get("failure_code") == "timeout" for row in e2e),
            "comparison_provider_calls": sum(
                row.get("comparison_provider_calls", 0) for row in results["comparisons"]
            ),
            "comparison_timeouts": sum(
                row.get("failure_code") == "timeout" for row in results["comparisons"]
            ),
            "judge_calls": sum(row["semantic"].get("calls", 0) for row in all_rows),
            "judge_provider_calls": sum(
                row["semantic"].get("provider_calls", 0) for row in all_rows
            ),
            "judge_latency": latency(row["semantic"].get("seconds") for row in all_rows),
            "judge_total_seconds": sum(row["semantic"].get("seconds") or 0 for row in all_rows),
        },
    }


async def score_collection(root, suite, validation, collection_path, judge):
    raw = collection_path.read_bytes()
    collection = json.loads(raw)
    for field in ("suite_version", "suite_sha256"):
        if collection.get(field) != validation[field]:
            raise ValueError(f"Collection {field} does not match the frozen suite")
    documents = collection.get("documents", {})
    for identifier, record in documents.items():
        source = suite.documents.get(identifier)
        if source is None or record.get("sha256") != source.sha256:
            raise ValueError(f"Collection source does not match the frozen suite: {identifier}")
    documents = {
        identifier: {
            **source.model_dump(),
            "status": "not_executed",
            **documents.get(identifier, {}),
        }
        for identifier, source in suite.documents.items()
    }
    runtime_ids = {
        identifier: record.get("document_id") for identifier, record in documents.items()
    }
    document_names = {
        identifier: (record.get("actual") or {}).get("name")
        for identifier, record in documents.items()
    }
    pages = {
        identifier: read_pdf_pages(root.resolve(), doc)
        for identifier, doc in suite.documents.items()
    }
    records = rows_by_id(collection.get("cases", []), "case_id", "application")
    comparisons = rows_by_id(collection.get("comparisons", []), "case_id", "comparisons")
    cases = {case.id: case for group in GROUPS[:-1] for case in getattr(suite, group)}
    if records.keys() - cases.keys() or comparisons.keys() - set(suite.comparison_positive_ids):
        raise ValueError("Collection contains case IDs outside the frozen suite")
    results = {}
    paired = {}
    for group in GROUPS:
        rows = []
        case_list = (
            (cases[identifier] for identifier in suite.comparison_positive_ids)
            if group == "comparisons"
            else getattr(suite, group)
        )
        indexed = comparisons if group == "comparisons" else records
        for case in case_list:
            record = indexed.get(case.id, {"status": "not_executed"})
            row = {
                "case_id": case.id,
                "status": record["status"],
                **{
                    key: record.get(key)
                    for key in (
                        "failure_stage",
                        "failure_code",
                        "first_token_seconds",
                        "terminal_seconds",
                        "seconds",
                    )
                },
                (
                    "comparison_provider_calls"
                    if group == "comparisons"
                    else "application_provider_calls"
                ): record.get("generation", {}).get("provider_calls", 0),
                **await score_case(
                    case, record, runtime_ids, pages, judge, document_names=document_names
                ),
            }
            if group == "positives":
                paired[case.id] = row["complete_pass"]
            if group == "comparisons":
                row["application_complete_pass"] = paired[case.id]
            rows.append(row)
        results[group] = rows
    from scripts.strata_observation import uses_real_openai
    from scripts.strata_semantic import SemanticJudge

    is_real_judge = type(judge) is SemanticJudge and uses_real_openai()
    judge_mode = "real_services" if is_real_judge else "test_doubles"
    real_judge_api = bool(
        is_real_judge
        and any(
            row["semantic"]["status"] == "judged" and row["semantic"].get("provider_calls", 0) > 0
            for group in GROUPS
            for row in results[group]
        )
    )
    return {
        "input_kind": validation.get("input_kind", "strata"),
        "suite_version": validation["suite_version"],
        "suite_sha256": validation["suite_sha256"],
        "collection_sha256": sha256(raw).hexdigest(),
        "collection_metadata": {
            key: value
            for key, value in collection.items()
            if key not in {"cases", "comparisons", "documents"}
        },
        "judge_mode": judge_mode,
        "real_judge_api": real_judge_api,
        "judge_configuration": judge.configuration(),
        "summary": summarize(results, documents),
        "results": results,
    }


def markdown_report(report):
    summary = report["summary"]
    run = report["collection_metadata"]
    embedding = run.get("embedding") or {}
    emb_profile = (embedding.get("embedding_profile") or {}).get("fingerprint")
    judge_cfg = report["judge_configuration"]
    lines = [
        "# Strata benchmark results",
        "",
        f"- Input kind: {report.get('input_kind', run.get('input_kind', 'unknown'))}",
        f"- Suite: {report['suite_version']} ({report['suite_sha256']})",
        f"- Collection: {report['collection_sha256']}",
        f"- Code fingerprint: {run.get('code_revision', 'unknown')} ({run.get('code_sha256', 'unknown')})",
        f"- Application model: {run.get('generation_model', 'unknown')}",
        (
            f"- Embedding: {embedding.get('model', 'unknown')} "
            f"(revision={embedding.get('actual_revision') or embedding.get('revision') or 'unknown'}, "
            f"profile={emb_profile or 'unknown'})"
        ),
        f"- Run mode and status: {run.get('run_mode', 'unknown')}, {run.get('status', 'unknown')}",
        (
            f"- Service verification: real_local_embedding={run.get('real_local_embedding', False)}, "
            f"real_generation_api={run.get('real_generation_api', False)}, "
            f"judge_mode={report.get('judge_mode', 'unknown')}, "
            f"real_judge_api={report.get('real_judge_api', False)}"
        ),
        (
            f"- Judge: {judge_cfg['model']} ({judge_cfg['rubric_version']}, "
            f"prompt={judge_cfg.get('prompt_sha256', 'unknown')}, "
            f"calibration={report.get('calibration_sha256', 'none')})"
        ),
        "",
        "## Outcome by group",
        "",
        "| Group | Planned | Passed | Judged | Outside scope | Execution status | Outcomes |",
        "| --- | ---: | ---: | ---: | ---: | --- | --- |",
    ]
    for group, stats in summary["groups"].items():
        score = stats["complete_pass"]
        lines.append(
            f"| {group} | {stats['denominator']} | {score.get('pass', 0)} | {score['observed']} | "
            f"{stats['outside_scope']} | {stats['status_counts']} | {stats['outcome_counts']} |"
        )
    lines.extend(["", "## Evidence, answers, and timing", ""])
    for field in (
        "ingestion",
        "retrieval_top5",
        "generation_coverage",
        "gold_page_hits",
        "answer_and_citations",
        "performance",
    ):
        data = {k: v for k, v in summary[field].items() if k != "documents"}
        lines.append(f"- **{field}** — `{json.dumps(data, ensure_ascii=False)}`")
    lines.append(
        f"- **Evidence found in the top five but missing from generation** — {summary['generation_missing_after_retrieval']}"
    )
    lines.extend(
        [
            "",
            "## Execution failures and scoring coverage",
            "",
            "| Group | Failure stage and code | Semantic scoring status | Semantic failure reasons |",
            "| --- | --- | --- | --- |",
        ]
    )
    for group, stats in summary["groups"].items():
        lines.append(
            f"| {group} | {stats['failure_counts']} | {stats['semantic_status_counts']} | "
            f"{stats.get('semantic_failure_reasons', {})} |"
        )
    for identifier, document in summary["ingestion"]["documents"].items():
        if document.get("failure_code"):
            lines.append(
                f"- {identifier} — {document.get('failure_stage')} / {document['failure_code']}"
            )
    lines.extend(
        [
            "",
            "## Correct-evidence pairs",
            "",
            "| Case | Application | Correct-evidence comparison | Run status |",
            "| --- | --- | --- | --- |",
        ]
    )
    for row in report["results"]["comparisons"]:
        lines.append(
            f"| {row['case_id']} | {row['application_complete_pass']} | {row['complete_pass']} | {row['status']} |"
        )
    lines.extend(
        ["", "See the JSON report for each case, its evidence checks, and failure reasons.", ""]
    )
    return "\n".join(lines)
