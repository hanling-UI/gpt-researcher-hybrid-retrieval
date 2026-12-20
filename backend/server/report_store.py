import asyncio
import json
from pathlib import Path
from typing import Any, Dict, List


class ReportStore:
    """JSON 文件报告存储。

    归属隔离：每条报告写入 `_owner`（浏览器会话 ID；未启用口令时为 "local"）。
    - 传入 owner 时，list/get/delete 只对同一 owner 可见；
    - 没有 `_owner` 的历史/演示数据视为兼容的公开数据：任何已登录会话都能读（历史行为是所有会话共享）；
    - owner=None 表示内部调用不做过滤（保留旧调用方式，仅限服务端内部使用）。
    """

    def __init__(self, path: Path):
        self._path = path
        self._lock = asyncio.Lock()

    async def _ensure_parent_dir(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)

    async def _read_all_unlocked(self) -> Dict[str, Dict[str, Any]]:
        if not self._path.exists():
            return {}
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data  # type: ignore[return-value]
        except Exception:
            return {}
        return {}

    async def _write_all_unlocked(self, data: Dict[str, Dict[str, Any]]) -> None:
        await self._ensure_parent_dir()
        tmp_path = self._path.with_suffix(self._path.suffix + ".tmp")
        tmp_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp_path.replace(self._path)

    @staticmethod
    def _visible(report: Dict[str, Any], owner: str | None) -> bool:
        if owner is None:
            return True
        stored = report.get("_owner")
        # 历史/演示数据没有 owner：保持历史数据的共享可见行为；带 owner 的会话数据互相隔离
        return (not stored) or stored == owner

    async def list_reports(self, report_ids: List[str] | None = None,
                           owner: str | None = None) -> List[Dict[str, Any]]:
        async with self._lock:
            data = await self._read_all_unlocked()
            items = list(data.values())
            if report_ids is not None:
                items = [data[rid] for rid in report_ids if rid in data]
            return [r for r in items if self._visible(r, owner)]

    async def get_report(self, report_id: str, owner: str | None = None) -> Dict[str, Any] | None:
        async with self._lock:
            data = await self._read_all_unlocked()
            report = data.get(report_id)
            if report is None or not self._visible(report, owner):
                return None
            return report

    async def upsert_report(self, report_id: str, report: Dict[str, Any],
                            owner: str | None = None) -> None:
        async with self._lock:
            data = await self._read_all_unlocked()
            old = data.get(report_id)
            if owner is not None and old is not None and old.get("_owner") != owner:
                raise PermissionError("Report belongs to another owner or is read-only")
            if owner is not None:
                report = {**report, "_owner": owner}
            elif old is not None and "_owner" in old:
                report = {**report, "_owner": old["_owner"]}
            data[report_id] = report
            await self._write_all_unlocked(data)

    async def delete_report(self, report_id: str, owner: str | None = None) -> bool:
        async with self._lock:
            data = await self._read_all_unlocked()
            report = data.get(report_id)
            if report is None or (owner is not None and report.get('_owner') != owner):
                return False
            del data[report_id]
            await self._write_all_unlocked(data)
            return True
