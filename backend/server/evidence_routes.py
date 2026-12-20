"""Shared evidence endpoints for the research server and the isolated offline demo."""
import logging
import sqlite3

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from .evidence_page import render_evidence_page
from .evidence_service import evidence_for_report
from .research_evidence import annotate_claim, stored_research_evidence

logger = logging.getLogger(__name__)


def evidence_router(store, owner_for, *, db_path=None, demo=False):
    router = APIRouter()

    async def visible(request, rid):
        report = await store.get_report(rid, owner=owner_for(request))
        if report is None:
            raise HTTPException(404, "报告不存在或无权查看")
        return report

    def snapshot(report, rid):
        try:
            saved = stored_research_evidence(rid, db_path=db_path)
        except (sqlite3.Error, OSError):
            logger.exception("读取证据库失败")
            return None
        if not saved:
            return None
        if saved["owner"] != report.get("_owner"):
            raise HTTPException(404, "报告与证据归属不一致")
        if saved["report"] != report.get("answer") or saved["question"] != report.get("question"):
            return None
        return saved

    @router.get("/evidence/{research_id}", response_class=HTMLResponse)
    async def page(request: Request, research_id: str):
        if research_id == "demo_evidence" and not demo:
            return HTMLResponse("<meta charset=utf-8><h2>旧版示例入口</h2>"
                                "<p>请从研究报告打开完整证据。离线练习请单独运行 demo_evidence.py。</p>"
                                "<a href='/'>返回研究首页</a>")
        await visible(request, research_id)
        return HTMLResponse(render_evidence_page(research_id))

    @router.get("/api/reports/{research_id}/evidence")
    async def evidence(request: Request, research_id: str):
        report = await visible(request, research_id)
        saved = snapshot(report, research_id)
        base = {"research_id": research_id, "question": report.get("question"), "demo": demo}
        if saved is not None:
            return {**base, "can_annotate": True, **{key: saved[key] for key in
                    ("claim_count", "source_count", "sources", "claims", "annotations", "verification")}}
        return {**base, **evidence_for_report(report), "annotations": [], "can_annotate": False,
                "notice": "仅可预览。当前报告没有对应的已保存证据，以下内容由报告摘录临时匹配。"}

    @router.post("/api/research/{research_id}/claims/{claim_id}/label")
    async def label(request: Request, research_id: str, claim_id: str, body: dict):
        report = await visible(request, research_id)
        saved = snapshot(report, research_id)
        if not saved:
            raise HTTPException(409, "此报告没有可标注的证据，请刷新页面")
        if not any(row["claim_id"] == claim_id for row in saved["claims"]):
            raise HTTPException(404, "此报告中没有该论断")
        value = str(body.get("label", "")).strip()
        value = {"支持": "support", "矛盾": "contradict", "无关": "irrelevant"}.get(value, value)
        try:
            row = annotate_claim(research_id, claim_id, value, str(body.get("note") or "")[:500],
                                 owner_for(request), db_path=db_path)
        except ValueError as exc:
            raise HTTPException(400, "请选择支持、矛盾或无关") from exc
        return {"ok": True, "annotation": row}

    @router.get("/api/research/{research_id}/annotations")
    async def annotations(request: Request, research_id: str):
        saved = snapshot(await visible(request, research_id), research_id)
        return {"research_id": research_id, "annotations": saved["annotations"] if saved else []}

    return router
