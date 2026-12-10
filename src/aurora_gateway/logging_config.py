"""structlog configuration: JSON lines to stdout for production (systemd/journald)."""
from __future__ import annotations

import logging
import os
from typing import TextIO

import structlog

_DEFAULT_LEVEL = "INFO"
_LEVEL_ENV = "LOG_LEVEL"


def configure_logging(level: str | None = None, stream: TextIO | None = None) -> None:
    """Configure structlog to render JSON lines with ISO timestamps.

    Level resolution: explicit argument > LOG_LEVEL env var > INFO default.
    ``stream`` exists for tests; production logs go to stdout (journald).
    """
    resolved = (level or os.environ.get(_LEVEL_ENV) or _DEFAULT_LEVEL).upper()
    numeric_level = logging.getLevelNamesMapping().get(resolved, logging.INFO)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(numeric_level),
        logger_factory=structlog.PrintLoggerFactory(file=stream),
        # Re-resolve config on every call: tests reconfigure repeatedly and
        # module-level loggers must pick up the latest configuration.
        cache_logger_on_first_use=False,
    )