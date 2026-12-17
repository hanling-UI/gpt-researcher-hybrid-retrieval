"""服务研究流程的受控工具。

工具：search_sources(query, time_range, domains) / fetch_source(url) /
      extract_evidence(source_id, question) / verify_claim(claim_id, evidence_ids) /
      export_brief(format)

约束：
- 入参 Pydantic 校验；URL 只允许 http/https，拒绝 localhost 与私有 IP 字面量；
- 每次调用消耗预算（次数/总耗时），并记录 trace（写入 research_tool_calls）；
- 网页内容只作为证据文本使用，不执行其中任何指令。
"""
from __future__ import annotations

import asyncio
import ipaddress
import re
import time
from pathlib import Path
from urllib.parse import urlparse

from pydantic import BaseModel, Field, ValidationError

from ..context.tokenize import tokenize
from .claims import verify_claim as _verify_claim
from .store import save_tool_trace, update_claim_result
from .tools import ToolBudget, ToolError

MAX_SOURCES = 5


class SearchSourcesIn(BaseModel):
    query: str = Field(min_length=1, max_length=400)
    time_range: str | None = Field(default=None, max_length=40)
    domains: list[str] = Field(default_factory=list)


class FetchSourceIn(BaseModel):
    url: str = Field(min_length=8, max_length=1200)


class ExtractEvidenceIn(BaseModel):
    source_id: str = Field(min_length=1, max_length=120)
    question: str = Field(min_length=1, max_length=500)


class VerifyClaimIn(BaseModel):
    claim_id: str = Field(min_length=1, max_length=120)
    evidence_ids: list[str] = Field(default_factory=list)


class ExportBriefIn(BaseModel):
    format: str = "md"


def validate_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ToolError("invalid_args", "只允许 http/https URL")
    host = parsed.hostname.lower()
    if host in ("localhost", "127.0.0.1", "::1", "0.0.0.0") or host.endswith((".local", ".internal")):
        raise ToolError("invalid_args", "不允许抓取本机/内网地址")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ToolError("invalid_args", "不允许抓取私有地址")
    except ValueError:
        pass
    return url


def _days_from_time_range(time_range: str | None) -> int | None:
    if not time_range:
        return None
    m = re.search(r"(\d+)\s*d", time_range.strip().lower())
    if m:
        return max(1, min(int(m.group(1)), 365))
    return None


def _tokens(text: str) -> set[str]:
    return {t for t in tokenize(text or "") if len(t) >= 2}


async def _search_sources(conn, cfg, args: SearchSourcesIn, ctx: dict) -> dict:
    from ..actions.query_processing import get_search_results
    from ..actions.retriever import get_retrievers

    domains = []
    for d in args.domains or []:
        d = str(d).strip()
        if d and re.fullmatch(r"[A-Za-z0-9.\-]+", d):
            domains.append(d)
    retrievers = get_retrievers(ctx.get("headers") or {}, cfg)
    if not retrievers:
        raise ToolError("no_retriever", "没有可用的检索器")
    retriever_cls = retrievers[0]
    results = None
    days = _days_from_time_range(args.time_range)
    if days and "tavily" in retriever_cls.__name__.lower():
        # Tavily 直接支持 days；其余检索器退回通用调用
        retriever = retriever_cls(args.query, query_domains=domains or None)
        raw = await asyncio.to_thread(
            retriever._search, args.query[:400], days=days, max_results=MAX_SOURCES,
            include_domains=domains or None,
        )
        results = raw.get("results", []) if isinstance(raw, dict) else []
    else:
        query = args.query if not args.time_range else f"{args.query} (时间范围: {args.time_range})"
        results = await get_search_results(
            query, retriever_cls, query_domains=domains or None, max_results=MAX_SOURCES,
        )
    out = []
    for r in results or []:
        if not isinstance(r, dict):
            continue
        # Tavily 直连时返回 {"href","body"}；通用检索器返回 {"url","title","content"}
        url = r.get("url") or r.get("href") or r.get("link")
        if not url:
            continue
        out.append({
            "url": str(url),
            "title": str(r.get("title") or r.get("name") or ""),
            "snippet": str(r.get("content") or r.get("snippet") or r.get("body") or "")[:500],
        })
    return {"query": args.query, "time_range": args.time_range, "domains": domains,
            "results": out[:MAX_SOURCES], "count": len(out[:MAX_SOURCES])}


async def _fetch_source(conn, cfg, args: FetchSourceIn, ctx: dict) -> dict:
    from ..actions.web_scraping import scrape_urls

    url = validate_url(args.url)
    worker_pool = ctx.get("worker_pool")
    if worker_pool is None:
        raise ToolError("not_ready", "worker_pool 未初始化")
    data, _images = await asyncio.wait_for(scrape_urls([url], cfg, worker_pool), timeout=60)
    page = None
    for item in data or []:
        if isinstance(item, dict) and item.get("url"):
            page = item
            break
    if page is None or not str(page.get("raw_content") or "").strip():
        raise ToolError("fetch_failed", "抓取失败或正文为空")
    return {
        "url": page.get("url") or url,
        "title": page.get("title") or "",
        "raw_content": page.get("raw_content") or "",
        "status": "ok",
    }


async def _extract_evidence(conn, cfg, args: ExtractEvidenceIn, ctx: dict) -> dict:
    rows = conn.execute(
        "SELECT c.chunk_id, c.source_id, c.text, s.url, s.title "
        "FROM chunks c JOIN sources s ON s.source_id = c.source_id "
        "JOIN research_sources rs ON rs.source_id=c.source_id "
        "WHERE c.source_id = ? AND rs.research_id = ? ORDER BY c.chunk_id",
        (args.source_id, ctx.get("research_id")),
    ).fetchall()
    if not rows:
        raise ToolError("not_found", "该来源没有可用文本（可能抓取失败）")
    q = _tokens(args.question)
    scored = []
    for r in rows:
        text = r["text"]
        score = len(q & _tokens(text))
        if score:
            scored.append((score, r))
    scored.sort(key=lambda x: (-x[0], x[1]["chunk_id"]))
    if not scored:
        scored = [(0, r) for r in rows[:3]]
    out = [{
        "chunk_id": r["chunk_id"], "source_id": r["source_id"], "url": r["url"],
        "title": r["title"], "text": r["text"], "score": score,
    } for score, r in scored[:5]]
    return {"source_id": args.source_id, "evidence": out, "count": len(out)}


async def _verify_claim_tool(conn, cfg, args: VerifyClaimIn, ctx: dict) -> dict:
    row = conn.execute("SELECT claim_id, run_id, text FROM claims WHERE claim_id=?",
                       (args.claim_id,)).fetchone()
    if row is None or row["run_id"] != ctx.get("research_id"):
        raise ToolError("not_found", "论断不存在")
    ev_rows = []
    for cid in args.evidence_ids[:30]:
        r = conn.execute(
            "SELECT c.chunk_id, c.text, s.url, s.title FROM chunks c "
            "JOIN sources s ON s.source_id=c.source_id "
            "JOIN research_sources rs ON rs.source_id=c.source_id "
            "WHERE c.chunk_id=? AND rs.research_id=?", (cid, row["run_id"])
        ).fetchone()
        if not r:
            raise ToolError("not_found", "当前研究中找不到此证据")
        ev_rows.append(r)
    result = _verify_claim(row["text"], [{"chunk_id": r["chunk_id"], "text": r["text"]} for r in ev_rows])
    meta = {r["chunk_id"]: dict(r) for r in ev_rows}
    evidence = [{
        "chunk_id": cid, "url": meta.get(cid, {}).get("url", ""),
        "title": meta.get(cid, {}).get("title", ""),
        "snippet": (result["snippets"].get(cid) or meta.get(cid, {}).get("text") or "")[:400],
    } for cid in (result.get("evidence_ids") or [])[:5]]
    update_claim_result(conn, args.claim_id, result["status"],
                        result.get("best_overlap", 0), evidence, result["review_reason"])
    return {"claim_id": args.claim_id, "status": result["status"], "review_reason": result["review_reason"],
            "best_overlap": result.get("best_overlap", 0), "evidence": evidence}


async def _export_brief(conn, cfg, args: ExportBriefIn, ctx: dict) -> dict:
    fmt = (args.format or "md").strip().lower()
    if fmt not in ("md", "docx", "pdf"):
        raise ToolError("invalid_args", "format 只支持 md/docx/pdf")
    report = ctx.get("report") or ""
    name = ctx.get("research_id") or "brief"
    try:
        from backend.utils import write_md_to_pdf, write_md_to_word, write_text_to_md  # type: ignore
    except ImportError:
        from utils import write_md_to_pdf, write_md_to_word, write_text_to_md  # type: ignore
    if fmt == "md":
        path = await write_text_to_md(report, name)
    elif fmt == "docx":
        path = await write_md_to_word(report, name)
    else:
        path = await write_md_to_pdf(report, name)
    return {"format": fmt, "path": str(path)}


_TOOLS = {
    "search_sources": (SearchSourcesIn, _search_sources, "search"),
    "fetch_source": (FetchSourceIn, _fetch_source, "fetch"),
    "extract_evidence": (ExtractEvidenceIn, _extract_evidence, "extract"),
    "verify_claim": (VerifyClaimIn, _verify_claim_tool, "verify"),
    "export_brief": (ExportBriefIn, _export_brief, "export"),
}


def tool_schemas() -> list[dict]:
    out = []
    for name, (model, _fn, _stage) in _TOOLS.items():
        schema = model.model_json_schema()
        out.append({"type": "function", "function": {
            "name": name,
            "parameters": {k: schema[k] for k in ("type", "properties", "required") if k in schema},
        }})
    return out


async def execute_research_tool(conn, cfg, name: str, args: dict, budget: ToolBudget,
                                traces: list, ctx: dict) -> dict:
    if name not in _TOOLS:
        raise ToolError("unknown_tool", f"未知工具：{name}")
    model, fn, stage = _TOOLS[name]
    try:
        budget.check()
    except ToolError as exc:
        traces.append({"stage": stage, "tool": name, "args": args, "ok": False,
                       "error_type": exc.code, "duration_ms": 0})
        raise
    started = time.perf_counter()
    try:
        parsed = model.model_validate(args or {})
    except ValidationError as exc:
        traces.append({"stage": stage, "tool": name, "args": args, "ok": False,
                       "error_type": "invalid_args", "duration_ms": 0,
                       "result_summary": str(exc)[:200]})
        save_tool_trace(conn, ctx.get("research_id") or "", stage, name, args, False,
                        "invalid_args", 0, str(exc)[:200])
        raise ToolError("invalid_args", f"{name} 参数不合法：{exc.errors()[:2]}") from exc
    try:
        result = await fn(conn, cfg, parsed, ctx)
    except ToolError as exc:
        elapsed = int((time.perf_counter() - started) * 1000)
        budget.calls += 1
        traces.append({"stage": stage, "tool": name, "args": parsed.model_dump(), "ok": False,
                       "error_type": exc.code, "duration_ms": elapsed,
                       "result_summary": exc.message[:200]})
        save_tool_trace(conn, ctx.get("research_id") or "", stage, name, parsed.model_dump(),
                        False, exc.code, elapsed, exc.message[:200])
        raise
    except Exception as exc:  # noqa: BLE001
        elapsed = int((time.perf_counter() - started) * 1000)
        budget.calls += 1
        traces.append({"stage": stage, "tool": name, "args": parsed.model_dump(), "ok": False,
                       "error_type": type(exc).__name__, "duration_ms": elapsed,
                       "result_summary": str(exc)[:200]})
        save_tool_trace(conn, ctx.get("research_id") or "", stage, name, parsed.model_dump(),
                        False, type(exc).__name__, elapsed, str(exc)[:200])
        raise ToolError("tool_failed", f"{name} 执行失败：{exc}") from exc
    elapsed = int((time.perf_counter() - started) * 1000)
    budget.calls += 1
    traces.append({"stage": stage, "tool": name, "args": parsed.model_dump(), "ok": True,
                   "error_type": "", "duration_ms": elapsed,
                   "result_summary": str(result)[:200]})
    save_tool_trace(conn, ctx.get("research_id") or "", stage, name, parsed.model_dump(),
                    True, "", elapsed, str(result)[:200])
    return result
