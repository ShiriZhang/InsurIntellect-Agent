"""Repeat exposed missing-evidence failures on the actual scoped retrieval path.
Cached query vectors are from the real pinned encoder, never a fake model.
"""
import json
from pathlib import Path
from sqlalchemy import create_engine
from app.services.index_coordinator import IndexCoordinator
from app.services.embedding_service import EmbeddingService
from app.services import citation_policy
from scripts.diagnose_qa_runtime import baseline_library


def main():
    root = Path(__file__).resolve().parents[1]
    baseline = json.loads((root / "docs/evaluation/runs/batch-10-first-real-run.json").read_text(encoding="utf-8"))
    dataset = json.loads((root / "docs/evaluation/bilingual-qa-v1.json").read_text(encoding="utf-8"))
    cases = [c for c in dataset["acceptance"] if c["group"] == "zh-to-en"]
    facts = {f["id"]: f for f in dataset["facts"]}
    profile = baseline["embedding"]["embedding_profile"]
    cache_path = root / "temp/clause-query-vectors.json"
    if cache_path.exists():
        cache = json.loads(cache_path.read_text(encoding="utf-8"))
        assert cache["profile"] == profile
    else:
        model = EmbeddingService()
        model.preflight()
        model.require_compatible(profile)
        cache = {"profile": profile, "vectors": {c["id"]: model.embed_query(c["question"]) for c in cases}}
        cache_path.write_text(json.dumps(cache), encoding="utf-8")
    library = baseline_library(baseline)
    engine = create_engine("sqlite:///" + (library / "library.db").as_posix())
    coordinator = IndexCoordinator(engine, vector_root=library / "vectors", processed_root=library / "processed")
    coordinator.recover()
    results = []
    def compact(text): return "".join(text.split()).casefold()
    try:
        for case in cases:
            ids = [baseline["documents"][s]["document_id"] for s in case["document_ids"]]
            with coordinator.open_view(ids, profile) as view:
                raw = view.search(case["question"], cache["vectors"][case["id"]])
                chunks = citation_policy.curate_citations(citation_policy.eligible_evidence(raw, .32), case["question"], limit=8)
                text = compact("\n".join(c["content"] for c in chunks))
                anchors = [e["anchor"] for f in case["fact_ids"] for e in facts[f]["evidence"]]
                missing = [a for a in anchors if compact(a) not in text]
                results.append({"case_id": case["id"], "missing_anchors": missing, "chunks": chunks})
                print(case["id"], "PASS" if not missing else "FAIL", "missing", len(missing), flush=True)
        (root / "temp/clause-retrieval-probe.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        assert all(not r["missing_anchors"] for r in results), "required original clauses absent from selected evidence"
    finally:
        engine.dispose()


if __name__ == "__main__": main()
