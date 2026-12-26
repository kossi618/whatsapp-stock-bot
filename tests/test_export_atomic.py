import csv
from pathlib import Path
import pytest

from app.services.inventory import write_orders_csv_atomic  # ou ton module cible


def test_write_orders_csv_atomic_utf8_bom_semicolon_and_no_tmp(tmp_path: Path):
    exports_dir = tmp_path / "exports"
    out_path = exports_dir / "orders.csv"

    headers = [
        "id",
        "customer_phone",
        "sku",
        "quantity",
        "total_fcfa",
        "status",
        "created_at",
    ]
    rows = [
        [7, "22890112233", "ECO-BT", 1, 8500, "EN_ATTENTE_TMONEY_FLOOZ", "2026-12-25 06:58:54"],
        [8, "22891223344", "COQ-IP13", 2, 6000, "PAYÉE", "2026-12-26 10:15:00"],
    ]

    result_path = write_orders_csv_atomic(out_path, headers, rows)

    assert result_path == out_path
    assert out_path.exists()

    raw = out_path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "Le BOM UTF-8 (utf-8-sig) doit être présent"

    decoded = raw.decode("utf-8-sig")
    parsed = list(csv.reader(decoded.splitlines(), delimiter=";"))
    assert parsed[0] == headers
    assert parsed[1] == ["7", "22890112233", "ECO-BT", "1", "8500", "EN_ATTENTE_TMONEY_FLOOZ", "2026-12-25 06:58:54"]
    assert parsed[2] == ["8", "22891223344", "COQ-IP13", "2", "6000", "PAYÉE", "2026-12-26 10:15:00"]

    leftovers = [p.name for p in exports_dir.iterdir() if p.name != "orders.csv"]
    assert leftovers == [], f"Fichiers temporaires résiduels détectés : {leftovers}"


def test_write_orders_csv_atomic_cleans_tmp_on_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    exports_dir = tmp_path / "exports"
    out_path = exports_dir / "orders.csv"

    def fail_replace(src, dst):
        raise PermissionError("Fichier verrouillé sous Windows")

    monkeypatch.setattr("os.replace", fail_replace)

    with pytest.raises(PermissionError):
        write_orders_csv_atomic(
            out_path,
            headers=["id", "sku"],
            rows=[[1, "CLAV-01"]],
        )

    assert list(exports_dir.iterdir()) == [], "Le fichier .tmp doit être nettoyé en cas d'échec"