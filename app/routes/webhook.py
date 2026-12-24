from __future__ import annotations
from flask import Blueprint, current_app, jsonify, request
import requests
from app.services.bot_parser import handle_message
import os
from flask import Blueprint, jsonify, request
from app.security import is_admin_phone, load_admin_phones, normalize_phone, verify_meta_signature

webhook_bp = Blueprint("webhook", __name__)
webhook_bp = Blueprint("webhook", __name__)


def send_whatsapp_text(to_phone: str, body: str) -> None:
    token = os.getenv("WHATSAPP_TOKEN", "").strip()
    dry_run = os.getenv("DRY_RUN", "true").strip().lower() in ("1", "true", "yes", "on")

    if dry_run or not token:
        print(f"[DRY-RUN WHATSAPP] -> {to_phone} : {body}")
        return

    cfg = current_app.config["APP_CONFIG"]
    if not cfg.WHATSAPP_TOKEN or not cfg.PHONE_NUMBER_ID:
        current_app.logger.info("[DRY-RUN WhatsApp -> %s] %s", to_phone, body)
        return

    url = f"https://graph.facebook.com/{cfg.GRAPH_API_VERSION}/{cfg.PHONE_NUMBER_ID}/messages"
    headers = {
        "Authorization": f"Bearer {cfg.WHATSAPP_TOKEN}",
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


@webhook_bp.get("/webhook")
def verify_webhook():
    cfg = current_app.config["APP_CONFIG"]
    mode = request.args.get("hub.mode")
    token = request.args.get("hub.verify_token")
    challenge = request.args.get("hub.challenge")

    if mode == "subscribe" and token == cfg.VERIFY_TOKEN:
        return challenge, 200
    return "Forbidden", 403


@webhook_bp.post("/webhook")
def receive_webhook():
    cfg = current_app.config["APP_CONFIG"]
    data = request.get_json(silent=True) or {}

    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for msg in value.get("messages", []):
                if msg.get("type") == "text":
                    sender = msg["from"]
                    text = msg["text"]["body"]
                    reply = handle_message(cfg.DB_PATH, sender, text, admin_phone=cfg.ADMIN_PHONE)
                    send_whatsapp_text(sender, reply)

    return jsonify({"status": "ok"}), 200


@webhook_bp.post("/local-test")
def local_test():
    """Endpoint de test sans Meta ni ngrok."""
    cfg = current_app.config["APP_CONFIG"]
    payload = request.get_json(silent=True) or {}
    sender = payload.get("from", "22890000000")
    text = payload.get("text", "catalogue")
    reply = handle_message(cfg.DB_PATH, sender, text, admin_phone=cfg.ADMIN_PHONE)
    return jsonify({"reply": reply}), 200

def _extract_incoming_messages(payload: dict) -> list[tuple[str, str]]:
    """Extrait (sender_phone, text_body) depuis un payload Cloud API WhatsApp."""
    messages: list[tuple[str, str]] = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for msg in value.get("messages", []):
                if msg.get("type") == "text":
                    sender = normalize_phone(msg.get("from"))
                    text = (msg.get("text") or {}).get("body", "").strip()
                    if sender and text:
                        messages.append((sender, text))
    return messages


@webhook_bp.post("/webhook/whatsapp")
def whatsapp_webhook():
    app_secret = os.getenv("WHATSAPP_APP_SECRET", "")
    signature = request.headers.get("X-Hub-Signature-256")
    raw_body = request.get_data()  # Octets bruts obligatoires pour le HMAC

    if not verify_meta_signature(raw_body, signature, app_secret):
        return jsonify({"error": "invalid signature"}), 401

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "invalid json payload"}), 400

    admin_phones = load_admin_phones()
    events = _extract_incoming_messages(payload)

    for sender_phone, text in events:
        is_admin = is_admin_phone(sender_phone, admin_phones)
        # Exemple de garde-fou : commandes admin réservées aux numéros autorisés
        if text.upper().startswith(("PAYE ", "RESTOCK ", "EXPORT")) and not is_admin:
            # Répondre "Accès refusé" côté bot sans toucher à SQLite
            continue
        # Sinon router vers ton parser / service inventory.py

    return jsonify({"status": "ok"}), 200