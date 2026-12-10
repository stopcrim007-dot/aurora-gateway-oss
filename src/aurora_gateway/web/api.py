"""Loopback-only HTTP API: POST /heartbeat, POST /notify, GET /health.

Bound strictly to 127.0.0.1 — the port is never exposed. Station access goes
through an SSH local-forward tunnel (see README / final spec).
"""
from __future__ import annotations

import hmac
import time
from datetime import UTC, datetime
from typing import Any

import aiosqlite
import structlog
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError
from aiohttp import web

from ..config import Settings
from ..db import Database, heartbeat_age_s
from ..models import HealthResponse, HeartbeatPayload, NotifyPayload

log = structlog.get_logger()


def _check_node_token(settings: Settings, request: web.Request) -> bool:
    """Constant-time comparison of the X-Node-Token header."""
    if not settings.node_token_configured:
        return False
    provided = request.headers.get("X-Node-Token", "")
    return hmac.compare_digest(provided, settings.node_token)


def create_app(
    settings: Settings, db: Database, conn: aiosqlite.Connection, bot: Any
) -> web.Application:
    """Build the aiohttp application. ``bot`` may be None in tests."""
    app = web.Application()
    app["settings"] = settings
    app["db"] = db
    app["conn"] = conn
    app["bot"] = bot
    app["started_at"] = time.monotonic()
    app.router.add_post("/heartbeat", handle_heartbeat)
    app.router.add_post("/notify", handle_notify)
    app.router.add_get("/health", handle_health)
    return app


async def handle_heartbeat(request: web.Request) -> web.Response:
    settings: Settings = request.app["settings"]
    if not settings.node_token_configured:
        return web.json_response({"ok": False, "error": "node_token_not_configured"}, status=503)
    if not _check_node_token(settings, request):
        return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
    try:
        payload = HeartbeatPayload.model_validate(await request.json())
    except Exception:  # noqa: BLE001 — validate-and-report, never crash the API
        return web.json_response({"ok": False, "error": "bad_payload"}, status=422)
    conn: aiosqlite.Connection = request.app["conn"]
    await request.app["db"].save_heartbeat(conn, payload)
    log.info("heartbeat", node=payload.node_id, gpu=len(payload.gpu))
    return web.json_response({"ok": True})


async def handle_notify(request: web.Request) -> web.Response:
    settings: Settings = request.app["settings"]
    if not settings.node_token_configured:
        return web.json_response({"ok": False, "error": "node_token_not_configured"}, status=503)
    if not _check_node_token(settings, request):
        return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
    try:
        payload = NotifyPayload.model_validate(await request.json())
    except Exception:  # noqa: BLE001
        return web.json_response({"ok": False, "error": "bad_payload"}, status=422)

    delivered = False
    bot = request.app["bot"]
    if bot is not None and settings.admin_configured:
        level_tag = {"info": "ℹ️", "warn": "⚠️", "critical": "🚨"}.get(payload.level, "ℹ️")
        try:
            await bot.send_message(settings.admin_chat_id, f"{level_tag} [station] {payload.text}")
        except TelegramForbiddenError as exc:
            # Admin blocked the bot: the alert cannot be delivered until they unblock.
            log.error(
                "notify_not_delivered",
                reason="bot_blocked_by_admin",
                error_type=type(exc).__name__,
                exc_info=exc,
            )
            return web.json_response(
                {"ok": False, "delivered": False, "error": "admin_blocked_bot"}, status=503
            )
        except TelegramAPIError as exc:
            # Telegram API / network failure: tell the failover monitor so it can retry.
            log.error(
                "notify_not_delivered",
                reason="telegram_api_error",
                error_type=type(exc).__name__,
                exc_info=exc,
            )
            return web.json_response(
                {"ok": False, "delivered": False, "error": "telegram_api_error"}, status=503
            )
        except Exception as exc:  # noqa: BLE001 — never crash the endpoint on delivery failure
            log.error(
                "notify_not_delivered",
                reason="unexpected_delivery_error",
                error_type=type(exc).__name__,
                exc_info=exc,
            )
            return web.json_response(
                {"ok": False, "delivered": False, "error": "delivery_failed"}, status=503
            )
        delivered = True
    else:
        log.warning("notify_not_delivered", reason="admin_or_bot_unavailable")
    return web.json_response({"ok": True, "delivered": delivered})


async def handle_health(request: web.Request) -> web.Response:
    conn: aiosqlite.Connection = request.app["conn"]
    started_at: float = request.app["started_at"]
    hb = await request.app["db"].latest_heartbeat(conn)
    age: float | None = None
    if hb is not None:
        try:
            age = heartbeat_age_s(hb, datetime.now(UTC))
        except ValueError:
            age = None
    body = HealthResponse(
        ok=True,
        uptime_s=round(time.monotonic() - started_at, 1),
        last_heartbeat_age_s=round(age, 1) if age is not None else None,
    )
    return web.json_response(body.model_dump())