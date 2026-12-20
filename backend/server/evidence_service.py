"""报告级论断-证据校验（服务端逻辑，与 HTTP 路由解耦，便于单测）。"""
from __future__ import annotations

from gpt_researcher.evidence.claims import extract_claims, verify_claim

_SOURCE_TEXT_KEYS = ("content", "raw_content", "snippet", "text")


def evidence_for_report(report: dict) -> dict:
    """把报告 answer 拆成论断，用 orderedData 的来源文本做可解释校验。"""
    sources = report.get("orderedData") or []
    chunks = []
    rows = []
    if isinstance(sources, list):
        for i, src in enumerate(sources):
            if not isinstance(src, dict):
                continue
            text = next((src.get(k) for k in _SOURCE_TEXT_KEYS if str(src.get(k) or "").strip()), "")
            rows.append({"url": src.get("url") or "", "title": src.get("title") or "",
                         "status": "ok" if str(text).strip() else "failed"})
            if not str(text).strip():
                continue
            chunks.append({
                "chunk_id": f"{src.get('url') or 'src'}:{i}",
                "text": str(text),
                "url": str(src.get("url") or ""),
                "title": str(src.get("title") or ""),
            })

    answer = report.get("answer") or ""
    claims = extract_claims(answer)[:20]
    meta = {c["chunk_id"]: c for c in chunks}
    results = []
    for claim in claims:
        r = verify_claim(claim, chunks)
        results.append({
            "claim": claim,
            "status": r["status"],
            "review_reason": r["review_reason"],
            "best_overlap": r["best_overlap"],
            "evidence": [{"chunk_id": cid, "url": meta.get(cid, {}).get("url", ""),
                          "title": meta.get(cid, {}).get("title", ""),
                          "snippet": (r.get("snippets", {}).get(cid) or meta[cid]["text"])[:400]}
                         for cid in (r["evidence_ids"] or [])[:5]],
        })
    return {
        "claim_count": len(claims),
        "source_count": len(rows), "sources": rows,
        "claims": results,
    }
