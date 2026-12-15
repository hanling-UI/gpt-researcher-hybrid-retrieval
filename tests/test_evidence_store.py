"""项目一阶段 A 测试：来源去重、chunk→source 追溯、论断校验。"""
import shutil
import uuid
from pathlib import Path

import pytest

from gpt_researcher.evidence import (
    connect, ingest_pages, list_sources, map_chunks, extract_claims, verify_claim, save_claim,
)

PAGES = [
    {"url": "https://example.com/a", "title": "Doc A",
     "raw_content": "混合检索把 BM25 与向量两路召回结果用 RRF 按名次融合。公式是 1/(k+rank)，k 通常取 60。"},
    {"url": "https://example.com/b", "title": "Doc B",
     "raw_content": "文本分块大小要兼顾语义完整与检索精度，常见几百字一块并设置重叠。"},
]


@pytest.fixture()
def workdir():
    d = Path(__file__).parent / "_tmp" / uuid.uuid4().hex
    d.mkdir(parents=True, exist_ok=True)
    try:
        yield d
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _conn(workdir):
    return connect(workdir / "research.db")


def test_source_dedup_and_chunk_traceability(workdir):
    conn = _conn(workdir)
    first = ingest_pages(conn, PAGES)
    assert first["sources"] == 2
    assert first["chunks"] >= 2
    again = ingest_pages(conn, PAGES)
    assert again["sources"] == 2
    assert again["chunks"] == 0
    assert len(list_sources(conn)) == 2
    rows = map_chunks(conn)
    assert rows and all(r["url"].startswith("https://example.com/") for r in rows)
    assert {r["url"] for r in rows} == {"https://example.com/a", "https://example.com/b"}


def test_claim_verification_supported_and_unsupported(workdir):
    conn = _conn(workdir)
    ingest_pages(conn, PAGES)
    evidence = [{"chunk_id": r["chunk_id"], "text": r["text"]} for r in map_chunks(conn)]

    ok = verify_claim("混合检索用 RRF 按名次融合两路召回结果", evidence)
    assert ok["status"] == "supported" and ok["evidence_ids"]

    bad = verify_claim("Kubernetes 的 Pod 重启策略分为 Always 和 Never", evidence)
    assert bad["status"] == "unsupported"

    none = verify_claim("任意论断", [])
    assert none["status"] == "unverifiable"


def test_extract_claims_splits_sentences(workdir):
    text = "第一句是完整的结论，包含足够的信息量。第二句也是结论，描述另一个事实。"
    claims = extract_claims(text)
    assert len(claims) == 2
    assert all(len(c) >= 10 for c in claims)


def test_save_claim_persists(workdir):
    conn = _conn(workdir)
    cid = save_claim(conn, "run1", "一个论断", {"status": "supported", "evidence_ids": ["src_1:0"]})
    row = conn.execute("SELECT * FROM claims WHERE claim_id=?", (cid,)).fetchone()
    assert row and row["status"] == "supported"
