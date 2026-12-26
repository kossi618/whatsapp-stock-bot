from pathlib import Path
import pytest

from app.services.inventory import prune_export_fallbacks


def test_prune_export_fallbacks_keeps_latest_and_preserves_orders_csv(tmp_path: Path) -> None:
    exports = tmp_path / "exports"
    exports.mkdir()

    primary = exports / "orders.csv"
    primary.write_text("id;sku\n", encoding="utf-8-sig")

    names = [
        "orders_20261226_090000.csv",
        "orders_20261226_090500.csv",
        "orders_20261226_091000.csv",
        "orders_20261226_091500.csv",
    ]
    for name in names:
        (exports / name).write_text("data", encoding="utf-8-sig")

    removed = prune_export_fallbacks(exports, keep=2)

    assert [p.name for p in removed] == [
        "orders_20261226_090500.csv",
        "orders_20261226_090000.csv",
    ]
    assert primary.exists()
    assert (exports / "orders_20261226_091500.csv").exists()
    assert (exports / "orders_20261226_091000.csv").exists()
    assert not (exports / "orders_20261226_090500.csv").exists()
    assert not (exports / "orders_20261226_090000.csv").exists()


def test_prune_export_fallbacks_ignores_locked_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exports = tmp_path / "exports"
    exports.mkdir()

    old_file = exports / "orders_20261226_080000.csv"
    recent_file = exports / "orders_20261226_090000.csv"
    old_file.write_text("old", encoding="utf-8-sig")
    recent_file.write_text("recent", encoding="utf-8-sig")

    orig_unlink = Path.unlink

    def flaky_unlink(self: Path, *args, **kwargs):
        if self == old_file:
            raise PermissionError("locked")
        return orig_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", flaky_unlink)

    removed = prune_export_fallbacks(exports, keep=1)
    assert removed == []
    assert old_file.exists()