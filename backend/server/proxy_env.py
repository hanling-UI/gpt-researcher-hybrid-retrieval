"""检测会弄崩 httpx 的异常代理环境变量（例如 NO_PROXY 含 "[::1]" 时 httpx 报
InvalidURL: Invalid port ':1]'），必要时忽略代理，让研究/聊天请求不至于一启动就失败。

只在本进程内生效；如果检测正常则什么都不做（保留用户原有的代理设置）。
"""
from __future__ import annotations

import os

_PROXY_KEYS = ("http_proxy", "https_proxy", "all_proxy", "no_proxy")


def sanitize_invalid_proxy_env(logger=None) -> bool:
    """httpx 无法读取当前代理变量时，移除它们并返回 True；否则返回 False。"""
    try:
        import httpx

        httpx.Client(trust_env=True, timeout=0.1)
        return False
    except Exception as exc:  # noqa: BLE001
        removed = []
        for key in list(os.environ):
            if key.lower() in _PROXY_KEYS:
                removed.append(key)
                os.environ.pop(key, None)
        message = (
            "检测到异常代理环境变量（%s: %s），已忽略代理直接连接（仅本进程）；"
            "如必须走代理，请把 NO_PROXY 里形如 [::1] 的值改成 ::1 或删掉后重启"
            % (type(exc).__name__, exc)
        )
        if logger is not None:
            logger.warning(message)
        else:
            print("[warn] " + message)
        return bool(removed) or True
