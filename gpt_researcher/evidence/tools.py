"""受控工具层：入参校验、调用预算与 trace。

模型（或上层编排）只能通过这些函数读取证据；每次调用都被记录：
  name / args / ok / error_type / duration_ms / result_summary
预算：最多 N 次调用、最长 M 秒；超限直接拒绝。
"""
from __future__ import annotations

import time
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from ..context.tokenize import tokenize
from .claims import verify_claim
from .store import map_chunks


class ToolError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class ToolBudget:
    def __init__(self, max_calls: int = 20, max_seconds: float = 30.0):
        self.max_calls = int(max_calls)
        self.max_seconds = float(max_seconds)
        self.calls = 0
        self.started = time.perf_counter()

    def check(self) -> None:
        if self.calls >= self.max_calls:
            raise ToolError("budget_exceeded", f"工具调用次数超过预算（{self.max_calls}）")
        if time.perf_counter() - self.started > self.max_seconds:
            raise ToolError("budget_exceeded", f"工具调用耗时超过预算（{self.max_seconds}s）")


class SearchIn(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    k: int = Field(default=5, ge=1, le=20)


class ReadIn(BaseModel):
    chunk_id: str = Field(min_length=1, max_length=120)


class VerifyIn(BaseModel):
    claim: str = Field(min_length=1, max_length=1000)


def _tokens(text: str) -> set[str]:
    return {t for t in tokenize(text or "") if len(t) >= 2}


def _search(conn, query: str, k: int = 5) -> dict:
    q = _tokens(query)
    scored = []
    for row in map_chunks(conn):
        t = _tokens(row["text"])
        overlap = len(q & t)
        if overlap:
            scored.append((overlap, row))
    scored.sort(key=lambda x: (-x[0], x[1]["chunk_id"]))
    top = [{
        "chunk_id": r["chunk_id"], "source_id": r["source_id"], "seq": r["seq"],
        "url": r["url"], "title": r["title"], "score": s, "text": r["text"][:300],
    } for s, r in scored[:k]]
    return {"query": query, "results": top, "total_matches": len(scored)}


def _read(conn, chunk_id: str) -> dict:
    row = conn.execute(
        "SELECT c.chunk_id, c.source_id, c.seq, c.text, s.url, s.title "
        "FROM chunks c JOIN sources s ON s.source_id=c.source_id WHERE c.chunk_id=?",
        (chunk_id,),
    ).fetchone()
    if row is None:
        raise ToolError("not_found", f"chunk {chunk_id} 不存在")
    return dict(row)


def _verify(conn, claim: str) -> dict:
    evidence = [{"chunk_id": r["chunk_id"], "text": r["text"]} for r in map_chunks(conn)]
    result = verify_claim(claim, evidence)
    ids = result["evidence_ids"][:5]
    meta = {}
    for cid in ids:
        try:
            row = _read(conn, cid)
            meta[cid] = {"url": row["url"], "title": row["title"]}
        except ToolError:
            meta[cid] = {}
    return {"claim": claim, "status": result["status"],
            "review_reason": result["review_reason"], "best_overlap": result["best_overlap"], "evidence": meta}


_TOOLS: dict[str, tuple[type[BaseModel], Any]] = {
    "search_evidence": (SearchIn, _search),
    "read_chunk": (ReadIn, _read),
    "verify_claim": (VerifyIn, _verify),
}


def openai_schemas(names: list[str] | None = None) -> list[dict]:
    out = []
    for name, (model, fn) in _TOOLS.items():
        if names is not None and name not in names:
            continue
        schema = model.model_json_schema()
        out.append({"type": "function", "function": {
            "name": name, "description": (fn.__doc__ or name).strip().split("\n")[0],
            "parameters": {k: schema[k] for k in ("type", "properties", "required") if k in schema},
        }})
    return out


def execute_tool(conn, name: str, args: dict, budget: ToolBudget | None = None,
                 trace: list | None = None) -> dict:
    if name not in _TOOLS:
        raise ToolError("unknown_tool", f"未知工具：{name}")
    model, fn = _TOOLS[name]
    budget = budget or ToolBudget()
    trace = trace if trace is not None else []
    budget.check()
    started = time.perf_counter()
    try:
        parsed = model.model_validate(args or {})
    except ValidationError as exc:
        trace.append({"tool": name, "args": args, "ok": False, "error_type": "invalid_args",
                      "duration_ms": 0, "result_summary": str(exc)[:200]})
        raise ToolError("invalid_args", f"{name} 参数不合法：{exc.errors()[:2]}") from exc
    try:
        result = fn(conn, **parsed.model_dump())
    except ToolError as exc:
        budget.calls += 1
        trace.append({"tool": name, "args": parsed.model_dump(), "ok": False,
                      "error_type": exc.code, "duration_ms": int((time.perf_counter() - started) * 1000),
                      "result_summary": exc.message[:200]})
        raise
    except Exception as exc:  # noqa: BLE001
        budget.calls += 1
        trace.append({"tool": name, "args": parsed.model_dump(), "ok": False,
                      "error_type": type(exc).__name__,
                      "duration_ms": int((time.perf_counter() - started) * 1000),
                      "result_summary": str(exc)[:200]})
        raise ToolError("tool_failed", f"{name} 执行失败：{exc}") from exc
    budget.calls += 1
    trace.append({"tool": name, "args": parsed.model_dump(), "ok": True, "error_type": "",
                  "duration_ms": int((time.perf_counter() - started) * 1000),
                  "result_summary": str(result)[:200]})
    return result
