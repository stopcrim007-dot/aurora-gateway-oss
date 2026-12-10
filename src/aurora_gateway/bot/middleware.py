"""Telegram middlewares: rate limiting, one-time captcha gate, file guard."""
from __future__ import annotations

import time
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable
from typing import Any

import aiosqlite
import structlog
from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from ..config import Settings
from ..db import Database
from ..incoming_files import check_incoming_file
from ..locales import detect_lang, t

log = structlog.get_logger()


def _chat_id_of(event: TelegramObject) -> int | None:
    if isinstance(event, Message) and event.chat is not None:
        return event.chat.id
    if isinstance(event, CallbackQuery) and event.from_user is not None:
        return event.from_user.id
    return None


def _lang_of(event: TelegramObject) -> str:
    user = event.from_user if isinstance(event, (Message, CallbackQuery)) else None
    return detect_lang(user.language_code if user else None)


async def _notify(event: TelegramObject, text: str) -> None:
    if isinstance(event, Message):
        await event.answer(text)
    elif isinstance(event, CallbackQuery):
        await event.answer(text, show_alert=True)


class RateLimitMiddleware(BaseMiddleware):
    """Sliding-window limit: no more than N messages per minute per chat."""

    def __init__(self, settings: Settings) -> None:
        self._limit = settings.rate_limit_per_min
        self._hits: dict[int, deque[float]] = defaultdict(deque)

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        chat_id = _chat_id_of(event)
        if chat_id is not None:
            now = time.monotonic()
            dq = self._hits[chat_id]
            while dq and now - dq[0] > 60.0:
                dq.popleft()
            if len(dq) >= self._limit:
                await _notify(event, t(_lang_of(event), "rate_limited"))
                return None  # swallow
            dq.append(now)
        return await handler(event, data)


class CaptchaMiddleware(BaseMiddleware):
    """Block plain text until the user passed the one-time captcha.

    Commands, callbacks (the captcha button itself) and the admin chat pass
    through untouched.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if isinstance(event, Message):
            text = event.text or ""
            is_command = text.startswith("/")
            is_admin = event.chat.id == self._settings.admin_chat_id
            if not is_command and not is_admin:
                db: Database = data["db"]
                conn: aiosqlite.Connection = data["conn"]
                if event.from_user is not None and not await db.is_verified(
                    conn, event.from_user.id
                ):
                    await event.answer(t(_lang_of(event), "need_captcha"))
                    return None  # swallow
        return await handler(event, data)


class DialogRelayMiddleware(BaseMiddleware):
    """Relay the live-dialog partner's text messages to the admin chat.

    Registered after CaptchaMiddleware. Only text messages from the single
    active dialog partner (opened via the ticket card's Dialog button) are
    forwarded. The admin's own chat messages are skipped here — the admin ->
    user direction is handled by admin_reply_router — so there is no echo
    loop when the owner tests a dialog with themselves.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        s = self._settings
        if (
            isinstance(event, Message)
            and event.text
            and event.from_user is not None
            and event.chat.id != s.admin_chat_id
        ):
            db: Database = data["db"]
            conn: aiosqlite.Connection = data["conn"]
            if await db.dialog_partner_for(conn, event.from_user.id):
                bot = event.bot
                if bot is not None:
                    try:
                        await bot.send_message(
                            s.admin_chat_id,
                            t(
                                "ru",
                                "dialog_user_msg",
                                user_id=event.from_user.id,
                                text=event.text,
                            ),
                        )
                    except Exception:
                        log.warning(
                            "dialog_relay_failed",
                            user_id=event.from_user.id,
                            exc_info=True,
                        )
        return await handler(event, data)


class IncomingFileGuardMiddleware(BaseMiddleware):
    """Reject incoming files before download: type whitelist, size cap, daily quota.

    Registered after CaptchaMiddleware so only verified users reach this gate.
    Rejections are answered with a localized HTML message and the update is
    swallowed (the file handler never runs).
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if isinstance(event, Message):
            has_file = any(
                getattr(event, attr, None) is not None
                for attr in (
                    "document", "photo", "video", "video_note", "voice", "audio",
                    "animation",
                )
            )
            if has_file:
                conn: aiosqlite.Connection = data["conn"]
                result = await check_incoming_file(event, conn)
                if not result.allowed and result.reason:
                    s = self._settings
                    log.warning(
                        "incoming_file_rejected",
                        user_id=getattr(event.from_user, "id", None),
                        chat_id=getattr(event.chat, "id", None),
                        reason=result.reason,
                        file_size=result.file_size,
                        content_type=result.content_type,
                    )
                    await event.answer(
                        t(
                            _lang_of(event),
                            result.reason,
                            max_mb=s.max_incoming_bytes // (1024 * 1024),
                            quota_mb=s.incoming_quota_per_day // (1024 * 1024),
                            support_email=s.support_email,
                        )
                    )
                    return None  # swallow
        return await handler(event, data)