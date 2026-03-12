"""Centralized JSON logging for the Bible video pipeline.

Provides setup_logging(), JsonLogFormatter, and ContextFilter so all entrypoints
can write structured JSON log lines to a logs/ directory while keeping
human-readable console output.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Optional

# Standard keys on logging.LogRecord (we exclude these when dumping "extra").
_STD_RECORD_ATTRS = frozenset(
    {
        "name", "msg", "args", "created", "filename", "funcName", "levelname",
        "levelno", "pathname", "lineno", "module", "process", "processName",
        "thread", "threadName", "exc_info", "exc_text", "stack_info", "message",
        "asctime", "taskName",
    }
)


def _repo_root() -> Path:
    """Directory containing common/, short_video/, long_video/."""
    return Path(__file__).resolve().parent.parent


class JsonLogFormatter(logging.Formatter):
    """Format log records as one JSON object per line (JSONL)."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat()
        out: dict[str, Any] = {
            "timestamp": ts,
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "module": record.module,
            "func": record.funcName,
            "line": record.lineno,
        }
        # Merge extra fields (anything not a standard LogRecord attribute).
        for k, v in record.__dict__.items():
            if k not in _STD_RECORD_ATTRS and v is not None:
                if isinstance(v, (str, int, float, bool)) or v is None:
                    out[k] = v
                else:
                    try:
                        json.dumps(v)
                        out[k] = v
                    except (TypeError, ValueError):
                        out[k] = str(v)
        # Include exception info when present.
        if record.exc_info:
            exc_type, exc_val, exc_tb = record.exc_info
            exc_lines = self.formatException(record.exc_info) if exc_type else None
            out["exception"] = {
                "type": exc_type.__name__ if exc_type else None,
                "message": str(exc_val) if exc_val else None,
                "stack": exc_lines,
            }
        return json.dumps(out, ensure_ascii=False, default=str)


class ContextFilter(logging.Filter):
    """Inject run_id, short_id, stage, etc. into every log record."""

    def __init__(self, **context: Any) -> None:
        super().__init__()
        self._context = {k: v for k, v in context.items() if v is not None}

    def filter(self, record: logging.LogRecord) -> bool:
        for k, v in self._context.items():
            setattr(record, k, v)
        return True


# Thread-local context so nested code can add short_id, stage without passing logger.
_context_local = threading.local()


def get_log_context() -> dict[str, Any]:
    """Return the current thread-local log context (run_id, short_id, stage, etc.)."""
    return getattr(_context_local, "context", {})


def set_log_context(**kwargs: Any) -> None:
    """Set thread-local log context; merged into JSON logs via ContextFilter."""
    if not hasattr(_context_local, "context"):
        _context_local.context = {}
    _context_local.context.update(kwargs)


def clear_log_context() -> None:
    """Clear thread-local log context."""
    if hasattr(_context_local, "context"):
        _context_local.context.clear()


class ContextInjector(logging.Filter):
    """Filter that injects thread-local context (run_id, short_id, stage) into the record."""

    def filter(self, record: logging.LogRecord) -> bool:
        ctx = get_log_context()
        for k, v in ctx.items():
            if k not in _STD_RECORD_ATTRS and v is not None:
                setattr(record, k, v)
        return True


def setup_logging(
    app_name: str,
    run_id: Optional[str] = None,
    log_level: Optional[int] = None,
    log_dir: Optional[Path] = None,
    initial_context: Optional[dict[str, Any]] = None,
    *,
    per_day: bool = True,
    max_bytes: Optional[int] = None,
    backup_count: int = 5,
) -> logging.Logger:
    """Configure root logger with console (human) and file (JSON) handlers.

    - Ensures log_dir (default: repo_root/logs) exists.
    - File naming is per-module, per-day: logs/{app_name}_YYYY-MM-DD.log.jsonl
      (optionally rotated by size via RotatingFileHandler).
    - Console: StreamHandler to stdout with a simple format.
    - Optional LOG_LEVEL and LOG_DIR env vars override level and directory.
    - run_id is stored in log record context (not in the filename) so multiple
      runs on the same day share one file per module but remain distinguishable.

    Returns the root logger. Call early in each entrypoint (e.g. main()).
    """
    root = logging.getLogger()
    # Avoid duplicate handlers when called multiple times (e.g. tests).
    root.handlers.clear()
    root.setLevel(logging.DEBUG)

    level = log_level
    if level is None:
        level_name = os.getenv("LOG_LEVEL", "INFO").upper()
        level = getattr(logging, level_name, logging.INFO)

    dir_path = log_dir
    if dir_path is None:
        dir_path = Path(os.getenv("LOG_DIR", str(_repo_root() / "logs")))
    dir_path = Path(dir_path)
    dir_path.mkdir(parents=True, exist_ok=True)

    # Derive daily file name; if per_day is False we still keep a stable name,
    # but without the date component.
    if per_day:
        date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        base_name = f"{app_name}_{date_str}.log.jsonl"
    else:
        base_name = f"{app_name}.log.jsonl"
    log_file = dir_path / base_name

    if max_bytes is not None and max_bytes > 0:
        file_handler: logging.Handler = RotatingFileHandler(
            log_file,
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
        )
    else:
        file_handler = logging.FileHandler(log_file, mode="a", encoding="utf-8")
    file_handler.setLevel(level)
    file_handler.setFormatter(JsonLogFormatter())
    root.addHandler(file_handler)

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    console_handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    )
    root.addHandler(console_handler)

    # Inject initial context (run_id, etc.) and thread-local context into records.
    ctx = dict(initial_context or {})
    if run_id is not None:
        ctx["run_id"] = run_id
    if ctx:
        cf = ContextFilter(**ctx)
        for h in root.handlers:
            h.addFilter(cf)
    root.addFilter(ContextInjector())

    root.setLevel(level)
    logger = logging.getLogger(__name__)
    logger.info("Logging to %s (level=%s)", log_file, logging.getLevelName(level))
    return root
