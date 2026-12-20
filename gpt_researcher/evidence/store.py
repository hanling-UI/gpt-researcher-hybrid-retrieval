"""来源/chunk 的 SQLite 存储与追溯。"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_DEFAULT = Path("data/research.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
  source_id TEXT PRIMARY KEY,
  url TEXT UNIQUE,
  title TEXT,
  fetched_at TEXT,
  content_hash TEXT,
  status TEXT,
  domain TEXT
);
CREATE TABLE IF NOT EXISTS chunks (
  chunk_id TEXT PRIMARY KEY,
  source_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  text TEXT NOT NULL,
  hash TEXT NOT NULL,
  FOREIGN KEY(source_id) REFERENCES sources(source_id)
);
CREATE INDEX IF NOT EXISTS idx_chunks_source ON chunks(source_id);
CREATE TABLE IF NOT EXISTS claims (
  claim_id TEXT PRIMARY KEY,
  run_id TEXT,
  text TEXT NOT NULL,
  status TEXT,
  evidence_json TEXT,
  created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_claims_run ON claims(run_id);
CREATE TABLE IF NOT EXISTS research_runs (
  research_id TEXT PRIMARY KEY,
  owner TEXT,
  question TEXT,
  report TEXT,
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS research_sources (
  research_id TEXT NOT NULL,
  source_id TEXT NOT NULL,
  PRIMARY KEY (research_id, source_id)
);
CREATE TABLE IF NOT EXISTS research_pages (
  research_id TEXT NOT NULL, source_id TEXT NOT NULL,
  url TEXT NOT NULL, title TEXT, fetched_at TEXT, status TEXT,
  content_hash TEXT, domain TEXT, PRIMARY KEY(research_id, source_id)
);
CREATE TABLE IF NOT EXISTS research_chunks (
  research_id TEXT NOT NULL, source_id TEXT NOT NULL, seq INTEGER NOT NULL,
  chunk_id TEXT NOT NULL, text TEXT NOT NULL,
  PRIMARY KEY(research_id, source_id, seq),
  FOREIGN KEY(research_id, source_id) REFERENCES research_pages(research_id, source_id)
);
CREATE TABLE IF NOT EXISTS claim_annotations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  research_id TEXT NOT NULL,
  claim_id TEXT NOT NULL,
  label TEXT NOT NULL,
  note TEXT,
  annotator TEXT,
  created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_annotations_run ON claim_annotations(research_id);
CREATE TABLE IF NOT EXISTS research_tool_calls (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  research_id TEXT,
  stage TEXT,
  tool TEXT NOT NULL,
  args_json TEXT,
  ok INTEGER,
  error_type TEXT,
  duration_ms INTEGER,
  result_summary TEXT,
  created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_tool_calls_run ON research_tool_calls(research_id);
"""


def content_hash(text: str) -> str:
    return hashlib.sha1((text or "").encode("utf-8")).hexdigest()


def source_id_for(url: str) -> str:
    return "src_" + hashlib.sha1((url or "").encode("utf-8")).hexdigest()[:16]


def _domain(url: str) -> str:
    try:
        from urllib.parse import urlparse

        return (urlparse(url).hostname or "").lower()
    except Exception:  # noqa: BLE001
        return ""


def connect(db_path: str | Path | None = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else DB_DEFAULT
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    init_db(conn)
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def register_source(conn, url: str, title: str = "", text: str = "",
                    fetched_at: str | None = None, status: str = "ok") -> str:
    """按 URL 去重：同一 URL 只对应一个 source_id（重复注册只更新状态/哈希）。"""
    sid = source_id_for(url)
    fetched = fetched_at or datetime.now(timezone.utc).isoformat()
    chash = content_hash(text)
    row = conn.execute("SELECT source_id FROM sources WHERE url=?", (url,)).fetchone()
    if row:
        conn.execute(
            "UPDATE sources SET title=?, fetched_at=?, content_hash=?, status=?, domain=? WHERE source_id=?",
            (title, fetched, chash, status, _domain(url), sid),
        )
    else:
        conn.execute(
            "INSERT INTO sources(source_id,url,title,fetched_at,content_hash,status,domain) "
            "VALUES (?,?,?,?,?,?,?)",
            (sid, url, title, fetched, chash, status, _domain(url)),
        )
    conn.commit()
    return sid


def add_chunks(conn, source_id: str, chunks) -> int:
    """chunks 可以是字符串列表或带 text 属性的对象；同一 (source,seq,hash) 幂等。"""
    added = 0
    for seq, ch in enumerate(chunks):
        text = getattr(ch, "text", None)
        if text is None:
            text = ch
        if not str(text).strip():
            continue
        cid = f"{source_id}:{seq}"
        h = content_hash(str(text))
        existing = conn.execute("SELECT hash FROM chunks WHERE chunk_id=?", (cid,)).fetchone()
        if existing and existing["hash"] == h:
            continue
        conn.execute(
            "INSERT OR REPLACE INTO chunks(chunk_id,source_id,seq,text,hash) VALUES (?,?,?,?,?)",
            (cid, source_id, seq, str(text), h),
        )
        added += 1
    conn.commit()
    return added


def ingest_pages(conn, pages: list[dict]) -> dict:
    """把一次抓取的 pages 入库：注册 source（按 URL 去重）+ 分块（可追溯）。"""
    from ..context.hybrid import chunk_pages

    sources = set()
    chunks_added = 0
    for page in pages or []:
        url = (page.get("url") or page.get("source") or "").strip()
        if not url:
            continue
        text = page.get("raw_content") or ""
        sid = register_source(conn, url, page.get("title") or "", text,
                              fetched_at=page.get("fetched_at"),
                              status="ok" if str(text).strip() else "failed")
        sources.add(sid)
        # 分块只属于这个 source：用该页文本单独切，保证 chunk 来源清晰
        pieces = chunk_pages([{**page, "url": url}])
        chunks_added += add_chunks(conn, sid, pieces)
    return {"sources": len(sources), "chunks": chunks_added}


def get_source(conn, source_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM sources WHERE source_id=?", (source_id,)).fetchone()
    return dict(row) if row else None


def list_sources(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM sources ORDER BY source_id").fetchall()]


def map_chunks(conn) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT c.chunk_id, c.source_id, c.seq, c.text, c.hash, s.url, s.title "
        "FROM chunks c JOIN sources s ON s.source_id = c.source_id ORDER BY c.chunk_id"
    ).fetchall()]


# ---------------------------------------------------------------------------
# 研究运行与论断证据（真实研究流程使用；与旧 claims 表共用，但 claim_id 按 run 隔离）
# ---------------------------------------------------------------------------

def save_research_run(conn, research_id: str, owner: str, question: str, report: str) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO research_runs(research_id, owner, question, report, created_at) "
        "VALUES (?,?,?,?,?)",
        (research_id, owner, question, report, datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()


def get_research_run(conn, research_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM research_runs WHERE research_id=?", (research_id,)).fetchone()
    return dict(row) if row else None


def list_research_runs(conn, owner: str | None = None) -> list[dict]:
    if owner is None:
        rows = conn.execute("SELECT * FROM research_runs ORDER BY created_at DESC").fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM research_runs WHERE owner=? ORDER BY created_at DESC", (owner,)
        ).fetchall()
    return [dict(r) for r in rows]


def save_research_claims(conn, run_id: str, results: list[dict]) -> int:
    """保存一次研究的论断证据结果；同一 run 重跑时覆盖该 run 的旧结果。"""
    conn.execute("DELETE FROM claims WHERE run_id=?", (run_id,))
    now = datetime.now(timezone.utc).isoformat()
    n = 0
    for r in results or []:
        claim = str(r.get("claim") or "").strip()
        if not claim:
            continue
        cid = "cl_" + hashlib.sha1((run_id + "|" + claim).encode("utf-8")).hexdigest()[:16]
        payload = {
            "best_overlap": r.get("best_overlap", 0),
            "review_reason": r.get("review_reason", ""),
            "evidence": r.get("evidence") or [],
        }
        conn.execute(
            "INSERT OR REPLACE INTO claims(claim_id, run_id, text, status, evidence_json, created_at) "
            "VALUES (?,?,?,?,?,?)",
            (cid, run_id, claim, r.get("status"), json.dumps(payload, ensure_ascii=False), now),
        )
        n += 1
    conn.commit()
    return n


def get_research_claims(conn, run_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT claim_id, run_id, text, status, evidence_json, created_at "
        "FROM claims WHERE run_id=? ORDER BY claim_id", (run_id,)
    ).fetchall()
    out = []
    for row in rows:
        try:
            payload = json.loads(row["evidence_json"] or "{}")
        except Exception:  # noqa: BLE001
            payload = {}
        out.append({
            "claim_id": row["claim_id"], "claim": row["text"], "status": row["status"],
            "best_overlap": payload.get("best_overlap", 0),
            "review_reason": payload.get("review_reason", ""),
            "evidence": payload.get("evidence") or [],
            "created_at": row["created_at"],
        })
    return out


def link_research_sources(conn, research_id: str, source_ids) -> None:
    conn.execute("DELETE FROM research_sources WHERE research_id=?", (research_id,))
    for sid in source_ids:
        conn.execute(
            "INSERT OR IGNORE INTO research_sources(research_id, source_id) VALUES (?,?)",
            (research_id, sid),
        )
    conn.commit()


def snapshot_pages(conn, research_id: str, pages: list[dict]) -> list[str]:
    """Freeze each run's text before verification. Never overwrite an earlier run's URL."""
    from ..context.hybrid import chunk_pages

    unique = {}
    for page in pages:
        url = str(page.get("url") or "").strip()
        if not url:
            continue
        text = str(page.get("raw_content") or page.get("content") or "").strip()
        if url not in unique or len(text) > len(unique[url]["raw_content"]):
            unique[url] = {**page, "url": url, "raw_content": text}
    ids = []
    with conn:
        for url, page in unique.items():
            sid = source_id_for(url)
            ids.append(sid)
            text = page["raw_content"]
            fetched = page.get("fetched_at") or datetime.now(timezone.utc).isoformat()
            conn.execute(
                "INSERT INTO research_pages(research_id,source_id,url,title,fetched_at,"
                "status,content_hash,domain) VALUES (?,?,?,?,?,?,?,?)",
                (research_id, sid, url, page.get("title") or "", fetched,
                 "ok" if text else "failed", content_hash(text), _domain(url)),
            )
            conn.execute("INSERT INTO research_sources(research_id,source_id) VALUES (?,?)",
                         (research_id, sid))
            if not text:
                continue
            parts = [piece.text for piece in chunk_pages([page])] or [text]
            version = content_hash(text)[:12]
            conn.executemany(
                "INSERT INTO research_chunks(research_id,source_id,seq,chunk_id,text) VALUES (?,?,?,?,?)",
                [(research_id, sid, seq, f"{sid}:{version}:{seq}", part)
                 for seq, part in enumerate(parts)],
            )
    return sorted(ids)


def get_research_sources(conn, research_id: str) -> list[dict]:
    frozen = conn.execute(
        "SELECT source_id,url,title,fetched_at,status,content_hash,domain FROM research_pages "
        "WHERE research_id=? ORDER BY source_id", (research_id,)
    ).fetchall()
    if frozen:
        return [dict(r) for r in frozen]
    # Keep legacy databases and offline evaluation fixtures readable.
    rows = conn.execute(
        "SELECT s.source_id, s.url, s.title, s.fetched_at, s.status, s.content_hash, s.domain "
        "FROM research_sources rs JOIN sources s ON s.source_id = rs.source_id "
        "WHERE rs.research_id=? ORDER BY s.source_id", (research_id,)
    ).fetchall()
    return [dict(r) for r in rows]


def get_research_chunks(conn, research_id: str) -> list[dict]:
    # Even a failed fetch owns a snapshot. Never substitute another run's chunks.
    if conn.execute("SELECT 1 FROM research_pages WHERE research_id=? LIMIT 1", (research_id,)).fetchone():
        rows = conn.execute(
            "SELECT c.chunk_id,c.source_id,c.seq,c.text,p.url,p.title FROM research_chunks c "
            "JOIN research_pages p USING(research_id,source_id) WHERE c.research_id=? "
            "ORDER BY c.source_id,c.seq", (research_id,)
        )
        return [dict(r) for r in rows]
    rows = conn.execute(
        "SELECT c.chunk_id, c.source_id, c.seq, c.text, s.url, s.title "
        "FROM research_sources rs JOIN chunks c ON c.source_id = rs.source_id "
        "JOIN sources s ON s.source_id = c.source_id WHERE rs.research_id=? "
        "ORDER BY c.chunk_id", (research_id,)
    ).fetchall()
    return [dict(r) for r in rows]


def save_claim_annotation(conn, research_id: str, claim_id: str, label: str,
                          note: str = "", annotator: str = "") -> int:
    """人工标注（支持/矛盾/无关）追加记录，永不覆盖历史，保留审计。"""
    cur = conn.execute(
        "INSERT INTO claim_annotations(research_id, claim_id, label, note, annotator, created_at) "
        "VALUES (?,?,?,?,?,?)",
        (research_id, claim_id, label, note[:500], annotator, datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()
    return int(cur.lastrowid)


def get_claim_annotations(conn, research_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT id, research_id, claim_id, label, note, annotator, created_at "
        "FROM claim_annotations WHERE research_id=? ORDER BY id", (research_id,)
    ).fetchall()
    return [dict(r) for r in rows]


def list_claim_annotations(conn, research_id: str | None = None) -> list[dict]:
    if research_id:
        return get_claim_annotations(conn, research_id)
    rows = conn.execute(
        "SELECT id, research_id, claim_id, label, note, annotator, created_at "
        "FROM claim_annotations ORDER BY id"
    ).fetchall()
    return [dict(r) for r in rows]


def update_claim_result(conn, claim_id: str, status: str, best_overlap: int = 0,
                        evidence: list | None = None, review_reason: str = "") -> None:
    payload = {"best_overlap": best_overlap, "review_reason": review_reason, "evidence": evidence or []}
    conn.execute(
        "UPDATE claims SET status=?, evidence_json=? WHERE claim_id=?",
        (status, json.dumps(payload, ensure_ascii=False), claim_id),
    )
    conn.commit()


def save_tool_trace(conn, research_id: str, stage: str, tool: str, args: dict,
                    ok: bool, error_type: str = "", duration_ms: int = 0,
                    result_summary: str = "") -> int:
    cur = conn.execute(
        "INSERT INTO research_tool_calls(research_id, stage, tool, args_json, ok, error_type, "
        "duration_ms, result_summary, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (research_id, stage, tool, json.dumps(args or {}, ensure_ascii=False)[:2000],
         1 if ok else 0, error_type, duration_ms, (result_summary or "")[:500],
         datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()
    return int(cur.lastrowid)


def get_tool_traces(conn, research_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT id, stage, tool, args_json, ok, error_type, duration_ms, result_summary, created_at "
        "FROM research_tool_calls WHERE research_id=? ORDER BY id", (research_id,)
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["args"] = json.loads(d.pop("args_json") or "{}")
        except Exception:  # noqa: BLE001
            d["args"] = {}
        out.append(d)
    return out
