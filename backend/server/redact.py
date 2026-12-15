"""日志/错误消息脱敏：不把 API key、口令、cookie 打进日志或接口错误。"""
from __future__ import annotations

import logging
import os
import re

_SENSITIVE_NAME = re.compile(r"(key|token|secret|password|passwd|authorization|cookie)", re.I)
_KV = re.compile(
    r"(?i)\b(api[_-]?key|access[_-]?token|auth[_-]?token|token|secret|password|passwd|authorization|cookie)"
    r"(\s*[\"']?\s*[:=]\s*[\"']?)([^\s\"',;}]+)"
)
_BEARER = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]+")


def redact_secrets(text: str) -> str:
    text = str(text or "")
    # 先处理 Bearer：否则 KV 规则会先把 "Authorization: Bearer" 的 Bearer 吃掉，留下后面的 token
    text = _BEARER.sub(lambda m: m.group(1) + "***", text)
    text = _KV.sub(lambda m: m.group(1) + m.group(2) + "***", text)
    return text


def is_secret_name(name: str) -> bool:
    return bool(_SENSITIVE_NAME.search(name or ""))


def redact_env(env: dict | None = None) -> dict:
    """返回一份可安全打印的环境变量副本（敏感键的值替换为 ***）。"""
    env = os.environ if env is None else env
    return {k: ("***" if is_secret_name(k) else v) for k, v in env.items()}


class RedactFilter(logging.Filter):
    """给日志记录脱敏（msg 与 args 中的字符串）。"""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            if isinstance(record.msg, str):
                record.msg = redact_secrets(record.msg)
            if record.args:
                if isinstance(record.args, dict):
                    record.args = {k: redact_secrets(v) if isinstance(v, str) else v
                                   for k, v in record.args.items()}
                elif isinstance(record.args, tuple):
                    record.args = tuple(redact_secrets(a) if isinstance(a, str) else a
                                        for a in record.args)
        except Exception:  # noqa: BLE001  脱敏失败不能影响日志本身
            pass
        return True
