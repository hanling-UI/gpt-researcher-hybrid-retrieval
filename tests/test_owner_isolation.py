"""项目一阶段 F 测试：报告/会话归属隔离（带 owner 的互相隔离，历史/演示数据共享可见）。"""
import shutil
import uuid
from pathlib import Path

import pytest

from backend.server.report_store import ReportStore
from backend.server.app import _session_visible
from backend.server import access


@pytest.fixture()
def workdir():
    d = Path(__file__).parent / "_tmp" / uuid.uuid4().hex
    d.mkdir(parents=True, exist_ok=True)
    try:
        yield d
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _store(workdir):
    return ReportStore(workdir / "reports.json")


def test_report_owner_isolation(workdir):
    import asyncio

    async def scenario():
        store = _store(workdir)
        await store.upsert_report("rA", {"id": "rA", "answer": "a"}, owner="ownerA")
        await store.upsert_report("rB", {"id": "rB", "answer": "b"}, owner="ownerB")
        assert [r["id"] for r in await store.list_reports(owner="ownerA")] == ["rA"]
        assert await store.get_report("rB", owner="ownerA") is None
        assert await store.get_report("rB", owner="ownerB") is not None
        assert await store.delete_report("rB", owner="ownerA") is False
        assert await store.delete_report("rB", owner="ownerB") is True
        return True

    assert asyncio.run(scenario())


def test_legacy_unowned_report_is_visible_to_logged_in_sessions(workdir):
    import asyncio

    async def scenario():
        store = _store(workdir)
        await store.upsert_report("legacy", {"id": "legacy"})  # 无 owner（历史/演示数据）
        assert await store.get_report("legacy", owner="local") is not None
        assert await store.get_report("legacy", owner="someone") is not None
        return True

    assert asyncio.run(scenario())


def test_session_visibility_and_cookie_name():
    assert access.OWNER_COOKIE == "gptr_owner"
    assert _session_visible({"id": "s1", "_owner": "A"}, "A") is True
    assert _session_visible({"id": "s1", "_owner": "A"}, "B") is False
    # 历史无 _owner 的会话对所有已登录会话可见（历史上是共享的）
    assert _session_visible({"id": "s0"}, "local") is True
    assert _session_visible({"id": "s0"}, "B") is True
