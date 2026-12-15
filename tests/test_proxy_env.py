"""异常代理环境变量处理测试。"""
import os

import httpx

from backend.server.proxy_env import sanitize_invalid_proxy_env


def test_sanitize_removes_bad_proxy_env(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "[::1],localhost")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy:7890")

    def boom(*args, **kwargs):
        raise ValueError("Invalid port ':1]'")

    monkeypatch.setattr(httpx, "Client", boom)
    changed = sanitize_invalid_proxy_env()
    assert changed is True
    assert os.environ.get("NO_PROXY") is None
    assert os.environ.get("HTTPS_PROXY") is None


def test_sanitize_noop_when_ok(monkeypatch):
    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

    monkeypatch.setattr(httpx, "Client", FakeClient)
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy:7890")
    assert sanitize_invalid_proxy_env() is False
    assert os.environ.get("HTTPS_PROXY") == "http://proxy:7890"
