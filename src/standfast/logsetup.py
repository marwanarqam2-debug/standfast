"""Structured logging for the CLI, configured by environment.

Two variables, both optional:

* ``STANDFAST_LOG_FORMAT`` -- ``text`` (default) or ``json``. JSON emits
  one object per line with ``time``, ``level``, ``logger``, ``message``
  and any structured fields, for log collectors.
* ``STANDFAST_LOG_LEVEL`` -- a standard level name (default ``WARNING``,
  so the CLI stays quiet and the stderr error contract is untouched; set
  ``INFO`` to record every command, completed or failed).

Logs always go to stderr, never stdout, so ``--json`` output stays clean
to pipe. Command logs carry the command, subcommand and actor -- never
argument values, which may contain customer details.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from standfast.errors import ValidationError

LOG_FORMATS = ("text", "json")
_RESERVED = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__)


class JsonFormatter(logging.Formatter):
    """One JSON object per record, including ``extra=`` fields."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(
                timespec="seconds"
            ),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key not in _RESERVED and not key.startswith("_"):
                payload[key] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, sort_keys=True, default=str)


def configure_logging(env: Mapping[str, str] | None = None) -> logging.Logger:
    """Configure the ``standfast`` logger from the environment.

    Safe to call repeatedly (each CLI invocation does): the previous
    handler is replaced rather than stacked. Invalid values are a
    validation error, not silently ignored.
    """
    source = os.environ if env is None else env
    log_format = source.get("STANDFAST_LOG_FORMAT", "text").strip().lower()
    if log_format not in LOG_FORMATS:
        raise ValidationError(
            f"STANDFAST_LOG_FORMAT must be one of {', '.join(LOG_FORMATS)}: {log_format!r}",
            code="log_format_invalid",
        )
    level_name = source.get("STANDFAST_LOG_LEVEL", "WARNING").strip().upper()
    level = getattr(logging, level_name, None)
    if not isinstance(level, int):
        raise ValidationError(
            f"STANDFAST_LOG_LEVEL is not a logging level: {level_name!r}",
            code="log_level_invalid",
        )
    handler = logging.StreamHandler(sys.stderr)
    if log_format == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger = logging.getLogger("standfast")
    logger.handlers = [handler]
    logger.setLevel(level)
    logger.propagate = False
    return logger


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"standfast.{name}")
