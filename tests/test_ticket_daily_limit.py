"""Daily ticket limit counts by Europe/Moscow day boundaries, not UTC."""
from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from aurora_gateway.db import Database

MSK = ZoneInfo("Europe/Moscow")


async def _insert_ticket(
    conn, user_id: int, category: str, text: str, created_at: str
) -> None:
    await conn.execute(
        "INSERT INTO tickets (user_id, category, text, status, created_at) "
        "VALUES (?, ?, ?, 'new', ?)",
        (user_id, category, text, created_at),
    )
    await conn.commit()


def test_msk_day_boundary_resets_limit(tmp_path: Path) -> None:
    """Yesterday 23:59 MSK and today 00:01 MSK are different days."""

    async def scenario() -> None:
        db = Database(tmp_path / "msk.db")
        conn = await db.open()
        try:
            # Stored in UTC (as production does): 23:59 MSK = 20:59 UTC.
            await _insert_ticket(
                conn, 1, "ai", "late yesterday",
                datetime(2026, 12, 7, 20, 59, tzinfo=ZoneInfo("UTC")).isoformat(),
            )
            now = datetime(2026, 12, 8, 12, 0, tzinfo=MSK)
            assert await db.tickets_today(conn, 1, now=now) == 0

            await _insert_ticket(
                conn, 1, "ai", "just after midnight",
                datetime(2026, 12, 8, 0, 1, tzinfo=MSK).astimezone(
                    ZoneInfo("UTC")
                ).isoformat(),
            )
            assert await db.tickets_today(conn, 1, now=now) == 1
        finally:
            await conn.close()

    asyncio.run(scenario())


def test_msk_early_morning_ticket_counts_today(tmp_path: Path) -> None:
    """02:30 MSK (still 'yesterday' in UTC) belongs to today's MSK quota."""

    async def scenario() -> None:
        db = Database(tmp_path / "early.db")
        conn = await db.open()
        try:
            # 02:30 MSK on 08.12.2026 == 23:30 UTC on 07.12.2026.
            await _insert_ticket(
                conn, 2, "net", "early morning",
                datetime(2026, 12, 7, 23, 30, tzinfo=ZoneInfo("UTC")).isoformat(),
            )
            now = datetime(2026, 12, 8, 9, 0, tzinfo=MSK)
            # Old UTC-based logic would have counted this as "yesterday".
            assert await db.tickets_today(conn, 2, now=now) == 1
        finally:
            await conn.close()

    asyncio.run(scenario())


def test_tickets_today_defaults_to_real_now(tmp_path: Path) -> None:
    """With now=None the count uses the real current time (regression guard)."""

    async def scenario() -> None:
        db = Database(tmp_path / "default.db")
        conn = await db.open()
        try:
            await db.ensure_user(conn, 3, "ru")
            await db.add_ticket(conn, 3, "other", "fresh")
            # add_ticket stamps with real now -> always within today.
            assert await db.tickets_today(conn, 3) == 1
            # A ticket from long ago must not be counted.
            await _insert_ticket(
                conn, 3, "other", "old",
                datetime(2020, 1, 1, 12, 0, tzinfo=ZoneInfo("UTC")).isoformat(),
            )
            assert await db.tickets_today(conn, 3) == 1
        finally:
            await conn.close()

    asyncio.run(scenario())
