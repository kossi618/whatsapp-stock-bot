from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.db import init_db

DEFAULT_DB = ROOT_DIR / "data" / "stock.sqlite3"

DEMO_PRODUCTS: list[tuple[str, str, int, int]] = [
    ("PWR-10K", "Batterie externe 10000 mAh", 12000, 5),
    ("CHG-USB", "Chargeur USB-C 25W", 5000, 12),
    ("COQ-IP13", "Coque iPhone 13", 3000, 0),
    ("ECO-BT", "Ecouteurs Bluetooth", 8500, 8),
    ("CBL-2M", "Cable USB-C tresse 2m", 2500, 2),
    ("SUP-AUTO", "Support telephone voiture", 4500, 0),
]

DEMO_ORDERS: list[tuple[str, str, int, int, str]] = [
    ("22890112233", "CHG-USB", 2, 10000, "EN_ATTENTE"),
    ("22891223344", "ECO-BT", 1, 8500, "PAYEE"),
]


def seed_database(db_path: Path, *, reset: bool = True) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)

    if reset and db_path.exists():
        db_path.unlink()

    init_db(db_path)

    with sqlite3.connect(db_path) as conn:
        conn.execute("DELETE FROM orders")
        conn.execute("DELETE FROM products")

        conn.executemany(
            """
            INSERT INTO products (sku, name, price_fcfa, stock)
            VALUES (?, ?, ?, ?)
            """,
            DEMO_PRODUCTS,
        )

        conn.executemany(
            """
            INSERT INTO orders (customer_phone, sku, quantity, total_fcfa, status)
            VALUES (?, ?, ?, ?, ?)
            """,
            DEMO_ORDERS,
        )

        conn.commit()


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialise la base SQLite de demo pour PME au Togo.")
    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB,
        help="Chemin vers le fichier SQLite (defaut: data/stock.sqlite3)",
    )
    parser.add_argument(
        "--no-reset",
        action="store_true",
        help="Conserve le fichier existant avant de recharger les donnees",
    )
    args = parser.parse_args()

    seed_database(args.db, reset=not args.no_reset)
    print(f"Base reinitialisee : {args.db} ({len(DEMO_PRODUCTS)} produits, {len(DEMO_ORDERS)} commandes)")


if __name__ == "__main__":
    main()