import sqlite3
from pathlib import Path


def get_connection(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path) -> None:
    with get_connection(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sku TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                price_fcfa INTEGER NOT NULL,
                stock INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_phone TEXT NOT NULL,
                sku TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                total_fcfa INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'EN_ATTENTE_TMONEY_FLOOZ',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
            """
        )

        count = conn.execute("SELECT COUNT(*) AS c FROM products").fetchone()["c"]
        if count == 0:
            demo_products = [
                ("CHG-USB", "Chargeur USB-C 25W", 5000, 14),
                ("ECO-BT", "Ecouteurs Bluetooth", 8500, 6),
                ("PWR-10K", "Batterie externe 10000 mAh", 12000, 3),
                ("COQ-IP13", "Coque iPhone 13", 3000, 0),
            ]
            conn.executemany(
                "INSERT INTO products (sku, name, price_fcfa, stock) VALUES (?, ?, ?, ?)",
                demo_products,
            )
        conn.commit()