"""阶段 C 测试：真实研究来源/论断证据落库与人工标注。"""
import shutil
import uuid
from pathlib import Path

import pytest

import backend.server.research_evidence as re_mod

SOURCES = [
    {"url": "https://example.com/a", "title": "Doc A",
     "raw_content": "混合检索把 BM25 与向量两路召回结果用 RRF 按名次融合，公式是 1/(k+rank)，k 通常取 60。" * 2},
    {"url": "https://example.com/a", "title": "Doc A 重复 URL",
     "raw_content": "混合检索把 BM25 与向量两路召回结果用 RRF 按名次融合，公式是 1/(k+rank)，k 通常取 60。" * 2},
    {"url": "https://example.com/empty", "title": "Empty", "raw_content": ""},
]
REPORT = ("混合检索用 RRF 按名次融合两路召回结果，公式是 1/(k+rank)，k 通常取 60。"
          "Kubernetes 的 Pod 可以自动扩容。")


@pytest.fixture()
def workdir(monkeypatch):
    d = Path(__file__).parent / "_tmp" / uuid.uuid4().hex
    d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(re_mod, "DB_PATH", d / "research.db")
    try:
        yield d
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_persist_sources_dedup_and_claim_statuses(workdir):
    out = re_mod.persist_research_evidence("run1", "问题", REPORT, SOURCES, owner="ownerA")
    assert out["source_count"] == 2  # 重复 URL 只算一个来源；空正文来源仍记录为 failed
    statuses = {c["status"] for c in out["claims"]}
    assert "supported" in statuses and "unsupported" in statuses
    assert all(c.get("claim_id") for c in out["claims"])
    src_status = {s["url"]: s["status"] for s in out["sources"]}
    assert src_status["https://example.com/empty"] == "failed"
    supported = next(c for c in out["claims"] if c["status"] == "supported")
    ev = supported["evidence"][0]
    assert ev["url"].startswith("https://example.com/")
    assert "1/(k+rank)" in ev["snippet"]


def test_retrieve_and_annotate_claims(workdir):
    out = re_mod.persist_research_evidence("run2", "问题", REPORT, SOURCES)
    stored = re_mod.stored_research_evidence("run2")
    assert stored["claim_count"] == out["claim_count"] == len(stored["claims"])
    claim_id = stored["claims"][0]["claim_id"]
    a1 = re_mod.annotate_claim("run2", claim_id, "support", "人工确认", "ownerA")
    re_mod.annotate_claim("run2", claim_id, "contradict", "再看一遍", "ownerB")
    stored2 = re_mod.stored_research_evidence("run2")
    anns = stored2["annotations"]
    assert len(anns) == 2 and anns[0]["label"] == "support" and anns[1]["label"] == "contradict"
    assert a1["id"] == anns[0]["id"]


def test_missing_run_returns_none(workdir):
    assert re_mod.stored_research_evidence("no_such_run") is None
