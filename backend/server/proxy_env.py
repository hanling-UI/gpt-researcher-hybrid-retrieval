"""修复会让旧版 httpx 启动即报错的代理环境变量。

典型情况：Windows 代理工具把 NO_PROXY 写成 `localhost,127.0.0.1,::1,[::1]`，
旧版 httpx 解析 `[::1]` 时报 `InvalidURL: Invalid port ':1]'`。这本进程内只修
NO_PROXY（去掉方括号 IPv6 条目），保留 HTTP_PROXY/HTTPS_PROXY（可能还需要它访问外网）。
"""
from __future__ import annotations

import os

_PROXY_KEYS = ("http_proxy", "https_proxy", "all_proxy", "no_proxy")


def _client_ok() -> bool:
    try:
        import httpx

        httpx.Client(trust_env=True, timeout=0.1)
        return True
    except Exception:  # noqa: BLE001
        return False


def _fix_no_proxy(logger=None) -> bool:
    changed = False
    for key in list(os.environ):
        if key.lower() != "no_proxy":
            continue
        raw = os.environ.get(key) or ""
        items = []
        seen = set()
        for item in raw.split(","):
            item = item.strip()
            if not item:
                continue
            # 去掉 [::1] 这种方括号写法（保留 ::1），旧版 httpx 会因此解析失败
            if item.startswith("[") and item.endswith("]"):
                item = item[1:-1]
                changed = True
            if item in seen:
                continue
            seen.add(item)
            items.append(item)
        if changed:
            os.environ[key] = ",".join(items)
    if changed and logger is not None:
        logger.warning("已修正 NO_PROXY 中的方括号 IPv6 条目（仅本进程）。")
    return changed


def sanitize_invalid_proxy_env(logger=None) -> bool:
    """httpx 无法读取当前代理变量时，尽量只修 NO_PROXY；不行再移除全部代理变量。"""
    if _client_ok():
        return False

    if _fix_no_proxy(logger) and _client_ok():
        return True

    # 兜底：仍然不行则移除全部代理变量（仅本进程）
    removed = []
    for key in list(os.environ):
        if key.lower() in _PROXY_KEYS:
            removed.append(key)
            os.environ.pop(key, None)
    message = "已忽略异常的代理环境变量（仅本进程），改用直连"
    if logger is not None:
        logger.warning(message)
    else:
        print("[warn] " + message)
    return bool(removed) or True
