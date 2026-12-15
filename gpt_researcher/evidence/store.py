"""来源/chunk 的 SQLite 存储与追溯。"""
from __future__ import annotations

import hashlib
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
                              fetched_at=page.get("fetched_at"))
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
