from __future__ import annotations

import csv
from pathlib import Path

from app.db import init_db
from app.services.bot_parser import handle_message

ADMIN = "22890000000"
CLIENT = "22890112233"


def test_admin_guard_and_pending_orders(tmp_path: Path) -> None:
    db_path = tmp_path / "stock.sqlite3"
    init_db(db_path)

    reply = handle_message(db_path, CLIENT, "commander CHG-USB 2", admin_phone=ADMIN)
    assert "Commande #1 creee" in reply

    denied = handle_message(db_path, CLIENT, "commandes", admin_phone=ADMIN)
    assert denied == "Commande reservee au gerant."

    pending = handle_message(db_path, ADMIN, "commandes", admin_phone=ADMIN)
    assert "#1" in pending


def test_out_of_stock_then_restock_and_order(tmp_path: Path) -> None:
    db_path = tmp_path / "stock.sqlite3"
    init_db(db_path)

    # COQ-IP13 démarre en rupture dans init_db
    out_reply = handle_message(db_path, CLIENT, "commander COQ-IP13 1", admin_phone=ADMIN)
    assert "Stock insuffisant" in out_reply

    # Réapprovisionnement réservé au gérant
    denied_restock = handle_message(db_path, CLIENT, "restock COQ-IP13 10", admin_phone=ADMIN)
    assert denied_restock == "Commande reservee au gerant."

    restock_reply = handle_message(db_path, ADMIN, "restock COQ-IP13 10", admin_phone=ADMIN)
    assert "10 en stock" in restock_reply

    # La commande passe désormais
    order_reply = handle_message(db_path, CLIENT, "commander COQ-IP13 3", admin_phone=ADMIN)
    assert "Commande #1 creee" in order_reply

    catalogue = handle_message(db_path, CLIENT, "catalogue", admin_phone=ADMIN)
    assert "[COQ-IP13] Coque iPhone 13 : 3,000 FCFA (7 en stock)" in catalogue


def test_double_payment_rejected(tmp_path: Path) -> None:
    db_path = tmp_path / "stock.sqlite3"
    init_db(db_path)

    handle_message(db_path, CLIENT, "commander CHG-USB 1", admin_phone=ADMIN)

    first_pay = handle_message(db_path, ADMIN, "payer 1", admin_phone=ADMIN)
    assert "payee" in first_pay.lower()

    second_pay = handle_message(db_path, ADMIN, "payer 1", admin_phone=ADMIN)
    assert "deja marquee PAYE" in second_pay


def test_export_command_generates_csv(tmp_path: Path) -> None:
    db_path = tmp_path / "stock.sqlite3"
    init_db(db_path)

    handle_message(db_path, CLIENT, "commander CHG-USB 2", admin_phone=ADMIN)
    handle_message(db_path, ADMIN, "payer 1", admin_phone=ADMIN)

    denied_export = handle_message(db_path, CLIENT, "export", admin_phone=ADMIN)
    assert denied_export == "Commande reservee au gerant."

    export_reply = handle_message(db_path, ADMIN, "export", admin_phone=ADMIN)
    assert "Export CSV genere" in export_reply

    csv_path = tmp_path / "exports" / "orders.csv"
    assert csv_path.exists()

    raw = csv_path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")

    content = raw.decode("utf-8-sig")
    rows = list(csv.reader(content.splitlines(), delimiter=";"))
    assert rows[0] == [
        "id",
        "customer_phone",
        "sku",
        "quantity",
        "total_fcfa",
        "status",
        "created_at",
    ]
    assert rows[1][1:6] == [CLIENT, "CHG-USB", "2", "10000", "PAYE"]