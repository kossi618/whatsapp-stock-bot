from __future__ import annotations
from datetime import datetime
import logging
import time
import re
from pathlib import Path
import uuid
from app.security import is_admin_phone
from app.services import inventory


def _format_products_lines(products: list[dict], title: str) -> str:
    if not products:
        return f"{title} : aucun produit."
    lines = [title]
    for p in products:
        lines.append(f"- [{p['sku']}] {p['name']} : {p['stock']} en stock ({p['price_fcfa']:,} FCFA)")
    return "\n".join(lines)


def handle_whatsapp_command(
    *,
    db_path: Path,
    exports_dir: Path,
    sender_phone: str,
    text: str,
    admin_phones: set[str],
) -> str:
    cleaned = " ".join(text.strip().split())
    upper = cleaned.upper()
    is_admin = is_admin_phone(sender_phone, admin_phones)

    # 1. STOCK / CATALOGUE
    if upper in {"STOCK", "LISTE", "CATALOGUE"}:
        products = inventory.list_products(db_path)
        return _format_products_lines(products, "Stock actuel")

    if upper.startswith("STOCK "):
        query = cleaned[6:].strip()
        products = inventory.search_products(db_path, query)
        return _format_products_lines(products, f"Resultats pour '{query}'")

    # 2. COMMANDE client : "CMD SKU QTE" ou "COMMANDER SKU QTE"
    match_order = re.match(r"^(?:CMD|COMMANDER)\s+([A-Za-z0-9_-]+)\s+(\d+)$", cleaned, re.IGNORECASE)
    if match_order:
        sku, qty_str = match_order.group(1), match_order.group(2)
        _, msg = inventory.create_order(db_path, sender_phone, sku, int(qty_str))
        return msg

    # 3. PAYE <id> (admin)
    match_paid = re.match(r"^PAYE\s+#?(\d+)$", cleaned, re.IGNORECASE)
    if match_paid:
        if not is_admin:
            return "Acces refuse : commande reservee aux administrateurs."
        _, msg = inventory.mark_order_paid(db_path, int(match_paid.group(1)))
        return msg

    # 4. RESTOCK <sku> <qty> (admin)
    match_restock = re.match(r"^RESTOCK\s+([A-Za-z0-9_-]+)\s+(\d+)$", cleaned, re.IGNORECASE)
    if match_restock:
        if not is_admin:
            return "Acces refuse : commande reservee aux administrateurs."
        sku, qty_str = match_restock.group(1), match_restock.group(2)
        _, msg = inventory.restock_product(db_path, sku, int(qty_str))
        return msg

    # 5. EXPORT [CSV] (admin)
    if upper in {"EXPORT", "EXPORT CSV"}:
        if not is_admin:
            return "Acces refuse : commande reservee aux administrateurs."
        out_path = inventory.export_orders_csv(
            db_path,
            exports_dir / "orders.csv",
            excel_bom=True,
            delimiter=";",
        )
        return f"Export CSV genere : {out_path.name}"

    # 6. ATTENTE (admin - bonus pratique)
    if upper in {"ATTENTE", "PENDING"}:
        if not is_admin:
            return "Acces refuse : commande reservee aux administrateurs."
        pending = inventory.list_pending_orders(db_path)
        if not pending:
            return "Aucune commande en attente TMoney / Flooz."
        lines = ["Commandes en attente :"]
        for o in pending:
            lines.append(f"- #{o['id']} | {o['sku']} x{o['quantity']} | {o['total_fcfa']:,} FCFA")
        return "\n".join(lines)

    return (
        "Commandes disponibles :\n"
        "- STOCK (ou STOCK <mot-cle>)\n"
        "- CMD <SKU> <QTE>\n"
        "Admin : PAYE <id>, RESTOCK <SKU> <QTE>, EXPORT, ATTENTE"
    )
def _fallback_export_path(exports_dir: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = exports_dir / f"orders_{stamp}.csv"
    if not candidate.exists():
        return candidate
    suffix = uuid.uuid4().hex[:6]
    return exports_dir / f"orders_{stamp}_{suffix}.csv"


def _handle_export_command(db_path: Path, exports_dir: Path) -> str:
    exports_dir.mkdir(parents=True, exist_ok=True)
    primary_path = exports_dir / "orders.csv"

    try:
        out_path = inventory.export_orders_csv(db_path, primary_path)
        return f"Export CSV genere : {out_path.name}"
    except PermissionError:
        fallback_path = _fallback_export_path(exports_dir)
        out_path = inventory.export_orders_csv(db_path, fallback_path)
        return (
            "Export CSV genere sous un nom de repli (orders.csv verrouille, "
            f"ex. Excel ouvert) : {out_path.name}"
        )

def _handle_export_command(
    db_path: Path,
    exports_dir: Path,
    keep_fallbacks: int = 10,
) -> str:
    exports_dir.mkdir(parents=True, exist_ok=True)
    primary_path = exports_dir / "orders.csv"

    try:
        out_path = inventory.export_orders_csv(db_path, primary_path)
        inventory.prune_export_fallbacks(exports_dir, keep=keep_fallbacks)
        return f"Export CSV genere : {out_path.name}"
    except PermissionError:
        fallback_path = _fallback_export_path(exports_dir)
        out_path = inventory.export_orders_csv(db_path, fallback_path)
        inventory.prune_export_fallbacks(exports_dir, keep=keep_fallbacks)
        return (
            "Export CSV genere sous un nom de repli (orders.csv verrouille, "
            f"ex. Excel ouvert) : {out_path.name}"
        )

logger = logging.getLogger(__name__)


def _handle_export_command(db_path: Path, exports_dir: Path, keep_fallbacks: int = 10) -> str:
    start = time.perf_counter()
    exports_dir.mkdir(parents=True, exist_ok=True)
    primary_path = exports_dir / "orders.csv"
    fallback_used = False

    try:
        out_path = inventory.export_orders_csv(db_path, primary_path)
        removed = inventory.prune_export_fallbacks(exports_dir, keep=keep_fallbacks)
        reply = f"Export CSV genere : {out_path.name}"
    except PermissionError:
        fallback_used = True
        fallback_path = _fallback_export_path(exports_dir)
        out_path = inventory.export_orders_csv(db_path, fallback_path)
        removed = inventory.prune_export_fallbacks(exports_dir, keep=keep_fallbacks)
        reply = (
            "Export CSV genere sous un nom de repli (orders.csv verrouille, "
            f"ex. Excel ouvert) : {out_path.name}"
        )

    duration_ms = round((time.perf_counter() - start) * 1000, 2)
    logger.info(
        "export_orders_completed",
        extra={
            "event": "export_orders",
            "cmd": "EXPORT",
            "fallback_used": fallback_used,
            "out_file": out_path.name,
            "pruned_count": len(removed),
            "duration_ms": duration_ms,
        },
    )
    return reply