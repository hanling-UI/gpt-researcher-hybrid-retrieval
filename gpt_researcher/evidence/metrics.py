"""检索与证据指标（纯函数，便于单测与复现）。

- Recall@K：前 K 个结果里命中的相关证据 / 全部相关证据（这里按必需事实计）
- MRR：第一个相关结果排名的倒数
- nDCG@K：二值相关性的折损累计增益 / 理想 DCG
"""
from __future__ import annotations

import math
import re
from typing import Iterable


def _flat(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def fact_presence(facts: Iterable[str], text: str) -> list[bool]:
    body = _flat(text)
    return [_flat(f) in body for f in facts]


def recall_at_k(relevant_flags: list[bool], k: int) -> float:
    if not relevant_flags:
        return 0.0
    top = relevant_flags[:k]
    return sum(1 for x in top if x) / len(relevant_flags)


def mrr(relevance: list[int], k: int | None = None) -> float:
    seq = relevance if k is None else relevance[:k]
    for i, r in enumerate(seq, 1):
        if r:
            return 1.0 / i
    return 0.0


def ndcg_at_k(relevance: list[int], k: int) -> float:
    seq = relevance[:k]
    dcg = sum((2 ** r - 1) / math.log2(i + 1) for i, r in enumerate(seq, 1) if r)
    ideal = sorted(relevance, reverse=True)[:k]
    idcg = sum((2 ** r - 1) / math.log2(i + 1) for i, r in enumerate(ideal, 1) if r)
    return dcg / idcg if idcg else 0.0


def evaluate_context(query_facts: list[str], chunks: list[str], k: int = 5) -> dict:
    """chunks 按相关性顺序给出；用必需事实判定每条 chunk 是否相关。"""
    flags = []
    fact_hits = []
    for ch in chunks:
        presence = fact_presence(query_facts, ch)
        flags.append(1 if any(presence) else 0)
        fact_hits.append(presence)
    topk_text = "\n".join(chunks[:k])
    covered = fact_presence(query_facts, topk_text)
    # 证据覆盖率（事实级） = 前 k 个 chunk 中出现的必需事实 / 全部必需事实
    fact_coverage = (sum(1 for x in covered if x) / len(covered)) if covered else 0.0
    return {
        "recall_at_k": round(fact_coverage, 4),
        "mrr": round(mrr(flags, k), 4),
        "ndcg_at_k": round(ndcg_at_k(flags, k), 4),
        "chunks_used": len(chunks),
        "top_k_chunks": min(k, len(chunks)),
        "facts_covered": covered,
    }
