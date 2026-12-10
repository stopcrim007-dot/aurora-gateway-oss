"""Ticket cards to the admin chat + routing admin replies back to users."""
from __future__ import annotations

from html import escape
from typing import Any

import aiosqlite
import structlog
from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from ..config import Settings
from ..db import Database
from ..locales import t

log = structlog.get_logger()
router = Router()

CATEGORY_TITLES: dict[str, str] = {
    # v2 B2B categories.
    "bot": "🤖 Telegram-бот для бизнеса / Business Telegram bot",
    "migrate": "🔄 Перенос бота в РФ (152-ФЗ) / Migration & 152-FZ",
    "parsing": "📊 Парсинг и сбор данных / Scraping & data",
    "ai_other": "🧠 ИИ-ассистент / Другое / AI assistant / Other",
    "project": "📡 Showcase project",
    # Legacy categories (existing tickets in the DB keep these).
    "ai": "🧠 Локальный ИИ / Local AI",
    "net": "🌐 Сети и шлюзы / Networks",
    "parse": "🔧 Парсинг и автоматизация / Parsing",
    "other": "📦 Другое / Other",
}

DIALOG_CB = "admDlg:"
LIST_CB = "admTkList"
TICKET_CB = "admTk:"
STATUS_CB = "admTkSt:"
# Ticket deletion: ask -> confirm, two taps, no undo.
DELETE_CB = "admTkDel:"
DELETE_CONFIRM_CB = "admTkDelQ:"

# Status lifecycle: admin moves a ticket through these;
# the user sees the same state in «Мои заявки» (locales st_* keys).
STATUS_LABELS_RU: dict[str, str] = {
    "new": "🆕 Новая",
    "in_progress": "🔧 В работе",
    "waiting": "⏳ Ожидает решения",
    "rejected": "❌ Отклонена",
}
STATUS_MARKS: dict[str, str] = {"new": "🆕", "in_progress": "🔧", "waiting": "⏳", "rejected": "❌"}
# Statuses the admin can set from the ticket view (new = initial, not a button).
ADMIN_SETTABLE_STATUSES = ("in_progress", "waiting", "rejected")
STATUS_BUTTON_LABELS = {
    "in_progress": "🔧 В работе",
    "waiting": "⏳ Ожидает решения",
    "rejected": "❌ Отклонить",
}


def _dialog_kb(ticket_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="💬 Диалог с автором / Dialog",
                    callback_data=f"{DIALOG_CB}{ticket_id}",
                ),
                InlineKeyboardButton(
                    text="📋 Все заявки",
                    callback_data=LIST_CB,
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🗑 Удалить заявку",
                    callback_data=f"{DELETE_CB}{ticket_id}",
                ),
            ],
        ]
    )


async def send_ticket_card(
    bot: Bot,
    db: Database,
    conn: aiosqlite.Connection,
    settings: Settings,
    *,
    ticket_id: int,
    user_chat_id: int,
    username: str | None,
    first_name: str,
    category: str,
    text: str,
    lang: str,
) -> bool:
    """Format and deliver a structured ticket card to the admin.

    Returns True if delivered. Records the admin_message_id -> user mapping so
    the admin can reply to the card and the answer reaches the user. The card
    also carries a "Dialog" button that opens a live two-way dialog with the
    ticket author (admin.py:open_dialog).
    """
    if not settings.admin_configured:
        log.warning("ticket_card_not_delivered", ticket=ticket_id, reason="admin_not_configured")
        return False

    cat = CATEGORY_TITLES.get(category, category)
    handle = f"@{username}" if username else "(скрыт / hidden)"
    card = (
        f"🎫 <b>Заявка #{ticket_id}</b>\n"
        f"<b>Категория:</b> {cat}\n"
        f"<b>От:</b> {first_name} {handle} (id <code>{user_chat_id}</code>)\n"
        f"<b>Язык:</b> {lang.upper()}\n\n"
        f"{text}"
    )
    sent = await bot.send_message(
        settings.admin_chat_id, card, reply_markup=_dialog_kb(ticket_id)
    )
    await db.map_admin_reply(conn, sent.message_id, user_chat_id)
    log.info("ticket_card_sent", ticket=ticket_id, admin_msg_id=sent.message_id)
    return True


@router.callback_query(F.data.startswith(STATUS_CB))
async def admin_ticket_status(
    callback: CallbackQuery, settings: Settings, db: Database, conn: aiosqlite.Connection
) -> None:
    """Admin sets a ticket status: «В работе» / «Ожидает решения» / «Отклонить»."""
    if settings.admin_chat_id is None or callback.from_user.id != settings.admin_chat_id:
        await callback.answer()
        return
    try:
        _, raw_id, status = (callback.data or "").split(":", 2)
        ticket_id, status = int(raw_id), status
    except ValueError:
        await callback.answer()
        return
    if status not in ADMIN_SETTABLE_STATUSES:
        await callback.answer("Неизвестный статус", show_alert=True)
        return
    tk = await db.get_ticket(conn, ticket_id)
    if tk is None:
        await callback.answer("Заявка не найдена", show_alert=True)
        return
    message = callback.message if isinstance(callback.message, Message) else None
    if message is None:
        await callback.answer()
        return
    await db.set_ticket_status(conn, ticket_id, status)
    _text, _markup = _ticket_view(tk | {"status": status})
    await _safe_edit(message, _text, _markup)
    label = STATUS_LABELS_RU.get(status, status)
    await callback.answer(f"Статус заявки #{ticket_id}: {label}")


@router.callback_query(F.data.startswith(DELETE_CB))
async def admin_ticket_delete_ask(
    callback: CallbackQuery, settings: Settings, db: Database, conn: aiosqlite.Connection
) -> None:
    """Admin taps «Удалить»: show an irreversible-delete confirmation first."""
    if settings.admin_chat_id is None or callback.from_user.id != settings.admin_chat_id:
        await callback.answer()
        return
    try:
        ticket_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer()
        return
    tk = await db.get_ticket(conn, ticket_id)
    if tk is None:
        await callback.answer("Заявка не найдена", show_alert=True)
        return
    message = _callback_message(callback)
    if message is None:
        await callback.answer()
        return
    text = (
        f"⚠️ <b>Удалить заявку #{ticket_id}?</b>\n"
        f"Действие необратимо: заявка исчезнет из списков и из «Мои заявки» автора."
    )
    markup = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Да, удалить",
                    callback_data=f"{DELETE_CONFIRM_CB}{ticket_id}",
                ),
                InlineKeyboardButton(
                    text="❌ Отмена",
                    callback_data=f"{TICKET_CB}{ticket_id}",
                ),
            ]
        ]
    )
    await _safe_edit(message, text, markup)
    await callback.answer()


@router.callback_query(F.data.startswith(DELETE_CONFIRM_CB))
async def admin_ticket_delete_do(
    callback: CallbackQuery, settings: Settings, db: Database, conn: aiosqlite.Connection
) -> None:
    """Confirmed delete: remove the ticket row and report the result."""
    if settings.admin_chat_id is None or callback.from_user.id != settings.admin_chat_id:
        await callback.answer()
        return
    try:
        ticket_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer()
        return
    deleted = await db.delete_ticket(conn, ticket_id)
    if not deleted:
        await callback.answer("Заявка не найдена (уже удалена?)", show_alert=True)
        return
    message = _callback_message(callback)
    if message is not None:
        text = f"🗑 <b>Заявка #{ticket_id} удалена.</b>"
        markup = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="📋 К списку заявок", callback_data=LIST_CB)]
            ]
        )
        await _safe_edit(message, text, markup)
    await callback.answer(f"Заявка #{ticket_id} удалена")
    log.info("admin_ticket_deleted", ticket=ticket_id)


@router.callback_query(F.data.startswith(DIALOG_CB))
async def open_dialog(
    callback: CallbackQuery,
    bot: Bot,
    settings: Settings,
    db: Database,
    conn: aiosqlite.Connection,
) -> None:
    """Admin taps 'Dialog' on a ticket card: open a live dialog with the author.

    While a dialog is open, the admin's plain text messages in the admin chat
    are relayed to the user (admin_reply_router), and the user's text messages
    are relayed back (DialogRelayMiddleware). One dialog at a time.
    """
    if callback.from_user is None or callback.from_user.id != settings.admin_chat_id:
        await callback.answer()
        return
    if callback.data is None:
        await callback.answer()
        return
    try:
        ticket_id = int(callback.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer()
        return
    ticket = await db.get_ticket(conn, ticket_id)
    if ticket is None:
        await callback.answer("Заявка не найдена / Ticket not found", show_alert=True)
        return
    user_chat_id = int(ticket["user_id"])
    await db.open_admin_dialog(conn, ticket_id, user_chat_id)
    await bot.send_message(
        settings.admin_chat_id,
        t("ru", "dialog_opened", ticket_id=ticket_id),
    )
    await callback.answer()
    log.info("admin_dialog_opened", ticket=ticket_id, user=user_chat_id)


@router.message(Command("dialog_stop"))
async def dialog_stop(
    message: Message,
    settings: Settings,
    db: Database,
    conn: aiosqlite.Connection,
) -> None:
    """Admin closes the active dialog: /dialog_stop."""
    if message.chat.id != settings.admin_chat_id:
        return
    await db.close_admin_dialog(conn)
    await message.answer(t("ru", "dialog_closed"))
    log.info("admin_dialog_closed")


# -- admin ticket list ---------------------------------------------------------
# a "Все заявки" button on every ticket card (plus the
# /tickets command) opens a newest-first list; tapping an entry reads it.

def _callback_message(callback: CallbackQuery) -> Message | None:
    message = callback.message
    return message if isinstance(message, Message) else None


async def _safe_edit(
    message: Message, text: str, reply_markup: InlineKeyboardMarkup | None
) -> None:
    """Edit that tolerates Telegram's "message is not modified" rejection."""
    try:
        await message.edit_text(text, reply_markup=reply_markup)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc):
            raise


def _tickets_list_view(tickets: list[dict[str, Any]]) -> tuple[str, InlineKeyboardMarkup]:
    if not tickets:
        return "📋 <b>Заявки</b>\n\nЗаявок пока нет.", InlineKeyboardMarkup(inline_keyboard=[])
    rows: list[list[InlineKeyboardButton]] = []
    for tk in tickets:
        cat_title = CATEGORY_TITLES.get(str(tk["category"])) or str(tk["category"])
        cat = cat_title.split(" / ")[0]
        when = str(tk["created_at"])[:16].replace("T", " ")[5:]
        mark = STATUS_MARKS.get(str(tk["status"]), "🆕")
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"#{tk['id']} · {cat} · {when} {mark}",
                    callback_data=f"{TICKET_CB}{tk['id']}",
                )
            ]
        )
    header = f"📋 <b>Заявки</b> (последние {len(tickets)})"
    return header, InlineKeyboardMarkup(inline_keyboard=rows)


def _ticket_view(tk: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup]:
    ticket_id = int(tk["id"])
    cat = CATEGORY_TITLES.get(tk["category"], tk["category"])
    when = str(tk["created_at"])[:16].replace("T", " ")
    status = STATUS_LABELS_RU.get(str(tk["status"]), f"📌 {tk['status']}")
    body = escape(str(tk["text"]))[:3500]
    text = (
        f"🎫 <b>Заявка #{ticket_id}</b>\n"
        f"👤 author: <code>{tk['user_id']}</code>\n"
        f"📂 {cat}\n"
        f"🕒 {when} UTC\n"
        f"{status}\n\n"
        f"{body}"
    )
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text="💬 Диалог с автором / Dialog",
                callback_data=f"{DIALOG_CB}{ticket_id}",
            )
        ],
        [
            InlineKeyboardButton(
                text=STATUS_BUTTON_LABELS[st],
                callback_data=f"{STATUS_CB}{ticket_id}:{st}",
            )
            for st in ADMIN_SETTABLE_STATUSES
        ],
        [
            InlineKeyboardButton(text="📋 К списку заявок", callback_data=LIST_CB),
            InlineKeyboardButton(
                text="🗑 Удалить",
                callback_data=f"{DELETE_CB}{ticket_id}",
            ),
        ],
    ]
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data == LIST_CB)
async def admin_ticket_list(
    callback: CallbackQuery,
    settings: Settings,
    db: Database,
    conn: aiosqlite.Connection,
) -> None:
    if callback.from_user is None or callback.from_user.id != settings.admin_chat_id:
        await callback.answer()
        return
    message = _callback_message(callback)
    if message is None:
        await callback.answer()
        return
    tickets = await db.list_tickets(conn, limit=20)
    text, markup = _tickets_list_view(tickets)
    await _safe_edit(message, text, markup)
    await callback.answer()
    log.info("admin_ticket_list", count=len(tickets))


@router.callback_query(F.data.startswith(TICKET_CB))
async def admin_ticket_view(
    callback: CallbackQuery,
    settings: Settings,
    db: Database,
    conn: aiosqlite.Connection,
) -> None:
    if callback.from_user is None or callback.from_user.id != settings.admin_chat_id:
        await callback.answer()
        return
    if callback.data is None:
        await callback.answer()
        return
    try:
        ticket_id = int(callback.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer()
        return
    ticket = await db.get_ticket(conn, ticket_id)
    if ticket is None:
        await callback.answer("Заявка не найдена / Ticket not found", show_alert=True)
        return
    message = _callback_message(callback)
    if message is None:
        await callback.answer()
        return
    text, markup = _ticket_view(ticket)
    await _safe_edit(message, text, markup)
    await callback.answer()
    log.info("admin_ticket_view", ticket=ticket_id)


@router.message(Command("tickets"))
async def tickets_command(
    message: Message,
    settings: Settings,
    db: Database,
    conn: aiosqlite.Connection,
) -> None:
    """/tickets — the same list as the card button, for the admin chat."""
    if settings.admin_chat_id is None or message.chat.id != settings.admin_chat_id:
        return
    tickets = await db.list_tickets(conn, limit=20)
    text, markup = _tickets_list_view(tickets)
    await message.answer(text, reply_markup=markup)
    log.info("admin_ticket_list_command", count=len(tickets))


@router.message(Command("id"))
async def id_command(message: Message, settings: Settings) -> None:
    """/id — self-diagnostic: the caller's own chat id and admin status.

    Reveals nothing about other users; lets the owner verify that
    ADMIN_CHAT_ID matches the account they actually chat from.
    """
    chat_id = message.chat.id
    is_admin = settings.admin_chat_id > 0 and chat_id == settings.admin_chat_id
    if is_admin:
        text = f"🆔 <b>{chat_id}</b>\n✅ Это админ-чат / This is the admin chat"
    else:
        text = f"🆔 <b>{chat_id}</b>\n⛔ Не админ-чат / Not the admin chat"
    await message.answer(text)


@router.message()
async def admin_reply_router(
    message: Message,
    bot: Bot,
    settings: Settings,
    db: Database,
    conn: aiosqlite.Connection,
) -> None:
    """Route admin text back to users.

    Two channels:
    1. Reply to a ticket card -> that card's author (existing behaviour).
    2. Plain text while a live dialog is open (opened via the card's Dialog
       button) -> the dialog partner.
    """
    if message.chat.id != settings.admin_chat_id:
        return
    user_chat_id: int | None = None
    if message.reply_to_message is not None:
        user_chat_id = await db.user_for_admin_msg(
            conn, message.reply_to_message.message_id
        )
    elif message.text:
        dialog = await db.get_active_dialog(conn)
        if dialog is not None:
            user_chat_id = int(dialog["user_chat_id"])
    if user_chat_id is None or not message.text:
        return
    lang = await db.get_lang(conn, user_chat_id) or "ru"
    prefix = t(lang, "admin_reply_prefix")
    await bot.send_message(user_chat_id, f"{prefix}\n\n{message.text}")
    log.info("admin_reply_forwarded", user=user_chat_id, admin_msg=message.message_id)