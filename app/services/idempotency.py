from __future__ import annotations

import sqlite3
from pathlib import Path

from app.db import get_connection

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS processed_messages (
    message_id TEXT PRIMARY KEY,
    sender_phone TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PROCESSED',
    processed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def ensure_processed_messages_table(db_path: Path) -> None:
    """Crée la table processed_messages si absente."""
    with get_connection(db_path) as conn:
        conn.execute(SCHEMA_SQL)
        conn.commit()


def claim_message(db_path: Path, message_id: str | None, sender_phone: str) -> bool:
    """Réserve message_id de façon atomique.

    Retourne True si le message est nouveau (à traiter),
    False s'il a déjà été reçu (retry Meta à ignorer).
    """
    msg_id = (message_id or "").strip()
    if not msg_id:
        # Si Meta omet l'id sur un payload synthétique, ne bloque pas le traitement.
        return True

    with get_connection(db_path) as conn:
        conn.execute(SCHEMA_SQL)
        conn.execute("BEGIN IMMEDIATE")
        try:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO processed_messages (message_id, sender_phone, status)
                VALUES (?, ?, 'IN_PROGRESS')
                """,
                (msg_id, sender_phone),
            )
            conn.commit()
            return cur.rowcount == 1
        except sqlite3.Error:
            conn.rollback()
            raise


def mark_message_processed(db_path: Path, message_id: str | None) -> None:
    """Marque un message réservé comme traité."""
    msg_id = (message_id or "").strip()
    if not msg_id:
        return

    with get_connection(db_path) as conn:
        conn.execute(
            "UPDATE processed_messages SET status = 'PROCESSED' WHERE message_id = ?",
            (msg_id,),
        )
        conn.commit()


def release_message_claim(db_path: Path, message_id: str | None) -> None:
    """Libère la réservation en cas d'échec critique avant traitement."""
    msg_id = (message_id or "").strip()
    if not msg_id:
        return

    with get_connection(db_path) as conn:
        conn.execute(
            "DELETE FROM processed_messages WHERE message_id = ? AND status = 'IN_PROGRESS'",
            (msg_id,),
        )
        conn.commit()