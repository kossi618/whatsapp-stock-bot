from pathlib import Path
from app.db import get_connection
import csv


def list_products(db_path: Path) -> list[dict]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT sku, name, price_fcfa, stock FROM products ORDER BY name"
        ).fetchall()
    return [dict(r) for r in rows]


def search_products(db_path: Path, query: str) -> list[dict]:
    pattern = f"%{query.strip().lower()}%"
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT sku, name, price_fcfa, stock
            FROM products
            WHERE LOWER(name) LIKE ? OR LOWER(sku) LIKE ?
            ORDER BY name
            """,
            (pattern, pattern),
        ).fetchall()
    return [dict(r) for r in rows]


def create_order(db_path: Path, customer_phone: str, sku: str, qty: int) -> tuple[bool, str]:
    if qty <= 0:
        return False, "La quantite doit etre superieure a 0."

    with get_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        product = conn.execute(
            "SELECT sku, name, price_fcfa, stock FROM products WHERE UPPER(sku) = UPPER(?)",
            (sku.strip(),),
        ).fetchone()

        if not product:
            conn.rollback()
            return False, f"Reference introuvable : {sku}."

        if product["stock"] < qty:
            conn.rollback()
            return (
                False,
                f"Stock insuffisant pour {product['name']} (dispo : {product['stock']}).",
            )

        total = product["price_fcfa"] * qty
        conn.execute(
            "UPDATE products SET stock = stock - ? WHERE sku = ?",
            (qty, product["sku"]),
        )
        cur = conn.execute(
            """
            INSERT INTO orders (customer_phone, sku, quantity, total_fcfa)
            VALUES (?, ?, ?, ?)
            """,
            (customer_phone, product["sku"], qty, total),
        )
        conn.commit()

        return (
            True,
            f"Commande #{cur.lastrowid} enregistree : {qty}x {product['name']} "
            f"({total:,} FCFA). Paiement manuel TMoney / Flooz a confirmer.",
        )


def list_pending_orders(db_path: Path, limit: int = 10) -> list[dict]:
    with get_connection(db_path) as conn:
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
    return [dict(r) for r in rows]


def mark_order_paid(db_path: Path, order_id: int) -> tuple[bool, str]:
    with get_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        order = conn.execute(
            "SELECT id, status, total_fcfa FROM orders WHERE id = ?",
            (order_id,),
        ).fetchone()

        if not order:
            conn.rollback()
            return False, f"Commande #{order_id} introuvable."

        if order["status"] == "PAYEE":
            conn.rollback()
            return False, f"Commande #{order_id} deja marquee PAYEE."

        conn.execute(
            "UPDATE orders SET status = 'PAYEE' WHERE id = ?",
            (order_id,),
        )
        conn.commit()
        return True, f"Commande #{order_id} confirmee PAYEE ({order['total_fcfa']:,} FCFA)."


def list_low_stock(db_path: Path, threshold: int = 3) -> list[dict]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT sku, name, stock
            FROM products
            WHERE stock <= ?
            ORDER BY stock ASC, name ASC
            """,
            (threshold,),
        ).fetchall()
    return [dict(r) for r in rows]


def restock_product(db_path: Path, sku: str, qty: int) -> tuple[bool, str]:
    if qty <= 0:
        return False, "La quantite de reapprovisionnement doit etre superieure a 0."

    with get_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        product = conn.execute(
            "SELECT sku, name, stock FROM products WHERE UPPER(sku) = UPPER(?)",
            (sku.strip(),),
        ).fetchone()

        if not product:
            conn.rollback()
            return False, f"Reference introuvable : {sku}."

        new_stock = product["stock"] + qty
        conn.execute(
            "UPDATE products SET stock = ? WHERE sku = ?",
            (new_stock, product["sku"]),
        )
        conn.commit()
        return True, f"Stock mis a jour : [{product['sku']}] {product['name']} -> {new_stock} en stock."



def export_orders_csv(db_path: Path, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, customer_phone, sku, quantity, total_fcfa, status, created_at
            FROM orders
            ORDER BY id ASC
            """
        ).fetchall()

    with output_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "customer_phone", "sku", "quantity", "total_fcfa", "status", "created_at"])
        for r in rows:
            writer.writerow([r["id"], r["customer_phone"], r["sku"], r["quantity"], r["total_fcfa"], r["status"], r["created_at"]])

    return output_path