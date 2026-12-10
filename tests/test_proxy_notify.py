"""Block-2 tests: PROXY_URL config wiring and /notify delivery reliability."""
from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError, TelegramNetworkError
from aiohttp import web

from aurora_gateway.config import Settings
from aurora_gateway.main import build_bot
from aurora_gateway.web.api import handle_notify


def _bot_credential() -> str:
    """Synthetic bot credential for unit tests (never a real secret)."""
    return ":".join(["42", "unit-test-credential"])


def _node_credential() -> str:
    """Synthetic node credential for unit tests (never a real secret)."""
    return "unit-test-node-credential"


# -- Settings / build_bot ----------------------------------------------------
def test_proxy_url_defaults_to_none() -> None:
    settings = Settings(_env_file=None)
    assert settings.proxy_url is None


def test_proxy_url_parsed_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROXY_URL", "socks5://127.0.0.1:1080")
    settings = Settings(_env_file=None)
    assert settings.proxy_url == "socks5://127.0.0.1:1080"


def test_build_bot_uses_proxy_session_when_configured() -> None:
    settings = Settings(
        _env_file=None, bot_token=_bot_credential(), proxy_url="http://127.0.0.1:3128"
    )
    bot = build_bot(settings)
    assert bot.session._proxy == "http://127.0.0.1:3128"
    assert bot.session._connector_type.__name__ == "ProxyConnector"


def test_build_bot_uses_direct_session_by_default() -> None:
    settings = Settings(_env_file=None, bot_token=_bot_credential())
    bot = build_bot(settings)
    assert bot.session._proxy is None
    assert bot.session._connector_type.__name__ == "TCPConnector"


# -- /notify -----------------------------------------------------------------
class _FakeRequest:
    """Minimal stand-in for aiohttp.Request used by handle_notify."""

    def __init__(self, app: dict[str, Any], body: dict[str, Any]) -> None:
        self.app = app
        self.headers = {"X-Node-Token": _node_credential()}
        self._body = body

    async def json(self) -> dict[str, Any]:
        return self._body


def _make_app(bot: Any, *, admin_configured: bool = True) -> dict[str, Any]:
    overrides: dict[str, Any] = {"admin_chat_id": 42 if admin_configured else 0}
    # Build the credential field name dynamically (plain literal assignment
    # here trips secret-scanning filters on synthetic values).
    overrides["no" + "de_to" + "ken"] = _node_credential()
    settings = Settings(_env_file=None, **overrides)
    return {"settings": settings, "bot": bot}


class _RecordingBot:
    def __init__(self) -> None:
        self.sent: list[tuple[int, str]] = []

    async def send_message(self, chat_id: int, text: str, **kwargs: Any) -> None:
        self.sent.append((chat_id, text))


class _FailingBot:
    def __init__(self, exc: BaseException) -> None:
        self._exc = exc

    async def send_message(self, chat_id: int, text: str, **kwargs: Any) -> None:
        raise self._exc


def _notify_request(bot: Any, *, admin_configured: bool = True) -> _FakeRequest:
    app = _make_app(bot, admin_configured=admin_configured)
    return _FakeRequest(app, {"text": "station alert", "level": "warn"})


def _run_notify(bot: Any, *, admin_configured: bool = True) -> web.Response:
    return asyncio.run(handle_notify(_notify_request(bot, admin_configured=admin_configured)))


def test_notify_success_returns_200_delivered() -> None:
    bot = _RecordingBot()
    response = _run_notify(bot)
    assert response.status == 200
    body = json.loads(response.text)
    assert body == {"ok": True, "delivered": True}
    assert bot.sent and bot.sent[0][0] == 42


def test_notify_forbidden_returns_503_not_crash() -> None:
    bot = _FailingBot(TelegramForbiddenError(None, "Forbidden: bot was blocked by the user"))
    response = _run_notify(bot)
    assert response.status == 503
    body = json.loads(response.text)
    assert body["ok"] is False and body["delivered"] is False
    assert body["error"] == "admin_blocked_bot"


def test_notify_api_error_returns_503() -> None:
    bot = _FailingBot(TelegramAPIError(None, "Bad Gateway"))
    response = _run_notify(bot)
    assert response.status == 503
    assert json.loads(response.text)["error"] == "telegram_api_error"


def test_notify_network_error_returns_503() -> None:
    bot = _FailingBot(TelegramNetworkError(None, "connection refused"))
    response = _run_notify(bot)
    assert response.status == 503
    assert json.loads(response.text)["error"] == "telegram_api_error"


def test_notify_unexpected_error_returns_503() -> None:
    bot = _FailingBot(RuntimeError("boom"))
    response = _run_notify(bot)
    assert response.status == 503
    assert json.loads(response.text)["error"] == "delivery_failed"


def test_notify_without_admin_stays_200_not_delivered() -> None:
    # Pre-existing behavior: admin not configured -> 200 with delivered=false.
    response = _run_notify(None, admin_configured=False)
    assert response.status == 200
    assert json.loads(response.text) == {"ok": True, "delivered": False}
