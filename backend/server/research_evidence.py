"""研究完成后的证据落库与论断校验（真实研究流程使用）。

- 来源 URL/标题/正文写入 SQLite（URL 去重、chunk→source 可追溯）；
- 报告拆成论断，逐条对照本次研究的 chunk 判断 supported/unsupported/unverifiable；
- 同时保存一份报告记录到 ReportStore（带 owner 与来源摘录），供 /evidence/{id} 访问。
"""
from __future__ import annotations

import os
from pathlib import Path

from gpt_researcher.evidence.claims import extract_claims, verify_claim
from gpt_researcher.evidence.store import (
    connect, get_claim_annotations, get_research_chunks, get_research_claims,
    get_research_sources, get_research_run, ingest_pages, link_research_sources,
    save_claim_annotation, save_research_claims, save_research_run, source_id_for,
)

DB_PATH = Path(os.getenv("EVIDENCE_DB_PATH", "data/research.db"))
MAX_CLAIMS = 20
MAX_SNIPPET = 400


def _pages_from_sources(sources: list[dict]) -> list[dict]:
    pages = []
    for src in sources or []:
        if not isinstance(src, dict):
            continue
        url = str(src.get("url") or src.get("source") or "").strip()
        if not url:
            continue
        pages.append({
            "url": url,
            "title": str(src.get("title") or src.get("meta_data", {}).get("title") or ""),
            "raw_content": src.get("raw_content") or src.get("content") or "",
        })
    return pages


def _claim_payload(claim: str, result: dict, meta: dict) -> dict:
    evidence = []
    for cid in (result.get("evidence_ids") or [])[:5]:
        row = meta.get(cid) or {}
        evidence.append({
            "chunk_id": cid,
            "url": row.get("url", ""),
            "title": row.get("title", ""),
            "snippet": (result.get("snippets", {}).get(cid) or row.get("text") or "")[:MAX_SNIPPET],
        })
    return {
        "claim": claim,
        "status": result.get("status"),
        "review_reason": result.get("review_reason", ""),
        "best_overlap": result.get("best_overlap", 0),
        "evidence": evidence,
    }


def persist_research_evidence(research_id: str, question: str, report: str,
                              sources: list[dict], owner: str = "local") -> dict:
    """把研究来源与论断证据落库，返回可发给前端的事件数据。"""
    conn = connect(DB_PATH)
    try:
        pages = _pages_from_sources(sources)
        ingest_pages(conn, pages)
        source_ids = sorted({source_id_for(p["url"]) for p in pages})
        link_research_sources(conn, research_id, source_ids)

        chunks = get_research_chunks(conn, research_id)
        evidence = [{"chunk_id": c["chunk_id"], "text": c["text"]} for c in chunks]
        meta = {c["chunk_id"]: c for c in chunks}
        results = []
        for claim in extract_claims(report)[:MAX_CLAIMS]:
            results.append(_claim_payload(claim, verify_claim(claim, evidence), meta))
        save_research_claims(conn, research_id, results)
        save_research_run(conn, research_id, owner, question, report)
        saved_claims = get_research_claims(conn, research_id)

        src_rows = get_research_sources(conn, research_id)
        return {
            "research_id": research_id,
            "question": question,
            "claim_count": len(saved_claims),
            "source_count": len(src_rows),
            "sources": [{
                "source_id": r["source_id"], "url": r["url"], "title": r["title"],
                "status": r["status"], "fetched_at": r["fetched_at"],
            } for r in src_rows[:30]],
            "claims": saved_claims,
            "annotations": get_claim_annotations(conn, research_id),
            "verification": "逐句文本匹配与差异提示，需人工核对语义",
        }
    finally:
        conn.close()


def stored_research_evidence(research_id: str) -> dict | None:
    """读取已落库的研究证据（不存在返回 None）。"""
    conn = connect(DB_PATH)
    try:
        run = get_research_run(conn, research_id)
        if run is None:
            return None
        claims = get_research_claims(conn, research_id)
        src_rows = get_research_sources(conn, research_id)
        return {
            "research_id": research_id,
            "question": run.get("question") or "",
            "report": run.get("report") or "",
            "owner": run.get("owner") or "",
            "claim_count": len(claims),
            "source_count": len(src_rows),
            "sources": [{
                "source_id": r["source_id"], "url": r["url"], "title": r["title"],
                "status": r["status"], "fetched_at": r["fetched_at"],
            } for r in src_rows[:30]],
            "claims": claims,
            "annotations": get_claim_annotations(conn, research_id),
            "verification": "逐句文本匹配与差异提示，需人工核对语义",
        }
    finally:
        conn.close()


def _ordered_sources(sources: list[dict], max_chars: int = 4000) -> list[dict]:
    out = []
    for src in sources or []:
        if not isinstance(src, dict):
            continue
        url = str(src.get("url") or src.get("source") or "").strip()
        if not url:
            continue
        out.append({
            "url": url,
            "title": str(src.get("title") or ""),
            "content": str(src.get("raw_content") or src.get("content") or "")[:max_chars],
        })
    return out


async def save_report_record(report_store, research_id: str, owner: str, question: str,
                             report: str, sources: list[dict]) -> None:
    """保存报告记录（供 /evidence/{id} 与 /api/reports 使用）。"""
    import time

    await report_store.upsert_report(research_id, {
        "id": research_id,
        "question": question,
        "answer": report,
        "orderedData": _ordered_sources(sources),
        "chatMessages": [],
        "timestamp": int(time.time() * 1000),
    }, owner=owner)


def annotate_claim(research_id: str, claim_id: str, label: str, note: str = "",
                   annotator: str = "") -> dict:
    """人工标注一条论断（追加审计记录）。"""
    if label not in ("support", "contradict", "irrelevant"):
        raise ValueError("label 必须是 support / contradict / irrelevant")
    conn = connect(DB_PATH)
    try:
        annotation_id = save_claim_annotation(conn, research_id, claim_id, label, note, annotator)
        row = conn.execute("SELECT * FROM claim_annotations WHERE id=?", (annotation_id,)).fetchone()
        return dict(row) if row else {"id": annotation_id}
    finally:
        conn.close()


def list_annotations(research_id: str | None = None) -> list[dict]:
    conn = connect(DB_PATH)
    try:
        from gpt_researcher.evidence.store import list_claim_annotations

        return list_claim_annotations(conn, research_id)
    finally:
        conn.close()
