"""阶段 E：可回放的检索评测 harness。

在固定语料快照上对比多个检索配置，记录：
- query、快照版本、检索配置、模型版本（embedding/rerank）
- top-k 块与来源、rank 指标（Recall@K/MRR/nDCG）
- 上下文预算档位下的质量/字符/时延/重复率
- 每阶段 trace；单条 query 失败不阻断其余评测（错误写入行内）
结果写入 eval_results/replay.json，供页面 /eval-report 查看。

用法：
    python eval_replay.py               # 全量 35 条 × 5 种配置
    python eval_replay.py --no-rerank   # 跳过需要 rerank API 的配置（更快）
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(".env")

try:  # 修复会让 httpx 建客户端失败的 NO_PROXY（只在本进程内）
    from backend.server.proxy_env import sanitize_invalid_proxy_env

    sanitize_invalid_proxy_env()
except Exception:  # noqa: BLE001
    pass

from gpt_researcher.config.config import Config  # noqa: E402
from gpt_researcher.context.hybrid import chunk_pages  # noqa: E402
from gpt_researcher.context.select import select_context  # noqa: E402
from gpt_researcher.evidence.metrics import evaluate_context, fact_presence  # noqa: E402

ROOT = Path(__file__).resolve().parent
DATASET = ROOT / "evals" / "datasets" / "queries_v1.json"
OUT = ROOT / "eval_results" / "replay.json"
K = 3
BUDGETS = [1000, 2000, 4000]


def split_blocks(text: str) -> list[str]:
    return [part.strip() for part in (text or "").split("Source:")[1:] if part.strip()]


def normalize(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def truncate_blocks(blocks: list[str], budget: int) -> list[str]:
    out, total = [], 0
    for b in blocks:
        if total >= budget:
            break
        piece = b[: max(0, budget - total)]
        out.append(piece)
        total += len(piece)
    return out


def duplicate_ratio(blocks: list[str]) -> float:
    seen, dup = set(), 0
    for b in blocks:
        h = hashlib.sha1(normalize(b).encode("utf-8")).hexdigest()
        if h in seen:
            dup += 1
        seen.add(h)
    return round(dup / len(blocks), 4) if blocks else 0.0


CFG_MODES = [
    ("upstream_direct", {"CONTEXT_FILTER": "none", "RERANK_BACKEND": "none"}, False),
    ("keyword", {"CONTEXT_FILTER": "keyword", "RERANK_BACKEND": "none"}, False),
    ("embeddings", {"CONTEXT_FILTER": "embeddings", "RERANK_BACKEND": "none"}, True),
    ("hybrid", {"CONTEXT_FILTER": "hybrid", "RERANK_BACKEND": "none"}, True),
    ("hybrid+rerank", {"CONTEXT_FILTER": "hybrid", "RERANK_BACKEND": "dashscope"}, True),
]


async def run(no_rerank: bool) -> None:
    dataset = json.loads(DATASET.read_text(encoding="utf-8"))
    modes = [m for m in CFG_MODES if not (no_rerank and m[0] == "hybrid+rerank")]
    cfg0 = Config()
    embedding = None
    if any(m[2] for m in modes):
        from gpt_researcher.memory.embeddings import Memory

        embedding = Memory(cfg0.embedding_provider, cfg0.embedding_model).get_embeddings()

    run_meta = {
        "dataset": str(DATASET.relative_to(ROOT)).replace("\\", "/"),
        "dataset_version": dataset.get("version"),
        "started_at": datetime.now(timezone.utc).isoformat(),
        "embedding_model": f"{getattr(cfg0, 'embedding_provider', '')}:{getattr(cfg0, 'embedding_model', '')}",
        "rerank_backend": os.environ.get("RERANK_BACKEND", "dashscope"),
        "rerank_top_k": os.environ.get("RERANK_TOP_K", "3"),
        "rank_k": K,
        "budgets": BUDGETS,
        "queries": len(dataset["queries"]),
        "modes": [m[0] for m in modes],
    }
    rows = []
    errors = []
    low_coverage = []
    for item in dataset["queries"]:
        snap = ROOT / item["snapshot"]
        pages = json.loads(snap.read_text(encoding="utf-8"))["pages"]
        facts = item.get("required_facts") or []
        for mode, env, needs_embedding in modes:
            os.environ.update(env)
            cfg = Config()
            started = time.perf_counter()
            trace = []
            row = {"query_id": item["query_id"], "query": item["query"], "mode": mode,
                   "snapshot": item["snapshot"], "snapshot_version": item.get("snapshot_version"),
                   "gold_source_ids": item.get("gold_source_ids") or []}
            try:
                trace.append({"stage": "start", "mode": mode,
                              "context_filter": env.get("CONTEXT_FILTER"),
                              "rerank_backend": env.get("RERANK_BACKEND")})
                text = await select_context(
                    item["query"], pages, cfg, max_results=20,
                    embeddings=(lambda: embedding) if (needs_embedding and embedding) else None,
                )
                blocks = split_blocks(text)
                latency_ms = round((time.perf_counter() - started) * 1000, 1)
                if not blocks:
                    raise RuntimeError("no blocks returned")
                rank = evaluate_context(facts, blocks, k=K)
                budgets = {}
                for b in BUDGETS:
                    used = truncate_blocks(blocks, b)
                    joined = "\n".join(used)
                    present = fact_presence(facts, joined)
                    coverage = (sum(1 for x in present if x) / len(present)) if present else 0.0
                    budgets[str(b)] = {
                        "fact_coverage": round(coverage, 4),
                        "context_chars": len(joined),
                        "duplicate_ratio": duplicate_ratio(used),
                        "blocks": len(used),
                    }
                top_sources = []
                for idx, b in enumerate(blocks[:5]):
                    first = b.split("\n")[0][:120]
                    top_sources.append({"rank": idx + 1, "title_or_source": first,
                                        "chars": len(b),
                                        "fact_hit": any(fact_presence(facts, b))})
                trace.append({"stage": "retrieve", "blocks": len(blocks), "rank_metrics": rank,
                              "budgets": budgets, "latency_ms": latency_ms})
                row.update({
                    "latency_ms": latency_ms,
                    "rank_metrics": rank,
                    "budgets": budgets,
                    "top_blocks": top_sources,
                    "error": "",
                })
                if budgets[str(min(BUDGETS))]["fact_coverage"] == 0:
                    low_coverage.append({"query_id": item["query_id"], "mode": mode,
                                         "reason": "1000 字符预算下证据覆盖为 0"})
            except Exception as exc:  # noqa: BLE001  单条失败继续
                row.update({"latency_ms": round((time.perf_counter() - started) * 1000, 1),
                            "error": f"{type(exc).__name__}: {exc}", "rank_metrics": None,
                            "budgets": {}, "top_blocks": []})
                trace.append({"stage": "error", "error": f"{type(exc).__name__}: {exc}"})
                errors.append({"query_id": item["query_id"], "mode": mode, "reason": row["error"]})
            row["trace"] = trace
            rows.append(row)

    # 聚合
    by_mode = defaultdict(list)
    for r in rows:
        if not r.get("error"):
            by_mode[r["mode"]].append(r)
    modes_agg = {}
    for mode, _env, _emb in modes:
        rs = by_mode.get(mode, [])
        if not rs:
            continue
        rank = [r["rank_metrics"] for r in rs]
        budgets_agg = {}
        for b in BUDGETS:
            key = str(b)
            vals = [r["budgets"][key] for r in rs if key in r["budgets"]]
            budgets_agg[key] = {
                "fact_coverage": round(sum(v["fact_coverage"] for v in vals) / len(vals), 4),
                "avg_chars": round(sum(v["context_chars"] for v in vals) / len(vals), 1),
                "duplicate_ratio": round(sum(v["duplicate_ratio"] for v in vals) / len(vals), 4),
            }
        modes_agg[mode] = {
            "queries": len(rs),
            "rank_k": K,
            "recall_at_k": round(sum(x["recall_at_k"] for x in rank) / len(rank), 4),
            "mrr": round(sum(x["mrr"] for x in rank) / len(rank), 4),
            "ndcg_at_k": round(sum(x["ndcg_at_k"] for x in rank) / len(rank), 4),
            "avg_latency_ms": round(sum(r["latency_ms"] for r in rs) / len(rs), 1),
            "budgets": budgets_agg,
        }
    run_meta["finished_at"] = datetime.now(timezone.utc).isoformat()
    payload = {
        "run_meta": run_meta,
        "summary": {"modes": modes_agg, "errors": len(errors),
                    "low_coverage_cases": len(low_coverage)},
        "errors": errors,
        "low_coverage_cases": low_coverage,
        "rows": rows,
        "note": (
            "单次固定快照回放；rank 指标基于块是否包含必需事实（词级），"
            "预算指标为截断后上下文的证据覆盖；成本仅记录上下文预算/字符，未计真实 API 费用。"
        ),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload["summary"], ensure_ascii=False, indent=2)[:2500])
    print("errors:", len(errors), "| low_coverage:", len(low_coverage), "| wrote", OUT)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-rerank", action="store_true")
    asyncio.run(run(parser.parse_args().no_rerank))
