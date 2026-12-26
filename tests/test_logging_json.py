from __future__ import annotations

import json
import logging

from app.logging_json import JsonLogFormatter, reset_log_wamid, set_log_wamid


def _make_logger(name: str = "test.json.logger") -> tuple[logging.Logger, list[str]]:
    lines: list[str] = []

    class _ListHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lines.append(self.format(record))

    logger = logging.getLogger(name)
    logger.handlers.clear()
    logger.setLevel(logging.INFO)
    logger.propagate = False

    handler = _ListHandler()
    handler.setFormatter(JsonLogFormatter())
    logger.addHandler(handler)
    return logger, lines


def test_json_formatter_serializes_wamid_and_fallback_single_line() -> None:
    logger, lines = _make_logger("test.json.export")

    token = set_log_wamid("wamid.HBgLMjI4OTAw")
    try:
        logger.info(
            "export_orders_completed",
            extra={
                "event": "export_orders",
                "cmd": "EXPORT",
                "fallback_used": True,
                "out_file": "orders_20261226_195600.csv",
                "pruned_count": 2,
                "duration_ms": 14.5,
            },
        )
    finally:
        reset_log_wamid(token)

    assert len(lines) == 1
    raw = lines[0]
    assert "\n" not in raw and "\r" not in raw

    payload = json.loads(raw)
    assert payload["msg"] == "export_orders_completed"
    assert payload["level"] == "INFO"
    assert payload["wamid"] == "wamid.HBgLMjI4OTAw"
    assert payload["fallback_used"] is True
    assert payload["out_file"] == "orders_20261226_195600.csv"
    assert payload["pruned_count"] == 2
    assert payload["ts"]


def test_json_formatter_serializes_exception_on_single_line() -> None:
    logger, lines = _make_logger("test.json.exc")

    token = set_log_wamid("wamid.ERR001")
    try:
        try:
            raise PermissionError("locked by Excel")
        except PermissionError:
            logger.exception("export_failed", extra={"fallback_used": False})
    finally:
        reset_log_wamid(token)

    assert len(lines) == 1
    raw = lines[0]
    # La sérialisation JSON échappe les \n internes de la traceback
    assert "\n" not in raw and "\r" not in raw

    payload = json.loads(raw)
    assert payload["level"] == "ERROR"
    assert payload["wamid"] == "wamid.ERR001"
    assert payload["fallback_used"] is False
    assert "PermissionError" in payload["exc"]
    assert "locked by Excel" in payload["exc"]


def test_json_formatter_resets_wamid_contextvar() -> None:
    logger, lines = _make_logger("test.json.reset")

    token = set_log_wamid("wamid.TEMP")
    reset_log_wamid(token)

    logger.info("after_reset")
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["wamid"] is None