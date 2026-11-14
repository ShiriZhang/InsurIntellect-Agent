import pytest
from app.services.citation_policy import align_quoted_citations, curate_citations, is_weak_citation_chunk


def test_quote_alignment_preserves_ambiguous_or_cross_document_attributions():
    quote = 'Cover will end at the end of the term.'
    passage = f'- [1]：“{quote}”'
    original = {'document_id': 1, 'page_number': 2, 'content': 'Policy term is stated in the schedule.'}
    supporting = {'document_id': 1, 'page_number': 3, 'content': quote}
    assert align_quoted_citations(passage, [original, supporting, dict(supporting)]) == f'- [2]：“{quote}”'
    assert align_quoted_citations(passage, [original, supporting, {**supporting, 'page_number': 4}]) == passage
    assert align_quoted_citations(passage, [original, {**supporting, 'document_id': 2}]) == passage
    assert align_quoted_citations(passage, [original, {**supporting, 'content': quote.replace('end', 'stop')}]) == passage


@pytest.mark.parametrize("content", ["LHO/Example Plan/CCN1.202610.1\n", "Conditions for Example Plan\nLHO/Example Plan/CCN1.202610.1", "Page 4 of 20", "PL/Example Plan/202204E\nPage 4 of 20"])
def test_document_furniture_does_not_consume_evidence_slots(content):
    assert is_weak_citation_chunk({"content": content})
    assert not curate_citations([{"content": content, "similarity_score": .9}], "示例产品有哪些选项？")


def test_short_real_clause_is_not_furniture():
    assert not is_weak_citation_chunk({"content": "No claims are payable during the waiting period."})


@pytest.mark.parametrize('content', ['Cancer/Stroke/Heart attack', 'HIV/AIDS/ARC', 'Conditions for benefit payment'])
def test_clause_table_entries_and_headings_are_not_page_furniture(content):
    assert not is_weak_citation_chunk({'content': content})


from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models.database_models import DocumentChunk
from test_index_coordinator import library, candidate  # noqa: F401


def test_selected_slice_includes_adjacent_condition_with_original_identity(library, monkeypatch):
    ingestion, coordinator, _ = library
    item = candidate(library, text="\n".join([f"Condition {i}: the claimant must supply required supporting records." for i in range(8)]))
    version = coordinator.publish(item.document_id, item.attempt)
    with Session(ingestion.engine) as db:
        rows = list(db.scalars(select(DocumentChunk).order_by(DocumentChunk.page_chunk_index)))
        seed, following = rows[0].vector_id, rows[1].content
    monkeypatch.setattr(coordinator.vectors, "query", lambda *a, **kw: ([seed], {seed: 0.0}))
    with coordinator.open_current_view([item.document_id]) as view:
        result = view.search("What conditions apply?", [1., .5, .25], top_k=1)
        assert len(result) == 1 and following in result[0]["content"]
        assert result[0]["document_id"] == item.document_id and result[0]["page_number"] == 1


def test_mixed_language_question_keeps_explicit_english_clause_terms():
    from rank_bm25 import BM25Plus
    from app.services.retrieval_text import tokenize_retrieval, rank_lexical_candidates
    tokens = [tokenize_retrieval("Example Plan premium information"), tokenize_retrieval("Terminal illness benefit is payable")]
    ids, _ = rank_lexical_candidates(BM25Plus(tokens), ["brand", "clause"], "terminal illness 的给付条件是什么？")
    assert 'clause' in ids


def test_footer_words_do_not_supply_brand_only_lexical_matches():
    from rank_bm25 import BM25Plus
    from app.services.retrieval_text import tokenize_retrieval, rank_lexical_candidates
    tokens = [tokenize_retrieval('Example Plan premium information'), tokenize_retrieval('Terminal illness benefit')]
    ids, _ = rank_lexical_candidates(BM25Plus(tokens), ['brand', 'clause'],
        'Example Plan的terminal illness给付条件是什么？', ignored_tokens={'example', 'plan'})
    assert ids == ['clause']


def test_number_alone_does_not_identify_clause_for_chinese_question():
    from rank_bm25 import BM25Plus
    from app.services.retrieval_text import tokenize_retrieval, rank_lexical_candidates
    tokens = [tokenize_retrieval('Protect 100 premium schedule'), tokenize_retrieval('Survival period conditions')]
    ids, _ = rank_lexical_candidates(BM25Plus(tokens), ['number', 'clause'], '100的生存期从何时算？')
    assert 'number' not in ids


@pytest.mark.parametrize('question,clause', [
    ('What receipts must accompany a claim?', '申请保险金时，须提供医疗费用原始凭证。'),
    ('Who receives a denial notice?', '本公司拒绝给付保险金时，向受益人发出通知书。'),
    ('What diagnostic certificate is needed for a claim application?', '保险金申请人须提供疾病诊断证明书。'),
])
def test_english_question_recalls_the_chinese_clause(library, monkeypatch, question, clause):
    from io import BytesIO
    from test_pdf_quality import make_pdf

    ingestion, coordinator, root = library
    path = make_pdf(root / 'claim.pdf', ['合同约定的等待期为九十日。', clause])
    item = ingestion.submit(BytesIO(path.read_bytes()), path.name)
    assert ingestion.run_until_idle()
    coordinator.publish(item.document_id, item.attempt)
    with Session(ingestion.engine) as db:
        ids = list(db.scalars(select(DocumentChunk.vector_id).order_by(DocumentChunk.page_number)))
    monkeypatch.setattr(coordinator.vectors, 'query', lambda *args, **kwargs: (ids, dict.fromkeys(ids, .2)))
    with coordinator.open_current_view([item.document_id]) as view:
        first, *_ = view.search(question, [1., .5, .25], top_k=1)
        assert first['page_number'] == 2 and clause in first['content']


def test_cross_page_continuation_keeps_its_own_citation_identity(library, monkeypatch):
    from io import BytesIO
    from test_pdf_quality import make_pdf
    ingestion, coordinator, root = library
    path = make_pdf(root / 'continuation.pdf', [
        "The total benefit is subject to the following limits;",
        "Cover ends when the aggregate benefit reaches the sum assured."])
    item = ingestion.submit(BytesIO(path.read_bytes()), path.name)
    assert ingestion.run_until_idle()
    coordinator.publish(item.document_id, item.attempt)
    with Session(ingestion.engine) as db:
        rows = list(db.scalars(select(DocumentChunk).order_by(DocumentChunk.page_number)))
        seed, continuation = rows[0].vector_id, rows[-1].vector_id
    monkeypatch.setattr(coordinator.vectors, "query", lambda *a, **kw: ([seed], {seed: 0.0}))
    with coordinator.open_current_view([item.document_id]) as view:
        result = view.search("What limits apply?", [1., .5, .25], top_k=1)
        following = next(c for c in result if c['chunk_id'] == continuation)
        assert following['page_number'] == 2
        assert 'Cover ends' in following['content']
        assert 'Cover ends' not in result[0]['content']


def test_continuation_does_not_evict_any_of_eight_ranked_seeds():
    seeds = [{'chunk_id': str(i), 'document_id': 1, 'page_number': i + 1,
              'content': f'Benefit {i} is subject to claim conditions.', 'metadata': {'attempt': 1}}
             for i in range(8)]
    continuation = {'chunk_id': 'next', 'document_id': 1, 'page_number': 9,
                    'content': 'The benefit ends when the maximum has been paid.',
                    'metadata': {'attempt': 1, 'continuation_of': '0'}}
    selected = curate_citations([seeds[0], continuation, *seeds[1:]], limit=8)
    assert {c['chunk_id'] for c in selected} == {str(i) for i in range(8)} | {'next'}


def test_context_with_changed_offsets_fails_closed(library, monkeypatch):
    from app.services.index_coordinator import IndexUnavailable
    ingestion, coordinator, _ = library
    item = candidate(library, text='\n'.join(f'Condition {i}: supporting records must be supplied.' for i in range(8)))
    coordinator.publish(item.document_id, item.attempt)
    with Session(ingestion.engine) as db:
        rows = list(db.scalars(select(DocumentChunk).order_by(DocumentChunk.page_chunk_index)))
        seed = rows[0].vector_id
        rows[1].source_start += 1
        db.commit()
    monkeypatch.setattr(coordinator.vectors, 'query', lambda *a, **kw: ([seed], {seed: 0.0}))
    with coordinator.open_current_view([item.document_id]) as view:
        with pytest.raises(IndexUnavailable, match='not_contiguous'):
            view.search('What conditions apply?', [1., .5, .25], top_k=1)
