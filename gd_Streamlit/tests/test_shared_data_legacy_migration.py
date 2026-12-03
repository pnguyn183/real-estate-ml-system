from pathlib import Path

import pytest

from shared_data.config import DatabaseSettings
from shared_data.legacy_migration import (
    LegacyFixtureError,
    import_fixture,
    inspect_fixture,
)


FIXTURE = (
    Path(__file__).parent / "fixtures" / "shared_data" / "legacy_listings_v1.json"
)


def test_fixture_preview_reports_only_counts_and_fingerprint():
    summary = inspect_fixture(FIXTURE, "unit-fixture")

    assert summary.source_count == 4
    assert summary.importable_count == 2
    assert summary.quarantined_count == 2
    assert len(summary.source_fingerprint) == 64


def test_import_rejects_non_fixture_paths():
    with pytest.raises(LegacyFixtureError, match="restricted"):
        inspect_fixture(Path(__file__), "unit-fixture")


def test_import_cannot_write_to_development_target():
    settings = DatabaseSettings(
        "development",
        "postgresql://test:opaque@127.0.0.1:55432/homenest_dev",
        "homenest_dev",
        55432,
    )

    with pytest.raises(LegacyFixtureError, match="test"):
        import_fixture(FIXTURE, "unit-fixture", settings=settings)
