import asyncio
from contextlib import closing

import pytest

from backend.server import research_evidence as server
from backend.server.evidence_page import render_evidence_page
from evals.claim_replay import CONTROLS
from gpt_researcher.evidence import research_tools as tools
from gpt_researcher.evidence.claims import verify_claim, extract_claims
from gpt_researcher.evidence.store import (
    connect, get_research_claims, ingest_pages, link_research_sources,
    save_research_claims, map_chunks,
)
from gpt_researcher.evidence.tools import ToolBudget, ToolError


@pytest.mark.parametrize("fact,wrong", CONTROLS)
def test_pairs(fact, wrong):
    evidence = [{"text": fact, "chunk_id": "a"}]
    assert verify_claim(fact, evidence)["status"] == "supported"
    result = verify_claim(wrong, evidence)
    assert result["status"] == "needs_review" and result["review_reason"]
    assert result["evidence_ids"] == ["a"]


def test_conflicting_sources():
    fact, wrong = CONTROLS[0]
    evidence = [{"text": fact, "chunk_id": "a"}, {"text": wrong, "chunk_id": "b"}]
    result = verify_claim(fact, evidence)
    assert result["status"] == "needs_review"
    assert result["evidence_ids"] == ["b", "a"]
    assert extract_claims("2026年10月系统启用新流程。")[0].startswith("2026")


def test_refresh_and_annotation(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "DB_PATH", tmp_path / "runs.db")
    fact, wrong = CONTROLS[0]
    sources = [{"url": "https://example.org/latency", "raw_content": (fact + "。") * 6}]
    result = server.persist_research_evidence("demo", "性能", wrong + "。", sources)
    row = result["claims"][0]
    assert row["status"] == "needs_review"
    assert fact in row["evidence"][0]["snippet"]
    server.annotate_claim("demo", row["claim_id"], "contradict")
    loaded = server.stored_research_evidence("demo")
    assert loaded["claims"] == result["claims"]
    assert loaded["annotations"][0]["label"] == "contradict"
    assert loaded["claims"][0]["review_reason"] == "数字或日期需核对"
    assert "</script><script>" not in render_evidence_page("</script><script>")


def test_brief_refuses_cross_session_chunks():
    with closing(connect(":memory:")) as db:
        fact, wrong = CONTROLS[0]
        ingest_pages(db, [{"url": "https://example.org/a", "raw_content": (fact + "。") * 6}])
        chunk = map_chunks(db)[0]
        link_research_sources(db, "other", [chunk["source_id"]])
        save_research_claims(db, "report", [{"claim": wrong, "status": "pending"}])
        row = get_research_claims(db, "report")[0]
        def verify(rid):
            return asyncio.run(tools.execute_research_tool(
                db, None, "verify_claim",
                {"claim_id": row["claim_id"], "evidence_ids": [chunk["chunk_id"]]},
                ToolBudget(max_calls=3), [], {"research_id": rid}))
        with pytest.raises(ToolError):
            verify("other")
        with pytest.raises(ToolError):
            verify("report")
        assert get_research_claims(db, "report")[0]["status"] == "pending"
        link_research_sources(db, "report", [chunk["source_id"]])
        assert verify("report")["status"] == "needs_review"
        assert get_research_claims(db, "report")[0]["review_reason"]


def test_offline_brief_flow(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from backend.server import evidence_research as brief

    monkeypatch.setattr(brief, "DB_PATH", tmp_path / "brief.db")
    monkeypatch.setattr(server, "DB_PATH", brief.DB_PATH)
    monkeypatch.setattr(brief, "Config", lambda: SimpleNamespace(
        max_scraper_workers=1, scraper_rate_limit_delay=0,
        smart_llm_model="fixture", smart_llm_provider="fixture"))
    monkeypatch.setattr(brief, "WorkerPool", lambda *_: None)
    monkeypatch.setattr(brief, "save_report_record", AsyncMock())
    fact, wrong = CONTROLS[0]
    monkeypatch.setattr(brief, "create_chat_completion", AsyncMock(return_value=wrong + " [S1]。"))
    url = "https://example.org/demo"
    simulated = {"search_sources": {"results": [{"url": url}]},
                 "fetch_source": {"url": url, "title": "延迟", "raw_content": (fact + "。") * 5},
                 "export_brief": {"format": "md"}}
    for name, value in simulated.items():
        schema, _, stage = tools._TOOLS[name]
        monkeypatch.setitem(tools._TOOLS, name, (schema, AsyncMock(return_value=value), stage))
    ws = AsyncMock()
    _, payload = asyncio.run(brief.run_evidence_brief("接口请求延迟", ws, {}, "test", "owner"))
    assert ws.send_json.await_count >= 4
    assert len(payload["trace"]) == 5
    assert payload["claims"][0]["review_reason"] == "数字或日期需核对"
    assert server.stored_research_evidence("test")["claims"] == payload["claims"]
