"""Entrypoint: Telegram long-polling + loopback HTTP API in one event loop."""
from __future__ import annotations

import asyncio
import signal

import aiosqlite
import structlog
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, ErrorEvent
from aiohttp import web

from .bot import admin as admin_router
from .bot import handlers
from .bot.middleware import (
    CaptchaMiddleware,
    DialogRelayMiddleware,
    IncomingFileGuardMiddleware,
    RateLimitMiddleware,
)
from .config import Settings, get_settings
from .db import Database
from .incoming_files import cleanup_old_files
from .logging_config import configure_logging
from .web.api import create_app

log = structlog.get_logger()


def build_bot(settings: Settings) -> Bot:
    """Construct the Bot, routing Telegram traffic through PROXY_URL when set.

    If ``settings.proxy_url`` is None the default direct aiohttp session is
    used (previous behavior). Verified against aiogram 3.34: AiohttpSession
    accepts a proxy URL string and switches to ProxyConnector (needs the
    optional aiohttp-socks dependency).
    """
    session = AiohttpSession(proxy=settings.proxy_url) if settings.proxy_url else None
    return Bot(
        settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        session=session,
    )


def polling_task_crashed(task: asyncio.Task[None]) -> BaseException | None:
    """Return the exception that killed the polling task, or None.

    A cancelled or still-running task is not a crash. Pure helper so the
    done-callback logic stays unit-testable without a real Dispatcher.
    """
    if not task.done() or task.cancelled():
        return None
    return task.exception()


async def handle_error(event: ErrorEvent) -> bool:
    """aiogram errors-handler: log the failed update and mark the error handled.

    aiogram 3.x semantics (verified against 3.34): ErrorsMiddleware propagates
    to the ``error`` observer and any response that is not UNHANDLED (here:
    True) counts as handled, so the exception stops there and is only logged.
    """
    log.error(
        "update_processing_error",
        update_id=event.update.update_id,
        error_type=type(event.exception).__name__,
        exc_info=event.exception,
    )
    return True


async def retention_loop(conn: aiosqlite.Connection) -> None:
    """Background task: purge incoming files older than the retention window.

    Runs once per 24 hours; exceptions are logged and the loop continues so
    one bad cleanup pass never kills retention.
    """
    while True:
        await asyncio.sleep(24 * 3600)
        try:
            deleted = await cleanup_old_files(conn)
            if deleted:
                log.info("retention_cleanup", deleted=deleted)
        except Exception as exc:
            log.error("retention_cleanup_failed", error_type=type(exc).__name__, exc_info=exc)


async def main() -> None:
    configure_logging()
    settings: Settings = get_settings()
    if not settings.bot_token:
        raise SystemExit("BOT_TOKEN is not set — fill .env (see .env.example)")
    if not settings.admin_configured:
        log.warning("admin_not_configured", hint="set ADMIN_CHAT_ID to deliver ticket cards")
    if not settings.node_token_configured:
        log.warning("node_token_not_configured", hint="/heartbeat and /notify will return 503")

    db = Database(settings.db_path)
    conn = await db.open()

    bot = build_bot(settings)
    dp = Dispatcher(storage=MemoryStorage())
    dp.workflow_data.update(settings=settings, db=db, conn=conn)

    # Rate limit is the outermost gate; captcha only guards plain user text.
    # DialogRelay sits after captcha (dialog partners are verified) and only
    # touches text messages from the single active dialog partner.
    dp.message.middleware(RateLimitMiddleware(settings))
    dp.message.middleware(CaptchaMiddleware(settings))
    dp.message.middleware(DialogRelayMiddleware(settings))
    dp.message.middleware(IncomingFileGuardMiddleware(settings))
    dp.callback_query.middleware(RateLimitMiddleware(settings))

    dp.include_router(handlers.router)
    dp.include_router(admin_router.router)
    dp.errors.register(handle_error)

    # Loopback-only HTTP API.
    app = create_app(settings, db, conn, bot)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", settings.port)
    await site.start()
    log.info("http_listening", addr=f"127.0.0.1:{settings.port}")

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    polling = asyncio.create_task(dp.start_polling(bot, handle_signals=False))
    retention = asyncio.create_task(retention_loop(conn))

    def on_polling_done(task: asyncio.Task[None]) -> None:
        # If polling died on its own, the HTTP server would stay healthy while
        # Telegram intake is dead. Log it and trigger graceful shutdown so the
        # process exits and systemd (Restart=always) brings it back.
        crash = polling_task_crashed(task)
        if crash is not None:
            log.error("polling_task_crashed", error_type=type(crash).__name__, exc_info=crash)
            stop.set()

    polling.add_done_callback(on_polling_done)

    # Surface the main commands in the Telegram UI (the "commands" button).
    # A failure here must never block polling startup.
    try:
        await bot.set_my_commands(
            [
                BotCommand(command="start", description="Главное меню / Main menu"),
                BotCommand(command="status", description="Статус GPU-ноды / GPU status"),
                BotCommand(command="help", description="Список команд / Command list"),
            ]
        )
    except Exception:
        log.warning("set_my_commands_failed", exc_info=True)

    log.info("aurora_started", version="0.1.0")
    await stop.wait()

    log.info("shutting_down")
    polling.cancel()
    retention.cancel()
    await runner.cleanup()
    await conn.close()
    await bot.session.close()


def run() -> None:
    asyncio.run(main())


if __name__ == "__main__":
    run()