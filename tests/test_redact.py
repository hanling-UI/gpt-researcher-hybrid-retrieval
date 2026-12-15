"""阶段 F 测试：日志/错误消息脱敏。"""
from backend.server.redact import redact_env, redact_secrets


def test_redact_key_value_pairs():
    text = 'Authorization: Bearer abc.def-123 api_key=sk-xyz password="p@ssw0rd" token: t0k3n'
    out = redact_secrets(text)
    assert "abc.def-123" not in out
    assert "sk-xyz" not in out
    assert "p@ssw0rd" not in out
    assert "t0k3n" not in out
    assert "***" in out


def test_redact_env_hides_secret_values():
    env = {"PATH": "/usr/bin", "OPENAI_API_KEY": "sk-secret", "ACCESS_PASSWORD": "pw", "TAVILY_API_KEY": "tv"}
    safe = redact_env(env)
    assert safe["PATH"] == "/usr/bin"
    assert safe["OPENAI_API_KEY"] == "***"
    assert safe["ACCESS_PASSWORD"] == "***"
    assert safe["TAVILY_API_KEY"] == "***"
