from __future__ import annotations

import hashlib
import hmac
import os
import re


def normalize_phone(raw_phone: str | None) -> str:
    """Normalise un numéro WhatsApp en chiffres (ex. '+228 90-00-00-01' -> '22890000001')."""
    if not raw_phone:
        return ""
    cleaned = raw_phone.replace("whatsapp:", "").strip()
    return re.sub(r"\D", "", cleaned)


def load_admin_phones(env_var: str = "ADMIN_PHONES") -> set[str]:
    """Charge la liste des numéros admin depuis l'environnement (séparés par virgules)."""
    raw = os.getenv(env_var, "")
    phones = {normalize_phone(part) for part in raw.split(",")}
    return {p for p in phones if p}


def is_admin_phone(sender_phone: str | None, admin_phones: set[str] | None = None) -> bool:
    normalized = normalize_phone(sender_phone)
    if not normalized:
        return False
    allowed = admin_phones if admin_phones is not None else load_admin_phones()
    return normalized in allowed


def verify_meta_signature(raw_body: bytes, signature_header: str | None, app_secret: str | None) -> bool:
    """Vérifie l'en-tête Meta X-Hub-Signature-256 (sha256=<hex>) en temps constant."""
    if not app_secret or not signature_header:
        return False
    header = signature_header.strip()
    if not header.startswith("sha256="):
        return False

    received_digest = header.removeprefix("sha256=").strip().lower()
    expected_digest = hmac.new(
        app_secret.encode("utf-8"),
        msg=raw_body,
        digestmod=hashlib.sha256,
    ).hexdigest()

    return hmac.compare_digest(received_digest, expected_digest)