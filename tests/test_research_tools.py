"""服务研究流程的受控工具（校验/预算/trace）。"""
import asyncio
import shutil
import uuid
from pathlib import Path

import pytest

from gpt_researcher.evidence import research_tools as rt
from gpt_researcher.evidence.store import (
    connect, get_research_claims, ingest_pages, save_research_claims, link_research_sources,
)
from gpt_researcher.evidence.tools import ToolBudget, ToolError


@pytest.fixture()
def conn():
    d = Path(__file__).parent / "_tmp" / uuid.uuid4().hex
    d.mkdir(parents=True, exist_ok=True)
    c = connect(d / "research.db")
    try:
        yield c
    finally:
        c.close()
        shutil.rmtree(d, ignore_errors=True)


def test_validate_url_blocks_local_and_non_http():
    assert rt.validate_url("https://example.com/a") == "https://example.com/a"
    for bad in ("file:///etc/passwd", "http://127.0.0.1/x", "http://localhost/x",
                "http://192.168.1.10/x", "http://intranet.local/x"):
        with pytest.raises(ToolError) as e:
            rt.validate_url(bad)
        assert e.value.code == "invalid_args"


def test_search_tool_maps_tavily_href_body_and_records_trace(conn, monkeypatch):
    import gpt_researcher.actions.query_processing as qp
    import gpt_researcher.actions.retriever as retriever_mod

    class FakeRetriever:
        def __init__(self, *a, **k):
            pass

    async def fake_search(query, retriever, query_domains=None, researcher=None, max_results=None):
        return [{"href": "https://example.com/rrf", "body": "RRF 1/(k+rank) k=60",
                 "title": "RRF"}]

    monkeypatch.setattr(retriever_mod, "get_retrievers", lambda headers, cfg: [FakeRetriever])
    monkeypatch.setattr(qp, "get_search_results", fake_search)

    traces = []
    budget = ToolBudget(max_calls=5)
    result = asyncio.run(rt.execute_research_tool(
        conn, None, "search_sources", {"query": "RRF", "domains": ["example.com"]},
        budget, traces, {"research_id": "r1"}))
    assert result["results"][0]["url"] == "https://example.com/rrf"
    assert traces and traces[0]["ok"] is True
    row = conn.execute("SELECT * FROM research_tool_calls WHERE research_id='r1'").fetchone()
    assert row is not None and row["tool"] == "search_sources" and row["ok"] == 1


def test_extract_and_verify_claim_tools(conn):
    ingest_pages(conn, [{"url": "https://example.com/a", "title": "Doc A",
                         "raw_content": "混合检索把 BM25 与向量两路召回结果用 RRF 按名次融合，"
                                        "公式是 1/(k+rank)，k 通常取 60。" * 2}])
    src = conn.execute("SELECT source_id FROM sources").fetchone()[0]
    budget = ToolBudget(max_calls=10)
    traces = []
    ctx = {"research_id": "r2"}
    link_research_sources(conn, "r2", [src])
    ev = asyncio.run(rt.execute_research_tool(
        conn, None, "extract_evidence", {"source_id": src, "question": "RRF 公式"}, budget, traces, ctx))
    assert ev["evidence"] and "RRF" in ev["evidence"][0]["text"]
    chunk_ids = [e["chunk_id"] for e in ev["evidence"]]

    save_research_claims(conn, "r2", [
        {"claim": "混合检索用 RRF 按名次融合两路召回结果，公式是 1/(k+rank)，k 通常取 60",
         "status": "pending", "best_overlap": 0, "evidence": []},
        {"claim": "Kubernetes 的 Pod 可以自动扩容", "status": "pending", "best_overlap": 0,
         "evidence": []},
    ])
    claims = {c["claim"][:8]: c for c in get_research_claims(conn, "r2")}
    good = next(c for c in claims.values() if c["claim"].startswith("混合检索"))
    bad = next(c for c in claims.values() if c["claim"].startswith("Kubernetes"))
    r1 = asyncio.run(rt.execute_research_tool(
        conn, None, "verify_claim", {"claim_id": good["claim_id"], "evidence_ids": chunk_ids},
        budget, traces, ctx))
    r2 = asyncio.run(rt.execute_research_tool(
        conn, None, "verify_claim", {"claim_id": bad["claim_id"], "evidence_ids": chunk_ids},
        budget, traces, ctx))
    assert r1["status"] == "supported" and r1["evidence"]
    assert r2["status"] == "unsupported"
    saved = {c["claim_id"]: c for c in get_research_claims(conn, "r2")}
    assert saved[good["claim_id"]]["status"] == "supported"
    assert saved[bad["claim_id"]]["status"] == "unsupported"


def test_budget_blocks_tool_calls(conn):
    budget = ToolBudget(max_calls=1)
    ctx = {"research_id": "r3"}
    traces = []
    with pytest.raises(ToolError):
        asyncio.run(rt.execute_research_tool(
            conn, None, "verify_claim", {"claim_id": "x", "evidence_ids": []}, budget, traces, ctx))
    # 第一次调用即使返回 not_found 也算消耗；第二次应在执行前被预算挡住
    with pytest.raises(ToolError) as e:
        asyncio.run(rt.execute_research_tool(
            conn, None, "verify_claim", {"claim_id": "x", "evidence_ids": []}, budget, traces, ctx))
    assert e.value.code == "budget_exceeded"
