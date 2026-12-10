"""Reliability tests: JSON logging config and polling crash detection."""
from __future__ import annotations

import asyncio
import io
import json

import pytest

from aurora_gateway.logging_config import configure_logging
from aurora_gateway.main import handle_error, polling_task_crashed


# -- configure_logging -------------------------------------------------------
def test_configure_logging_renders_json_lines() -> None:
    buf = io.StringIO()
    configure_logging(stream=buf)
    import structlog

    logger = structlog.get_logger().bind(component="test")
    logger.info("hello", ticket_id=42)
    logger.warning("careful")

    lines = [json.loads(line) for line in buf.getvalue().splitlines()]
    assert len(lines) == 2
    assert lines[0]["event"] == "hello"
    assert lines[0]["level"] == "info"
    assert lines[0]["ticket_id"] == 42
    assert lines[0]["component"] == "test"
    assert "timestamp" in lines[0]
    # ISO timestamp sanity: contains date separator and 'T'.
    assert "T" in lines[0]["timestamp"]
    assert lines[1]["event"] == "careful"
    assert lines[1]["level"] == "warning"


def test_configure_logging_renders_exception_as_json() -> None:
    buf = io.StringIO()
    configure_logging(stream=buf)
    import structlog

    logger = structlog.get_logger()
    try:
        raise ValueError("boom")
    except ValueError as exc:
        logger.error("failed", exc_info=exc, error_type=type(exc).__name__)

    record = json.loads(buf.getvalue())
    assert record["level"] == "error"
    assert record["error_type"] == "ValueError"
    assert "ValueError: boom" in record["exception"]


def test_configure_logging_level_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    buf = io.StringIO()
    monkeypatch.setenv("LOG_LEVEL", "ERROR")
    configure_logging(stream=buf)
    import structlog

    logger = structlog.get_logger()
    logger.info("invisible")
    logger.error("visible")

    lines = [json.loads(line) for line in buf.getvalue().splitlines()]
    assert [rec["event"] for rec in lines] == ["visible"]


def test_configure_logging_explicit_level_wins_over_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    buf = io.StringIO()
    monkeypatch.setenv("LOG_LEVEL", "ERROR")
    configure_logging(level="DEBUG", stream=buf)
    import structlog

    structlog.get_logger().debug("visible")
    lines = [json.loads(line) for line in buf.getvalue().splitlines()]
    assert [rec["event"] for rec in lines] == ["visible"]


def test_default_level_is_info(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    buf = io.StringIO()
    configure_logging(stream=buf)
    import structlog

    structlog.get_logger().info("shown")
    assert json.loads(buf.getvalue())["event"] == "shown"


# -- polling crash detection --------------------------------------------------
def test_polling_task_crashed_detects_exception() -> None:
    async def scenario() -> None:
        async def boom() -> None:
            raise RuntimeError("polling died")

        task = asyncio.create_task(boom())
        await asyncio.sleep(0)  # let the task run and fail
        crash = polling_task_crashed(task)
        assert isinstance(crash, RuntimeError)
        assert str(crash) == "polling died"

    asyncio.run(scenario())


def test_polling_task_crashed_ignores_clean_completion() -> None:
    async def scenario() -> None:
        task = asyncio.create_task(asyncio.sleep(0))
        await task
        assert polling_task_crashed(task) is None

    asyncio.run(scenario())


def test_polling_task_crashed_ignores_cancellation() -> None:
    async def scenario() -> None:
        task = asyncio.create_task(asyncio.sleep(60))
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        assert polling_task_crashed(task) is None

    asyncio.run(scenario())


def test_polling_task_crashed_ignores_running_task() -> None:
    async def scenario() -> None:
        task = asyncio.create_task(asyncio.sleep(60))
        assert polling_task_crashed(task) is None
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(scenario())


def test_done_callback_sets_stop_on_crash() -> None:
    """End-to-end-ish: a crashing task triggers the stop event via the callback."""
    async def scenario() -> None:
        stop = asyncio.Event()

        async def boom() -> None:
            raise RuntimeError("dead")

        async def on_done(task: asyncio.Task) -> None:
            crash = polling_task_crashed(task)
            if crash is not None:
                stop.set()

        task = asyncio.create_task(boom())
        task.add_done_callback(lambda t: asyncio.ensure_future(on_done(t)))
        await asyncio.sleep(0.05)
        assert stop.is_set()

    asyncio.run(scenario())


# -- errors handler ------------------------------------------------------------
def test_handle_error_returns_true_and_swallows() -> None:
    from aiogram.types import ErrorEvent, Update

    event = ErrorEvent(update=Update(update_id=7), exception=ValueError("bad update"))
    result = asyncio.run(handle_error(event))
    assert result is True


def test_handle_error_is_registered_as_aiogram_error_observer() -> None:
    """aiogram 3.34: `error` observer exists and accepts our handler signature."""
    from aiogram import Dispatcher

    dp = Dispatcher()
    dp.errors.register(handle_error)
    assert any(h.callback is handle_error for h in dp.errors.handlers)