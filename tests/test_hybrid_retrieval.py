"""Focused, offline unit tests for the custom hybrid retrieval path."""
import pytest

from gpt_researcher.context.hybrid import (
    Chunk,
    _cosine,
    bm25_rank,
    chunk_pages,
    hybrid_retrieve,
    rrf_fuse,
)


def chunk(chunk_id: int, text: str = "A sufficiently long passage about retrieval.") -> Chunk:
    return Chunk(text=text, url=f"https://example.test/{chunk_id}", title=f"p{chunk_id}", chunk_id=chunk_id)


def test_rrf_rewards_consensus_across_retrievers():
    first, shared, second = chunk(1), chunk(2), chunk(3)
    fused = rrf_fuse([
        [(first, 99.0), (shared, 1.0)],
        [(shared, 0.01), (second, 0.99)],
    ], k=60)
    assert [item.chunk_id for item, _ in fused] == [2, 1, 3]
    assert fused[0][1] == pytest.approx(1 / 62 + 1 / 61)


def test_rrf_deduplicates_same_chunk_within_and_across_lists():
    item = chunk(7)
    fused = rrf_fuse([[(item, 1), (item, 0.5)], [(item, 0.2)]], k=60)
    assert len(fused) == 1
    assert fused[0][1] == pytest.approx(1 / 61 + 1 / 62 + 1 / 61)


def test_rrf_empty_input_and_top_k():
    assert rrf_fuse([]) == []
    items = [chunk(i) for i in range(4)]
    assert len(rrf_fuse([[(x, 1) for x in items]], top_k=2)) == 2
    assert rrf_fuse([[(items[0], 1)]], top_k=0) == []


def test_rrf_breaks_equal_score_ties_by_chunk_id():
    high, low = chunk(9), chunk(2)
    fused = rrf_fuse([[(high, 1), (low, 1)], [(low, 1), (high, 1)]])
    assert [item.chunk_id for item, _ in fused] == [2, 9]


def test_cosine_similarity_handles_identical_orthogonal_and_zero_vectors():
    assert _cosine([1, 2], [1, 2]) == pytest.approx(1.0)
    assert _cosine([1, 0], [0, 1]) == pytest.approx(0.0)
    assert _cosine([0, 0], [1, 2]) == 0.0


def test_chunk_pages_splits_text_and_preserves_source_metadata():
    text = ("第一段说明检索方法与测试流程。" * 12) + ("第二段介绍向量排序与结果融合。" * 12)
    chunks = chunk_pages([{"url": "u1", "title": "标题", "raw_content": text}], chunk_size=80, chunk_overlap=10)
    assert len(chunks) > 1
    assert all(c.url == "u1" and c.title == "标题" for c in chunks)
    assert [c.chunk_id for c in chunks] == list(range(len(chunks)))


def test_chunk_pages_skips_empty_and_too_short_fragments():
    chunks = chunk_pages([{"raw_content": ""}, {"raw_content": "短片段。"}])
    assert chunks == []


def test_bm25_chinese_tokenization_ranks_relevant_passage_first():
    relevant = chunk(1, "混合检索使用 BM25 和向量召回，再用 RRF 融合排名。" * 4)
    unrelated = chunk(2, "今天的天气晴朗，适合外出散步和运动。" * 4)
    ranked = bm25_rank("BM25 向量召回 RRF 融合", [unrelated, relevant])
    assert ranked
    assert ranked[0][0].chunk_id == 1


def test_bm25_returns_no_zero_score_fillers():
    ranked = bm25_rank("quantum chromodynamics", [chunk(1, "本段只有中文检索内容。" * 4)])
    assert ranked == []


def test_hybrid_retrieve_degrades_to_bm25_when_embeddings_unavailable():
    relevant = "BM25 RRF 向量检索与融合排序。" * 12
    unrelated = "烘焙面包需要面粉、酵母、水和时间。" * 12
    pages = [
        {"url": "u1", "title": "无关", "raw_content": unrelated},
        {"url": "u2", "title": "相关", "raw_content": relevant},
    ]
    found = hybrid_retrieve("BM25 RRF 向量检索", pages, embeddings=None)
    assert found
    assert found[0][0].url == "u2"


def test_hybrid_retrieve_empty_pages_returns_empty():
    assert hybrid_retrieve("query", [], embeddings=None) == []


def test_rerank_failure_falls_back_to_original_rrf_order(monkeypatch):
    from gpt_researcher.context import rerank

    items = [chunk(5), chunk(3)]

    def fail_backend():
        raise rerank.RerankError("simulated outage")

    monkeypatch.setattr(rerank, "get_reranker", fail_backend)
    fallback = rerank.rerank_or_fallback("query", items, top_n=1)
    assert [item.chunk_id for item, _score in fallback] == [5]
