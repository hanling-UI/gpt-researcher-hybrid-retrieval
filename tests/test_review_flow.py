"""Offline regressions: real HTTP, WebSocket and database, with no external model calls."""
import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.server import app as web
from demo_evidence import create_demo_app, REPORT
from gpt_researcher.evidence.store import connect, get_research_chunks
from server import access, research_evidence as evidence

FACT = "北京区域的接口响应时间在优化后下降了百分之十五。"
SECOND = "上海机房完成了绿色电力设施升级与设备更新。"
URL = "https://example.org/doc"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ACCESS_PASSWORD", "")
    monkeypatch.setattr(web.report_store, "_path", tmp_path / "reports.json")
    monkeypatch.setattr(web, "_SESSIONS_FILE", tmp_path / "sessions.json")
    monkeypatch.setattr(evidence, "DB_PATH", tmp_path / "research.db")
    return TestClient(web.app)


def persist(rid, text, owner="local", *, fail=False):
    pages = [{"url": URL, "title": rid, "raw_content": "" if fail else text}]
    data = evidence.persist_research_evidence(rid, rid, text, pages, owner=owner)
    asyncio.run(evidence.save_report_record(web.report_store, rid, owner, rid, text, pages))
    return data


def test_demo_offline_and_restart(client, tmp_path):
    folder = tmp_path / "offline"
    with TestClient(create_demo_app(folder)) as demo:
        assert "离线演示" in demo.get("/").text
        result = demo.get("/api/reports/demo_evidence/evidence").json()
        assert result["demo"] and result["can_annotate"]
        assert result["source_count"] == len(result["sources"]) == 2
        assert len(result["claims"]) == 3
        snippets = [ev["snippet"] for c in result["claims"] for ev in c["evidence"]]
        assert len(snippets) >= 2 and all(snippets)
        for row, label in zip(result["claims"], ("support", "contradict", "irrelevant")):
            url = f"/api/research/demo_evidence/claims/{row['claim_id']}/label"
            assert demo.post(url, json={"label": label}).status_code == 200
        assert demo.get("/api/reports").status_code == 404
    with TestClient(create_demo_app(folder)) as demo:
        saved = demo.get("/api/reports/demo_evidence/evidence").json()
        assert [r["label"] for r in saved["annotations"]] == ["support", "contradict", "irrelevant"]
    assert client.get("/api/reports").json()["reports"] == []
    assert "旧版示例入口" in client.get("/evidence/demo_evidence").text


def test_legacy_page_read_only(client):
    asyncio.run(web.report_store.upsert_report("old", dict(REPORT, id="old")))
    result = client.get("/api/reports/old/evidence").json()
    assert not result["can_annotate"] and result["notice"]
    assert len(result["sources"]) == 2
    assert result["claims"][0]["evidence"][0]["snippet"]
    assert client.post("/api/research/old/claims/unknown/label", json={"label": "support"}).status_code == 409


def test_snapshot_and_owner_checks(client, monkeypatch):
    row = persist("A", FACT, "alice")["claims"][0]
    persist("B", SECOND, "bob")
    assert not persist("C", SECOND, "bob", fail=True)["claims"][0]["evidence"]
    db = connect(evidence.DB_PATH)
    try:
        assert [r["text"] for r in get_research_chunks(db, "A")] == [FACT]
        assert [r["text"] for r in get_research_chunks(db, "B")] == [SECOND]
        assert not get_research_chunks(db, "C")
    finally:
        db.close()
    monkeypatch.setenv("ACCESS_PASSWORD", "offline-test")
    client.cookies.set(access.COOKIE_NAME, access.expected_token())
    client.cookies.set(access.OWNER_COOKIE, "bob")
    target = f"/api/research/A/claims/{row['claim_id']}/label"
    assert client.get("/api/reports/A/evidence").status_code == 404
    assert client.post(target, json={"label": "support"}).status_code == 404
    assert client.post("/api/reports", json={"id": "A", "answer": "other"}).status_code == 403
    assert client.post(target.replace("/A/", "/B/"), json={"label": "support"}).status_code == 404
    client.cookies.set(access.OWNER_COOKIE, "alice")
    assert client.post(target, json={"label": "other"}).status_code == 400
    assert client.post(target, json={"label": "支持"}).status_code == 200
    assert client.put("/api/reports/A", json={"answer": SECOND}).status_code == 200
    assert not client.get("/api/reports/A/evidence").json()["can_annotate"]
    assert client.post(target, json={"label": "support"}).status_code == 409


def test_two_websocket_runs_and_session_restore(client, monkeypatch):
    async def model(task, *args, **kwargs):
        assert kwargs["return_researcher"]
        text = FACT if task == "北京" else SECOND
        await args[5].send_json({"type": "report", "output": text})
        return text, SimpleNamespace(research_sources=[{"url": URL, "raw_content": text}])

    monkeypatch.setattr(web.manager, "start_streaming", model)
    ids = []
    for task in ("北京", "上海", "北京"):
        with client.websocket_connect("/ws") as ws:
            ws.send_text("start " + json.dumps({"task": task, "report_type": "research_report"}))
            events = []
            while True:
                event = ws.receive_json()
                assert event.get("content") != "error", event
                events.append(event)
                if event.get("type") == "path":
                    break
            data = next(e for e in events if e.get("type") == "evidence")
            assert next(e for e in events if e.get("type") == "report_finished")["markdown"] == (FACT if task == "北京" else SECOND)
            rid = data["research_id"]
            ids.append(rid)
            assert data["question"] == task and task in data["claims"][0]["evidence"][0]["snippet"]
            assert client.get("/evidence/" + rid).status_code == 200
            url = f"/api/research/{rid}/claims/{data['claims'][0]['claim_id']}/label"
            for label in ("support", "contradict", "irrelevant"):
                assert client.post(url, json={"label": label}).status_code == 200
    assert len(set(ids)) == 3
    sessions = [{"id": f"s{i}", "researchId": rid} for i, rid in enumerate(ids)]
    assert client.post("/api/sessions", json={"sessions": sessions}).status_code == 200
    restored = client.get("/api/sessions").json()["sessions"][0]["researchId"]
    stored = client.get(f"/api/reports/{restored}/evidence").json()
    assert stored["question"] == "北京" and len(stored["annotations"]) == 3
    assert stored["annotations"][-1]["label"] == "irrelevant"
