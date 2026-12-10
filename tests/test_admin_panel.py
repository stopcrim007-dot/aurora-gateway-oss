"""Admin-panel entry in the main menu + /id self-diagnostic.

Covers: the admin-only "Админ-панель" button on the main menu, the callback
parity between keyboards.CB_ADMIN_PANEL and admin.LIST_CB (the button must
open the existing ticket-list screen), and the /id command output.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from aiogram.types import Chat, Message, User

from aurora_gateway.bot import admin as admin_mod
from aurora_gateway.bot import keyboards as kb

ADMIN_CHAT = 999
USER_CHAT = 42


def _fake_message(chat_id: int, user_id: int) -> MagicMock:
    template = Message(
        message_id=1,
        date=datetime.now(UTC),
        chat=Chat(id=chat_id, type="private"),
        from_user=User(id=user_id, is_bot=False, first_name="u"),
        text="/id",
    )
    m = MagicMock(spec=template)
    m.chat.id = chat_id
    m.from_user.id = user_id
    m.answer = AsyncMock()
    return m


def _settings(admin_chat_id: int) -> SimpleNamespace:
    return SimpleNamespace(admin_chat_id=admin_chat_id)


def _buttons(markup: object) -> list[str]:
    rows = markup.inline_keyboard  # type: ignore[attr-defined]
    return [btn.callback_data for row in rows for btn in row]  # type: ignore[attr-defined]


# -- main menu button ---------------------------------------------------------


def test_main_kb_without_admin_has_no_panel_button() -> None:
    assert kb.CB_ADMIN_PANEL not in _buttons(kb.main_kb())
    assert kb.CB_ADMIN_PANEL not in _buttons(kb.main_kb(admin=False))


def test_main_kb_with_admin_has_panel_button_first() -> None:
    rows = kb.main_kb(admin=True).inline_keyboard
    assert rows[0][0].callback_data == kb.CB_ADMIN_PANEL
    # Regular buttons must survive. GPU telemetry moved to the second-level
    # R&D hub in the B2B v2 redesign, so the main menu now
    # carries the ticket, my-tickets and R&D-hub entries instead of GPU status.
    callbacks = _buttons(kb.main_kb(admin=True))
    for expected in (kb.CB_TICKET, kb.CB_MY_TICKETS, kb.CB_RNDLAB):
        assert expected in callbacks


def test_admin_panel_callback_opens_ticket_list() -> None:
    # The button must route into the existing admin ticket-list screen.
    assert kb.CB_ADMIN_PANEL == admin_mod.LIST_CB


# -- /id command ---------------------------------------------------------------


def test_id_command_admin_chat() -> None:
    message = _fake_message(ADMIN_CHAT, ADMIN_CHAT)
    asyncio.run(admin_mod.id_command(message, _settings(ADMIN_CHAT)))
    text = message.answer.await_args.args[0]
    assert str(ADMIN_CHAT) in text
    assert "админ-чат" in text


def test_id_command_non_admin_chat() -> None:
    message = _fake_message(USER_CHAT, USER_CHAT)
    asyncio.run(admin_mod.id_command(message, _settings(ADMIN_CHAT)))
    text = message.answer.await_args.args[0]
    assert str(USER_CHAT) in text
    assert "Не админ-чат" in text


def test_id_command_admin_unset() -> None:
    # ADMIN_CHAT_ID=0 → nobody is admin; /id must say so, not crash.
    message = _fake_message(USER_CHAT, USER_CHAT)
    asyncio.run(admin_mod.id_command(message, _settings(0)))
    text = message.answer.await_args.args[0]
    assert "Не админ-чат" in text