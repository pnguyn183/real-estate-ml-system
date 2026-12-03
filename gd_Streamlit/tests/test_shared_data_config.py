import pytest

from shared_data.config import (
    DatabaseSettings,
    GraphSettings,
    SharedDataConfigurationError,
    database_settings,
    graph_settings,
    validate_database_settings,
    validate_graph_settings,
)
from shared_data.graph import GraphProjectionError, Neo4jProjection


def test_database_target_requires_exact_local_development_or_test_url():
    settings = database_settings({
        "HOMENEST_DATA_TARGET": "test",
        "HOMENEST_DATABASE_URL":
            "postgresql://test:opaque@127.0.0.1:55433/homenest_test",
    })
    assert settings.target == "test"
    assert settings.database == "homenest_test"

    for target, url in (
        ("production", "postgresql://db.example/homenest"),
        ("test", "postgresql://test@db.example:55433/homenest_test"),
        ("test", "postgresql://test@127.0.0.1:55432/homenest_test"),
        ("test", "postgresql://test@127.0.0.1:55433/homenest_dev"),
        ("test", "postgresql://test@localhost:55433/homenest_test"),
    ):
        with pytest.raises(SharedDataConfigurationError):
            database_settings({
                "HOMENEST_DATA_TARGET": target,
                "HOMENEST_DATABASE_URL": url,
            })


def test_direct_settings_cannot_bypass_database_destination_guard():
    settings = DatabaseSettings(
        "test",
        "postgresql://test@db.example:55433/homenest_test",
        "homenest_test",
        55433,
    )
    with pytest.raises(SharedDataConfigurationError):
        validate_database_settings(settings)


def test_graph_target_must_match_local_test_endpoint_and_password_policy():
    settings = graph_settings({
        "HOMENEST_DATA_TARGET": "test",
        "HOMENEST_GRAPH_TARGET": "test",
        "HOMENEST_GRAPH_URL": "http://127.0.0.1:7481",
        "HOMENEST_GRAPH_USER": "neo4j",
        "HOMENEST_GRAPH_PASSWORD": "x" * 24,
    })
    assert settings.target == "test"
    assert settings.database == "neo4j"

    with pytest.raises(SharedDataConfigurationError):
        graph_settings({
            "HOMENEST_DATA_TARGET": "test",
            "HOMENEST_GRAPH_TARGET": "development",
            "HOMENEST_GRAPH_URL": "http://127.0.0.1:7481",
            "HOMENEST_GRAPH_USER": "neo4j",
            "HOMENEST_GRAPH_PASSWORD": "x" * 24,
        })

    with pytest.raises(SharedDataConfigurationError):
        validate_graph_settings(GraphSettings(
            "test", "http://graph.example:7481", "neo4j", "x" * 24,
        ))
    with pytest.raises(SharedDataConfigurationError):
        validate_graph_settings(GraphSettings(
            "test", "http://127.0.0.1:7481", "neo4j", "x" * 24,
            database="system",
        ))


def test_graph_rejects_mismatched_event_id_before_network_write():
    settings = GraphSettings(
        "test", "http://127.0.0.1:7481", "neo4j", "x" * 24,
    )

    class NoNetwork:
        def post(self, *args, **kwargs):
            pytest.fail("A mismatched event must be rejected before connecting.")

    graph = Neo4jProjection(settings, session=NoNetwork())
    with pytest.raises(GraphProjectionError, match="identity"):
        graph.apply_event("user.upserted", "expected", {"id": "different"})
