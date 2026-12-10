"""Telegram handlers: captcha gate, main menu, tickets, GPU status, showcase."""
from __future__ import annotations

from datetime import UTC, datetime
from html import escape
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import aiosqlite
import structlog
from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from ..config import ENGINE_NAME, HARDWARE_SPEC, SNAPSHOT_CONFIG, Settings
from ..db import Database, heartbeat_age_s, parse_ts
from ..downloader import FileTooLargeError, download_file
from ..incoming_files import check_incoming_file
from ..locales import detect_lang, t
from ..models import GpuReading, HeartbeatPayload
from . import keyboards as kb
from .admin import CATEGORY_TITLES, send_ticket_card

log = structlog.get_logger()
router = Router()

MSK = ZoneInfo("Europe/Moscow")


class Ticket(StatesGroup):
    waiting_description = State()
    waiting_bugreport = State()


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _msg(callback: CallbackQuery) -> Message | None:
    """Safe access to CallbackQuery.message (InaccessibleMessage has no API)."""
    message = callback.message
    return message if isinstance(message, Message) else None


def _is_admin(settings: Settings, chat_id: int) -> bool:
    """True when the event's chat is the configured admin chat (private DM)."""
    return settings.admin_chat_id > 0 and chat_id == settings.admin_chat_id


async def _edit(message: Message, text: str, **kwargs: Any) -> None:
    """Idempotent edit: re-renders with identical content are a no-op.

    Telegram rejects ``edit_text`` with "message is not modified"; a repeated
    button tap must not surface that as an error.
    """
    try:
        await message.edit_text(text, **kwargs)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc):
            raise


def _fmt_uptime(seconds: float, lang: str = "ru") -> str:
    total = int(seconds)
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if lang == "en":
        if hours:
            return f"{hours}h {minutes}m"
        if minutes:
            return f"{minutes}m {secs}s"
        return f"{secs}s"
    if hours:
        return f"{hours} ч {minutes} мин"
    if minutes:
        return f"{minutes} мин {secs} с"
    return f"{secs} с"


def _gpu_line(idx: int, gpu: GpuReading, lang: str) -> str:
    """One per-GPU line: 'GPU 0: 38°C | VRAM: 12.7 / 16.0 ГБ' (spec §3)."""
    body_parts: list[str] = []
    temp = _gpu_temp(gpu)
    if temp is not None:
        body_parts.append(f"{temp:.0f}°C")
    if gpu.hbm_used_gb is not None and gpu.hbm_total_gb is not None:
        body_parts.append(
            t(
                lang,
                "status_vram",
                used=f"{gpu.hbm_used_gb:.1f}",
                total=f"{gpu.hbm_total_gb:.1f}",
            )
        )
    if not body_parts:
        body_parts.append("—")
    return t(lang, "status_gpu_line", idx=idx, body=" | ".join(body_parts))


def _fmt_age(age_s: float, lang: str) -> str:
    """Freshness suffix: 'только что' / 'N мин назад' (spec §3)."""
    if age_s < 60:
        return t(lang, "status_fresh_now")
    return t(lang, "status_fresh_min", n=int(age_s // 60))


def _fmt_msk_when(ts: str, now: datetime, lang: str) -> str:
    """Render heartbeat time as 'сегодня в HH:MM (МСК)' or a dated variant."""
    try:
        dt = parse_ts(ts).astimezone(MSK)
    except ValueError:
        return ts
    if dt.date() == now.astimezone(MSK).date():
        return t(lang, "msk_today", time=dt.strftime("%H:%M"))
    return t(lang, "msk_date", date=dt.strftime("%d.%m.%Y"), time=dt.strftime("%H:%M"))


def _perf_line(hb: HeartbeatPayload, lang: str) -> str | None:
    """'Контекст / Скорость' line — rendered only if at least one field set."""
    parts: list[str] = []
    if hb.context_k is not None:
        parts.append(t(lang, "status_ctx_k", n=hb.context_k))
    if hb.tok_per_s is not None:
        parts.append(t(lang, "status_tok", n=f"{hb.tok_per_s:.1f}"))
    if not parts:
        return None
    return t(lang, "status_speed_ctx", value=" | ".join(parts))


def _hbm_total_line(hb: HeartbeatPayload, lang: str) -> str | None:
    """Aggregate HBM across GPUs: 'Итого HBM2: 26.5 / 32.0 ГБ (82.8%)'."""
    used = 0.0
    total = 0.0
    for gpu in hb.gpu:
        if gpu.hbm_used_gb is not None and gpu.hbm_total_gb is not None:
            used += gpu.hbm_used_gb
            total += gpu.hbm_total_gb
    if total <= 0:
        return None
    return t(
        lang,
        "status_hbm_total",
        used=f"{used:.1f}",
        total=f"{total:.1f}",
        pct=f"{used / total * 100:.1f}",
    )


def _gpu_temp(gpu: GpuReading) -> float | None:
    """Edge temperature with junction fallback."""
    if gpu.temp_edge is not None:
        return gpu.temp_edge
    return gpu.temp_junction


def _sleep_snapshot_lines(hb: HeartbeatPayload, lang: str) -> list[str]:
    """'Последний зафиксированный снапшот' block from the last heartbeat."""
    lines = [
        t(lang, "status_snapshot_header"),
        t(lang, "status_snapshot_config", config=SNAPSHOT_CONFIG),
    ]
    if hb.model:
        lines.append(t(lang, "status_snapshot_model", model=escape(hb.model)))
    if hb.tok_per_s is not None:
        peak = t(lang, "status_tok_plain", n=f"{hb.tok_per_s:.1f}")
        if hb.context_k is not None:
            peak += " " + t(lang, "status_snapshot_ctx_suffix", ctx=hb.context_k)
        lines.append(t(lang, "status_snapshot_peak", speed=peak))
    temps = [f"{temp:.0f}°C" for temp in map(_gpu_temp, hb.gpu) if temp is not None]
    if temps:
        lines.append(t(lang, "status_snapshot_temps", temps=" / ".join(temps)))
    return lines


def format_node_status(
    hb: HeartbeatPayload | None,
    age_s: float | None,
    ttl: int,
    lang: str,
    now: datetime | None = None,
) -> str:
    """Pure renderer for the GPU-node status block (ONLINE vs SLEEP MODE).

    Layout follows UX spec §3. SLEEP MODE shows the last recorded snapshot
    (the stored heartbeat doubles as the snapshot source).
    """
    if hb is None:
        return t(lang, "status_no_data")
    now = now or datetime.now(UTC)
    if age_s is None or age_s >= ttl:
        lines = [
            t(lang, "status_sleep"),
            t(lang, "status_last_activity", when=_fmt_msk_when(hb.ts, now, lang)),
            "",
            t(lang, "status_sleep_explain"),
            "",
        ]
        lines.extend(_sleep_snapshot_lines(hb, lang))
        return "\n".join(lines)
    lines = [t(lang, "status_online")]
    if age_s is not None:
        lines.append(t(lang, "status_updated", when=_fmt_age(age_s, lang)))
    lines.append(t(lang, "status_hardware", spec=HARDWARE_SPEC))
    lines.append(t(lang, "status_engine", engine=ENGINE_NAME))
    for i, gpu in enumerate(hb.gpu):
        lines.append(_gpu_line(i, gpu, lang))
    hbm_line = _hbm_total_line(hb, lang)
    if hbm_line:
        lines.append(hbm_line)
    if hb.model:
        lines.append(t(lang, "status_model", model=escape(hb.model)))
    perf_line = _perf_line(hb, lang)
    if perf_line:
        lines.append(perf_line)
    if hb.uptime_s is not None:
        lines.append(t(lang, "status_uptime", uptime=_fmt_uptime(hb.uptime_s, lang)))
    return "\n".join(lines)


async def _lang_for(
    conn: aiosqlite.Connection, db: Database, user_id: int, fallback: str
) -> str:
    return await db.get_lang(conn, user_id) or fallback


async def _render_status(
    db: Database, settings: Settings, conn: aiosqlite.Connection, lang: str
) -> str:
    hb = await db.latest_heartbeat(conn)
    age = heartbeat_age_s(hb, datetime.now(UTC)) if hb else None
    return format_node_status(hb, age, settings.heartbeat_ttl, lang)


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------
@router.message(CommandStart())
async def cmd_start(
    message: Message,
    settings: Settings,
    db: Database,
    conn: aiosqlite.Connection,
    state: FSMContext,
) -> None:
    if message.from_user is None:
        return
    # ensure_user never overwrites an existing row, so the stored language
    # (explicitly chosen via the Language button) wins over the client's
    # current Telegram language on a repeat /start.
    client_lang = detect_lang(message.from_user.language_code)
    await db.ensure_user(conn, message.from_user.id, client_lang)
    lang = await _lang_for(conn, db, message.from_user.id, client_lang)
    await state.clear()
    if await db.is_verified(conn, message.from_user.id):
        admin = _is_admin(settings, message.chat.id)
        await message.answer(
            t(lang, "welcome"), reply_markup=kb.main_kb(admin=admin, lang=lang)
        )
    else:
        await message.answer(t(lang, "captcha_prompt"), reply_markup=kb.captcha_kb())


@router.message(Command("status"))
async def cmd_status(
    message: Message,
    settings: Settings,
    db: Database,
    conn: aiosqlite.Connection,
) -> None:
    user_id = message.from_user.id if message.from_user else 0
    lang = await _lang_for(conn, db, user_id, "ru")
    await message.answer(
        await _render_status(db, settings, conn, lang), reply_markup=kb.status_kb()
    )


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    lang = detect_lang(message.from_user.language_code if message.from_user else None)
    await message.answer(t(lang, "help_text"))


# --------------------------------------------------------------------------
# captcha + menu callbacks
# --------------------------------------------------------------------------
@router.callback_query(F.data == kb.CB_CAPTCHA)
async def captcha_ok(
    callback: CallbackQuery, settings: Settings, db: Database, conn: aiosqlite.Connection
) -> None:
    if callback.from_user is None:
        return
    message = _msg(callback)
    if message is None:
        return
    lang = await _lang_for(
        conn, db, callback.from_user.id, detect_lang(callback.from_user.language_code)
    )
    await db.set_verified(conn, callback.from_user.id)
    admin = _is_admin(settings, callback.from_user.id)
    await _edit(
        message,
        f"{t(lang, 'captcha_done')}\n\n{t(lang, 'menu')}",
        reply_markup=kb.main_kb(admin=admin, lang=lang),
    )
    await callback.answer()


@router.callback_query(F.data == kb.CB_STATUS)
async def menu_status(
    callback: CallbackQuery,
    settings: Settings,
    db: Database,
    conn: aiosqlite.Connection,
) -> None:
    if callback.from_user is None:
        return
    message = _msg(callback)
    if message is None:
        return
    lang = await _lang_for(conn, db, callback.from_user.id, "ru")
    await _edit(message, 
        await _render_status(db, settings, conn, lang), reply_markup=kb.status_kb()
    )
    await callback.answer()


@router.callback_query(F.data == kb.CB_TICKET)
async def menu_ticket(
    callback: CallbackQuery, state: FSMContext, db: Database, conn: aiosqlite.Connection
) -> None:
    message = _msg(callback)
    if message is None:
        return
    lang = "ru"
    if callback.from_user is not None:
        lang = await _lang_for(conn, db, callback.from_user.id, "ru")
    await state.clear()
    await _edit(
        message, t(lang, "choose_category"), reply_markup=kb.category_kb(lang=lang)
    )
    await callback.answer()


@router.callback_query(F.data == kb.CB_RNDLAB)
async def menu_rndlab(
    callback: CallbackQuery, db: Database, conn: aiosqlite.Connection
) -> None:
    """Second-level «Кейсы и R&D-стенд» hub."""
    message = _msg(callback)
    if message is None:
        return
    lang = "ru"
    if callback.from_user is not None:
        lang = await _lang_for(conn, db, callback.from_user.id, "ru")
    await _edit(message, t(lang, "rnd_hub_text"), reply_markup=kb.rnd_lab_kb(lang))
    await callback.answer()


@router.callback_query(F.data == kb.CB_SERVICES)
async def menu_services(
    callback: CallbackQuery, db: Database, conn: aiosqlite.Connection
) -> None:
    """Services & pricing screen."""
    message = _msg(callback)
    if message is None:
        return
    lang = "ru"
    if callback.from_user is not None:
        lang = await _lang_for(conn, db, callback.from_user.id, "ru")
    await _edit(message, t(lang, "services_text"), reply_markup=kb.back_kb())
    await callback.answer()


@router.callback_query(F.data == kb.CB_CASES)
async def menu_cases(
    callback: CallbackQuery, db: Database, conn: aiosqlite.Connection
) -> None:
    message = _msg(callback)
    if message is None:
        return
    lang = "ru"
    if callback.from_user is not None:
        lang = await _lang_for(conn, db, callback.from_user.id, "ru")
    # The Telegram-bots offering lives inside the cases screen: the main
    # menu stays compact, cases = "what I can do".
    await _edit(message, 
        f"{t(lang, 'cases_text')}\n\n{t(lang, 'tgbots_text')}",
        reply_markup=kb.back_kb(),
    )
    await callback.answer()


@router.callback_query(F.data == kb.CB_PROJECT)
async def menu_project(
    callback: CallbackQuery, db: Database, conn: aiosqlite.Connection
) -> None:
    message = _msg(callback)
    if message is None:
        return
    lang = "ru"
    if callback.from_user is not None:
        lang = await _lang_for(conn, db, callback.from_user.id, "ru")
    await _edit(message, 
        f"{t(lang, 'project_info')}\n{t(lang, 'project_link')}",
        reply_markup=kb.project_kb(),
    )
    await callback.answer()


@router.callback_query(F.data == kb.CB_HELP)
async def menu_help(
    callback: CallbackQuery, db: Database, conn: aiosqlite.Connection
) -> None:
    message = _msg(callback)
    if message is None:
        return
    lang = "ru"
    if callback.from_user is not None:
        lang = await _lang_for(conn, db, callback.from_user.id, "ru")
    await _edit(message, t(lang, "help_text"), reply_markup=kb.back_kb())
    await callback.answer()


@router.callback_query(F.data == kb.CB_LANG)
async def menu_lang(
    callback: CallbackQuery, settings: Settings, db: Database, conn: aiosqlite.Connection
) -> None:
    if callback.from_user is None:
        return
    message = _msg(callback)
    if message is None:
        return
    current = await _lang_for(conn, db, callback.from_user.id, "ru")
    new_lang = "en" if current == "ru" else "ru"
    await db.set_lang(conn, callback.from_user.id, new_lang)
    admin = _is_admin(settings, callback.from_user.id)
    await _edit(
        message,
        t(new_lang, "lang_set"),
        reply_markup=kb.main_kb(admin=admin, lang=new_lang),
    )
    await callback.answer()


@router.callback_query(F.data == kb.CB_BACK)
async def menu_back(
    callback: CallbackQuery,
    settings: Settings,
    db: Database,
    conn: aiosqlite.Connection,
    state: FSMContext,
) -> None:
    message = _msg(callback)
    if message is None:
        return
    lang = "ru"
    admin = False
    if callback.from_user is not None:
        lang = await _lang_for(conn, db, callback.from_user.id, "ru")
        admin = _is_admin(settings, callback.from_user.id)
    # Leaving any sub-screen must also leave an in-flight ticket/bugreport
    # FSM state; otherwise the next free-text message would silently create
    # a ticket the user no longer intended.
    await state.clear()
    await _edit(
        message, t(lang, "menu"), reply_markup=kb.main_kb(admin=admin, lang=lang)
    )
    await callback.answer()


# --------------------------------------------------------------------------
# «Мои заявки» — user-side ticket status
# --------------------------------------------------------------------------
def _my_ticket_status_label(lang: str, status: str) -> str:
    """Localized status label; unknown statuses fall through as-is."""
    if status in ("new", "in_progress", "waiting", "rejected"):
        return t(lang, f"st_{status}")
    return status


def _my_ticket_category(category: str) -> str:
    """Short bilingual-free category label for user-facing screens."""
    title = CATEGORY_TITLES.get(category, category)
    return title.split(" / ")[0]


@router.callback_query(F.data == kb.CB_MY_TICKETS)
async def menu_my_tickets(
    callback: CallbackQuery, db: Database, conn: aiosqlite.Connection
) -> None:
    """List the caller's own tickets, newest first, with current statuses."""
    message = _msg(callback)
    if message is None or callback.from_user is None:
        return
    lang = await _lang_for(conn, db, callback.from_user.id, "ru")
    tickets = await db.list_user_tickets(conn, callback.from_user.id)
    if not tickets:
        await _edit(message, t(lang, "my_tickets_empty"), reply_markup=kb.back_kb())
        await callback.answer()
        return
    rows: list[list[InlineKeyboardButton]] = []
    for tk in tickets:
        when = str(tk["created_at"])[:10]
        status = _my_ticket_status_label(lang, str(tk["status"]))
        rows.append(
            [
                InlineKeyboardButton(
                    text=(
                        f"#⃣{tk['id']} · {_my_ticket_category(str(tk['category']))}"
                        f" · {when} · {status}"
                    ),
                    callback_data=f"{kb.CB_MY_TICKET}{tk['id']}",
                )
            ]
        )
    rows.append([InlineKeyboardButton(text="⬅️ Назад / Back", callback_data=kb.CB_BACK)])
    await _edit(
        message,
        f"{t(lang, 'my_tickets_title')} · {len(tickets)}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await callback.answer()


@router.callback_query(F.data.startswith(kb.CB_MY_TICKET))
async def menu_my_ticket_detail(
    callback: CallbackQuery, db: Database, conn: aiosqlite.Connection
) -> None:
    """Full view of one of the caller's own tickets (ownership enforced)."""
    message = _msg(callback)
    if message is None or callback.from_user is None:
        return
    try:
        ticket_id = int((callback.data or "")[len(kb.CB_MY_TICKET):])
    except ValueError:
        await callback.answer()
        return
    tk = await db.get_ticket(conn, ticket_id)
    if tk is None or int(tk["user_id"]) != callback.from_user.id:
        await callback.answer("Не найдено / Not found", show_alert=True)
        return
    lang = await _lang_for(conn, db, callback.from_user.id, "ru")
    when = str(tk["created_at"])[:16].replace("T", " ")
    status = _my_ticket_status_label(lang, str(tk["status"]))
    body = escape(str(tk["text"]))[:3500]
    text = (
        f"{t(lang, 'my_tickets_title')}\n\n"
        f"🎫 #{ticket_id} · {_my_ticket_category(str(tk['category']))}\n"
        f"🕒 {when}\n"
        f"{t(lang, 'my_ticket_status', status=status)}\n\n"
        f"{body}"
    )
    markup = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📋 К списку / To list", callback_data=kb.CB_MY_TICKETS
                )
            ],
            [InlineKeyboardButton(text="⬅️ Назад / Back", callback_data=kb.CB_BACK)],
        ]
    )
    await _edit(message, text, reply_markup=markup)
    await callback.answer()


# --------------------------------------------------------------------------
# ticket flow
# --------------------------------------------------------------------------
@router.callback_query(F.data.startswith("cat:"))
async def choose_category(
    callback: CallbackQuery,
    state: FSMContext,
    db: Database,
    conn: aiosqlite.Connection,
) -> None:
    message = _msg(callback)
    data = callback.data
    if message is None or data is None:
        await callback.answer()
        return
    category = data.split(":", 1)[1]
    lang = "ru"
    if callback.from_user is not None:
        lang = await _lang_for(conn, db, callback.from_user.id, "ru")
    if category not in kb.CATEGORIES:
        # Stale category button from a pre-v2 menu (or a hand-crafted
        # callback): re-show the current picker instead of ignoring the tap.
        await callback.answer()
        await _edit(
            message, t(lang, "choose_category"), reply_markup=kb.category_kb(lang)
        )
        return
    await state.set_state(Ticket.waiting_description)
    await state.update_data(category=category)
    # Category-specific intro + prompt instead of a generic description ask.
    text = f"{t(lang, f'cat_{category}_intro')}\n\n{t(lang, f'cat_{category}_prompt')}"
    # Back button so a user who changes their mind mid-flow can leave the
    # FSM (menu_back clears state) without burning a daily ticket slot.
    await _edit(message, text, reply_markup=kb.back_kb())
    await callback.answer()


@router.callback_query(F.data == kb.CB_BUGREPORT)
async def bugreport_start(
    callback: CallbackQuery, state: FSMContext, db: Database, conn: aiosqlite.Connection
) -> None:
    message = _msg(callback)
    if message is None:
        return
    lang = "ru"
    if callback.from_user is not None:
        lang = await _lang_for(conn, db, callback.from_user.id, "ru")
    await state.set_state(Ticket.waiting_bugreport)
    await _edit(message, t(lang, "bugreport_prompt"), reply_markup=kb.back_kb())
    await callback.answer()


async def _create_ticket(
    message: Message,
    settings: Settings,
    db: Database,
    conn: aiosqlite.Connection,
    state: FSMContext,
    bot: Bot,
    category: str,
) -> None:
    if message.from_user is None or not message.text:
        # A non-text message (file/sticker/etc.) arrived while the ticket FSM
        # was active. Do not swallow it silently: ask for the text description.
        if message.from_user is not None:
            lang = await _lang_for(conn, db, message.from_user.id, "ru")
            await message.answer(t(lang, "ticket_need_text"))
        return
    user_id = message.from_user.id
    lang = await _lang_for(conn, db, user_id, "ru")

    if await db.tickets_today(conn, user_id) >= settings.tickets_per_day:
        admin = _is_admin(settings, message.chat.id)
        await message.answer(
            t(lang, "tickets_limit"), reply_markup=kb.main_kb(admin=admin, lang=lang)
        )
        await state.clear()
        return

    ticket_id = await db.add_ticket(conn, user_id, category, message.text)
    await send_ticket_card(
        bot,
        db,
        conn,
        settings,
        ticket_id=ticket_id,
        user_chat_id=user_id,
        username=message.from_user.username,
        first_name=message.from_user.first_name or "",
        category=category,
        text=message.text,
        lang=lang,
    )
    # No ticket number in the user-facing confirmation; the admin card
    # still carries the number internally. Return the author to the main
    # menu right away.
    admin = _is_admin(settings, message.chat.id)
    await message.answer(
        t(lang, "ticket_received"), reply_markup=kb.main_kb(admin=admin, lang=lang)
    )
    await state.clear()


@router.message(Ticket.waiting_description)
async def ticket_description(
    message: Message,
    settings: Settings,
    db: Database,
    conn: aiosqlite.Connection,
    state: FSMContext,
    bot: Bot,
) -> None:
    data = await state.get_data()
    category = str(data.get("category", "other"))
    await _create_ticket(message, settings, db, conn, state, bot, category)


@router.message(Ticket.waiting_bugreport)
async def ticket_bugreport(
    message: Message,
    settings: Settings,
    db: Database,
    conn: aiosqlite.Connection,
    state: FSMContext,
    bot: Bot,
) -> None:
    await _create_ticket(message, settings, db, conn, state, bot, "project")


# --------------------------------------------------------------------------
# incoming files (guard middleware rejects oversized/quota/type violations
# before this handler runs; here we only download allowed files)
# --------------------------------------------------------------------------
DOWNLOAD_DIR = Path("data/incoming")

_FILE_FIELDS = ("document", "photo", "video", "video_note", "voice", "audio", "animation")


def _file_payload(message: Message) -> tuple[str, str, int | None] | None:
    """(file_id, content_type, file_size) for the first file in the message."""
    for field in _FILE_FIELDS:
        obj = getattr(message, field, None)
        if obj is None:
            continue
        if field == "photo":
            obj = obj[-1]  # largest size
        return obj.file_id, field, obj.file_size
    return None


@router.message(F.document | F.photo | F.video | F.video_note | F.voice | F.audio | F.animation)
async def incoming_file(
    message: Message,
    settings: Settings,
    db: Database,
    conn: aiosqlite.Connection,
    bot: Bot,
) -> None:
    if message.from_user is None:
        return
    payload = _file_payload(message)
    if payload is None:
        return
    file_id, content_type, file_size = payload
    lang = await _lang_for(conn, db, message.from_user.id, "ru")

    # Defense in depth: the guard middleware already checked this, but a
    # direct invocation (tests, future refactor) must not bypass the caps.
    result = await check_incoming_file(message, conn)
    if not result.allowed:
        return

    try:
        path = await download_file(
            bot,
            file_id,
            DOWNLOAD_DIR,
            settings.max_incoming_bytes,
            db=conn,
            user_id=message.from_user.id,
            content_type=content_type,
        )
    except FileTooLargeError:
        await message.answer(
            t(
                lang,
                "file_too_large",
                max_mb=settings.max_incoming_bytes // (1024 * 1024),
                support_email=settings.support_email,
            )
        )
        return
    except Exception:
        log.exception("file_download_failed", file_id=file_id)
        await message.answer(t(lang, "file_download_failed"))
        return
    log.info("incoming_file_saved", path=str(path), size=file_size)
    await message.answer(t(lang, "file_received"))