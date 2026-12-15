"""阶段 D 测试：受控工具（校验/预算/trace）。"""
import shutil
import uuid
from pathlib import Path

import pytest

from gpt_researcher.evidence.store import connect, ingest_pages
from gpt_researcher.evidence.tools import (
    ToolBudget, ToolError, execute_tool, openai_schemas,
)

PAGES = [
    {"url": "https://example.com/a", "title": "Doc A",
     "raw_content": "混合检索把 BM25 与向量两路召回结果用 RRF 按名次融合，公式是 1/(k+rank)，k 通常取 60。"},
]


@pytest.fixture()
def conn():
    d = Path(__file__).parent / "_tmp" / uuid.uuid4().hex
    d.mkdir(parents=True, exist_ok=True)
    c = connect(d / "research.db")
    ingest_pages(c, PAGES)
    try:
        yield c
    finally:
        c.close()
        shutil.rmtree(d, ignore_errors=True)


def test_search_and_trace(conn):
    trace = []
    out = execute_tool(conn, "search_evidence", {"query": "RRF 融合", "k": 3}, trace=trace)
    assert out["results"]
    assert trace and trace[0]["tool"] == "search_evidence" and trace[0]["ok"] is True


def test_invalid_args_rejected(conn):
    trace = []
    with pytest.raises(ToolError) as e:
        execute_tool(conn, "search_evidence", {"query": "", "k": 3}, trace=trace)
    assert e.value.code == "invalid_args"
    assert trace[0]["ok"] is False


def test_unknown_tool_rejected(conn):
    with pytest.raises(ToolError) as e:
        execute_tool(conn, "drop_table", {})
    assert e.value.code == "unknown_tool"


def test_budget_blocks(conn):
    budget = ToolBudget(max_calls=1)
    execute_tool(conn, "search_evidence", {"query": "BM25"}, budget=budget)
    with pytest.raises(ToolError) as e:
        execute_tool(conn, "search_evidence", {"query": "BM25"}, budget=budget)
    assert e.value.code == "budget_exceeded"


def test_verify_claim_tool(conn):
    out = execute_tool(conn, "verify_claim", {"claim": "RRF 使用 1/(k+rank) 融合排名"})
    assert out["status"] == "supported" and out["evidence"]
    bad = execute_tool(conn, "verify_claim", {"claim": "Kubernetes 的 Pod 可以自动扩容"})
    assert bad["status"] == "unsupported"


def test_schemas_exposed():
    names = {s["function"]["name"] for s in openai_schemas()}
    assert {"search_evidence", "read_chunk", "verify_claim"} <= names
