from __future__ import annotations

import csv
import hashlib
import hmac
import importlib
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from app.db import init_db
from app.services import inventory

ADMIN_PHONE = "22890000000"
CLIENT_PHONE = "22890112233"
APP_SECRET = "test-whatsapp-app-secret"


def _sign_payload(raw_body: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _build_whatsapp_payload(
    *,
    sender_phone: str,
    text: str,
    message_id: str,
    phone_number_id: str = "1234567890",
) -> dict[str, Any]:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "entry-1",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {"phone_number_id": phone_number_id},
                            "messages": [
                                {
                                    "from": sender_phone,
                                    "id": message_id,
                                    "timestamp": "1766640000",
                                    "type": "text",
                                    "text": {"body": text},
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }


def _resolve_webhook_path(app: Any) -> str:
    for rule in app.url_map.iter_rules():
        if "webhook" in rule.rule and "POST" in rule.methods:
            return rule.rule
    return "/webhook"


def _seed_products(db_path: Path) -> None:
    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            """
            INSERT OR REPLACE INTO products (sku, name, price_fcfa, stock)
            VALUES (?, ?, ?, ?)
            """,
            [
                ("CHG-USB", "Chargeur USB-C", 5000, 14),
                ("COQ-IP13", "Coque iPhone 13", 3000, 0),
                ("ECO-BT", "Ecouteurs Bluetooth", 15000, 6),
            ],
        )
        conn.commit()


@pytest.fixture
def webhook_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "stock.sqlite3"
    export_dir = tmp_path / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)
    init_db(db_path)
    _seed_products(db_path)

    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("EXPORTS_DIR", str(export_dir))
    monkeypatch.setenv("ADMIN_PHONES", ADMIN_PHONE)
    monkeypatch.setenv("WHATSAPP_APP_SECRET", APP_SECRET)
    monkeypatch.setenv("REQUIRE_META_SIGNATURE", "true")
    monkeypatch.setenv("DRY_RUN", "false")

    sent_messages: list[tuple[str, str]] = []

    def _fake_send_text(to_phone: str, body: str) -> bool:
        sent_messages.append((to_phone, body))
        return True

    webhook_mod = importlib.import_module("app.routes.webhook")
    monkeypatch.setattr(webhook_mod, "send_whatsapp_text", _fake_send_text)

    app_module = importlib.import_module("app")
    app = app_module.create_app() if hasattr(app_module, "create_app") else webhook_mod.app

    cfg = app.config.get("APP_CONFIG")
    if cfg is not None:
        monkeypatch.setattr(cfg, "DB_PATH", db_path, raising=False)
        monkeypatch.setattr(cfg, "EXPORTS_DIR", export_dir, raising=False)
        monkeypatch.setattr(cfg, "APP_SECRET", APP_SECRET, raising=False)
        monkeypatch.setattr(cfg, "ADMIN_PHONE", ADMIN_PHONE, raising=False)
        monkeypatch.setattr(cfg, "DRY_RUN", False, raising=False)

    app.config.update(
        {
            "TESTING": True,
            "BASE_DIR": tmp_path,
            "DATABASE_PATH": str(db_path),
            "EXPORTS_DIR": str(export_dir),
            "ADMIN_PHONES": ADMIN_PHONE,
            "WHATSAPP_APP_SECRET": APP_SECRET,
        }
    )

    client = app.test_client()
    endpoint = _resolve_webhook_path(app)

    def post_command(
        *,
        sender_phone: str,
        text: str,
        message_id: str,
        sign: bool = True,
    ):
        payload = _build_whatsapp_payload(
            sender_phone=sender_phone,
            text=text,
            message_id=message_id,
        )
        raw_body = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if sign:
            headers["X-Hub-Signature-256"] = _sign_payload(raw_body, APP_SECRET)
        return client.post(endpoint, data=raw_body, headers=headers)

    return {
        "client": client,
        "db_path": db_path,
        "export_dir": export_dir,
        "admin_phone": ADMIN_PHONE,
        "sent_messages": sent_messages,
        "post_command": post_command,
    }


def test_webhook_stock_cmd_paye_restock_and_export_flow(webhook_client) -> None:
    post_command = webhook_client["post_command"]
    db_path = webhook_client["db_path"]
    sent = webhook_client["sent_messages"]

    # 1. STOCK : consultation catalogue client
    res_stock = post_command(
        sender_phone=CLIENT_PHONE,
        text="STOCK",
        message_id="wamid.stock.1",
    )
    assert res_stock.status_code in (200, 202)
    assert any("CHG-USB" in body for _, body in sent)

    # 2. CMD : création de commande + décrément atomique
    res_cmd = post_command(
        sender_phone=CLIENT_PHONE,
        text="CMD CHG-USB 2",
        message_id="wamid.cmd.1",
    )
    assert res_cmd.status_code in (200, 202)
    products_after_cmd = {p["sku"]: p for p in inventory.list_products(db_path)}
    assert products_after_cmd["CHG-USB"]["stock"] == 12
    pending = inventory.list_pending_orders(db_path)
    assert len(pending) == 1
    order_id = pending[0]["id"]

    # 3. PAYE : refus pour non-admin, puis validation admin
    res_pay_denied = post_command(
        sender_phone=CLIENT_PHONE,
        text=f"PAYE {order_id}",
        message_id="wamid.pay.denied",
    )
    assert res_pay_denied.status_code in (200, 202)
    assert len(inventory.list_pending_orders(db_path)) == 1

    res_pay_ok = post_command(
        sender_phone=ADMIN_PHONE,
        text=f"PAYE {order_id}",
        message_id="wamid.pay.ok",
    )
    assert res_pay_ok.status_code in (200, 202)
    assert inventory.list_pending_orders(db_path) == []

    # 4. RESTOCK : réapprovisionnement réservé au gérant
    res_restock = post_command(
        sender_phone=ADMIN_PHONE,
        text="RESTOCK COQ-IP13 10",
        message_id="wamid.restock.1",
    )
    assert res_restock.status_code in (200, 202)
    products_after_restock = {p["sku"]: p for p in inventory.list_products(db_path)}
    assert products_after_restock["COQ-IP13"]["stock"] == 10

    # 5. EXPORT : génération CSV côté gérant
    res_export = post_command(
        sender_phone=ADMIN_PHONE,
        text="EXPORT",
        message_id="wamid.export.1",
    )
    assert res_export.status_code in (200, 202)
    csv_candidates = list(webhook_client["export_dir"].glob("*.csv")) + list(
        webhook_client["db_path"].parent.rglob("*.csv")
    )
    assert csv_candidates, "Aucun fichier CSV généré après la commande EXPORT."
    csv_content = csv_candidates[0].read_text(encoding="utf-8-sig")
    assert "CHG-USB" in csv_content
    assert "PAYE" in csv_content


def test_webhook_retry_idempotency_does_not_duplicate_order(webhook_client) -> None:
    post_command = webhook_client["post_command"]
    db_path = webhook_client["db_path"]

    first = post_command(
        sender_phone=CLIENT_PHONE,
        text="CMD ECO-BT 1",
        message_id="wamid.retry.same",
    )
    retry = post_command(
        sender_phone=CLIENT_PHONE,
        text="CMD ECO-BT 1",
        message_id="wamid.retry.same",
    )

    assert first.status_code in (200, 202)
    assert retry.status_code in (200, 202)

    pending = inventory.list_pending_orders(db_path)
    assert len(pending) == 1
    products = {p["sku"]: p for p in inventory.list_products(db_path)}
    assert products["ECO-BT"]["stock"] == 5


def _count_rows(db_path: Path, table: str) -> int:
    with sqlite3.connect(db_path) as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


@pytest.mark.parametrize(
    ("case", "header_value"),
    [
        ("missing_signature", None),
        ("invalid_hmac", "sha256=" + "0" * 64),
    ],
)
def test_webhook_rejects_missing_or_invalid_hmac_without_writing_db(
    webhook_client,
    case: str,
    header_value: str | None,
) -> None:
    client = webhook_client["client"]
    endpoint = _resolve_webhook_path(client.application)
    db_path = webhook_client["db_path"]
    sent = webhook_client["sent_messages"]

    products_before = {p["sku"]: p["stock"] for p in inventory.list_products(db_path)}
    orders_before = _count_rows(db_path, "orders")

    payload = _build_whatsapp_payload(
        sender_phone=CLIENT_PHONE,
        text="CMD CHG-USB 2",
        message_id=f"wamid.unauth.{case}",
    )
    raw_body = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if header_value is not None:
        headers["X-Hub-Signature-256"] = header_value

    res = client.post(endpoint, data=raw_body, headers=headers)

    assert res.status_code == 401
    assert sent == []
    assert _count_rows(db_path, "orders") == orders_before
    products_after = {p["sku"]: p["stock"] for p in inventory.list_products(db_path)}
    assert products_after == products_before

    with sqlite3.connect(db_path) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if "processed_messages" in tables:
            claimed = conn.execute(
                "SELECT 1 FROM processed_messages WHERE message_id = ?",
                (f"wamid.unauth.{case}",),
            ).fetchone()
            assert claimed is None


@pytest.mark.parametrize(
    ("mode", "token", "challenge", "expected_status", "expected_body"),
    [
        ("subscribe", "test-verify-token", "challenge-123", 200, "challenge-123"),
        ("subscribe", "wrong-token", "challenge-123", 403, "Forbidden"),
        ("subscribe", "", "challenge-123", 403, "Forbidden"),
    ],
)
def test_webhook_get_verify_challenge(
    webhook_client,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    token: str,
    challenge: str,
    expected_status: int,
    expected_body: str,
) -> None:
    client = webhook_client["client"]
    app = client.application
    verify_token = "test-verify-token"

    monkeypatch.setenv("VERIFY_TOKEN", verify_token)
    cfg = app.config.get("APP_CONFIG")
    if cfg is not None:
        monkeypatch.setattr(cfg, "VERIFY_TOKEN", verify_token, raising=False)
    app.config["VERIFY_TOKEN"] = verify_token

    res = client.get(
        "/webhook",
        query_string={
            "hub.mode": mode,
            "hub.verify_token": token,
            "hub.challenge": challenge,
        },
    )

    assert res.status_code == expected_status
    assert res.get_data(as_text=True) == expected_body


def test_webhook_admin_export_generates_excel_utf8_bom_csv(
    webhook_client,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = webhook_client["client"]
    app = client.application
    post_command = webhook_client["post_command"]

    exports_dir = tmp_path / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("EXPORTS_DIR", str(exports_dir))
    monkeypatch.setenv("EXPORT_DIR", str(exports_dir))
    app.config["EXPORTS_DIR"] = exports_dir
    cfg = app.config.get("APP_CONFIG")
    if cfg is not None:
        monkeypatch.setattr(cfg, "EXPORTS_DIR", exports_dir, raising=False)

    res = post_command(
        sender_phone=webhook_client["admin_phone"],
        text="EXPORT",
        message_id="wamid.admin.export.excel.1",
    )

    assert res.status_code in (200, 202)
    body = res.get_data(as_text=True).lower()
    assert "export" in body or "orders.csv" in body

    candidates = sorted(
        list(exports_dir.glob("*.csv"))
        + list(webhook_client["export_dir"].glob("*.csv"))
        + list(webhook_client["db_path"].parent.rglob("orders*.csv")),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    assert candidates, "Aucun fichier CSV généré par la commande admin EXPORT"

    csv_path = candidates[0]
    raw = csv_path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "Le BOM UTF-8 (EF BB BF) est manquant"

    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f, delimiter=";"))

    assert rows[0] == [
        "id",
        "customer_phone",
        "sku",
        "quantity",
        "total_fcfa",
        "status",
        "created_at",
    ]