"""Console logging with task-local request and run IDs."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from logging.config import dictConfig
from threading import Lock
from typing import TypedDict, Unpack

from app.core.config import get_settings


class LogContext(TypedDict, total=False):
    request_id: str | None
    run_id: str | None


_context: ContextVar[LogContext | None] = ContextVar("log_context", default=None)
_setup_lock = Lock()
_configured = False


def bind_log_context(**kwargs: Unpack[LogContext]) -> None:
    """Update logging context in the current task."""
    _context.set({**(_context.get() or {}), **kwargs})


@contextmanager
def log_context(**kwargs: Unpack[LogContext]) -> Iterator[None]:
    """Bind logging context and restore it on exit."""
    token = _context.set({**(_context.get() or {}), **kwargs})
    try:
        yield
    finally:
        _context.reset(token)


class ContextFilter(logging.Filter):
    """Attach request and run IDs to console records."""

    def filter(self, record: logging.LogRecord) -> bool:
        context = _context.get() or {}
        record.request_id = context.get("request_id") or "-"
        record.run_id = context.get("run_id") or "-"
        return True


def setup_logging() -> None:
    """Configure one shared console handler per process."""
    global _configured

    with _setup_lock:
        if _configured:
            return

        level = get_settings().log_level
        dictConfig({
            "version": 1,
            "disable_existing_loggers": False,
            "filters": {"context": {"()": ContextFilter}},
            "formatters": {
                "text": {
                    "format": (
                        "%(asctime)s %(levelname)-8s %(name)s "
                        "[request_id=%(request_id)s run_id=%(run_id)s] %(message)s"
                    ),
                    "datefmt": "%Y-%m-%d %H:%M:%S",
                },
            },
            "handlers": {
                "console": {
                    "class": "logging.StreamHandler",
                    "stream": "ext://sys.stdout",
                    "formatter": "text",
                    "filters": ["context"],
                },
            },
            "root": {"level": level, "handlers": ["console"]},
            "loggers": {
                name: {"level": logger_level, "handlers": [], "propagate": True}
                for name, logger_level in {
                    "uvicorn": level,
                    "uvicorn.error": level,
                    "uvicorn.access": level,
                    "sqlalchemy.engine": "WARNING",
                    "httpx": "WARNING",
                }.items()
            },
        })
        _configured = True
