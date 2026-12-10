"""Admin ticket list feature.

Covers: the "Все заявки" button on ticket cards, the admTkList list view,
the admTk:<id> read view, the /tickets command, admin-only guards, the
idempotent _edit helper, and main-menu return after ticket submission.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import Chat, Message, User

from aurora_gateway.bot import admin as admin_mod
from aurora_gateway.bot import handlers as handlers_mod
from aurora_gateway.bot import keyboards as kb
from aurora_gateway.db import Database

ADMIN_CHAT = 999
USER_CHAT = 42


def _fake_message(chat_id: int, text: str, user_id: int) -> MagicMock:
    """Message-shaped mock that passes isinstance(Message) checks."""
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
    m.edit_text = AsyncMock()
    m.answer = AsyncMock()
    return m


def _fake_callback(data: str | None, user_id: int, chat_id: int = ADMIN_CHAT) -> MagicMock:
    message = _fake_message(chat_id, "card", user_id)
    cb = MagicMock()
    cb.data = data
    cb.message = message
    cb.from_user = User(id=user_id, is_bot=False, first_name="admin")
    cb.answer = AsyncMock()
    return cb


def _settings() -> SimpleNamespace:
    return SimpleNamespace(admin_chat_id=ADMIN_CHAT)


async def _seed_db(tmp_path) -> tuple[Database, object]:
    db = Database(tmp_path / "tickets.db")
    conn = await db.open()
    await db.add_ticket(conn, USER_CHAT, "ai", "Хочу бота для Telegram")
    await db.add_ticket(conn, 777, "parse", "Нужен парсинг сайта")
    return db, conn


# -- list view ----------------------------------------------------------------


def test_card_carries_list_button(tmp_path) -> None:
    async def scenario() -> None:
        db, conn = await _seed_db(tmp_path)
        bot = AsyncMock()
        sent = SimpleNamespace(message_id=77)
        bot.send_message = AsyncMock(return_value=sent)
        settings = SimpleNamespace(admin_chat_id=ADMIN_CHAT, admin_configured=True)
        ok = await admin_mod.send_ticket_card(
            bot, db, conn, settings,
            ticket_id=1, user_chat_id=USER_CHAT, username="u", first_name="U",
            category="ai", text="test", lang="ru",
        )
        assert ok is True
        kwargs = bot.send_message.call_args.kwargs
        rows = kwargs["reply_markup"].inline_keyboard
        flat = [b.callback_data for row in rows for b in row]
        assert admin_mod.LIST_CB in flat
        assert "admDlg:1" in flat

    asyncio.run(scenario())


def test_admin_ticket_list_renders_entries(tmp_path) -> None:
    async def scenario() -> None:
        db, conn = await _seed_db(tmp_path)
        cb = _fake_callback(admin_mod.LIST_CB, ADMIN_CHAT)
        await admin_mod.admin_ticket_list(cb, _settings(), db, conn)
        message = cb.message
        message.edit_text.assert_awaited_once()
        text = message.edit_text.call_args.args[0]
        markup = message.edit_text.call_args.kwargs["reply_markup"]
        assert "Заявки" in text
        assert len(markup.inline_keyboard) == 2  # two seeded tickets
        assert markup.inline_keyboard[0][0].callback_data == "admTk:2"  # newest first
        cb.answer.assert_awaited_once()

    asyncio.run(scenario())


def test_admin_ticket_list_empty(tmp_path) -> None:
    async def scenario() -> None:
        db = Database(tmp_path / "empty.db")
        conn = await db.open()
        cb = _fake_callback(admin_mod.LIST_CB, ADMIN_CHAT)
        await admin_mod.admin_ticket_list(cb, _settings(), db, conn)
        text = cb.message.edit_text.call_args.args[0]
        assert "пока нет" in text

    asyncio.run(scenario())


def test_admin_ticket_view_reads_ticket(tmp_path) -> None:
    async def scenario() -> None:
        db, conn = await _seed_db(tmp_path)
        cb = _fake_callback("admTk:1", ADMIN_CHAT)
        await admin_mod.admin_ticket_view(cb, _settings(), db, conn)
        text = cb.message.edit_text.call_args.args[0]
        markup = cb.message.edit_text.call_args.kwargs["reply_markup"]
        assert "Заявка #1" in text
        assert "Хочу бота для Telegram" in text
        flat = [b.callback_data for row in markup.inline_keyboard for b in row]
        assert "admDlg:1" in flat
        assert admin_mod.LIST_CB in flat

    asyncio.run(scenario())


def test_admin_ticket_view_missing_shows_alert(tmp_path) -> None:
    async def scenario() -> None:
        db, conn = await _seed_db(tmp_path)
        cb = _fake_callback("admTk:999", ADMIN_CHAT)
        await admin_mod.admin_ticket_view(cb, _settings(), db, conn)
        cb.message.edit_text.assert_not_awaited()
        cb.answer.assert_awaited_once()
        assert cb.answer.call_args.kwargs.get("show_alert") is True

    asyncio.run(scenario())


def test_list_ignores_non_admin(tmp_path) -> None:
    async def scenario() -> None:
        db, conn = await _seed_db(tmp_path)
        cb = _fake_callback(admin_mod.LIST_CB, user_id=123, chat_id=123)
        await admin_mod.admin_ticket_list(cb, _settings(), db, conn)
        cb.message.edit_text.assert_not_awaited()
        cb.answer.assert_awaited_once()

    asyncio.run(scenario())


def test_tickets_command(tmp_path) -> None:
    async def scenario() -> None:
        db, conn = await _seed_db(tmp_path)
        admin_msg = _fake_message(ADMIN_CHAT, "/tickets", ADMIN_CHAT)
        admin_msg.answer = AsyncMock()
        await admin_mod.tickets_command(admin_msg, _settings(), db, conn)
        admin_msg.answer.assert_awaited_once()
        assert admin_msg.answer.call_args.kwargs["reply_markup"] is not None

        user_msg = _fake_message(123, "/tickets", 123)
        user_msg.answer = AsyncMock()
        await admin_mod.tickets_command(user_msg, _settings(), db, conn)
        user_msg.answer.assert_not_awaited()

    asyncio.run(scenario())


# -- hardening -----------------------------------------------------------------


def test_edit_helper_swallows_not_modified() -> None:
    async def scenario() -> None:
        message = MagicMock()
        message.edit_text = AsyncMock(
            side_effect=TelegramBadRequest(
                method="editMessageText", message="message is not modified"
            )
        )
        await handlers_mod._edit(message, "same text")  # must not raise

        message2 = MagicMock()
        message2.edit_text = AsyncMock(
            side_effect=TelegramBadRequest(method="editMessageText", message="chat not found")
        )
        try:
            await handlers_mod._edit(message2, "text")
        except TelegramBadRequest:
            pass
        else:
            raise AssertionError("other BadRequest must propagate")

    asyncio.run(scenario())


def test_ticket_confirmation_returns_to_main_menu(tmp_path, monkeypatch) -> None:
    async def scenario() -> None:
        db = Database(tmp_path / "flow.db")
        conn = await db.open()
        monkeypatch.setattr(handlers_mod, "send_ticket_card", AsyncMock(return_value=True))
        settings = SimpleNamespace(
            tickets_per_day=5, support_email="x@example.com", admin_chat_id=0
        )
        state = MagicMock()
        state.clear = AsyncMock()
        message = _fake_message(USER_CHAT, "Описание заявки", USER_CHAT)
        message.answer = AsyncMock()
        await handlers_mod._create_ticket(
            message, settings, db, conn, state, AsyncMock(), "ai"
        )
        answer_calls = [c for c in message.answer.call_args_list if c.args]
        assert answer_calls, "confirmation must be sent"
        kwargs = answer_calls[-1].kwargs
        assert kwargs.get("reply_markup") is not None  # main menu attached
        state.clear.assert_awaited_once()

    asyncio.run(scenario())


# -- ticket statuses ------------------------------------


def test_db_set_ticket_status_validates_and_persists(tmp_path) -> None:
    async def scenario() -> None:
        db, conn = await _seed_db(tmp_path)
        assert await db.set_ticket_status(conn, 1, "in_progress") is True
        tk = await db.get_ticket(conn, 1)
        assert tk["status"] == "in_progress"
        assert await db.set_ticket_status(conn, 1, "hacked") is False
        tk = await db.get_ticket(conn, 1)
        assert tk["status"] == "in_progress"  # invalid status never lands

    asyncio.run(scenario())


def test_db_list_user_tickets_filters_and_orders(tmp_path) -> None:
    async def scenario() -> None:
        db, conn = await _seed_db(tmp_path)
        own = await db.list_user_tickets(conn, USER_CHAT)
        assert [tk["id"] for tk in own] == [1]  # only ticket #1 belongs to USER_CHAT
        assert own[0]["status"] == "new"
        other = await db.list_user_tickets(conn, 777)
        assert [tk["id"] for tk in other] == [2]
        stranger = await db.list_user_tickets(conn, 12345)
        assert stranger == []

    asyncio.run(scenario())


def test_main_menu_carries_my_tickets_button() -> None:
    rows = kb.main_kb().inline_keyboard
    flat = [b.callback_data for row in rows for b in row]
    assert kb.CB_MY_TICKETS in flat


def test_admin_status_change_updates_db_and_view(tmp_path) -> None:
    async def scenario() -> None:
        db, conn = await _seed_db(tmp_path)
        cb = _fake_callback("admTkSt:1:in_progress", ADMIN_CHAT)
        await admin_mod.admin_ticket_status(cb, _settings(), db, conn)
        tk = await db.get_ticket(conn, 1)
        assert tk["status"] == "in_progress"
        text = cb.message.edit_text.call_args.args[0]
        assert "В работе" in text
        assert cb.answer.call_args.kwargs.get("show_alert") is None  # toast, not alert

    asyncio.run(scenario())


def test_admin_status_rejects_unknown_status(tmp_path) -> None:
    async def scenario() -> None:
        db, conn = await _seed_db(tmp_path)
        cb = _fake_callback("admTkSt:1:hacked", ADMIN_CHAT)
        await admin_mod.admin_ticket_status(cb, _settings(), db, conn)
        cb.message.edit_text.assert_not_awaited()
        assert cb.answer.call_args.kwargs.get("show_alert") is True
        tk = await db.get_ticket(conn, 1)
        assert tk["status"] == "new"

    asyncio.run(scenario())


def test_admin_status_ignores_non_admin(tmp_path) -> None:
    async def scenario() -> None:
        db, conn = await _seed_db(tmp_path)
        cb = _fake_callback("admTkSt:1:rejected", user_id=123, chat_id=123)
        await admin_mod.admin_ticket_status(cb, _settings(), db, conn)
        cb.message.edit_text.assert_not_awaited()
        tk = await db.get_ticket(conn, 1)
        assert tk["status"] == "new"

    asyncio.run(scenario())


def test_admin_ticket_view_offers_status_buttons(tmp_path) -> None:
    async def scenario() -> None:
        db, conn = await _seed_db(tmp_path)
        cb = _fake_callback("admTk:1", ADMIN_CHAT)
        await admin_mod.admin_ticket_view(cb, _settings(), db, conn)
        markup = cb.message.edit_text.call_args.kwargs["reply_markup"]
        flat = [b.callback_data for row in markup.inline_keyboard for b in row]
        assert "admTkSt:1:in_progress" in flat
        assert "admTkSt:1:waiting" in flat
        assert "admTkSt:1:rejected" in flat

    asyncio.run(scenario())


def test_my_tickets_lists_own_with_status(tmp_path) -> None:
    async def scenario() -> None:
        db, conn = await _seed_db(tmp_path)
        await db.set_ticket_status(conn, 1, "waiting")
        cb = _fake_callback(kb.CB_MY_TICKETS, USER_CHAT, chat_id=USER_CHAT)
        await handlers_mod.menu_my_tickets(cb, db, conn)
        text = cb.message.edit_text.call_args.args[0]
        assert "Мои заявки" in text
        markup = cb.message.edit_text.call_args.kwargs["reply_markup"]
        assert len(markup.inline_keyboard) == 2  # one ticket + Back
        button = markup.inline_keyboard[0][0]
        assert button.callback_data == "myTk:1"
        assert "Ожидает решения" in button.text

    asyncio.run(scenario())


def test_my_tickets_empty(tmp_path) -> None:
    async def scenario() -> None:
        db = Database(tmp_path / "empty2.db")
        conn = await db.open()
        cb = _fake_callback(kb.CB_MY_TICKETS, 555, chat_id=555)
        await handlers_mod.menu_my_tickets(cb, db, conn)
        text = cb.message.edit_text.call_args.args[0]
        assert "пока нет" in text

    asyncio.run(scenario())


def test_my_ticket_detail_shows_status(tmp_path) -> None:
    async def scenario() -> None:
        db, conn = await _seed_db(tmp_path)
        await db.set_ticket_status(conn, 1, "in_progress")
        cb = _fake_callback("myTk:1", USER_CHAT, chat_id=USER_CHAT)
        await handlers_mod.menu_my_ticket_detail(cb, db, conn)
        text = cb.message.edit_text.call_args.args[0]
        assert "В работе" in text
        assert "Хочу бота для Telegram" in text

    asyncio.run(scenario())


def test_my_ticket_detail_enforces_ownership(tmp_path) -> None:
    async def scenario() -> None:
        db, conn = await _seed_db(tmp_path)
        cb = _fake_callback("myTk:2", USER_CHAT, chat_id=USER_CHAT)  # ticket #2 is user 777's
        await handlers_mod.menu_my_ticket_detail(cb, db, conn)
        cb.message.edit_text.assert_not_awaited()
        assert cb.answer.call_args.kwargs.get("show_alert") is True

    asyncio.run(scenario())


# -- ticket deletion -------------------------------------


def test_db_delete_ticket_removes_only_target(tmp_path) -> None:
    async def scenario() -> None:
        db, conn = await _seed_db(tmp_path)
        assert await db.delete_ticket(conn, 1) is True
        assert await db.get_ticket(conn, 1) is None
        assert await db.delete_ticket(conn, 1) is False  # second delete: no-op
        assert await db.get_ticket(conn, 2) is not None  # other tickets intact

    asyncio.run(scenario())


def test_db_delete_ticket_closes_own_dialog_only(tmp_path) -> None:
    async def scenario() -> None:
        db, conn = await _seed_db(tmp_path)
        await db.open_admin_dialog(conn, 1, USER_CHAT)
        assert await db.delete_ticket(conn, 2) is True  # dialog targets #1 -> stays
        assert await db.get_active_dialog(conn) is not None
        assert await db.delete_ticket(conn, 1) is True
        assert await db.get_active_dialog(conn) is None  # dialog closed with its ticket

    asyncio.run(scenario())


def test_ticket_view_and_card_offer_delete_button(tmp_path) -> None:
    async def scenario() -> None:
        db, conn = await _seed_db(tmp_path)
        cb = _fake_callback("admTk:1", ADMIN_CHAT)
        await admin_mod.admin_ticket_view(cb, _settings(), db, conn)
        markup = cb.message.edit_text.call_args.kwargs["reply_markup"]
        flat = [b.callback_data for row in markup.inline_keyboard for b in row]
        assert "admTkDel:1" in flat

        bot = AsyncMock()
        sent = SimpleNamespace(message_id=78)
        bot.send_message = AsyncMock(return_value=sent)
        settings = SimpleNamespace(admin_chat_id=ADMIN_CHAT, admin_configured=True)
        await admin_mod.send_ticket_card(
            bot, db, conn, settings,
            ticket_id=1, user_chat_id=USER_CHAT, username="u", first_name="U",
            category="ai", text="test", lang="ru",
        )
        card_rows = bot.send_message.call_args.kwargs["reply_markup"].inline_keyboard
        card_flat = [b.callback_data for row in card_rows for b in row]
        assert "admTkDel:1" in card_flat

    asyncio.run(scenario())


def test_admin_delete_asks_confirmation_then_removes(tmp_path) -> None:
    async def scenario() -> None:
        db, conn = await _seed_db(tmp_path)
        ask = _fake_callback("admTkDel:1", ADMIN_CHAT)
        await admin_mod.admin_ticket_delete_ask(ask, _settings(), db, conn)
        assert await db.get_ticket(conn, 1) is not None  # nothing deleted yet
        markup = ask.message.edit_text.call_args.kwargs["reply_markup"]
        flat = [b.callback_data for row in markup.inline_keyboard for b in row]
        assert "admTkDelQ:1" in flat
        assert "admTk:1" in flat  # cancel returns to the ticket view

        do = _fake_callback("admTkDelQ:1", ADMIN_CHAT)
        await admin_mod.admin_ticket_delete_do(do, _settings(), db, conn)
        assert await db.get_ticket(conn, 1) is None
        assert "удалена" in do.message.edit_text.call_args.args[0]

    asyncio.run(scenario())


def test_admin_delete_confirm_missing_shows_alert(tmp_path) -> None:
    async def scenario() -> None:
        db, conn = await _seed_db(tmp_path)
        cb = _fake_callback("admTkDelQ:999", ADMIN_CHAT)
        await admin_mod.admin_ticket_delete_do(cb, _settings(), db, conn)
        cb.message.edit_text.assert_not_awaited()
        assert cb.answer.call_args.kwargs.get("show_alert") is True

    asyncio.run(scenario())


def test_admin_delete_ignores_non_admin(tmp_path) -> None:
    async def scenario() -> None:
        db, conn = await _seed_db(tmp_path)
        cb = _fake_callback("admTkDelQ:1", user_id=123, chat_id=123)
        await admin_mod.admin_ticket_delete_do(cb, _settings(), db, conn)
        assert await db.get_ticket(conn, 1) is not None
        cb.message.edit_text.assert_not_awaited()

    asyncio.run(scenario())