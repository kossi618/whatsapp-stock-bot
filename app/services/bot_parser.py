from pathlib import Path
import re
from app.services.inventory import (
    create_order,
    export_orders_csv,
    list_low_stock,
    list_pending_orders,
    list_products,
    mark_order_paid,
    restock_product,
    search_products,
)


def _digits(phone: str) -> str:
    return "".join(ch for ch in (phone or "") if ch.isdigit())


def _is_admin(sender: str, admin_phone: str) -> bool:
    if not admin_phone:
        return True
    return _digits(sender) == _digits(admin_phone)


def handle_message(db_path: Path, sender: str, text: str, admin_phone: str = "") -> str:
    clean = (text or "").strip()
    lower = clean.lower()

    if lower in {"bonjour", "salut", "menu", "aide", "start"}:
        return (
            "Bienvenue chez Boutique Lome Demo !\n"
            "- `catalogue` : voir les articles\n"
            "- `stock <mot>` : rechercher (ex: `stock chargeur`)\n"
            "- `commander <SKU> <qte>` : passer commande (ex: `commander CHG-USB 2`)\n"
            "- `alertes` : stock bas / ruptures\n"
            "- `commandes` : (gerant) commandes en attente TMoney/Flooz\n"
            "- `payer <id>` : (gerant) confirmer paiement\n"
            "- `restock <SKU> <qte>` : (gerant) ajouter du stock\n"
            "- `export` : (gerant) exporter orders.csv"
        )

    if lower in {"catalogue", "liste", "stock"}:
        items = list_products(db_path)
        lines = ["Catalogue actuel :"]
        for p in items:
            dispo = f"{p['stock']} en stock" if p["stock"] > 0 else "rupture"
            lines.append(f"- [{p['sku']}] {p['name']} : {p['price_fcfa']:,} FCFA ({dispo})")
        return "\n".join(lines)

    if lower.startswith("stock "):
        term = clean[6:].strip()
        matches = search_products(db_path, term)
        if not matches:
            return f"Aucun article trouve pour '{term}'."
        return "\n".join(
            f"- [{p['sku']}] {p['name']} : {p['price_fcfa']:,} FCFA (stock: {p['stock']})"
            for p in matches
        )

    if lower in {"alertes", "stock bas"}:
        low = list_low_stock(db_path, threshold=3)
        if not low:
            return "Aucune alerte stock bas."
        lines = ["Alertes stock (<= 3) :"]
        for p in low:
            etat = "RUPTURE" if p["stock"] == 0 else f"{p['stock']} restants"
            lines.append(f"- [{p['sku']}] {p['name']} : {etat}")
        return "\n".join(lines)

    if lower in {"commandes", "en attente"}:
        if not _is_admin(sender, admin_phone):
            return "Commande reservee au gerant."
        orders = list_pending_orders(db_path)
        if not orders:
            return "Aucune commande en attente de paiement."
        lines = ["Commandes en attente :"]
        for o in orders:
            lines.append(
                f"- #{o['id']} | {o['customer_phone']} | {o['quantity']}x {o['sku']} "
                f"| {o['total_fcfa']:,} FCFA"
            )
        return "\n".join(lines)

    match_pay = re.match(r"^payer\s+(\d+)$", clean, re.IGNORECASE)
    if match_pay:
        if not _is_admin(sender, admin_phone):
            return "Commande reservee au gerant."
        order_id = int(match_pay.group(1))
        _, reply = mark_order_paid(db_path, order_id)
        return reply

    match_restock = re.match(r"^restock\s+([a-zA-Z0-9_-]+)\s+(\d+)$", clean, re.IGNORECASE)
    if match_restock:
        if not _is_admin(sender, admin_phone):
            return "Commande reservee au gerant."
        sku, qty = match_restock.group(1), int(match_restock.group(2))
        _, reply = restock_product(db_path, sku, qty)
        return reply

    if lower == "export":
        if not _is_admin(sender, admin_phone):
            return "Commande reservee au gerant."
        out = export_orders_csv(db_path, db_path.parent / "exports" / "orders.csv")
        return f"Export CSV genere : {out}"

    match_order = re.match(r"^commander\s+([a-zA-Z0-9_-]+)\s+(\d+)$", clean, re.IGNORECASE)
    if match_order:
        sku, qty = match_order.group(1), int(match_order.group(2))
        _, reply = create_order(db_path, sender, sku, qty)
        return reply

    return "Je n'ai pas compris. Envoie `menu` pour voir les commandes disponibles."