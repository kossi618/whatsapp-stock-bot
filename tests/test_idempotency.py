from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.services.idempotency import (
    claim_message,
    mark_message_processed,
    release_message_claim,
)


def test_claim_message_ignores_retry(tmp_path: Path) -> None:
    db_path = tmp_path / "stock.sqlite3"
    msg_id = "wamid.HBgLMjI4OTAwMDAwMDE="

    assert claim_message(db_path, msg_id, "22890000001") is True
    assert claim_message(db_path, msg_id, "22890000001") is False

    mark_message_processed(db_path, msg_id)
    assert claim_message(db_path, msg_id, "22890000001") is False


def test_release_message_claim_allows_retry_after_failure(tmp_path: Path) -> None:
    db_path = tmp_path / "stock.sqlite3"
    msg_id = "wamid.FAILURE_TEST_01"

    assert claim_message(db_path, msg_id, "22890000001") is True
    release_message_claim(db_path, msg_id)

    # Après libération d'un IN_PROGRESS échoué, un retry Meta peut retenter
    assert claim_message(db_path, msg_id, "22890000001") is True


def test_concurrent_claims_only_one_wins(tmp_path: Path) -> None:
    db_path = tmp_path / "stock.sqlite3"
    msg_id = "wamid.RACE_CONDITION_01"

    def _try_claim(_: int) -> bool:
        return claim_message(db_path, msg_id, "22890000001")

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(_try_claim, range(6)))

    assert results.count(True) == 1
    assert results.count(False) == 5


def test_missing_message_id_does_not_block(tmp_path: Path) -> None:
    db_path = tmp_path / "stock.sqlite3"

    assert claim_message(db_path, None, "22890000001") is True
    assert claim_message(db_path, "   ", "22890000001") is True