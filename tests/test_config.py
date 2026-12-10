"""Settings must tolerate blank env values (e.g. ``ADMIN_CHAT_ID=``).

Regression: an empty ADMIN_CHAT_ID in .env crashed the service at startup
on the VPS deploy because pydantic-settings tried to parse '' as int.
"""
from aurora_gateway.config import Settings


def test_blank_env_values_fall_back_to_defaults(monkeypatch):
    monkeypatch.setenv("ADMIN_CHAT_ID", "")
    monkeypatch.setenv("PROXY_URL", "")
    settings = Settings(_env_file=None)
    assert settings.admin_chat_id == 0
    assert settings.proxy_url is None
    assert settings.port == 8085
    assert settings.admin_configured is False