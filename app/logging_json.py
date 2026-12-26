from __future__ import annotations

import json
import logging
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

_current_wamid: ContextVar[str | None] = ContextVar("current_wamid", default=None)


def set_log_wamid(wamid: str | None):
    return _current_wamid.set(wamid)


def reset_log_wamid(token) -> None:
    _current_wamid.reset(token)


class JsonLogFormatter(logging.Formatter):
    """Formateur JSON compact sur une ligne (stdout / Waitress)."""

    _EXTRA_FIELDS = (
        "event",
        "cmd",
        "fallback_used",
        "out_file",
        "pruned_count",
        "duration_ms",
        "status_code",
    )

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "wamid": getattr(record, "wamid", None) or _current_wamid.get(),
        }

        for key in self._EXTRA_FIELDS:
            if hasattr(record, key):
                payload[key] = getattr(record, key)

        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)

        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def configure_json_logging(level: int = logging.INFO) -> None:
    root = logging.getLogger()
    root.setLevel(level)

    handler = logging.StreamHandler()
    handler.setFormatter(JsonLogFormatter())
    root.handlers = [handler]

    # Aligne Waitress sur le même flux JSON
    for name in ("waitress", "waitress.queue", "app"):
        lg = logging.getLogger(name)
        lg.handlers.clear()
        lg.propagate = True