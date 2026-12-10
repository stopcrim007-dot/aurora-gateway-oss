"""Inline keyboards for the Aurora bot (B2B v2 navigation).

Callback-data constants are the single source of truth shared with the
handlers and the test-suite. Button labels are localized through ``locales.t``
so the menu follows the user's language; the sub-screen keyboards that stay
bilingual keep their hardcoded "RU / EN" labels on purpose.
"""
from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from ..locales import t

# Callback-data constants (single source of truth).
CB_CAPTCHA = "captcha:ok"
CB_STATUS = "menu:status"
CB_TICKET = "menu:ticket"
CB_MY_TICKETS = "menu:mytickets"
CB_MY_TICKET = "myTk:"
CB_CASES = "menu:cases"
CB_RNDLAB = "menu:rndlab"  # v2: second-level hub «Кейсы и R&D-стенд»
CB_SERVICES = "menu:services"  # v2: services & pricing screen
CB_PROJECT = "menu:project"
CB_HELP = "menu:help"
CB_LANG = "menu:lang"
CB_BACK = "menu:back"
CB_BUGREPORT = "ticket:bug"
# Opens the admin ticket list. Mirrors admin.LIST_CB on purpose (the admin
# module owns the list screen); tests/test_admin_panel.py asserts the parity
# so the two can never drift apart silently.
CB_ADMIN_PANEL = "admTkList"

# v2 B2B ticket categories (business-oriented wording).
CATEGORIES = ("bot", "migrate", "parsing", "ai_other")

# Public GitHub profile linked from the R&D hub.
GITHUB_URL = "https://github.com"


def captcha_kb() -> InlineKeyboardMarkup:
    """Captcha gate keyboard (shown once before the bot becomes usable)."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Я не робот / I'm not a robot", callback_data=CB_CAPTCHA
                )
            ]
        ]
    )


def main_kb(admin: bool = False, lang: str = "ru") -> InlineKeyboardMarkup:
    """Main menu (B2B v2): the offer leads, engineering lives one level down.

    The «Команды» button is kept for convenience even though the v2
    wireframe omits it. GPU telemetry, the showcase project and the cases
    moved to the second-level R&D hub (:func:`rnd_lab_kb`). There is
    deliberately no Back button here — this is the top level.
    """
    rows: list[list[InlineKeyboardButton]] = []
    if admin:
        rows.append(
            [
                InlineKeyboardButton(
                    text="🛠 Админ-панель / Admin panel", callback_data=CB_ADMIN_PANEL
                )
            ]
        )
    rows.append(
        [InlineKeyboardButton(text=t(lang, "btn_new_ticket"), callback_data=CB_TICKET)]
    )
    rows.append(
        [
            InlineKeyboardButton(text=t(lang, "btn_services"), callback_data=CB_SERVICES),
            InlineKeyboardButton(
                text=t(lang, "btn_my_tickets"), callback_data=CB_MY_TICKETS
            ),
        ]
    )
    rows.append(
        [InlineKeyboardButton(text=t(lang, "btn_rnd_lab"), callback_data=CB_RNDLAB)]
    )
    rows.append(
        [InlineKeyboardButton(text=t(lang, "btn_commands"), callback_data=CB_HELP)]
    )
    rows.append(
        [InlineKeyboardButton(text=t(lang, "btn_lang"), callback_data=CB_LANG)]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def rnd_lab_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """Second-level hub: GPU telemetry, cases, showcase project, open source."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=t(lang, "btn_gpu_status"), callback_data=CB_STATUS)],
            [InlineKeyboardButton(text=t(lang, "btn_cases"), callback_data=CB_CASES)],
            [InlineKeyboardButton(text=t(lang, "btn_project"), callback_data=CB_PROJECT)],
            [InlineKeyboardButton(text=t(lang, "btn_github"), url=GITHUB_URL)],
            [InlineKeyboardButton(text=t(lang, "btn_back_main"), callback_data=CB_BACK)],
        ]
    )


def category_kb(lang: str = "ru") -> InlineKeyboardMarkup:
    """B2B ticket category picker (business wording)."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=t(lang, "cat_bot"), callback_data="cat:bot")],
            [InlineKeyboardButton(text=t(lang, "cat_migrate"), callback_data="cat:migrate")],
            [InlineKeyboardButton(text=t(lang, "cat_parsing"), callback_data="cat:parsing")],
            [InlineKeyboardButton(text=t(lang, "cat_ai_other"), callback_data="cat:ai_other")],
            [InlineKeyboardButton(text=t(lang, "back"), callback_data=CB_BACK)],
        ]
    )


def back_kb() -> InlineKeyboardMarkup:
    """Single Back button: attach to any sub-screen or in-flow prompt."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад / Back", callback_data=CB_BACK)]
        ]
    )


def cases_kb() -> InlineKeyboardMarkup:
    """Keyboard for the cases screen (Back to main menu)."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад / Back", callback_data=CB_BACK)]
        ]
    )


def status_kb() -> InlineKeyboardMarkup:
    """Sub-screen keyboard for the GPU status view (Back to main menu)."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад / Back", callback_data=CB_BACK)]
        ]
    )


def project_kb() -> InlineKeyboardMarkup:
    """Keyboard for the showcase project screen (bug report + Back)."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🐞 Баг / отзыв / bug / feedback", callback_data=CB_BUGREPORT
                )
            ],
            [InlineKeyboardButton(text="⬅️ Назад / Back", callback_data=CB_BACK)],
        ]
    )