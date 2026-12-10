"""Incoming file restrictions: cap, quota, type whitelist, retention.

Enforcement layers:
1. Pre-check on metadata (file_size from update) — reject before download.
2. Streaming guard — abort if declared size lies or is unknown.
3. Per-user daily quota (MSK boundaries) — track bytes received.
4. Retention — delete files older than N days.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from aiogram.types import Message

from aurora_gateway.config import get_settings

if TYPE_CHECKING:
    import aiosqlite

logger = logging.getLogger(__name__)


@dataclass
class FileCheckResult:
    """Result of pre-download file validation."""
    allowed: bool
    reason: str | None = None  # key: file_too_large | quota_exceeded | type_not_allowed
    file_size: int | None = None
    content_type: str | None = None


def _extract_file_info(message: Message) -> tuple[str | None, int | None]:
    """Extract content type and file size from message.
    
    Returns (content_type, file_size) or (None, None) if no file.
    """
    if message.document:
        return "document", message.document.file_size
    if message.photo:
        # Telegram sends multiple sizes; take the largest (last in list).
        largest = message.photo[-1]
        return "photo", largest.file_size
    if message.video:
        return "video", message.video.file_size
    if message.video_note:
        return "video_note", message.video_note.file_size
    if message.voice:
        return "voice", message.voice.file_size
    if message.audio:
        return "audio", message.audio.file_size
    if message.animation:
        return "animation", message.animation.file_size
    # Telegram не имеет отдельного типа "archive", но document может быть архивом
    # (zip, rar, 7z, tar и т.д.) — они уже покрыты типом "document" выше.
    # Если нужно явно различать архивы, можно проверить mime_type document.
    return None, None


def _get_msk_day_start(dt: datetime | None = None) -> datetime:
    """Return start of current MSK day (00:00 MSK)."""
    if dt is None:
        dt = datetime.now()
    # MSK = UTC+3
    msk_offset = timedelta(hours=3)
    msk_now = dt + msk_offset
    msk_day_start = msk_now.replace(hour=0, minute=0, second=0, microsecond=0)
    return msk_day_start - msk_offset  # back to UTC


async def check_incoming_file(message: Message, db: aiosqlite.Connection) -> FileCheckResult:
    """Validate incoming file against all restrictions.
    
    Returns FileCheckResult with allowed=True if file passes all checks,
    or allowed=False with reason (localized key) if rejected.
    """
    settings = get_settings()
    content_type, file_size = _extract_file_info(message)
    
    # No file in message — allow (text, commands, etc.)
    if content_type is None:
        return FileCheckResult(allowed=True)
    
    # Layer 1: type whitelist
    if content_type not in settings.allowed_content_types:
        logger.info(f"File rejected: type '{content_type}' not in whitelist")
        return FileCheckResult(
            allowed=False,
            reason="type_not_allowed",
            content_type=content_type,
            file_size=file_size,
        )
    
    # Layer 2: file size cap (pre-check on metadata)
    if file_size is not None and file_size > settings.max_incoming_bytes:
        logger.info(
            f"File rejected: size {file_size} > cap {settings.max_incoming_bytes}"
        )
        return FileCheckResult(
            allowed=False,
            reason="file_too_large",
            content_type=content_type,
            file_size=file_size,
        )
    
    # Layer 3: per-user daily quota (MSK boundaries)
    user_id = message.from_user.id if message.from_user else 0
    quota_used = await _get_user_quota_used(db, user_id)
    quota_limit = settings.incoming_quota_per_day
    
    if quota_used + (file_size or 0) > quota_limit:
        logger.info(
            f"File rejected: quota {quota_used}+{file_size} > {quota_limit}"
        )
        return FileCheckResult(
            allowed=False,
            reason="quota_exceeded",
            content_type=content_type,
            file_size=file_size,
        )
    
    # All checks passed
    return FileCheckResult(
        allowed=True,
        content_type=content_type,
        file_size=file_size,
    )


async def _get_user_quota_used(db: aiosqlite.Connection, user_id: int) -> int:
    """Get bytes received by user today (MSK day)."""
    msk_day_start = _get_msk_day_start()
    async with db.execute(
        """
        SELECT COALESCE(SUM(file_size), 0)
        FROM incoming_files
        WHERE user_id = ? AND received_at >= ?
        """,
        (user_id, msk_day_start.isoformat()),
    ) as cursor:
        row = await cursor.fetchone()
        return row[0] if row else 0


async def record_incoming_file(
    db: aiosqlite.Connection,
    user_id: int,
    file_size: int,
    content_type: str,
    file_path: Path,
) -> None:
    """Record successful file download for quota tracking and retention."""
    await db.execute(
        """
        INSERT INTO incoming_files (user_id, file_size, content_type, file_path, received_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            user_id,
            file_size,
            content_type,
            str(file_path),
            datetime.now(UTC).replace(tzinfo=None).isoformat(),
        ),
    )
    await db.commit()


async def cleanup_old_files(db: aiosqlite.Connection) -> int:
    """Delete files older than retention_days. Returns count of deleted records."""
    settings = get_settings()
    cutoff_naive = datetime.now(UTC).replace(tzinfo=None)
    cutoff = cutoff_naive - timedelta(days=settings.incoming_retention_days)
    
    async with db.execute(
        """
        SELECT id, file_path FROM incoming_files WHERE received_at < ?
        """,
        (cutoff.isoformat(),),
    ) as cursor:
        rows = await cursor.fetchall()
    
    deleted = 0
    for _, file_path_str in rows:
        path = Path(file_path_str)
        try:
            await asyncio.to_thread(path.unlink)
            deleted += 1
        except FileNotFoundError:
            pass
        except OSError as exc:
            logger.warning(f"Failed to delete {path}: {exc}")
    
    if deleted:
        await db.execute(
            "DELETE FROM incoming_files WHERE received_at < ?",
            (cutoff.isoformat(),),
        )
        await db.commit()
    
    logger.info(f"Retention cleanup: deleted {deleted} old files")
    return deleted


def create_incoming_files_table_sql() -> str:
    """SQL to create incoming_files table for quota tracking."""
    return """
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
    """