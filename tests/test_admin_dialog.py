"""Admin<->user live dialog: DB lifecycle, relay middleware, admin routing.

Covers the dialog feature: tapping "Dialog" on a ticket card opens a
single live dialog; the admin's plain text goes to the author and the
author's text is relayed back to the admin chat.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from aiogram.types import Chat, Message, User

from aurora_gateway.bot import admin as admin_mod
from aurora_gateway.bot.middleware import DialogRelayMiddleware
from aurora_gateway.db import Database

ADMIN_CHAT = 999
USER_CHAT = 42


def _fake_message(chat_id: int, text: str, user_id: int) -> MagicMock:
    """A Message-shaped mock: passes isinstance checks, records sends.

    Spec must come from an INSTANCE — ``spec=Message`` (the class) only
    exposes class-level attributes, and pydantic fields like ``chat`` are
    instance-level.
    """
    template = Message(
        message_id=1,
        date=datetime.now(UTC),
        chat=Chat(id=chat_id, type="private"),
        from_user=User(id=user_id, is_bot=False, first_name="u"),
        text=text,
    )
    m = MagicMock(spec=template)
    m.chat.id = chat_id
    m.text = text
    m.from_user.id = user_id
    m.message_id = 7
    m.reply_to_message = None
    m.bot = AsyncMock()
    return m


def _settings() -> SimpleNamespace:
    return SimpleNamespace(admin_chat_id=ADMIN_CHAT)


# -- database lifecycle -------------------------------------------------------


def test_dialog_db_lifecycle(tmp_path: Path) -> None:
    async def scenario() -> None:
        db = Database(tmp_path / "dialog.db")
        conn = await db.open()
        try:
            ticket_id = await db.add_ticket(conn, USER_CHAT, "ai", "нужен бот")
            assert await db.get_active_dialog(conn) is None

            await db.open_admin_dialog(conn, ticket_id, USER_CHAT)
            dialog = await db.get_active_dialog(conn)
            assert dialog is not None
            assert dialog["ticket_id"] == ticket_id
            assert dialog["user_chat_id"] == USER_CHAT

            assert await db.dialog_partner_for(conn, USER_CHAT) is True
            assert await db.dialog_partner_for(conn, 12345) is False

            ticket = await db.get_ticket(conn, ticket_id)
            assert ticket is not None
            assert ticket["user_id"] == USER_CHAT
            assert ticket["category"] == "ai"

            await db.close_admin_dialog(conn)
            assert await db.get_active_dialog(conn) is None
            assert await db.dialog_partner_for(conn, USER_CHAT) is False
        finally:
            await conn.close()

    asyncio.run(scenario())


def test_ensure_user_keeps_chosen_lang(tmp_path: Path) -> None:
    """A returning user's explicit language must survive a repeat /start."""
    async def scenario() -> None:
        db = Database(tmp_path / "lang.db")
        conn = await db.open()
        try:
            await db.ensure_user(conn, USER_CHAT, "ru")
            await db.set_lang(conn, USER_CHAT, "en")  # explicit switch
            await db.ensure_user(conn, USER_CHAT, "ru")  # /start, RU client
            assert await db.get_lang(conn, USER_CHAT) == "en"
        finally:
            await conn.close()

    asyncio.run(scenario())


# -- user -> admin relay (middleware) -----------------------------------------


def _run_relay(message: MagicMock, partner: bool) -> AsyncMock:
    handler = AsyncMock()
    db = AsyncMock()
    db.dialog_partner_for = AsyncMock(return_value=partner)
    conn = AsyncMock()
    mw = DialogRelayMiddleware(_settings())
    asyncio.run(mw(handler, message, {"db": db, "conn": conn}))
    return handler


def test_relay_forwards_partner_text() -> None:
    msg = _fake_message(USER_CHAT, "нужен бот", USER_CHAT)
    handler = _run_relay(msg, partner=True)
    msg.bot.send_message.assert_awaited_once()
    args = msg.bot.send_message.await_args.args
    assert args[0] == ADMIN_CHAT
    assert "нужен бот" in args[1]
    handler.assert_awaited_once()  # propagation continues


def test_relay_skips_non_partner() -> None:
    msg = _fake_message(USER_CHAT, "привет", USER_CHAT)
    handler = _run_relay(msg, partner=False)
    msg.bot.send_message.assert_not_awaited()
    handler.assert_awaited_once()


def test_relay_skips_admin_chat() -> None:
    # Admin -> user direction lives in admin_reply_router; relaying admin
    # text here would create an echo loop.
    msg = _fake_message(ADMIN_CHAT, "моё сообщение", ADMIN_CHAT)
    handler = _run_relay(msg, partner=True)
    msg.bot.send_message.assert_not_awaited()
    handler.assert_awaited_once()


def test_relay_ignores_files() -> None:
    msg = _fake_message(USER_CHAT, "", USER_CHAT)  # text=None/"" -> file/sticker
    handler = _run_relay(msg, partner=True)
    msg.bot.send_message.assert_not_awaited()
    handler.assert_awaited_once()


# -- admin -> user routing -----------------------------------------------------


def _run_admin_router(message: MagicMock, dialog: dict | None) -> AsyncMock:
    bot = AsyncMock()
    db = AsyncMock()
    db.get_active_dialog = AsyncMock(return_value=dialog)
    db.get_lang = AsyncMock(return_value="ru")
    db.user_for_admin_msg = AsyncMock(return_value=None)
    conn = AsyncMock()
    asyncio.run(
        admin_mod.admin_reply_router(message, bot, _settings(), db, conn)
    )
    return bot


def test_admin_plain_text_relayed_to_dialog_partner() -> None:
    msg = _fake_message(ADMIN_CHAT, "здравствуйте! обсудим детали", ADMIN_CHAT)
    bot = _run_admin_router(msg, dialog={"ticket_id": 1, "user_chat_id": USER_CHAT})
    bot.send_message.assert_awaited_once()
    args = bot.send_message.await_args.args
    assert args[0] == USER_CHAT
    assert "здравствуйте" in args[1]


def test_admin_text_without_dialog_is_dropped() -> None:
    msg = _fake_message(ADMIN_CHAT, "просто текст", ADMIN_CHAT)
    bot = _run_admin_router(msg, dialog=None)
    bot.send_message.assert_not_awaited()