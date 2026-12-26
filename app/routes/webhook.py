from __future__ import annotations

import os
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

import requests
from flask import Blueprint, current_app, jsonify, request

from app.db import get_connection
from app.logging_json import reset_log_wamid, set_log_wamid
from app.security import load_admin_phones, normalize_phone, verify_meta_signature
from app.services.bot_parser import handle_message
from app.services.command_router import handle_whatsapp_command
from app.services.idempotency import (
    claim_message,
    mark_message_processed,
    release_message_claim,
)

webhook_bp = Blueprint("webhook", __name__)


def _cfg() -> Any:
    return current_app.config.get("APP_CONFIG")


def _paths(cfg: Any) -> tuple[Path, Path]:
    base_dir = Path(current_app.config.get("BASE_DIR", Path.cwd()))
    db_path = Path(
        current_app.config.get("DB_PATH")
        or getattr(cfg, "DB_PATH", None)
        or current_app.config.get("DATABASE_PATH")
        or os.getenv("DATABASE_PATH")
        or (base_dir / "data" / "stock.sqlite3")
    )
    exports_dir = Path(
        current_app.config.get("EXPORTS_DIR")
        or getattr(cfg, "EXPORTS_DIR", None)
        or os.getenv("EXPORTS_DIR")
        or (base_dir / "data" / "exports")
    )
    return db_path, exports_dir


def _admins(cfg: Any) -> set[str]:
    admins = set(load_admin_phones())
    cfg_admin = getattr(cfg, "ADMIN_PHONE", None) or current_app.config.get("ADMIN_PHONES")
    if cfg_admin:
        for raw in str(cfg_admin).split(","):
            norm = normalize_phone(raw.strip())
            if norm:
                admins.add(norm)
    return admins


def _secret(cfg: Any) -> str:
    return str(
        getattr(cfg, "APP_SECRET", None)
        or current_app.config.get("WHATSAPP_APP_SECRET")
        or os.getenv("WHATSAPP_APP_SECRET")
        or ""
    ).strip()


def _dry_run(cfg: Any) -> bool:
    env_val = os.getenv("DRY_RUN", "").strip().lower()
    if env_val in ("1", "true", "yes", "on"):
        return True
    if env_val in ("0", "false", "no", "off"):
        return False
    return bool(getattr(cfg, "DRY_RUN", True))


def send_whatsapp_text(to_phone: str, body: str) -> bool:
    cfg = _cfg()
    token = str(getattr(cfg, "WHATSAPP_TOKEN", None) or os.getenv("WHATSAPP_TOKEN") or "").strip()
    phone_id = str(
        getattr(cfg, "PHONE_NUMBER_ID", None) or os.getenv("WHATSAPP_PHONE_NUMBER_ID") or ""
    ).strip()
    api_ver = str(
        getattr(cfg, "GRAPH_API_VERSION", None) or os.getenv("GRAPH_API_VERSION") or "v21.0"
    ).strip()

    if _dry_run(cfg) or not token or not phone_id:
        current_app.logger.info("[DRY-RUN WhatsApp -> %s] %s", to_phone, body)
        return False

    url = f"https://graph.facebook.com/{api_ver}/{phone_id}/messages"
    resp = requests.post(
        url,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={
            "messaging_product": "whatsapp",
            "to": to_phone,
            "type": "text",
            "text": {"body": body},
        },
        timeout=10,
    )
    resp.raise_for_status()
    return True


def _extract_messages(payload: dict[str, Any]) -> list[tuple[str | None, str, str]]:
    out: list[tuple[str | None, str, str]] = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for msg in value.get("messages", []):
                if msg.get("type") == "text":
                    sender = normalize_phone(msg.get("from"))
                    body = ((msg.get("text") or {}).get("body") or "").strip()
                    if sender and body:
                        out.append((msg.get("id"), sender, body))
    return out


def _dispatch(
    cfg: Any,
    db_path: Path,
    exports_dir: Path,
    sender: str,
    text: str,
    admins: set[str],
) -> str:
    try:
        return handle_whatsapp_command(
            db_path=db_path,
            exports_dir=exports_dir,
            sender_phone=sender,
            text=text,
            admin_phones=admins,
        )
    except Exception:
        admin_phone = getattr(cfg, "ADMIN_PHONE", "") if cfg else ""
        return handle_message(db_path, sender, text, admin_phone=admin_phone)


def _handle_webhook_post():
    cfg = _cfg()
    raw_body = request.get_data()
    sig = request.headers.get("X-Hub-Signature-256")
    require_sig = os.getenv("REQUIRE_META_SIGNATURE", "true").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )

    if require_sig and not verify_meta_signature(raw_body, sig, _secret(cfg)):
        return jsonify({"error": "invalid signature"}), 401

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "invalid json payload"}), 400

    db_path, exports_dir = _paths(cfg)
    admins = _admins(cfg)
    replies: list[dict[str, str]] = []

    for msg_id, sender, text in _extract_messages(payload):
        token = set_log_wamid(msg_id)
        try:
            if not claim_message(db_path, msg_id, sender):
                replies.append(
                    {"message_id": msg_id or "", "to": sender, "status": "duplicate_ignored"}
                )
                continue
            try:
                reply = _dispatch(cfg, db_path, exports_dir, sender, text, admins)
                sent = send_whatsapp_text(sender, reply)
                mark_message_processed(db_path, msg_id)
            except Exception:
                release_message_claim(db_path, msg_id)
                raise
            replies.append(
                {
                    "message_id": msg_id or "",
                    "to": sender,
                    "reply": reply,
                    "sent_via_meta": "true" if sent else "false",
                }
            )
        finally:
            reset_log_wamid(token)

    return jsonify({"status": "ok", "replies": replies}), 200


@webhook_bp.get("/webhook")
def verify_webhook():
    cfg = _cfg()
    verify_token = getattr(cfg, "VERIFY_TOKEN", None) or os.getenv("VERIFY_TOKEN", "")
    if (
        request.args.get("hub.mode") == "subscribe"
        and verify_token
        and request.args.get("hub.verify_token") == verify_token
    ):
        return request.args.get("hub.challenge"), 200
    return "Forbidden", 403


@webhook_bp.post("/webhook")
def receive_webhook():
    return _handle_webhook_post()


@webhook_bp.post("/webhook/whatsapp")
def whatsapp_webhook():
    return _handle_webhook_post()


@webhook_bp.post("/local-test")
def local_test():
    cfg = _cfg()
    payload = request.get_json(silent=True) or {}
    sender = normalize_phone(payload.get("from", "22890000000")) or "22890000000"
    text = (payload.get("text") or "catalogue").strip()
    db_path, exports_dir = _paths(cfg)
    token = set_log_wamid("local-test")
    try:
        reply = _dispatch(cfg, db_path, exports_dir, sender, text, _admins(cfg))
    finally:
        reset_log_wamid(token)
    return jsonify({"reply": reply}), 200


def _check_exports_dir(exports_dir: Path) -> tuple[bool, str]:
    try:
        exports_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=exports_dir,
            prefix=".healthz.",
            suffix=".tmp",
            delete=True,
        ):
            pass
        return True, "writable"
    except OSError as exc:
        return False, f"error:{exc.__class__.__name__}"


def _check_sqlite(db_path: Path) -> tuple[bool, str]:
    conn = None
    try:
        conn = get_connection(db_path)
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        conn.execute("SELECT 1;").fetchone()
        return True, str(mode).lower()
    except (sqlite3.Error, OSError) as exc:
        return False, f"error:{exc.__class__.__name__}"
    finally:
        if conn is not None:
            conn.close()

@webhook_bp.get("/healthz")
def healthz():
    cfg = _cfg()
    db_path, exports_dir = _paths(cfg)

    db_ok, db_detail = _check_sqlite(db_path)
    exports_ok, exports_detail = _check_exports_dir(exports_dir)

    healthy = db_ok and exports_ok
    payload = {
        "status": "ok" if healthy else "degraded",
        "checks": {
            "sqlite": {"ok": db_ok, "detail": db_detail},
            "exports": {"ok": exports_ok, "detail": exports_detail},
        },
    }
    return jsonify(payload), (200 if healthy else 503)