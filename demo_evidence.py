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
        {"url": "https://developer.cloud.tencent.com/article/2710906",
         "title": "混合检索RAG：多路召回+Reranker重排模型实战-腾讯云开发者社区",
         "content": "RRF_score(d) = Σ 1 / (k + rank_i(d))。对文档 d，把它在每一路召回结果里的排名 rank_i 取倒数再累加，"
                    "k 是个平滑常数（通常取 60），防止排名靠前的文档权重过大导致分数差距失真。"
                    "排名越靠前，1/(k+rank) 越大，贡献越高。"},
        {"url": "https://developer.cloud.tencent.com/article/2588231",
         "title": "构建AI智能体：RAG超越语义搜索：如何用Rerank模型实现检索精度的大幅提升",
         "content": "Rerank 模型通过执行更深入的“查询-文档”对交叉分析，专门针对“相关性”进行优化。"
                    "为了提高召回率（Recall），我们通常会初始检索大量文档（K 值较大），"
                    "但这其中必然包含许多不精确或冗余的文档；Rerank 适合对少量候选精排。"},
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
