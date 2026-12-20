"""运行 python demo_evidence.py 单独启动离线标注练习，无需模型或搜索 API。"""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from backend.server.evidence_routes import evidence_router
from backend.server.report_store import ReportStore
from backend.server.research_evidence import persist_research_evidence, stored_research_evidence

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


def create_demo_app(directory: Path) -> FastAPI:
    store = ReportStore(directory / "reports.json")
    db = directory / "evidence.db"

    @asynccontextmanager
    async def lifespan(app):
        if not stored_research_evidence(DEMO_ID, db_path=db):
            persist_research_evidence(DEMO_ID, REPORT["question"], REPORT["answer"],
                                      REPORT["orderedData"], owner="demo", db_path=db)
        await store.upsert_report(DEMO_ID, REPORT, owner="demo")
        yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(evidence_router(store, lambda request: "demo", db_path=db, demo=True))

    @app.get("/")
    async def home():
        return RedirectResponse("/evidence/" + DEMO_ID)

    return app


if __name__ == "__main__":
    import uvicorn

    directory = Path(__file__).resolve().parent / "data" / "offline_demo"
    print("离线示例（预置材料，标注单独保存） http://127.0.0.1:8011/")
    uvicorn.run(create_demo_app(directory), host="127.0.0.1", port=8011)
