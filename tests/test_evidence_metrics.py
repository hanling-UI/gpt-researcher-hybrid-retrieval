"""检索指标纯函数测试。"""
from gpt_researcher.evidence.metrics import (
    evaluate_context, fact_presence, mrr, ndcg_at_k, recall_at_k,
)


def test_recall_at_k():
    # 4 个必需事实里，前 2 个结果覆盖 2 个，前 5 个覆盖 3 个
    covered = [True, True, False, True]
    assert recall_at_k(covered, 2) == 0.5
    assert recall_at_k(covered, 5) == 0.75


def test_mrr_uses_first_relevant_rank():
    assert mrr([0, 0, 1, 1]) == 1 / 3
    assert mrr([0, 0, 0]) == 0.0


def test_ndcg_is_one_for_ideal_order():
    assert ndcg_at_k([1, 1, 0, 0], 4) == 1.0
    assert ndcg_at_k([0, 0, 1, 0], 4) < 1.0


def test_evaluate_context_detects_fact_coverage():
    facts = ["1/(k+rank)", "k=60"]
    chunks = ["不相关的内容", "公式是 1/(k+rank)，k=60 是常用值"]
    m = evaluate_context(facts, chunks, k=2)
    assert m["recall_at_k"] == 1.0
    assert m["mrr"] == 0.5


def test_fact_presence_ignores_whitespace():
    assert fact_presence(["混合检索"], "混 合 检 索 的说明") == [True]
