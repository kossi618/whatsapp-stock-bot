from __future__ import annotations

import csv
import sqlite3
from pathlib import Path

from app.db import get_connection, immediate_transaction, init_db
from app.security import normalize_phone


def _ensure_db_initialized(path: Path) -> None:
    if not path.exists() or path.stat().st_size == 0:
        init_db(path)
        return

    conn = get_connection(path)
    try:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('products', 'orders')"
            ).fetchall()
        }
    finally:
        conn.close()

    if not {"products", "orders"}.issubset(tables):
        try:
            init_db(path)
        except sqlite3.OperationalError:
            pass


def list_products(db_path: Path | str) -> list[dict]:
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            "SELECT sku, name, price_fcfa, stock FROM products ORDER BY name"
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def search_products(db_path: Path | str, query: str) -> list[dict]:
    pattern = f"%{query.strip().lower()}%"
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT sku, name, price_fcfa, stock
            FROM products
            WHERE LOWER(name) LIKE ? OR LOWER(sku) LIKE ?
            ORDER BY name
            """,
            (pattern, pattern),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def create_order(
    db_path: Path | str,
    customer_phone: str,
    sku: str,
    quantity: int,
) -> tuple[bool, str]:
    """Crée une commande et décrémente le stock de façon atomique."""
    path = Path(db_path)
    _ensure_db_initialized(path)

    clean_sku = sku.strip().upper()
    phone = normalize_phone(customer_phone) or customer_phone.strip()

    if quantity <= 0:
        return False, "Quantite invalide : doit etre superieure a 0."

    with immediate_transaction(path) as conn:
        product = conn.execute(
            "SELECT sku, name, price_fcfa, stock FROM products WHERE sku = ?",
            (clean_sku,),
        ).fetchone()

        if product is None:
            return False, f"Reference introuvable : {clean_sku}."

        if product["stock"] < quantity:
            return (
                False,
                f"Stock insuffisant pour {clean_sku} ({product['stock']} disponible(s)).",
            )

        updated = conn.execute(
            """
            UPDATE products
            SET stock = stock - ?
            WHERE sku = ? AND stock >= ?
            """,
            (quantity, clean_sku, quantity),
        )
        if updated.rowcount != 1:
            return False, f"Stock insuffisant pour {clean_sku}."

        total_fcfa = int(product["price_fcfa"]) * quantity
        cursor = conn.execute(
            """
            INSERT INTO orders (customer_phone, sku, quantity, total_fcfa, status)
            VALUES (?, ?, ?, ?, 'EN_ATTENTE_TMONEY_FLOOZ')
            """,
            (phone, clean_sku, quantity, total_fcfa),
        )
        order_id = cursor.lastrowid

    return (
        True,
        f"Commande #{order_id} creee : {clean_sku} x{quantity} ({total_fcfa:,} FCFA, attente TMoney/Flooz).",
    )


def list_pending_orders(db_path: Path | str, limit: int = 10) -> list[dict]:
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT id, customer_phone, sku, quantity, total_fcfa, status, created_at
            FROM orders
            WHERE status = 'EN_ATTENTE_TMONEY_FLOOZ'
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def mark_order_paid(
    db_path: Path | str,
    order_id: int,
) -> tuple[bool, str]:
    """Passe une commande en PAYE de façon idempotente sous verrou d'écriture."""
    path = Path(db_path)
    _ensure_db_initialized(path)

    if order_id <= 0:
        return False, "Identifiant de commande invalide."

    with immediate_transaction(path) as conn:
        order = conn.execute(
            "SELECT id, sku, quantity, total_fcfa, status FROM orders WHERE id = ?",
            (order_id,),
        ).fetchone()

        if order is None:
            return False, f"Commande #{order_id} introuvable."

        if order["status"] == "PAYE":
            return False, f"Commande #{order_id} deja marquee PAYE."

        updated = conn.execute(
            """
            UPDATE orders
            SET status = 'PAYE'
            WHERE id = ? AND status != 'PAYE'
            """,
            (order_id,),
        )
        if updated.rowcount != 1:
            return False, f"Commande #{order_id} deja marquee PAYE."

    return True, f"Commande #{order_id} payee ({int(order['total_fcfa']):,} FCFA)."


def list_low_stock(db_path: Path | str, threshold: int = 3) -> list[dict]:
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT sku, name, stock
            FROM products
            WHERE stock <= ?
            ORDER BY stock ASC, name ASC
            """,
            (threshold,),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def restock_product(db_path: Path | str, sku: str, qty: int) -> tuple[bool, str]:
    """Réapprovisionne un produit sous transaction immédiate."""
    if qty <= 0:
        return False, "La quantite de reapprovisionnement doit etre superieure a 0."

    path = Path(db_path)
    _ensure_db_initialized(path)
    clean_sku = sku.strip().upper()

    with immediate_transaction(path) as conn:
        product = conn.execute(
            "SELECT sku, name, stock FROM products WHERE UPPER(sku) = ?",
            (clean_sku,),
        ).fetchone()

        if not product:
            return False, f"Reference introuvable : {sku}."

        new_stock = int(product["stock"]) + qty
        conn.execute(
            "UPDATE products SET stock = ? WHERE sku = ?",
            (new_stock, product["sku"]),
        )

    return (
        True,
        f"Stock mis a jour : [{product['sku']}] {product['name']} -> {new_stock} en stock.",
    )


def export_orders_csv(
    db_path: Path | str,
    output_path: Path | str,
    *,
    excel_bom: bool = False,
    delimiter: str = ",",
) -> Path:
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT id, customer_phone, sku, quantity, total_fcfa, status, created_at
            FROM orders
            ORDER BY id ASC
            """
        ).fetchall()
    finally:
        conn.close()

    encoding = "utf-8-sig" if excel_bom else "utf-8"
    with out.open("w", newline="", encoding=encoding) as f:
        writer = csv.writer(f, delimiter=delimiter, lineterminator="\r\n")
        writer.writerow(
            ["id", "customer_phone", "sku", "quantity", "total_fcfa", "status", "created_at"]
        )
        for r in rows:
            writer.writerow(
                [
                    r["id"],
                    r["customer_phone"],
                    r["sku"],
                    r["quantity"],
                    r["total_fcfa"],
                    r["status"],
                    r["created_at"],
                ]
            )

    return out