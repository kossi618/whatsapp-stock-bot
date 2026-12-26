from __future__ import annotations

from pathlib import Path
import pytest

from app import create_app
from app.db import init_db


@pytest.fixture()
def client(tmp_path: Path):
    db_path = tmp_path / "stock.sqlite3"
    exports_dir = tmp_path / "exports"
    init_db(db_path)

    app = create_app()
    app.config.update(
        {
            "TESTING": True,
            "APP_CONFIG": None,
            "DB_PATH": str(db_path),
            "EXPORTS_DIR": str(exports_dir),
        }
    )
    with app.test_client() as test_client:
        yield test_client


def test_healthz_ok(client) -> None:
    resp = client.get("/healthz")
    assert resp.status_code == 200

    body = resp.get_json()
    assert body["status"] == "ok"
    assert body["checks"]["sqlite"]["ok"] is True
    assert body["checks"]["exports"]["ok"] is True


def test_healthz_degraded_when_sqlite_missing(client, tmp_path: Path) -> None:
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("x", encoding="utf-8")
    client.application.config["DB_PATH"] = str(blocker / "stock.sqlite3")

    resp = client.get("/healthz")
    assert resp.status_code == 503

    body = resp.get_json()
    assert body["status"] == "degraded"
    assert body["checks"]["sqlite"]["ok"] is False