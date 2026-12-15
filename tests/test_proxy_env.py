"""异常代理环境变量处理测试（只修 NO_PROXY，尽量保留 HTTP(S)_PROXY）。"""
import os

import httpx

from backend.server.proxy_env import sanitize_invalid_proxy_env


def test_fix_no_proxy_and_keep_https_proxy(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1,[::1]")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy:7890")

    class FakeClient:
        def __init__(self, *args, **kwargs):
            value = os.environ.get("NO_PROXY", "")
            if "[" in value:
                raise ValueError("Invalid port ':1]'")

    monkeypatch.setattr(httpx, "Client", FakeClient)
    changed = sanitize_invalid_proxy_env()
    assert changed is True
    assert os.environ["NO_PROXY"] == "localhost,127.0.0.1,::1"
    assert os.environ["HTTPS_PROXY"] == "http://proxy:7890"


def test_fallback_removes_all_proxies(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy:7890")

    def boom(*args, **kwargs):
        raise ValueError("Invalid port ':1]'")

    monkeypatch.setattr(httpx, "Client", boom)
    assert sanitize_invalid_proxy_env() is True
    assert os.environ.get("HTTPS_PROXY") is None


def test_noop_when_client_ok(monkeypatch):
    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

    monkeypatch.setattr(httpx, "Client", FakeClient)
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy:7890")
    assert sanitize_invalid_proxy_env() is False
    assert os.environ["HTTPS_PROXY"] == "http://proxy:7890"
