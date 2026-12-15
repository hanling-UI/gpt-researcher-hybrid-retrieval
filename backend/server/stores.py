"""共享的存储实例：让 HTTP 路由与 WebSocket 研究流程使用同一个 ReportStore。"""
from __future__ import annotations

import os
from pathlib import Path

try:  # 兼容 backend.server.* 与 server.* 两种导入路径
    from .report_store import ReportStore
except ImportError:  # pragma: no cover
    from server.report_store import ReportStore

report_store = ReportStore(
    Path(os.getenv("REPORT_STORE_PATH", os.path.join("data", "reports.json")))
)
