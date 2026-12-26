from pathlib import Path
import pytest

from app.db import init_db
from app.services import command_router, inventory


def test_export_fallback_on_permission_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path = tmp_path / "stock.sqlite3"
    exports_dir = tmp_path / "exports"
    init_db(db_path)

    real_export = inventory.export_orders_csv
    calls: list[Path] = []

    def flaky_export(db: Path, out_path: Path) -> Path:
        target = Path(out_path)
        calls.append(target)
        if target.name == "orders.csv":
            raise PermissionError("locked by Excel")
        return real_export(db, target)

    monkeypatch.setattr(inventory, "export_orders_csv", flaky_export)

    reply = command_router._handle_export_command(db_path, exports_dir)

    assert len(calls) == 2
    assert calls[0] == exports_dir / "orders.csv"
    assert calls[1].name.startswith("orders_")
    assert calls[1].exists()
    assert "repli" in reply.lower()