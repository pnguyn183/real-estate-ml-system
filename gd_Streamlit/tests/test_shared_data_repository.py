from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
import uuid

import pytest

from shared_data.config import DatabaseSettings
from shared_data.db import read_transaction
from shared_data.repository import SharedDataRepository, SharedDataValidationError


@pytest.fixture
def repository():
    settings = DatabaseSettings(
        "test",
        "postgresql://test:opaque@127.0.0.1:55433/homenest_test",
        "homenest_test",
        55433,
    )
    return SharedDataRepository(settings)


def test_listing_rejects_non_integer_price_before_opening_database(repository):
    with pytest.raises(SharedDataValidationError, match="price_vnd"):
        repository.upsert_listing(
            uuid.uuid4(),
            property_id=uuid.uuid4(),
            owner_id=uuid.uuid4(),
            location_id=None,
            publication_status="draft",
            transaction_type="sale",
            property_type="house",
            price_vnd=1.5,
            area_m2=100,
        )


def test_listing_rejects_non_finite_area_before_opening_database(repository):
    with pytest.raises(SharedDataValidationError, match="area_m2"):
        repository.upsert_listing(
            uuid.uuid4(),
            property_id=uuid.uuid4(),
            owner_id=uuid.uuid4(),
            location_id=None,
            publication_status="draft",
            transaction_type="sale",
            property_type="house",
            price_vnd=100_000_000,
            area_m2=float("inf"),
        )


def test_listing_search_is_public_parameterized_and_stably_paginated(repository, monkeypatch):
    class Cursor:
        def __init__(self, rows):
            self.rows = rows

        def fetchone(self):
            return self.rows[0] if self.rows else None

        def fetchall(self):
            return self.rows

    created = datetime(2026, 1, 2, tzinfo=timezone.utc)
    row = (
        {"id": 17, "title": "Public home", "type": "Nhà phố"},
        "published", "sale", "Nhà phố", 500_000_000, Decimal("80.00"),
        False, "user", created, created,
    )

    class Connection:
        def __init__(self):
            self.calls = []

        def execute(self, query, params=None):
            self.calls.append((query, params))
            return Cursor([(2,)] if query.startswith("SELECT count(*)") else [row])

    connection = Connection()

    @contextmanager
    def fake_read_transaction(settings):
        assert settings == repository.settings
        yield connection

    monkeypatch.setattr("shared_data.repository.read_transaction", fake_read_transaction)
    injection_like_query = "%' OR TRUE --"
    records, total = repository.search_public_listings(
        {
            "query": injection_like_query,
            "transaction": "sale",
            "property_type": "Nhà phố",
            "province_code": "79",
            "ward_code": "26737",
            "rental_period": "month",
            "min_price": 100_000_000,
            "max_price": 1_000_000_000,
            "min_area": 60,
            "max_area": 100,
            "bedrooms": 2,
            "bathrooms": 1,
            "order": "price_asc",
        },
        page=2,
        page_size=3,
    )

    count_sql, count_params = connection.calls[0]
    page_sql, page_params = connection.calls[1]
    assert total == 2
    assert records[0]["id"] == 17
    assert records[0]["price"] == 500_000_000
    assert records[0]["area"] == 80
    assert records[0]["status"] == "Bán"
    assert injection_like_query in count_params
    assert injection_like_query not in count_sql
    assert "l.is_synthetic IS FALSE" in page_sql
    assert "trim(l.source_type) <> ''" in page_sql
    assert "l.publication_status = 'published'" in page_sql
    assert "ORDER BY l.transaction_type" in page_sql
    assert page_sql.endswith("LIMIT %s OFFSET %s")
    assert page_params[-2:] == (3, 3)


def test_listing_search_rejects_invalid_paging_and_filter_keys(repository, monkeypatch):
    def no_connection(*args, **kwargs):
        pytest.fail("Invalid search options must fail before opening a database.")

    monkeypatch.setattr("shared_data.repository.read_transaction", no_connection)
    with pytest.raises(SharedDataValidationError, match="page_size"):
        repository.search_public_listings({}, page=1, page_size=100)
    with pytest.raises(SharedDataValidationError, match="unsupported fields"):
        repository.search_public_listings({"owner_id": "private"})


def test_read_transaction_sets_read_only_before_target_verification(monkeypatch):
    settings = DatabaseSettings(
        "test",
        "postgresql://test:opaque@127.0.0.1:55433/homenest_test",
        "homenest_test",
        55433,
    )

    class Cursor:
        def __init__(self, row=None):
            self.row = row

        def fetchone(self):
            return self.row

    class Transaction:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

    class Connection:
        def __init__(self):
            self.queries = []
            self.closed = False

        def transaction(self):
            return Transaction()

        def execute(self, query, params=None):
            self.queries.append(query)
            if query.startswith("SELECT current_database"):
                return Cursor(("homenest_test", "160000"))
            if "shared_data_environment" in query and "to_regclass" in query:
                return Cursor((None,))
            if "shared_data_schema_migrations" in query and "to_regclass" in query:
                return Cursor((None,))
            return Cursor()

        def close(self):
            self.closed = True

    connection = Connection()
    monkeypatch.setattr("shared_data.db.connect", lambda selected: connection)
    with read_transaction(settings) as active:
        assert active is connection
        assert connection.queries[0] == (
            "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
        )
    assert connection.closed
