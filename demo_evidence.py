"""写入一条演示报告（含来源），用于查看 /evidence/{id} 证据检查页。

用法：python demo_evidence.py
不启用 ACCESS_PASSWORD 时，报告归属为 local，可直接在浏览器打开打印出的地址。
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from backend.server.report_store import ReportStore

DEMO_ID = "demo_evidence"
REPORT = {
    "id": DEMO_ID,
    "question": "混合检索 RRF 与 rerank 的作用？",
    "answer": (
        "混合检索把 BM25 与向量两路召回结果用 RRF 按名次融合，公式是 1/(k+rank)，k 通常取 60。"
        "Rerank 会对候选文档做更精细的交叉分析并重新排序。"
        "Kubernetes 的 Pod 可以自动扩容。"
    ),
    "orderedData": [
        {"url": "https://example.com/rrf", "title": "RRF 融合说明",
         "content": "RRF（Reciprocal Rank Fusion，倒数排名融合）不看原始分数，只看排名，"
                    "公式是 1/(k+rank)，业界经验值 k=60。"},
        {"url": "https://example.com/rerank", "title": "Rerank 重排",
         "content": "Rerank 模型对初步检索到的文档结果进行精细化重新排序，"
                    "通过查询-文档交叉分析提升相关性。"},
    ],
    "timestamp": 0,
    "chatMessages": [],
}


async def main() -> None:
    store = ReportStore(Path("data/reports.json"))
    await store.upsert_report(DEMO_ID, REPORT)
    print("已写入演示报告:", DEMO_ID)
    print("打开 http://127.0.0.1:8010/evidence/" + DEMO_ID + " 查看论断-证据检查")
    print("说明：其中第 3 条论断（Kubernetes）没有来源支持，会显示 unsupported；"
          "前两条会命中来源。")


if __name__ == "__main__":
    asyncio.run(main())
