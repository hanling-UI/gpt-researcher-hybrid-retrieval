"""证据级检索评测（v2）：固定语料快照 + 必需事实，输出 Recall@K / MRR / nDCG@K。

与旧 eval_context.py 的区别：
- 指标按「返回的块是否覆盖必需事实」计算，不再用黄金段余弦相似度替代答案质量；
- 每个查询、每种模式的 top-k 块与事实覆盖明细都落盘（便于定位失败案例）；
- 结果写入 eval_results/retrieval_metrics.json。

用法：
    python eval_retrieval_v2.py                 # keyword + hybrid（无 embedding 时 hybrid 退化为 BM25）
    python eval_retrieval_v2.py --with-embeddings
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from gpt_researcher.config.config import Config
from gpt_researcher.context.select import select_context
from gpt_researcher.evidence.metrics import evaluate_context

ROOT = Path(__file__).resolve().parent
DATASET = ROOT / "evals" / "datasets" / "queries_v1.json"
OUT = ROOT / "eval_results" / "retrieval_metrics.json"
K = 3  # hybrid/rerank 默认只返回 Top-3；两者同口径比较


def split_blocks(text: str) -> list[str]:
    """select_context 的输出按 'Source:' 切成块（与旧评测同口径）。"""
    return [part.strip() for part in (text or "").split("Source:")[1:] if part.strip()]


async def run(with_embeddings: bool) -> None:
    dataset = json.loads(DATASET.read_text(encoding="utf-8"))
    modes = [("keyword", {"CONTEXT_FILTER": "keyword", "RERANK_BACKEND": "none"}),
             ("hybrid", {"CONTEXT_FILTER": "hybrid", "RERANK_BACKEND": "none"}),
             ("hybrid+rerank", {"CONTEXT_FILTER": "hybrid", "RERANK_BACKEND": "dashscope"})]
    embeddings = None
    if with_embeddings:
        from gpt_researcher.memory.embeddings import Memory

        cfg = Config()
        embeddings = Memory(cfg.embedding_provider, cfg.embedding_model).get_embeddings()

    results = []
    for item in dataset["queries"]:
        snap = ROOT / item["snapshot"]
        if not snap.exists():
            results.append({"query_id": item["query_id"], "error": "snapshot 缺失"})
            continue
        pages = json.loads(snap.read_text(encoding="utf-8"))["pages"]
        for label, env in modes:
            os.environ.update(env)
            cfg = Config()
            started = time.perf_counter()
            text = await select_context(item["query"], pages, cfg, max_results=10,
                                        embeddings=(lambda: embeddings) if embeddings else None)
            elapsed = time.perf_counter() - started
            blocks = split_blocks(text)
            m = evaluate_context(item["required_facts"], blocks, k=K)
            results.append({
                "query_id": item["query_id"], "query": item["query"],
                "mode": label, "seconds": round(elapsed, 3),
                "recall_at_k": m["recall_at_k"], "mrr": m["mrr"], "ndcg_at_k": m["ndcg_at_k"],
                "chunks_used": m["chunks_used"],
                "facts_covered": m["facts_covered"],
                "top_k_sources": [b.split("\n")[0][:120] for b in blocks[:K]],
            })

    summary = {}
    for label, _ in modes:
        rows = [r for r in results if r.get("mode") == label and "error" not in r]
        if not rows:
            continue
        summary[label] = {
            "queries": len(rows),
            "recall_at_k": round(sum(r["recall_at_k"] for r in rows) / len(rows), 4),
            "mrr": round(sum(r["mrr"] for r in rows) / len(rows), 4),
            "ndcg_at_k": round(sum(r["ndcg_at_k"] for r in rows) / len(rows), 4),
            "avg_seconds": round(sum(r["seconds"] for r in rows) / len(rows), 3),
        }
    payload = {
        "date": "2026-12-15",
        "dataset": str(DATASET.relative_to(ROOT)).replace("\\", "/"),
        "dataset_version": dataset.get("version"),
        "sample_size": len(dataset["queries"]),
        "k": K,
        "with_embeddings": with_embeddings,
        "summary": summary,
        "rows": results,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("已写入", OUT)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--with-embeddings", action="store_true")
    asyncio.run(run(parser.parse_args().with_embeddings))
