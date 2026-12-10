"""SQLite (WAL) storage: users, tickets, admin reply mapping, node state."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import aiosqlite

from .models import HeartbeatPayload

MSK = ZoneInfo("Europe/Moscow")

# Ticket lifecycle: admin moves tickets through these.
TICKET_STATUSES = ("new", "in_progress", "waiting", "rejected")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    chat_id    INTEGER PRIMARY KEY,
    lang       TEXT    NOT NULL DEFAULT 'ru',
    verified   INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL
);
CREATE TABLE IF NOT EXISTS tickets (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    category   TEXT    NOT NULL,
    text       TEXT    NOT NULL,
    status     TEXT    NOT NULL DEFAULT 'new',
    created_at TEXT    NOT NULL
);
CREATE TABLE IF NOT EXISTS admin_map (
    admin_msg_id INTEGER PRIMARY KEY,
    user_chat_id INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS node_state (
    node_id      TEXT PRIMARY KEY,
    ts           TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS incoming_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    file_size INTEGER NOT NULL,
    content_type TEXT NOT NULL,
    file_path TEXT NOT NULL,
    received_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_incoming_files_user_day
    ON incoming_files (user_id, received_at);
CREATE TABLE IF NOT EXISTS admin_dialog (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    ticket_id   INTEGER NOT NULL,
    user_chat_id INTEGER NOT NULL,
    opened_at   TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat()


class Database:
    """Thin async wrapper over a single shared aiosqlite connection."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)

    async def open(self) -> aiosqlite.Connection:
        conn = await aiosqlite.connect(self._path)
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA journal_mode=WAL")
        await conn.executescript(SCHEMA)
        await conn.commit()
        return conn

    # -- users ---------------------------------------------------------
    async def ensure_user(self, conn: aiosqlite.Connection, chat_id: int, lang: str) -> None:
        # DO NOTHING on conflict: a returning user's explicitly chosen language
        # (via the Language button) must survive /start. Only new users get the
        # client-detected language.
        await conn.execute(
            "INSERT INTO users (chat_id, lang, verified, created_at) VALUES (?, ?, 0, ?) "
            "ON CONFLICT(chat_id) DO NOTHING",
            (chat_id, lang, _now()),
        )
        await conn.commit()

    async def is_verified(self, conn: aiosqlite.Connection, chat_id: int) -> bool:
        async with conn.execute(
            "SELECT verified FROM users WHERE chat_id = ?", (chat_id,)
        ) as cur:
            row = await cur.fetchone()
        return bool(row and row["verified"])

    async def set_verified(self, conn: aiosqlite.Connection, chat_id: int) -> None:
        await conn.execute("UPDATE users SET verified = 1 WHERE chat_id = ?", (chat_id,))
        await conn.commit()

    async def get_lang(self, conn: aiosqlite.Connection, chat_id: int) -> str | None:
        async with conn.execute(
            "SELECT lang FROM users WHERE chat_id = ?", (chat_id,)
        ) as cur:
            row = await cur.fetchone()
        return str(row["lang"]) if row else None

    async def set_lang(self, conn: aiosqlite.Connection, chat_id: int, lang: str) -> None:
        await conn.execute("UPDATE users SET lang = ? WHERE chat_id = ?", (lang, chat_id))
        await conn.commit()

    # -- tickets -------------------------------------------------------
    async def add_ticket(
        self, conn: aiosqlite.Connection, user_id: int, category: str, text: str
    ) -> int:
        cur = await conn.execute(
            "INSERT INTO tickets (user_id, category, text, status, created_at) "
            "VALUES (?, ?, ?, 'new', ?)",
            (user_id, category, text, _now()),
        )
        await conn.commit()
        assert cur.lastrowid is not None
        return int(cur.lastrowid)

    async def tickets_today(
        self,
        conn: aiosqlite.Connection,
        user_id: int,
        now: datetime | None = None,
    ) -> int:
        """Count tickets created since the start of the current day in MSK.

        ``now`` is injectable for deterministic tests; by default the current
        Europe/Moscow time is used, so the daily limit resets at 00:00 MSK.
        """
        now = now or datetime.now(MSK)
        day_start = (
            now.astimezone(MSK).replace(hour=0, minute=0, second=0, microsecond=0)
        )
        async with conn.execute(
            "SELECT created_at FROM tickets WHERE user_id = ?", (user_id,)
        ) as cur:
            rows = await cur.fetchall()
        return sum(
            1 for row in rows if parse_ts(str(row["created_at"])) >= day_start
        )

    # -- admin reply mapping -------------------------------------------
    async def map_admin_reply(
        self, conn: aiosqlite.Connection, admin_msg_id: int, user_chat_id: int
    ) -> None:
        await conn.execute(
            "INSERT OR REPLACE INTO admin_map (admin_msg_id, user_chat_id) VALUES (?, ?)",
            (admin_msg_id, user_chat_id),
        )
        await conn.commit()

    async def user_for_admin_msg(
        self, conn: aiosqlite.Connection, admin_msg_id: int
    ) -> int | None:
        async with conn.execute(
            "SELECT user_chat_id FROM admin_map WHERE admin_msg_id = ?", (admin_msg_id,)
        ) as cur:
            row = await cur.fetchone()
        return int(row["user_chat_id"]) if row else None

    # -- tickets & admin dialog ---------------------------------------
    async def get_ticket(
        self, conn: aiosqlite.Connection, ticket_id: int
    ) -> dict[str, Any] | None:
        async with conn.execute(
            "SELECT id, user_id, category, text, status, created_at "
            "FROM tickets WHERE id = ?",
            (ticket_id,),
        ) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    async def list_tickets(
        self, conn: aiosqlite.Connection, limit: int = 20
    ) -> list[dict[str, Any]]:
        """Newest-first ticket rows for the admin list view."""
        async with conn.execute(
            "SELECT id, user_id, category, text, status, created_at "
            "FROM tickets ORDER BY id DESC LIMIT ?",
            (limit,),
        ) as cur:
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    async def list_user_tickets(
        self, conn: aiosqlite.Connection, user_id: int, limit: int = 20
    ) -> list[dict[str, Any]]:
        """Newest-first tickets of one user (the «Мои заявки» screen)."""
        async with conn.execute(
            "SELECT id, user_id, category, text, status, created_at "
            "FROM tickets WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (user_id, limit),
        ) as cur:
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    async def set_ticket_status(
        self, conn: aiosqlite.Connection, ticket_id: int, status: str
    ) -> bool:
        """Move a ticket to ``status``. Returns False for unknown status."""
        if status not in TICKET_STATUSES:
            return False
        await conn.execute(
            "UPDATE tickets SET status = ? WHERE id = ?", (status, ticket_id)
        )
        await conn.commit()
        return True

    async def delete_ticket(self, conn: aiosqlite.Connection, ticket_id: int) -> bool:
        """Hard-delete a ticket row. Returns False when no such ticket exists.

        Closes the active admin dialog when it targets this ticket, so the
        relay can't keep pointing at a deleted request. Deleting a ticket also
        frees the author's daily quota (``tickets_today`` counts table rows).
        """
        async with conn.execute(
            "SELECT 1 FROM tickets WHERE id = ?", (ticket_id,)
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return False
        await conn.execute("DELETE FROM tickets WHERE id = ?", (ticket_id,))
        await conn.execute(
            "DELETE FROM admin_dialog WHERE id = 1 AND ticket_id = ?", (ticket_id,)
        )
        await conn.commit()
        return True

    async def open_admin_dialog(
        self, conn: aiosqlite.Connection, ticket_id: int, user_chat_id: int
    ) -> None:
        """Open (or replace) the single active admin<->user dialog."""
        await conn.execute(
            "INSERT OR REPLACE INTO admin_dialog (id, ticket_id, user_chat_id, opened_at) "
            "VALUES (1, ?, ?, ?)",
            (ticket_id, user_chat_id, _now()),
        )
        await conn.commit()

    async def get_active_dialog(
        self, conn: aiosqlite.Connection
    ) -> dict[str, Any] | None:
        async with conn.execute(
            "SELECT ticket_id, user_chat_id, opened_at FROM admin_dialog WHERE id = 1"
        ) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    async def close_admin_dialog(self, conn: aiosqlite.Connection) -> None:
        await conn.execute("DELETE FROM admin_dialog WHERE id = 1")
        await conn.commit()

    async def dialog_partner_for(
        self, conn: aiosqlite.Connection, user_chat_id: int
    ) -> bool:
        """True when ``user_chat_id`` is the partner of the active dialog."""
        async with conn.execute(
            "SELECT 1 FROM admin_dialog WHERE id = 1 AND user_chat_id = ?",
            (user_chat_id,),
        ) as cur:
            row = await cur.fetchone()
        return row is not None

    # -- node state ----------------------------------------------------
    async def save_heartbeat(
        self, conn: aiosqlite.Connection, payload: HeartbeatPayload
    ) -> None:
        await conn.execute(
            "INSERT OR REPLACE INTO node_state (node_id, ts, payload_json) VALUES (?, ?, ?)",
            (payload.node_id, payload.ts, json.dumps(payload.model_dump())),
        )
        await conn.commit()

    async def latest_heartbeat(
        self, conn: aiosqlite.Connection
    ) -> HeartbeatPayload | None:
        async with conn.execute(
            "SELECT payload_json FROM node_state ORDER BY ts DESC LIMIT 1"
        ) as cur:
            row = await cur.fetchone()
        if not row:
            return None
        data: dict[str, Any] = json.loads(row["payload_json"])
        return HeartbeatPayload.model_validate(data)


def parse_ts(ts: str) -> datetime:
    """Parse an ISO-8601 timestamp leniently (handles trailing 'Z')."""
    normalized = ts.replace("Z", "+00:00")
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt


def heartbeat_age_s(payload: HeartbeatPayload, now: datetime | None = None) -> float:
    """Seconds elapsed since the heartbeat timestamp."""
    now = now or datetime.now(UTC)
    return (now - parse_ts(payload.ts)).total_seconds()