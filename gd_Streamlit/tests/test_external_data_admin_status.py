from contextlib import contextmanager
from datetime import datetime, timezone

from fastapi import HTTPException
import pytest

import api
import homenest.api.admin as admin_api
from shared_data.config import DatabaseSettings, SharedDataConfigurationError
from shared_data.external_data import ExternalDataRepository


def test_external_admin_status_uses_metadata_only_read_queries(monkeypatch):
    class Cursor:
        def __init__(self, rows):
            self.rows = rows

        def fetchall(self):
            return self.rows

    class Connection:
        def __init__(self):
            self.calls = []

        def execute(self, query, parameters=None):
            self.calls.append((query, parameters))
            if "FROM external_data_sources" in query:
                return Cursor([(
                    "test:source", "test/dataset", "Test publisher", "https://example.test/data",
                    "revision-1", "test-only", "approved", "test-approval",
                    datetime(2026, 11, 20, tzinfo=timezone.utc),
                    datetime(2026, 11, 20, tzinfo=timezone.utc),
                )])
            return Cursor([(
                "batch-1", "test:source", "revision-1", "a" * 64, "completed",
                None, 2, 1, 1, 1, 1, 0,
                datetime(2026, 11, 20, tzinfo=timezone.utc),
                datetime(2026, 11, 20, tzinfo=timezone.utc),
                datetime(2026, 11, 20, tzinfo=timezone.utc),
            )])

    connection = Connection()

    @contextmanager
    def fake_read_transaction(settings):
        assert settings.target == "test"
        yield connection

    monkeypatch.setattr("shared_data.external_data.read_transaction", fake_read_transaction)
    repository = ExternalDataRepository(DatabaseSettings(
        "test",
        "postgresql://test:opaque@127.0.0.1:55433/homenest_test",
        "homenest_test",
        55433,
    ))

    result = repository.read_admin_status(limit=1)

    assert result["sources"][0]["rights_review_status"] == "approved"
    assert result["batches"][0]["quarantined_count"] == 1
    assert [query.strip().split()[0] for query, _ in connection.calls] == ["SELECT", "SELECT"]
    assert all("normalized_record" not in query for query, _ in connection.calls)
    assert all(parameters == (1,) for _, parameters in connection.calls)


def test_external_admin_status_rejects_bad_limits_before_database_access():
    repository = ExternalDataRepository(DatabaseSettings(
        "test",
        "postgresql://test:opaque@127.0.0.1:55433/homenest_test",
        "homenest_test",
        55433,
    ))
    with pytest.raises(ValueError, match="between 1 and 100"):
        repository.read_admin_status(limit=0)


def test_external_admin_status_is_admin_only_and_has_stable_route(monkeypatch):
    expected = {"sources": [], "batches": []}
    monkeypatch.setattr(admin_api, "read_external_import_status", lambda: expected)

    with pytest.raises(HTTPException) as error:
        api.admin_external_data_status({"app_role": "User"})
    assert error.value.status_code == 403

    assert api.admin_external_data_status({"app_role": "Admin"}) == expected
    route = next(
        route for route in admin_api.router.routes
        if getattr(route, "path", None) == "/api/v1/admin/external-data/status"
    )
    assert getattr(route, "methods", None) == {"GET"}


def test_external_status_returns_service_unavailable_without_test_target(monkeypatch):
    class NonTestRepository:
        def __init__(self):
            raise SharedDataConfigurationError("TEST target required.")

    monkeypatch.setattr("shared_data.external_data.ExternalDataRepository", NonTestRepository)
    with pytest.raises(HTTPException) as error:
        api.read_external_import_status()
    assert error.value.status_code == 503
