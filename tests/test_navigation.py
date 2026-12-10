"""Navigation contract tests: sub-screens must offer a way back, and Back
must also clear any in-flight ticket/bugreport FSM state."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.types import CallbackQuery, Chat, InlineKeyboardMarkup, Message, User

from aurora_gateway.bot import handlers
from aurora_gateway.bot import keyboards as kb

# -- keyboard contracts ------------------------------------------------------


@pytest.mark.parametrize(
    "factory",
    [kb.cases_kb, kb.project_kb, kb.category_kb, kb.status_kb],
)
def test_subscreens_have_back_button(factory: Callable[[], InlineKeyboardMarkup]) -> None:
    rows = factory().inline_keyboard
    callbacks = [btn.callback_data for row in rows for btn in row]
    assert kb.CB_BACK in callbacks, f"{factory.__name__} has no Back button"


def test_status_kb_is_back_only() -> None:
    rows = kb.status_kb().inline_keyboard
    assert len(rows) == 1
    assert rows[0][0].callback_data == kb.CB_BACK


def test_main_kb_has_no_back_button() -> None:
    # The main menu is the top level: a Back button there would be a no-op loop.
    rows = kb.main_kb().inline_keyboard
    callbacks = [btn.callback_data for row in rows for btn in row]
    assert kb.CB_BACK not in callbacks


# -- menu_back behaviour ------------------------------------------------------

_USER = User(id=42, is_bot=False, first_name="tester")


def _real_message() -> Message:
    # A genuine Message instance: handlers._msg() guards on isinstance.
    return Message(
        message_id=1,
        date=datetime.now(UTC),
        chat=Chat(id=42, type="private"),
        from_user=_USER,
    )


def _back_callback() -> CallbackQuery:
    callback = MagicMock(spec=CallbackQuery)
    callback.data = kb.CB_BACK
    callback.from_user = _USER
    callback.message = _real_message()
    callback.answer = AsyncMock()
    return callback


def _run_menu_back(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    calls: dict[str, Any] = {}

    async def fake_edit_text(self: Message, text: str, **kwargs: Any) -> None:
        calls["text"] = text
        calls["kwargs"] = kwargs

    monkeypatch.setattr(Message, "edit_text", fake_edit_text)
    callback = _back_callback()
    db = AsyncMock()
    db.get_lang = AsyncMock(return_value="ru")
    state = AsyncMock()
    conn = AsyncMock()
    settings = SimpleNamespace(admin_chat_id=0)  # non-admin → plain main menu
    asyncio.run(handlers.menu_back(callback, settings, db, conn, state))
    return calls


def test_menu_back_clears_fsm_state(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict[str, Any] = {}

    async def fake_edit_text(self: Message, text: str, **kwargs: Any) -> None:
        calls["text"] = text

    monkeypatch.setattr(Message, "edit_text", fake_edit_text)
    callback = _back_callback()
    db = AsyncMock()
    db.get_lang = AsyncMock(return_value="ru")
    state = AsyncMock()
    conn = AsyncMock()
    settings = SimpleNamespace(admin_chat_id=0)
    asyncio.run(handlers.menu_back(callback, settings, db, conn, state))

    state.clear.assert_awaited_once()


def test_menu_back_shows_main_menu_keyboard(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _run_menu_back(monkeypatch)
    markup = calls["kwargs"].get("reply_markup")
    assert markup is not None
    rows = markup.inline_keyboard
    callbacks = [btn.callback_data for row in rows for btn in row]
    # B2B v2: GPU telemetry moved to the second-level R&D
    # hub, so the main menu now leads with the ticket and the R&D-hub entry.
    assert kb.CB_TICKET in callbacks and kb.CB_RNDLAB in callbacks


def test_main_kb_has_commands_button() -> None:
    # A button listing the main commands.
    rows = kb.main_kb().inline_keyboard
    callbacks = [btn.callback_data for row in rows for btn in row]
    assert kb.CB_HELP in callbacks


def _run_edit_handler(
    monkeypatch: pytest.MonkeyPatch, callback: CallbackQuery, coro: Any
) -> dict[str, Any]:
    """Run an edit_text-based handler; capture text + reply_markup kwargs."""
    calls: dict[str, Any] = {}

    async def fake_edit_text(self: Message, text: str, **kwargs: Any) -> None:
        calls["text"] = text
        calls["kwargs"] = kwargs

    monkeypatch.setattr(Message, "edit_text", fake_edit_text)
    db = AsyncMock()
    db.get_lang = AsyncMock(return_value="ru")
    state = AsyncMock()
    conn = AsyncMock()
    asyncio.run(coro(callback, state, db, conn))
    return calls


def _flow_callback(data: str) -> CallbackQuery:
    callback = MagicMock(spec=CallbackQuery)
    callback.data = data
    callback.from_user = _USER
    callback.message = _real_message()
    callback.answer = AsyncMock()
    return callback


def test_choose_category_prompt_has_back_button(monkeypatch: pytest.MonkeyPatch) -> None:
    # A user who changes their mind mid-ticket must be able to leave the FSM
    # without burning a daily slot (menu_back clears state).
    calls = _run_edit_handler(
        monkeypatch,
        _flow_callback("cat:ai"),
        handlers.choose_category,
    )
    markup = calls["kwargs"].get("reply_markup")
    assert markup is not None
    callbacks = [btn.callback_data for row in markup.inline_keyboard for btn in row]
    assert kb.CB_BACK in callbacks


def test_bugreport_prompt_has_back_button(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _run_edit_handler(
        monkeypatch,
        _flow_callback(kb.CB_BUGREPORT),
        handlers.bugreport_start,
    )
    markup = calls["kwargs"].get("reply_markup")
    assert markup is not None
    callbacks = [btn.callback_data for row in markup.inline_keyboard for btn in row]
    assert kb.CB_BACK in callbacks


def test_cases_screen_has_back_button(monkeypatch: pytest.MonkeyPatch) -> None:
    callback = MagicMock(spec=CallbackQuery)
    callback.data = kb.CB_CASES
    callback.from_user = _USER
    callback.message = _real_message()
    callback.answer = AsyncMock()

    calls: dict[str, Any] = {}

    async def fake_edit_text(self: Message, text: str, **kwargs: Any) -> None:
        calls["text"] = text
        calls["kwargs"] = kwargs

    monkeypatch.setattr(Message, "edit_text", fake_edit_text)
    db = AsyncMock()
    db.get_lang = AsyncMock(return_value="ru")
    conn = AsyncMock()
    asyncio.run(handlers.menu_cases(callback, db, conn))

    # The Telegram-bots offering lives inside the cases screen.
    assert "Telegram-боты" in calls["text"] or "Telegram bots" in calls["text"]
    markup = calls["kwargs"].get("reply_markup")
    assert markup is not None
    callbacks = [btn.callback_data for row in markup.inline_keyboard for btn in row]
    assert kb.CB_BACK in callbacks