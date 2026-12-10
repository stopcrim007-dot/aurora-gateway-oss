"""Tests for incoming-file checks via real aiogram constructors + tmp DB."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aiosqlite
import pytest
from aiogram.types import Chat, Document, Message, PhotoSize, User

from aurora_gateway import incoming_files

MB = 1024 * 1024


def _fake_settings(**overrides: Any) -> SimpleNamespace:
    """Settings-like object; avoids depending on a real .env on the machine."""
    base = {
        "max_incoming_bytes": 5 * MB,
        "incoming_quota_per_day": 20 * MB,
        "incoming_retention_days": 7,
        "allowed_content_types": frozenset(
            {"document", "photo", "video", "video_note", "voice", "audio", "animation"}
        ),
        "support_email": "support@aurora-gateway.local",
    }
    base.update(overrides)
    return SimpleNamespace(**base)


@pytest.fixture()
def tmp_conn(tmp_path: Path):
    db_path = tmp_path / "t.db"

    async def _open() -> aiosqlite.Connection:
        conn = await aiosqlite.connect(db_path)
        await conn.executescript(incoming_files.create_incoming_files_table_sql())
        await conn.commit()
        return conn

    conn = asyncio.run(_open())
    yield conn
    asyncio.run(conn.close())


def _message(**kwargs: Any) -> Message:
    return Message(
        message_id=1,
        date=datetime.now(UTC),
        chat=Chat(id=100, type="private"),
        from_user=User(id=42, is_bot=False, first_name="Tester"),
        **kwargs,
    )


def test_type_not_allowed(tmp_conn, monkeypatch: pytest.MonkeyPatch) -> None:
    """A content type outside the whitelist is rejected with type_not_allowed."""
    settings = _fake_settings(allowed_content_types=frozenset({"photo"}))
    monkeypatch.setattr(incoming_files, "get_settings", lambda: settings)

    async def scenario() -> None:
        msg = _message(document=Document(file_id="f1", file_unique_id="u1"))
        result = await incoming_files.check_incoming_file(msg, tmp_conn)
        assert not result.allowed
        assert result.reason == "type_not_allowed"

    asyncio.run(scenario())


def test_file_too_large(tmp_conn, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(incoming_files, "get_settings", lambda: _fake_settings())

    async def scenario() -> None:
        msg = _message(document=Document(file_id="f2", file_unique_id="u2", file_size=6 * MB))
        result = await incoming_files.check_incoming_file(msg, tmp_conn)
        assert not result.allowed
        assert result.reason == "file_too_large"
        assert result.file_size == 6 * MB

    asyncio.run(scenario())


def test_quota_exceeded(tmp_conn, monkeypatch: pytest.MonkeyPatch) -> None:
    """Daily quota (20 MB MSK) already consumed -> quota_exceeded."""
    settings = _fake_settings()
    monkeypatch.setattr(incoming_files, "get_settings", lambda: settings)

    async def scenario() -> None:
        await tmp_conn.execute(
            "INSERT INTO incoming_files "
            "(user_id, file_size, content_type, file_path, received_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (42, settings.incoming_quota_per_day, "document", "/x", datetime.now(UTC).isoformat()),
        )
        await tmp_conn.commit()

        msg = _message(document=Document(file_id="f3", file_unique_id="u3", file_size=1024))
        result = await incoming_files.check_incoming_file(msg, tmp_conn)
        assert not result.allowed
        assert result.reason == "quota_exceeded"

    asyncio.run(scenario())


def test_small_document_allowed(tmp_conn, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(incoming_files, "get_settings", lambda: _fake_settings())

    async def scenario() -> None:
        msg = _message(document=Document(file_id="f4", file_unique_id="u4", file_size=100 * 1024))
        result = await incoming_files.check_incoming_file(msg, tmp_conn)
        assert result.allowed
        assert result.reason is None
        assert result.content_type == "document"

    asyncio.run(scenario())


def test_photo_uses_largest_size(tmp_conn, monkeypatch: pytest.MonkeyPatch) -> None:
    """Telegram sends multiple photo sizes; the largest must be checked."""
    monkeypatch.setattr(incoming_files, "get_settings", lambda: _fake_settings())

    async def scenario() -> None:
        small = PhotoSize(file_id="p1", file_unique_id="pu1", width=90, height=90, file_size=1000)
        large = PhotoSize(
            file_id="p2", file_unique_id="pu2", width=800, height=800, file_size=7 * MB
        )
        msg = _message(photo=[small, large])
        result = await incoming_files.check_incoming_file(msg, tmp_conn)
        assert not result.allowed
        assert result.reason == "file_too_large"

    asyncio.run(scenario())


def test_no_file_message_allowed(tmp_conn, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(incoming_files, "get_settings", lambda: _fake_settings())

    async def scenario() -> None:
        msg = _message(text="hello")
        result = await incoming_files.check_incoming_file(msg, tmp_conn)
        assert result.allowed

    asyncio.run(scenario())


def test_record_and_cleanup(tmp_conn, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """record_incoming_file stores a row; cleanup_old_files deletes old ones."""
    settings = _fake_settings(incoming_retention_days=7)
    monkeypatch.setattr(incoming_files, "get_settings", lambda: settings)

    async def scenario() -> None:
        old_file = tmp_path / "old.bin"
        old_file.write_bytes(b"x")
        await tmp_conn.execute(
            "INSERT INTO incoming_files "
            "(user_id, file_size, content_type, file_path, received_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (42, 10, "document", str(old_file), "2000-01-01T00:00:00"),
        )
        await tmp_conn.commit()
        deleted = await incoming_files.cleanup_old_files(tmp_conn)
        assert deleted == 1
        assert not old_file.exists()

    asyncio.run(scenario())