from __future__ import annotations

import concurrent.futures
import csv
import sqlite3
from pathlib import Path

import pytest

from app.services import inventory


def _init_db(db_path: Path) -> Path:
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE products (
                sku TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                price_fcfa INTEGER NOT NULL,
                stock INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_phone TEXT NOT NULL,
                sku TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                total_fcfa INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'EN_ATTENTE_TMONEY_FLOOZ',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (sku) REFERENCES products (sku)
            )
            """
        )
        conn.executemany(
            "INSERT INTO products (sku, name, price_fcfa, stock) VALUES (?, ?, ?, ?)",
            [
                ("CLAV-01", "Clavier Mecanique", 25000, 10),
                ("SOUR-02", "Souris Sans Fil", 12000, 3),
                ("ECRM-03", "Ecran 27 Pouces", 145000, 0),
            ],
        )
        conn.commit()
    return db_path


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return _init_db(tmp_path / "stock.sqlite3")


def test_list_and_search_products(db_path: Path) -> None:
    products = inventory.list_products(db_path)
    assert [p["sku"] for p in products] == ["CLAV-01", "ECRM-03", "SOUR-02"]

    found = inventory.search_products(db_path, "  clav ")
    assert len(found) == 1
    assert found[0]["sku"] == "CLAV-01"

    by_sku = inventory.search_products(db_path, "sour-02")
    assert len(by_sku) == 1
    assert by_sku[0]["stock"] == 3

    assert inventory.search_products(db_path, "introuvable") == []


def test_create_order_success_and_stock_decrement(db_path: Path) -> None:
    ok, msg = inventory.create_order(db_path, "+22890000001", "clav-01", 2)

    assert ok is True
    assert "Commande #1" in msg
    assert "50,000 FCFA" in msg

    products = {p["sku"]: p for p in inventory.list_products(db_path)}
    assert products["CLAV-01"]["stock"] == 8

    pending = inventory.list_pending_orders(db_path)
    assert len(pending) == 1
    assert pending[0]["status"] == "EN_ATTENTE_TMONEY_FLOOZ"
    assert pending[0]["total_fcfa"] == 50000


@pytest.mark.parametrize(
    ("sku", "qty", "expected_fragment"),
    [
        ("CLAV-01", 0, "superieure a 0"),
        ("CLAV-01", -1, "superieure a 0"),
        ("INCONNU", 1, "Reference introuvable"),
        ("ECRM-03", 1, "Stock insuffisant"),
        ("SOUR-02", 4, "Stock insuffisant"),
    ],
)
def test_create_order_rejects_invalid_cases(
    db_path: Path, sku: str, qty: int, expected_fragment: str
) -> None:
    ok, msg = inventory.create_order(db_path, "+22890000002", sku, qty)
    assert ok is False
    assert expected_fragment in msg


def test_create_order_concurrent_race_condition(db_path: Path) -> None:
    # SOUR-02 a un stock initial de 3 : deux commandes de 2 ne peuvent pas passer toutes les deux.
    def _attempt(phone: str) -> tuple[bool, str]:
        return inventory.create_order(db_path, phone, "SOUR-02", 2)

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_attempt, ["+22890000010", "+22890000011"]))

    successes = [r for r in results if r[0] is True]
    failures = [r for r in results if r[0] is False]

    assert len(successes) == 1
    assert len(failures) == 1
    assert "Stock insuffisant" in failures[0][1]

    products = {p["sku"]: p for p in inventory.list_products(db_path)}
    assert products["SOUR-02"]["stock"] == 1


def test_mark_order_paid_and_idempotency(db_path: Path) -> None:
    ok, _ = inventory.create_order(db_path, "+22890000003", "SOUR-02", 1)
    assert ok is True

    paid_ok, paid_msg = inventory.mark_order_paid(db_path, 1)
    assert paid_ok is True
    assert "payee" in paid_msg.lower()
    assert inventory.list_pending_orders(db_path) == []

    # Deuxième appel : doit refuser un double paiement
    again_ok, again_msg = inventory.mark_order_paid(db_path, 1)
    assert again_ok is False
    assert "deja marquee paye" in again_msg.lower()

    missing_ok, _ = inventory.mark_order_paid(db_path, 999)
    assert missing_ok is False


def test_low_stock_restock_and_export_csv(db_path: Path, tmp_path: Path) -> None:
    low = inventory.list_low_stock(db_path, threshold=3)
    assert [(p["sku"], p["stock"]) for p in low] == [("ECRM-03", 0), ("SOUR-02", 3)]

    restock_ok, restock_msg = inventory.restock_product(db_path, "ecrm-03", 5)
    assert restock_ok is True
    assert "-> 5 en stock" in restock_msg

    inventory.create_order(db_path, "+22890000004", "ECRM-03", 1)
    export_path = inventory.export_orders_csv(db_path, tmp_path / "exports" / "orders.csv")

    assert export_path.exists()
    with export_path.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))

    assert rows[0] == [
        "id",
        "customer_phone",
        "sku",
        "quantity",
        "total_fcfa",
        "status",
        "created_at",
    ]
    assert len(rows) == 2
    assert rows[1][2] == "ECRM-03"