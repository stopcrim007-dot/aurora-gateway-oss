"""Chunked streaming download of Telegram files with a hard byte cap.

Kept separate from handlers.py to avoid merge conflicts. The download is
resumable via HTTP Range headers, retried on 429/5xx, and guarded by a
module-level semaphore so at most 3 downloads run at once.
"""
from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING

import aiohttp
from aiogram import Bot

from .config import get_settings
from .incoming_files import record_incoming_file

if TYPE_CHECKING:
    import aiosqlite

logger = logging.getLogger(__name__)

_CHUNK = 12 * 1024
_RETRIABLE_STATUSES = frozenset({429, 500, 502, 503, 504})
_MAX_ATTEMPTS = 3
# Safe across event loops (no loop bound at creation time on CPython 3.10+).
_SEM = asyncio.Semaphore(3)


class DownloadError(Exception):
    """Any unrecoverable download failure."""


class FileTooLargeError(DownloadError):
    """Streamed bytes exceeded max_bytes — declared size lied."""


class _RetriableError(Exception):
    def __init__(self, status: int) -> None:
        super().__init__(f"retriable HTTP {status}")
        self.status = status


def build_file_url(bot: Bot, file_path: str) -> str:
    """Telegram file URL; routed through the PROXY_URL mirror when configured.

    The literal ``bot`` segment in ``/file/bot<TOKEN>/`` is mandatory.
    """
    settings = get_settings()
    base = (
        os.environ.get("TG_API_MIRROR_BASE", "https://tg-api.example.com")
        if settings.proxy_url
        else "https://api.telegram.org"
    )
    return f"{base}/file/bot{bot.token}/{file_path}"


async def download_file(
    bot: Bot,
    file_id: str,
    dest_dir: str | Path,
    max_bytes: int,
    *,
    db: aiosqlite.Connection | None = None,
    user_id: int = 0,
    content_type: str = "document",
) -> Path:
    """Download a Telegram file to ``dest_dir`` enforcing ``max_bytes``.

    On success optionally records the file for quota/retention tracking
    (requires ``db`` — an aiosqlite.Connection — plus ``user_id``).
    Any failure removes the partial file and raises.
    """
    tg_file = await bot.get_file(file_id)
    file_path = tg_file.file_path
    if not file_path:
        raise DownloadError(f"file {file_id} has no file_path")
    url = build_file_url(bot, file_path)

    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / Path(file_path).name

    async with _SEM:
        try:
            await _stream_download(url, path, max_bytes)
        except BaseException:
            path.unlink(missing_ok=True)
            raise

    size = path.stat().st_size
    if db is not None and user_id:
        await record_incoming_file(db, user_id, size, content_type, path)
    logger.info("file_downloaded path=%s size=%d", path, size)
    return path


async def _stream_download(url: str, path: Path, max_bytes: int) -> None:
    async with aiohttp.ClientSession() as session:
        offset = 0
        attempt = 0
        while True:
            headers = {}
            if offset:
                headers["Range"] = f"bytes={offset}-{offset + _CHUNK - 1}"
            try:
                async with session.get(url, headers=headers) as resp:
                    if resp.status in _RETRIABLE_STATUSES:
                        raise _RetriableError(resp.status)
                    resp.raise_for_status()
                    if resp.status == 200 and offset:
                        # Server ignored the Range header — restart from zero.
                        offset = 0
                    with path.open("r+b" if offset else "wb") as fh:
                        fh.seek(offset)
                        async for chunk in resp.content.iter_chunked(_CHUNK):
                            fh.write(chunk)
                            offset += len(chunk)
                            if offset > max_bytes:
                                raise FileTooLargeError(
                                    f"stream exceeded {max_bytes} bytes "
                                    f"(at {offset})"
                                )
                    return
            except _RetriableError as exc:
                attempt += 1
                if attempt >= _MAX_ATTEMPTS:
                    raise DownloadError(
                        f"download failed after {attempt} attempts "
                        f"(HTTP {exc.status})"
                    ) from exc
                await asyncio.sleep(attempt)  # 1s, then 2s