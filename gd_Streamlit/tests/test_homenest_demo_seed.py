import json
import os
import sqlite3
from pathlib import Path

from homenest.data import storage
from homenest.portal.services.catalog import demo_catalog_enabled, public_catalog
from homenest.listings.listing_address import is_current_address_record
from scripts.seed_homenest_demo import (
    DATASET_ID,
    build_listings,
    reset,
    seed,
    verify,
)


def test_demo_listing_distribution_and_valuation_cluster():
    listings = build_listings()
    rerun = build_listings()
    assert len(listings) == 180
    assert [row["micro_features"] for row in listings] == [row["micro_features"] for row in rerun]
    assert len({row["type"] for row in listings}) >= 4
    cluster = [
        row for row in listings
        if row["type"] == "Căn hộ"
        and row["ward"] == "Phường Sài Gòn"
        and row["province"] == "Thành phố Hồ Chí Minh"
        and row["publication_status"] == "published"
    ]
    assert len(cluster) == 32
    assert len([row for row in cluster if row["status"] == "Bán"]) == 27
    assert all(row["is_synthetic"] and row["demo_dataset_id"] == DATASET_ID for row in listings)
    assert all(is_current_address_record(row) for row in listings)
    assert all("district" not in row for row in listings)
    rentals = [row for row in cluster if row["status"] == "Cho thuê"]
    assert len(rentals) == 5
    assert all(row["rental_period"] == "month" for row in rentals)
    assert len({row["micro_features"]["building_id"] for row in rentals}) == 1
    assert len({row["micro_features"]["project_id"] for row in cluster}) > 1
    assert any(row["micro_features"]["project_id"] == rentals[0]["micro_features"]["project_id"]
               and row["micro_features"]["building_id"] != rentals[0]["micro_features"]["building_id"]
               for row in cluster)


def test_seed_verify_rerun_and_reset(tmp_path):
    data_dir = tmp_path / "homenest_demo"
    result = seed(data_dir)
    assert result["listing_count"] == 180
    assert verify(data_dir)["account_count"] == 12

    connection = sqlite3.connect(data_dir / "accounts.sqlite3")
    try:
        connection.execute(
            "INSERT INTO accounts (email, full_name, password_salt, password_hash, role) "
            "VALUES (?, ?, ?, ?, ?)",
            ("existing@example.test", "Existing User", b"salt", b"hash", "User"),
        )
        connection.commit()
    finally:
        connection.close()
    assert verify(data_dir)["account_count"] == 12

    seed(data_dir)
    rows = json.loads((data_dir / "properties.json").read_text(encoding="utf-8"))
    assert len(rows) == 180
    connection = sqlite3.connect(data_dir / "accounts.sqlite3")
    try:
        count = connection.execute(
            "SELECT COUNT(*) FROM accounts WHERE email LIKE '%@demo.homenest.invalid'"
        ).fetchone()[0]
        existing_count = connection.execute(
            "SELECT COUNT(*) FROM accounts WHERE email = 'existing@example.test'"
        ).fetchone()[0]
    finally:
        connection.close()
    assert count == 12
    assert existing_count == 1

    reset(data_dir)
    assert not (data_dir / "demo_manifest.json").exists()
    assert json.loads((data_dir / "properties.json").read_text(encoding="utf-8")) == []


def test_demo_mode_requires_server_marker(tmp_path, monkeypatch):
    data_dir = tmp_path / "homenest_demo"
    data_dir.mkdir()
    monkeypatch.setattr(storage, "DATA_DIR", data_dir)
    monkeypatch.setattr(storage, "DATA_FILE", data_dir / "properties.json")
    synthetic = {
        "id": 900001,
        "title": "Demo",
        "type": "Căn hộ",
        "status": "Bán",
        "price": 100,
        "area": 1,
        "location": "Phường Sài Gòn, TP.HCM",
        "publication_status": "published",
        "is_synthetic": True,
        "source_type": "synthetic",
    }
    monkeypatch.setenv("HOMENEST_DEMO_MODE", "1")
    monkeypatch.setenv("HOMENEST_DATA_DIR", str(data_dir))
    assert not demo_catalog_enabled()
    assert public_catalog([synthetic]) == []

    records = build_listings()
    (data_dir / "properties.json").write_text(json.dumps(records), encoding="utf-8")
    (data_dir / "demo_manifest.json").write_text(json.dumps({
        "dataset_id": DATASET_ID,
        "synthetic": True,
        "isolated": True,
        "data_dir": str(data_dir.resolve()),
        "listing_count": len(records),
    }), encoding="utf-8")
    assert demo_catalog_enabled()
    assert public_catalog([records[0]]) == [records[0]]
    assert public_catalog([synthetic]) == []
    assert public_catalog([dict(records[0], demo_dataset_id="other-dataset")]) == []
    monkeypatch.setenv("HOMENEST_DATA_DIR", str(tmp_path / "another_demo"))
    assert not demo_catalog_enabled()
    monkeypatch.setenv("HOMENEST_DATA_DIR", str(data_dir))
    mixed = [*records, dict(records[0], id=999001, is_synthetic=False, demo_dataset_id="real")]
    (data_dir / "properties.json").write_text(json.dumps(mixed), encoding="utf-8")
    (data_dir / "demo_manifest.json").write_text(json.dumps({
        "dataset_id": DATASET_ID,
        "synthetic": True,
        "isolated": True,
        "data_dir": str(data_dir.resolve()),
        "listing_count": len(mixed),
    }), encoding="utf-8")
    assert not demo_catalog_enabled()
