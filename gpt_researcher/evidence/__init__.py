"""来源与证据存储（SQLite，标准库，无新依赖）。

目标：
- 每个来源有稳定 ID、URL、标题、抓取时间、原文哈希、状态；
- 每个 chunk 都能回溯到 source（不能只留拼接后的上下文字符串）；
- 同一 URL 不会因为被多个 query 抓到而成为多个独立来源。
"""
from .store import (
    connect, init_db, register_source, add_chunks, ingest_pages,
    get_source, list_sources, map_chunks, content_hash, source_id_for,
)
from .claims import extract_claims, verify_claim, save_claim

__all__ = [
    "connect", "init_db", "register_source", "add_chunks", "ingest_pages",
    "get_source", "list_sources", "map_chunks", "content_hash", "source_id_for",
    "extract_claims", "verify_claim", "save_claim",
]
