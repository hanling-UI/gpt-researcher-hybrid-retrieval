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
        s = re.sub(r"^(?:[\s\-*•#>]+|\d{1,3}[.、](?!\d))+", "", raw).strip()
        if len(s) < _MIN_CLAIM_LEN:
            continue
        out.append(s[:400])
        if len(out) >= max_claims:
            break
    return out


_SENTENCE = re.compile(r"[。！？；!?\n]|(?<!\d)\.(?=\s|$)")
_NUMBER = re.compile(r"(?<!\d)\d{4}[-/]\d{1,2}[-/]\d{1,2}(?!\d)|(?<![a-zA-Z0-9.])[-+]?\d+(?:\.\d+)?(?:\s*(?:%|％|ms|秒|毫秒|年|月|日|次|天|元|GB|MB))?")
_NEGATION = re.compile(r"不(?:能|支持|允许|会|包含|提供|需要|可|使用|依赖|是)|没有|无法|禁止|未(?:开启|启用|通过|提供|支持)|\b(?:not|never|cannot|without)\b", re.I)


def _numbers(text):
    return {re.sub(r"\s+", "", n).replace("％", "%") for n in _NUMBER.findall(text)}


def _conflict(claim, sentence):
    if _numbers(claim) - _numbers(sentence):
        return "数字或日期需核对"
    if bool(_NEGATION.search(claim)) != bool(_NEGATION.search(sentence)):
        return "否定表述需核对"
    return ""


def verify_claim(claim: str, evidence: list[dict], min_overlap: int = 2) -> dict:
    """Rank matching sentences and defer ambiguous statements to the reader.

    Textual matches are hints, not entailment. Keep conflicting source IDs for review.
    """
    # Source markers are references, not facts or numeric measurements.
    claim = re.sub(r"\[S\d+\]", "", claim, flags=re.I).strip()
    terms = _terms(claim)
    result = {"status": "unverifiable", "evidence_ids": [], "best_overlap": 0,
              "review_reason": "", "snippets": {}}
    if not evidence or not terms:
        return result
    matches = []
    for ev in evidence:
        text = ev.get("text") or ""
        for sentence in _SENTENCE.split(text):
            sentence = sentence.strip()
            if not sentence:
                continue
            overlap = len(terms & _terms(sentence))
            result["best_overlap"] = max(result["best_overlap"], overlap)
            exact = len(claim.strip()) >= 4 and claim.strip() in sentence
            if not exact and overlap < min_overlap:
                continue
            reason = _conflict(claim, sentence)
            if not exact and overlap / len(terms) < 0.6:
                reason = "同句匹配不足"
            matches.append((exact, overlap, ev["chunk_id"], sentence, reason))
    if not matches:
        result["status"] = "unsupported"
        return result

    matches.sort(key=lambda m: (m[0], m[1]), reverse=True)
    # Never discard a high-coverage conflict just because another source agrees.
    conflict = next((m for m in matches if m[4] and m[4] != "同句匹配不足"), None)
    leader = conflict or matches[0]
    result["review_reason"] = leader[4]
    result["status"] = "needs_review" if leader[4] else "supported"
    for match in [leader, *matches]:
        _, _, cid, sentence, reason = match
        if cid in result["snippets"] or (reason and match != leader):
            continue
        result["evidence_ids"].append(cid)
        result["snippets"][cid] = sentence
        if len(result["evidence_ids"]) == 5:
            break
    return result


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
