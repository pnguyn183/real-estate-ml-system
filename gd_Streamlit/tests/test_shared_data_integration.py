import os
import uuid

import pytest

from shared_data.config import database_settings, graph_settings
from shared_data.db import DatabaseTargetError, write_transaction
from shared_data.graph import GraphProjectionError, GraphUnavailable, Neo4jProjection
from shared_data.migrations import apply_migrations
from shared_data.outbox import requeue_failed_event, run_once
from shared_data.repository import SharedDataRepository


pytestmark = pytest.mark.skipif(
    os.environ.get("HOMENEST_SHARED_DATA_INTEGRATION") != "1",
    reason="Requires the isolated shared-data PostgreSQL and Neo4j test services.",
)


@pytest.fixture(scope="module")
def settings():
    selected = database_settings()
    if selected.target != "test":
        pytest.fail("Shared-data integration tests require HOMENEST_DATA_TARGET=test.")
    apply_migrations(selected)
    return selected


def test_migrations_are_idempotent_and_versioned(settings):
    assert apply_migrations(settings) == []
    with write_transaction(settings) as connection:
        rows = connection.execute(
            "SELECT version, name, checksum FROM shared_data_schema_migrations ORDER BY version"
        ).fetchall()
        objects = {
            row[0] for row in connection.execute(
                """SELECT table_name FROM information_schema.tables
                   WHERE table_schema = 'public'"""
            ).fetchall()
        }
        indexes = {
            row[0] for row in connection.execute(
                """SELECT indexname FROM pg_indexes WHERE schemaname = 'public'"""
            ).fetchall()
        }
    assert [(row[0], row[1]) for row in rows] == [
        (1, "0001_canonical_core.sql"),
        (2, "0002_legacy_import_control.sql"),
        (3, "0003_legacy_import_ledger.sql"),
        (4, "0004_external_source_ingestion.sql"),
    ]
    assert len(rows[0][2]) == 64
    assert {
        "shared_data_environment", "app_users", "auth_identities", "locations",
        "administrative_location_aliases", "properties", "listings",
        "property_versions", "listing_versions", "price_observations", "government_documents",
        "government_price_rows", "valuations", "valuation_samples",
        "agent_runs", "admin_actions", "favorites", "shared_data_outbox",
        "legacy_import_batches", "legacy_record_crosswalk", "legacy_record_quarantine",
        "external_data_sources", "external_import_batches", "external_source_records",
        "external_record_processing_history", "external_import_records",
        "external_quarantine_records", "external_duplicate_candidates",
        "external_invalid_events",
    }.issubset(objects)
    assert {"locations_point_gix", "listings_public_search_idx",
            "shared_data_outbox_ready_idx", "external_import_batches_source_idx",
            "external_quarantine_status_idx"}.issubset(indexes)
    with write_transaction(settings) as connection:
        marker = connection.execute(
            "SELECT target, database_name FROM shared_data_environment WHERE singleton"
        ).fetchone()
    assert tuple(marker) == ("test", "homenest_test")


def test_database_environment_marker_blocks_cross_target_writes(settings):
    import psycopg

    with psycopg.connect(settings.dsn) as connection:
        connection.execute(
            "UPDATE shared_data_environment SET target = 'development' WHERE singleton"
        )
    try:
        with pytest.raises(DatabaseTargetError, match="not marked"):
            with write_transaction(settings):
                pytest.fail("A mismatched environment marker must block before yielding.")
    finally:
        with psycopg.connect(settings.dsn) as connection:
            connection.execute(
                "UPDATE shared_data_environment SET target = 'test' WHERE singleton"
            )
    with psycopg.connect(settings.dsn) as connection:
        connection.execute("DELETE FROM shared_data_environment WHERE singleton")
    try:
        with pytest.raises(DatabaseTargetError, match="not marked"):
            with write_transaction(settings):
                pytest.fail("A missing environment marker must block before yielding.")
    finally:
        with psycopg.connect(settings.dsn) as connection:
            connection.execute(
                """INSERT INTO shared_data_environment(singleton, target, database_name)
                   VALUES (TRUE, 'test', 'homenest_test')
                   ON CONFLICT (singleton) DO UPDATE SET
                     target = EXCLUDED.target, database_name = EXCLUDED.database_name"""
            )


def test_repository_and_outbox_commit_atomically_and_retry(settings):
    repository = SharedDataRepository(settings)
    user_id = uuid.uuid4()
    location_id = uuid.uuid4()
    property_id = uuid.uuid4()
    listing_id = uuid.uuid4()
    repository.create_user(
        user_id, issuer="homenest-test", subject=str(user_id), role="User"
    )
    conflicting_user = uuid.uuid4()
    with pytest.raises(ValueError, match="different user"):
        repository.create_user(
            conflicting_user, issuer="homenest-test", subject=str(user_id), role="User"
        )
    repository.create_location(
        location_id, admin_level="ward", canonical_name="Test Ward",
        admin_code=f"T-{location_id.hex[:8]}", latitude=10.75, longitude=106.67,
    )
    repository.create_property(
        property_id, location_id=location_id, address_status="unresolved",
        canonical_address={}, legacy_address={"source": "isolated-test"},
    )
    repository.upsert_listing(
        listing_id,
        property_id=property_id,
        owner_id=user_id,
        location_id=location_id,
        publication_status="draft",
        transaction_type="sale",
        property_type="house",
        price_vnd=3_000_000_000,
        area_m2=80,
    )

    with write_transaction(settings) as connection:
        rows = connection.execute(
            """SELECT event_type, entity_id, status FROM shared_data_outbox
               WHERE entity_id IN (%s, %s, %s, %s) ORDER BY created_at""",
            (user_id, location_id, property_id, listing_id),
        ).fetchall()
        assert connection.execute(
            "SELECT count(*) FROM app_users WHERE user_id = %s",
            (conflicting_user,),
        ).fetchone()[0] == 0
    assert [row[0] for row in rows] == [
        "user.upserted", "location.upserted", "property.upserted", "listing.upserted",
    ]
    assert all(row[2] == "pending" for row in rows)

    class FlakyGraph:
        calls = 0

        def apply_event(self, event_type, entity_id, payload):
            self.calls += 1
            if self.calls == 1:
                raise GraphUnavailable("test outage")

    graph = FlakyGraph()
    first = run_once(settings=settings, graph=graph, worker_id=f"test-{uuid.uuid4()}")
    assert first.state == "retry"
    with write_transaction(settings) as connection:
        connection.execute(
            "UPDATE shared_data_outbox SET next_attempt_at = now() WHERE event_id = %s",
            (uuid.UUID(first.event_id),),
        )
    second = run_once(settings=settings, graph=graph, worker_id=f"test-{uuid.uuid4()}")
    assert second.state == "processed"

    class InvalidGraph:
        def apply_event(self, event_type, entity_id, payload):
            raise GraphProjectionError("malformed event")

    failed = run_once(
        settings=settings, graph=InvalidGraph(), worker_id=f"test-{uuid.uuid4()}"
    )
    assert failed.state == "failed"
    requeue_failed_event(failed.event_id, settings=settings)
    with write_transaction(settings) as connection:
        status = connection.execute(
            "SELECT status, attempts FROM shared_data_outbox WHERE event_id = %s",
            (uuid.UUID(failed.event_id),),
        ).fetchone()
    assert tuple(status) == ("pending", 0)


def test_real_neo4j_projection_uses_canonical_postgres_ids(settings):
    graph = Neo4jProjection(graph_settings())
    graph.verify_target()
    repository = SharedDataRepository(settings)
    user_id = uuid.uuid4()
    property_id = uuid.uuid4()
    listing_id = uuid.uuid4()
    repository.create_user(
        user_id, issuer="homenest-test", subject=str(user_id), role="User"
    )
    repository.create_property(
        property_id, location_id=None, address_status="unresolved",
        canonical_address={}, legacy_address={},
    )
    _, version = repository.upsert_listing(
        listing_id,
        property_id=property_id,
        owner_id=user_id,
        location_id=None,
        publication_status="draft",
        transaction_type="sale",
        property_type="house",
        price_vnd=1_000_000_000,
        area_m2=60,
    )
    for _ in range(20):
        result = run_once(settings=settings, graph=graph)
        if result.state == "idle":
            break
        assert result.state == "processed"
    else:
        pytest.fail("The isolated outbox did not drain within the expected event limit.")
    assert graph.contains_node("Listing", str(listing_id))
    run_id = uuid.uuid4()
    repository.upsert_agent_run(
        run_id, agent_type="publication_review", subject_type="listing",
        subject_id=listing_id, status="succeeded", input_snapshot={},
        output_snapshot={"decision": "needs_review"},
    )
    run_result = run_once(settings=settings, graph=graph)
    assert run_result.state == "processed"
    run_state = graph.node_state("AgentRun", str(run_id))
    assert run_state is not None
    assert run_state["id"] == str(run_id)
    assert run_state["version"] == 1
    deleted_version = repository.soft_delete_listing(listing_id)
    deleted_result = run_once(settings=settings, graph=graph)
    assert deleted_result.state == "processed"
    assert deleted_result.event_id is not None
    with write_transaction(settings) as connection:
        deleted_outbox = connection.execute(
            "SELECT entity_id FROM shared_data_outbox WHERE event_id = %s",
            (uuid.UUID(deleted_result.event_id),),
        ).fetchone()
    assert deleted_outbox[0] == listing_id
    graph.apply_event("listing.upserted", str(listing_id), {
        "id": str(listing_id), "property_id": str(property_id),
        "owner_id": str(user_id), "location_id": None,
        "publication_status": "draft", "transaction_type": "sale",
        "property_type": "house", "is_synthetic": False, "version": version,
    })
    state = graph.node_state("Listing", str(listing_id))
    assert state is not None
    assert state["id"] == str(listing_id)
    assert state["publication_status"] == "deleted"
    assert state["version"] == deleted_version


def test_synthetic_fixture_import_is_resumable_and_quarantines_unsafe_rows(settings):
    from pathlib import Path

    from shared_data.legacy_migration import import_fixture, inspect_fixture

    fixture = (
        Path(__file__).parent / "fixtures" / "shared_data" / "legacy_listings_v1.json"
    )
    source_system = f"phase3-fixture-{uuid.uuid4().hex[:8]}"
    preview = inspect_fixture(fixture, source_system)
    assert (preview.source_count, preview.importable_count, preview.quarantined_count) == (
        4, 2, 2
    )

    first = import_fixture(fixture, source_system, batch_size=1, settings=settings)
    second = import_fixture(fixture, source_system, batch_size=2, settings=settings)
    assert first == second == preview
    conflict_fixture = (
        Path(__file__).parent / "fixtures" / "shared_data"
        / "legacy_listings_conflict_v1.json"
    )
    conflict = import_fixture(conflict_fixture, source_system, settings=settings)
    assert (conflict.source_count, conflict.importable_count, conflict.quarantined_count) == (
        1, 0, 1
    )

    with write_transaction(settings) as connection:
        batch = connection.execute(
            """SELECT status, source_count, processed_count, imported_count,
                      quarantined_count
               FROM legacy_import_batches
               WHERE source_system = %s AND source_fingerprint = %s""",
            (source_system, preview.source_fingerprint),
        ).fetchone()
        listings = connection.execute(
            """SELECT count(*), bool_and(is_synthetic)
               FROM listings WHERE source_type = 'legacy_fixture'
                 AND source_record_id IN ('101', '102')"""
        ).fetchone()
        reasons = {
            row[0] for row in connection.execute(
                """SELECT reason FROM legacy_record_quarantine
                   WHERE source_system = %s""",
                (source_system,),
            ).fetchall()
        }
        fixture_events = connection.execute(
            """SELECT count(*) FROM shared_data_outbox AS events
               JOIN legacy_record_crosswalk AS crosswalk
                 ON events.entity_id = crosswalk.canonical_id
               WHERE crosswalk.source_system = %s""",
            (source_system,),
        ).fetchone()[0]
    assert tuple(batch) == ("completed", 4, 4, 2, 2)
    assert tuple(listings) == (2, True)
    assert reasons == {
        "not_explicitly_synthetic", "invalid_area", "source_crosswalk_conflict",
    }
    assert fixture_events == 4


def test_public_listing_search_excludes_imported_synthetic_fixture(settings):
    from pathlib import Path

    from shared_data.legacy_migration import import_fixture

    fixture = (
        Path(__file__).parent / "fixtures" / "shared_data" / "legacy_listings_v1.json"
    )
    source_system = f"phase3-search-{uuid.uuid4().hex[:8]}"
    import_fixture(fixture, source_system, settings=settings)

    repository = SharedDataRepository(settings)
    queries = (
        {},
        {"query": "synthetic", "transaction": "sale", "property_type": "house"},
        {
            "transaction": "sale", "property_type": "house",
            "province_code": "79", "ward_code": "26737",
            "min_price": 1, "max_price": 10_000_000_000,
            "min_area": 1, "max_area": 1_000,
            "bedrooms": 1, "bathrooms": 1, "order": "price_desc",
        },
        {"transaction": "rent", "rental_period": "month", "order": "price_asc"},
        {"order": "area_asc"},
        {"order": "area_desc"},
    )
    for filters in queries:
        records, total = repository.search_public_listings(filters, page=2, page_size=9)
        assert records == []
        assert total == 0


def test_graph_rebuild_reconciles_projection_and_preserves_unowned_nodes(settings):
    from shared_data.rebuild import rebuild_projection, reconcile_projection

    graph = Neo4jProjection(graph_settings())
    unrelated_id = uuid.uuid4()
    graph._transaction([graph._statement(
        "CREATE (n:HomeNestUser {id: $id, note: 'unowned fixture node'}) RETURN n.id",
        id=str(unrelated_id),
    )])
    with pytest.raises(GraphProjectionError):
        graph.apply_event("user.upserted", str(unrelated_id), {
            "id": str(unrelated_id), "role": "User", "active": True, "version": 1,
        })

    report = rebuild_projection(settings=settings, graph=graph)
    assert report.is_consistent
    assert reconcile_projection(settings=settings, graph=graph).is_consistent
    unrelated = graph._transaction([graph._statement(
        "MATCH (n:HomeNestUser {id: $id}) RETURN properties(n)",
        id=str(unrelated_id),
    )])[0]["data"][0]["row"][0]
    assert unrelated == {"id": str(unrelated_id), "note": "unowned fixture node"}
