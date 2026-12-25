from __future__ import annotations

import hashlib
import hmac
import json

import pytest
from flask import Flask

from app.routes.webhook import webhook_bp
from app.security import is_admin_phone, load_admin_phones, normalize_phone, verify_meta_signature


def _sign_payload(raw_body: bytes, secret: str) -> str:
    digest = hmac.new(
        secret.encode("utf-8"),
        msg=raw_body,
        digestmod=hashlib.sha256,
    ).hexdigest()
    return f"sha256={digest}"


def _sample_whatsapp_payload(sender: str, text: str) -> bytes:
    payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "messages": [
                                {
                                    "from": sender,
                                    "type": "text",
                                    "text": {"body": text},
                                }
                            ]
                        }
                    }
                ]
            }
        ],
    }
    return json.dumps(payload).encode("utf-8")


@pytest.fixture
def flask_client(monkeypatch: pytest.MonkeyPatch):
    secret = "test-meta-app-secret-2026"
    monkeypatch.setenv("WHATSAPP_APP_SECRET", secret)
    monkeypatch.setenv("ADMIN_PHONES", "+228 90-00-00-01, whatsapp:+33612345678")

    app = Flask(__name__)
    app.config["TESTING"] = True
    app.register_blueprint(webhook_bp)
    return app.test_client(), secret


def test_normalize_and_admin_phone_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    assert normalize_phone("whatsapp:+228 90-00-00-01") == "22890000001"
    assert normalize_phone(None) == ""

    monkeypatch.setenv("ADMIN_PHONES", "22890000001, 33612345678")
    admins = load_admin_phones()
    assert admins == {"22890000001", "33612345678"}
    assert is_admin_phone("+22890000001", admins) is True
    assert is_admin_phone("+22899999999", admins) is False


def test_verify_meta_signature_edge_cases() -> None:
    body = b'{"hello":"world"}'
    secret = "super-secret"
    valid_sig = _sign_payload(body, secret)

    assert verify_meta_signature(body, valid_sig, secret) is True
    assert verify_meta_signature(body, valid_sig.upper().replace("SHA256=", "sha256="), secret) is True
    assert verify_meta_signature(body, None, secret) is False
    assert verify_meta_signature(body, "md5=deadbeef", secret) is False
    assert verify_meta_signature(body + b" ", valid_sig, secret) is False
    assert verify_meta_signature(body, valid_sig, "") is False


def test_webhook_rejects_missing_or_invalid_signature(flask_client) -> None:
    client, secret = flask_client
    body = _sample_whatsapp_payload("22890000001", "STOCK")

    resp_missing = client.post("/webhook/whatsapp", data=body, content_type="application/json")
    assert resp_missing.status_code == 401

    resp_bad = client.post(
        "/webhook/whatsapp",
        data=body,
        content_type="application/json",
        headers={"X-Hub-Signature-256": _sign_payload(body, "wrong-secret")},
    )
    assert resp_bad.status_code == 401


def test_webhook_accepts_valid_signature_and_invalid_json(flask_client) -> None:
    client, secret = flask_client

    bad_json = b"{not-json"
    resp_400 = client.post(
        "/webhook/whatsapp",
        data=bad_json,
        content_type="application/json",
        headers={"X-Hub-Signature-256": _sign_payload(bad_json, secret)},
    )
    assert resp_400.status_code == 400

    valid_body = _sample_whatsapp_payload("22890000001", "PAYE 12")
    resp_200 = client.post(
        "/webhook/whatsapp",
        data=valid_body,
        content_type="application/json",
        headers={"X-Hub-Signature-256": _sign_payload(valid_body, secret)},
    )
    assert resp_200.status_code == 200
    body = resp_200.get_json()
    assert body["status"] == "ok"
    assert isinstance(body.get("replies"), list)


def test_webhook_admin_command_filtering(flask_client, monkeypatch: pytest.MonkeyPatch) -> None:
    client, secret = flask_client
    recorded_calls: list[tuple[str, str, bool]] = []

    def fake_is_admin(phone: str | None, admin_phones=None) -> bool:
        normalized = normalize_phone(phone)
        allowed = normalized == "22890000001"
        recorded_calls.append(("is_admin", normalized, allowed))
        return allowed

    monkeypatch.setattr("app.services.command_router.is_admin_phone", fake_is_admin)

    non_admin_body = _sample_whatsapp_payload("22899999999", "RESTOCK CLAV-01 5")
    resp = client.post(
        "/webhook/whatsapp",
        data=non_admin_body,
        content_type="application/json",
        headers={"X-Hub-Signature-256": _sign_payload(non_admin_body, secret)},
    )
    assert resp.status_code == 200
    assert recorded_calls == [("is_admin", "22899999999", False)]