from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import requests
from flask import Blueprint, current_app, jsonify, request

from app.security import load_admin_phones, normalize_phone, verify_meta_signature
from app.services.bot_parser import handle_message
from app.services.command_router import handle_whatsapp_command
from app.services.idempotency import (
    claim_message,
    mark_message_processed,
    release_message_claim,
)

webhook_bp = Blueprint("webhook", __name__)


def _get_cfg() -> Any:
    return current_app.config.get("APP_CONFIG")


def _resolve_db_and_exports(cfg: Any) -> tuple[Path, Path]:
    base_dir = Path(current_app.config.get("BASE_DIR", Path.cwd()))
    db_raw = getattr(cfg, "DB_PATH", None) or os.getenv("DATABASE_PATH") or (base_dir / "data" / "stock.sqlite3")
    exports_raw = (
        getattr(cfg, "EXPORTS_DIR", None)
        or os.getenv("EXPORTS_DIR")
        or (base_dir / "data" / "exports")
    )
    return Path(db_raw), Path(exports_raw)


def _resolve_admin_phones(cfg: Any) -> set[str]:
    phones = load_admin_phones()
    cfg_admin = getattr(cfg, "ADMIN_PHONE", None)
    if cfg_admin:
        norm = normalize_phone(str(cfg_admin))
        if norm:
            phones.add(norm)
    return phones


def _is_dry_run(cfg: Any) -> bool:
    if os.getenv("DRY_RUN", "").strip():
        return os.getenv("DRY_RUN", "true").strip().lower() in ("1", "true", "yes", "on")
    return bool(getattr(cfg, "DRY_RUN", True))


def send_whatsapp_text(to_phone: str, body: str) -> bool:
    """Envoie un message texte via Meta Cloud API, ou affiche en mode DRY_RUN."""
    cfg = _get_cfg()
    token = (getattr(cfg, "WHATSAPP_TOKEN", None) or os.getenv("WHATSAPP_TOKEN", "")).strip()
    phone_number_id = (
        getattr(cfg, "PHONE_NUMBER_ID", None) or os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
    ).strip()
    api_version = getattr(cfg, "GRAPH_API_VERSION", None) or os.getenv("GRAPH_API_VERSION", "v21.0")

    if _is_dry_run(cfg) or not token or not phone_number_id:
        current_app.logger.info("[DRY-RUN WhatsApp -> %s] %s", to_phone, body)
        return False

    url = f"https://graph.facebook.com/{api_version}/{phone_number_id}/messages"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    payload = {
        "messaging_product": "whatsapp",
        "to": to_phone,
        "type": "text",
        "text": {"body": body},
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=10)
    resp.raise_for_status()
    return True


def _extract_messages(payload: dict[str, Any]) -> list[tuple[str | None, str, str]]:
    """Extrait (message_id, sender_phone, text_body) depuis un payload Cloud API."""
    items: list[tuple[str | None, str, str]] = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for msg in value.get("messages", []):
                if msg.get("type") == "text":
                    msg_id = msg.get("id")
                    sender = normalize_phone(msg.get("from"))
                    body = ((msg.get("text") or {}).get("body") or "").strip()
                    if sender and body:
                        items.append((msg_id, sender, body))
    return items


def _dispatch_reply(db_path: Path, exports_dir: Path, sender: str, text: str, admin_phones: set[str], cfg: Any) -> str:
    try:
        return handle_whatsapp_command(
            db_path=db_path,
            exports_dir=exports_dir,
            sender_phone=sender,
            text=text,
            admin_phones=admin_phones,
        )
    except Exception:
        admin_phone = getattr(cfg, "ADMIN_PHONE", "") if cfg else ""
        return handle_message(db_path, sender, text, admin_phone=admin_phone)


def _process_webhook_post():
    cfg = _get_cfg()
    app_secret = (getattr(cfg, "APP_SECRET", None) or os.getenv("WHATSAPP_APP_SECRET", "")).strip()
    signature = request.headers.get("X-Hub-Signature-256")
    raw_body = request.get_data()

    # En test unitaire sans secret configuré, garde la possibilité de bypasser uniquement si EXPLICITEMENT autorisé
    require_sig = os.getenv("REQUIRE_META_SIGNATURE", "true").strip().lower() in ("1", "true", "yes", "on")
    if require_sig and not verify_meta_signature(raw_body, signature, app_secret):
        return jsonify({"error": "invalid signature"}), 401

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "invalid json payload"}), 400

    db_path, exports_dir = _resolve_db_and_exports(cfg)
    admin_phones = _resolve_admin_phones(cfg)
    replies: list[dict[str, str]] = []

    for message_id, sender_phone, text in _extract_messages(payload):
        if not claim_message(db_path, message_id, sender_phone):
            replies.append(
                {
                    "message_id": message_id or "",
                    "to": sender_phone,
                    "status": "duplicate_ignored",
                }
            )
            continue

        try:
            reply_text = _dispatch_reply(db_path, exports_dir, sender_phone, text, admin_phones, cfg)
            sent = send_whatsapp_text(sender_phone, reply_text)
            mark_message_processed(db_path, message_id)
        except Exception:
            release_message_claim(db_path, message_id)
            raise

        replies.append(
            {
                "message_id": message_id or "",
                "to": sender_phone,
                "reply": reply_text,
                "sent_via_meta": "true" if sent else "false",
            }
        )

    return jsonify({"status": "ok", "replies": replies}), 200


@webhook_bp.get("/webhook")
def verify_webhook():
    cfg = _get_cfg()
    verify_token = getattr(cfg, "VERIFY_TOKEN", None) or os.getenv("VERIFY_TOKEN", "")
    mode = request.args.get("hub.mode")
    token = request.args.get("hub.verify_token")
    challenge = request.args.get("hub.challenge")

    if mode == "subscribe" and verify_token and token == verify_token:
        return challenge, 200
    return "Forbidden", 403


@webhook_bp.post("/webhook")
def receive_webhook():
    return _process_webhook_post()


@webhook_bp.post("/webhook/whatsapp")
def whatsapp_webhook():
    return _process_webhook_post()


@webhook_bp.post("/local-test")
def local_test():
    """Endpoint de test sans Meta ni ngrok."""
    cfg = _get_cfg()
    payload = request.get_json(silent=True) or {}
    sender = normalize_phone(payload.get("from", "22890000000"))
    text = (payload.get("text") or "catalogue").strip()
    db_path, exports_dir = _resolve_db_and_exports(cfg)
    admin_phones = _resolve_admin_phones(cfg)
    reply = _dispatch_reply(db_path, exports_dir, sender, text, admin_phones, cfg)
    return jsonify({"reply": reply}), 200