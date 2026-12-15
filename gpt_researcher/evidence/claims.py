"""论断抽取与证据校验（确定性版本，不依赖模型）。"""
from __future__ import annotations

import hashlib
import re
import sqlite3
from datetime import datetime, timezone

from ..context.tokenize import tokenize

_CLAIM_SPLIT = re.compile(r"[。！？!?\n]+")
_MIN_CLAIM_LEN = 10


def _terms(text: str) -> set[str]:
    return {t for t in tokenize(text or "") if len(t) >= 2}


def extract_claims(text: str, max_claims: int = 20) -> list[str]:
    """把报告拆成原子论断：按句号/问号/换行切，过滤太短与纯标点。"""
    out = []
    for raw in _CLAIM_SPLIT.split(text or ""):
        s = re.sub(r"^[\s\-*•\d.、#>]+", "", raw).strip()
        if len(s) < _MIN_CLAIM_LEN:
            continue
        out.append(s[:400])
        if len(out) >= max_claims:
            break
    return out


def verify_claim(claim: str, evidence: list[dict], min_overlap: int = 2) -> dict:
    """逐条证据判断是否支持该论断。

    evidence: [{chunk_id, text}]；返回 {status, evidence_ids, best_overlap}。
    status: supported / unsupported / unverifiable
    说明：这是词级重叠的确定性校验，仅用于标记"有文本支持"；它不能证明语义蕴含，
    也不做矛盾判定（矛盾另需人工标注或模型评审）。
    """
    if not evidence:
        return {"status": "unverifiable", "evidence_ids": [], "best_overlap": 0}
    terms = _terms(claim)
    if not terms:
        return {"status": "unverifiable", "evidence_ids": [], "best_overlap": 0}
    best = 0
    ids = []
    for ev in evidence:
        overlap = len(terms & _terms(ev.get("text") or ""))
        if overlap >= min_overlap:
            ids.append(ev.get("chunk_id"))
        best = max(best, overlap)
    status = "supported" if ids else "unsupported"
    return {"status": status, "evidence_ids": ids, "best_overlap": best}


def save_claim(conn: sqlite3.Connection, run_id: str, claim: str, result: dict) -> str:
    cid = "cl_" + hashlib.sha1((claim or "").encode("utf-8")).hexdigest()[:16]
    import json

    conn.execute(
        "INSERT OR REPLACE INTO claims(claim_id,run_id,text,status,evidence_json,created_at) "
        "VALUES (?,?,?,?,?,?)",
        (cid, run_id, claim, result.get("status"), json.dumps(result.get("evidence_ids") or []),
         datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()
    return cid
