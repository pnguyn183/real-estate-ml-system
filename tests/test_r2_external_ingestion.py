from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import uuid

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from processing.external_data_store import (
    ExternalMongoStore,
    validate_external_test_kafka_servers,
)
from processing.real_data_contract import (
    R2_SOURCE_SPEC,
    build_batch_event,
    build_listing_event,
)
from processing.real_data_pipeline import process_external_listing
from scraper.real_data_importer import (
    ImportBlockedError,
    import_snapshot,
)
from shared_data.config import DatabaseSettings, SharedDataConfigurationError
from shared_data.external_data import ExternalDataRepository
from shared_data.migrations import migration_files
from scraper.kafka_producer import KafkaDeliveryError
from tests.pipeline.test_agent_pipeline import Message, make_pipeline


_TEST_SOURCE = {
    "source_id": "test:synthetic-parquet-fixture",
    "dataset_id": "test/synthetic-parquet-fixture",
    "organization": "HomeNest isolated test",
    "download_url": "https://example.test/fixture",
    "revision": "fixture-revision-1",
    "license": "test-only",
}
_COLUMNS = [
    "name", "description", "property_type_name", "province_name", "district_name",
    "ward_name", "street_name", "price", "area", "published_at", "transaction_type",
]


def test_external_kafka_test_target_must_be_loopback():
    assert validate_external_test_kafka_servers(
        " 127.0.0.1:19092,localhost:9092,[::1]:9093 "
    ) == "127.0.0.1:19092,localhost:9092,[::1]:9093"
    with pytest.raises(RuntimeError, match="loopback"):
        validate_external_test_kafka_servers("broker.example.com:9092")


def _rows():
    return [
        {
            "name": "synthetic title 1",
            "description": "synthetic contact 0900000000",
            "property_type_name": "Nhà",
            "province_name": "Hồ Chí Minh",
            "district_name": "Quận Cũ",
            "ward_name": "Phường Cũ",
            "street_name": "Đường thử",
            "price": "2 tỷ",
            "area": 80.0,
            "published_at": "2026-02-01",
            "transaction_type": "Bán",
        },
        {
            "name": "synthetic rent",
            "description": "not exported",
            "property_type_name": "Căn hộ chung cư",
            "province_name": "Hồ Chí Minh",
            "district_name": "Quận Cũ",
            "ward_name": "Phường Cũ",
            "street_name": "Đường thử",
            "price": "20 triệu/tháng",
            "area": 70.0,
            "published_at": "2026-02-02",
            "transaction_type": "Cho thuê",
        },
        {
            "name": "synthetic outside province",
            "description": "not exported",
            "property_type_name": "Nhà",
            "province_name": "Hà Nội",
            "district_name": "Quận Cũ",
            "ward_name": "Phường Cũ",
            "street_name": "Đường thử",
            "price": "3 tỷ",
            "area": 90.0,
            "published_at": "2026-02-03",
            "transaction_type": "Bán",
        },
        {
            "name": "synthetic unsupported type",
            "description": "not exported",
            "property_type_name": "Loại chưa biết",
            "province_name": "Hồ Chí Minh",
            "district_name": "Quận Cũ",
            "ward_name": "Phường Cũ",
            "street_name": "Đường thử",
            "price": "4 tỷ",
            "area": 100.0,
            "published_at": "2026-02-04",
            "transaction_type": "Bán",
        },
        {
            "name": "synthetic missing price",
            "description": "not exported",
            "property_type_name": "Đất",
            "province_name": "TP. Hồ Chí Minh",
            "district_name": "Quận Cũ",
            "ward_name": "Phường Cũ",
            "street_name": "Đường thử",
            "price": None,
            "area": 100.0,
            "published_at": "2026-02-05",
            "transaction_type": "sale",
        },
    ]


def _write_snapshot(directory: Path, rows=None, *, include_transaction=True):
    directory.mkdir(parents=True, exist_ok=True)
    material = _rows() if rows is None else rows
    columns = _COLUMNS if include_transaction else [c for c in _COLUMNS if c != "transaction_type"]
    table = pa.Table.from_pylist([{key: row.get(key) for key in columns} for row in material])
    path = directory / "part-000.parquet"
    pq.write_table(table, path, row_group_size=2)
    return path


def _approval(directory: Path, source=_TEST_SOURCE, *, status="approved"):
    path = directory / "rights-approval.json"
    path.write_text(
        json.dumps({
            **source,
            "rights_review_status": status,
            "approval_reference": "R2-TEST-ONLY",
            "reviewed_at": datetime.now(timezone.utc).isoformat(),
        }),
        encoding="utf-8",
    )
    return path


class _Producer:
    def __init__(self, *, fail_at=None):
        self.sent = []
        self.fail_at = fail_at
        self.pending = []

    def produce(self, topic, key, value, callback=None):
        payload = json.loads(value)
        self.sent.append((topic, key, payload))
        if callback:
            error = "test delivery failure" if len(self.sent) == self.fail_at else None
            self.pending.append((callback, error))

    def flush(self, _timeout):
        assert _timeout > 0
        while self.pending:
            callback, error = self.pending.pop(0)
            callback(error, None)
        return 0


def test_importer_dry_run_filters_only_explicit_hcm_sales_and_never_exports_text(tmp_path):
    snapshot = tmp_path / "source-snapshot"
    _write_snapshot(snapshot)
    approval = _approval(tmp_path)
    report = import_snapshot(
        snapshot, approval, limit=10, max_scan_rows=20, batch_size=2,
        source_spec=_TEST_SOURCE,
    )
    assert report["status"] == "DRY_RUN_COMPLETE"
    assert report["dry_run"] is True
    assert report["rows_read"] == 5
    assert report["events_prepared"] == 2
    assert report["filtered"] == {
        "not_a_sale": 1,
        "outside_target_province": 1,
        "unsupported_property_type": 1,
    }

    event, reason = build_listing_event(
        _rows()[0],
        source={**_TEST_SOURCE, "rights_review_status": "approved", "approval_reference": "TEST"},
        batch_id=str(uuid.uuid4()),
        snapshot_checksum="a" * 64,
        ingested_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
    )
    assert reason is None
    assert event is not None
    assert event["record"]["fingerprint_kind"] == "internal_sha256_not_source_record_id"
    assert event["record"]["source_record_id"] is None
    assert "description" not in event["record"] and "name" not in event["record"]
    assert event["record"]["price_raw"] == "2 tỷ"
    assert event["record"]["price_currency"] is None
    assert event["record"]["price_scale"] is None
    assert "snapshot_row_offset" not in event["record"]["raw_payload_reference"]

    row = {**_rows()[0], "bedroom_count": 2}
    first, _ = build_listing_event(
        row, source={**_TEST_SOURCE, "rights_review_status": "approved", "approval_reference": "TEST"},
        batch_id=str(uuid.uuid4()), snapshot_checksum="a" * 64, snapshot_row_offset=4,
    )
    same_listing, _ = build_listing_event(
        {**row, "name": "another title", "description": "different contact 0911111111"},
        source={**_TEST_SOURCE, "rights_review_status": "approved", "approval_reference": "TEST"},
        batch_id=str(uuid.uuid4()), snapshot_checksum="a" * 64, snapshot_row_offset=4,
    )
    distinct_row, _ = build_listing_event(
        row, source={**_TEST_SOURCE, "rights_review_status": "approved", "approval_reference": "TEST"},
        batch_id=str(uuid.uuid4()), snapshot_checksum="a" * 64, snapshot_row_offset=5,
    )
    assert first is not None and same_listing is not None and distinct_row is not None
    assert first["event_id"] == same_listing["event_id"]
    assert first["event_id"] != distinct_row["event_id"]
    assert first["record"]["raw_payload_reference"]["snapshot_row_offset"] == 4
    assert "another title" not in json.dumps(same_listing)
    assert "different contact" not in json.dumps(same_listing)


def test_importer_publish_is_test_only_acknowledged_checkpointed_and_resumable(tmp_path):
    snapshot = tmp_path / "source-snapshot"
    _write_snapshot(snapshot)
    approval = _approval(tmp_path)
    checkpoint = tmp_path / "private-state" / "import.json"
    producer = _Producer()
    environment = {
        "HOMENEST_DATA_TARGET": "test",
        "KAFKA_TEST_BOOTSTRAP_SERVERS": "127.0.0.1:19092",
    }
    first = import_snapshot(
        snapshot, approval, limit=1, max_scan_rows=20, batch_size=2,
        publish=True, topic="real_estate_raw", checkpoint_path=checkpoint,
        producer=producer, source_spec=_TEST_SOURCE, environ=environment,
    )
    state = json.loads(checkpoint.read_text(encoding="utf-8"))
    assert first["status"] == "PARTIAL_LIMIT_REACHED"
    assert state["next_row_offset"] == 1
    assert state["started_published"] is True and state["completed"] is False

    resumed = import_snapshot(
        snapshot, approval, limit=10, max_scan_rows=20, batch_size=2,
        publish=True, topic="real_estate_raw", checkpoint_path=checkpoint,
        producer=producer, source_spec=_TEST_SOURCE, environ=environment,
    )
    state = json.loads(checkpoint.read_text(encoding="utf-8"))
    assert resumed["status"] == "COMPLETED"
    assert resumed["events_published"] == 1
    assert state["completed"] is True
    assert [item[2]["event_type"] for item in producer.sent] == [
        "homenest.external_import_batch",
        "homenest.external_listing",
        "homenest.external_import_batch",
        "homenest.external_listing",
        "homenest.external_import_batch",
    ]
    assert [
        item[2]["import"]["status"]
        for item in producer.sent if item[2]["event_type"] == "homenest.external_import_batch"
    ] == ["started", "partial", "completed"]
    assert all(item[1] == state["batch_id"] for item in producer.sent)


def test_importer_delivery_failure_does_not_advance_the_source_checkpoint(tmp_path):
    snapshot = tmp_path / "source-snapshot"
    _write_snapshot(snapshot, _rows()[:1])
    approval = _approval(tmp_path)
    checkpoint = tmp_path / "private-state" / "import.json"
    with pytest.raises(KafkaDeliveryError):
        import_snapshot(
            snapshot, approval, limit=10, publish=True,
            checkpoint_path=checkpoint, producer=_Producer(fail_at=1),
            source_spec=_TEST_SOURCE,
            environ={
                "HOMENEST_DATA_TARGET": "test",
                "KAFKA_TEST_BOOTSTRAP_SERVERS": "127.0.0.1:19092",
            },
        )
    state = json.loads(checkpoint.read_text(encoding="utf-8"))
    assert state["next_row_offset"] == 0
    assert state["started_published"] is False


def test_importer_classifies_snapshot_without_source_transaction_column(tmp_path):
    snapshot = tmp_path / "source-snapshot"
    rows = _rows()[:1]
    rows[0]["name"] = "Cần bán nhà"
    _write_snapshot(snapshot, rows, include_transaction=False)
    approved = _approval(tmp_path)
    report = import_snapshot(snapshot, approved, source_spec=_TEST_SOURCE)

    assert report["status"] == "DRY_RUN_COMPLETE"
    assert report["transaction_classification_counts"] == {
        "SALE": 1,
        "RENT": 0,
        "AMBIGUOUS": 0,
        "UNKNOWN": 0,
    }
    assert report["events_prepared"] == 0
    assert report["filtered"] == {"inferred_transaction_policy_not_approved": 1}


def test_importer_refuses_non_test_publish_and_stale_checkpoint_snapshot(tmp_path):
    snapshot = tmp_path / "source-snapshot"
    parquet = _write_snapshot(snapshot, _rows()[:1])
    approval = _approval(tmp_path)
    producer = _Producer()
    checkpoint = tmp_path / "private-state" / "import.json"
    with pytest.raises(ImportBlockedError, match="HOMENEST_DATA_TARGET=test"):
        import_snapshot(
            snapshot, approval, publish=True, checkpoint_path=checkpoint,
            producer=producer, source_spec=_TEST_SOURCE,
            environ={"KAFKA_TEST_BOOTSTRAP_SERVERS": "127.0.0.1:19092"},
        )
    partial = import_snapshot(
        snapshot, approval, limit=1, publish=True, checkpoint_path=checkpoint,
        producer=producer, source_spec=_TEST_SOURCE,
        environ={
            "HOMENEST_DATA_TARGET": "test",
            "KAFKA_TEST_BOOTSTRAP_SERVERS": "127.0.0.1:19092",
        },
    )
    assert partial["status"] == "COMPLETED"
    changed = _rows()[:1]
    changed[0]["price"] = "2.1 tỷ"
    pq.write_table(pa.Table.from_pylist(changed), parquet)
    with pytest.raises(ImportBlockedError, match="revision/checksum"):
        import_snapshot(
            snapshot, approval, publish=True, checkpoint_path=checkpoint,
            producer=producer, source_spec=_TEST_SOURCE,
            environ={
                "HOMENEST_DATA_TARGET": "test",
                "KAFKA_TEST_BOOTSTRAP_SERVERS": "127.0.0.1:19092",
            },
        )


def _pinned_event():
    source = {
        **R2_SOURCE_SPEC,
        "rights_review_status": "approved",
        "approval_reference": "R2-TEST-ONLY",
    }
    row = {
        "name": "synthetic title",
        "description": "synthetic contact 0900000000",
        "property_type_name": "Nhà",
        "province_name": "Hồ Chí Minh",
        "district_name": "Quận Cũ",
        "ward_name": "Phường Cũ",
        "street_name": "Đường thử",
        "price": "2 tỷ",
        "area": 80.0,
        "published_at": "2026-03-01",
        "transaction_type": "Bán",
    }
    event, reason = build_listing_event(
        row,
        source=source,
        batch_id=str(uuid.uuid4()),
        snapshot_checksum="b" * 64,
        ingested_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
    )
    assert reason is None
    assert event is not None
    return event


def test_r1_normalization_and_model_eligibility_remain_conservative_for_dataset_gaps():
    event = _pinned_event()
    processed = process_external_listing(
        event,
        crosswalk_rows=(),
        processed_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
    )
    assert processed["address_mapping_status"] == "UNRESOLVED"
    assert processed["address"]["canonical_ward_code"] is None
    assert processed["price_vnd"] is None
    assert processed["process_status"] == "QUARANTINED"
    assert processed["stage_statuses"]["REVIEW_REQUIRED"] is True
    assert processed["stage_statuses"]["VALUATION_ELIGIBLE"] is False
    assert processed["stage_statuses"]["ML_TRAINING_ELIGIBLE"] is False
    assert processed["source_record_id"] is None
    assert processed["assigned_homeowner_id"] is None
    assert processed["raw_data_modified"] is False


class _Collection:
    def __init__(self):
        self.documents = []
        self.indexes = []

    def create_index(self, *args, **kwargs):
        self.indexes.append((args, kwargs))

    def find_one(self, query):
        return next(
            (row for row in self.documents if all(row.get(k) == v for k, v in query.items())),
            None,
        )

    def update_one(self, query, update, upsert=False):
        current = self.find_one(query)
        inserted = current is None
        if inserted and not upsert:
            return
        if inserted:
            current = dict(query)
            self.documents.append(current)
        if inserted:
            current.update(update.get("$setOnInsert", {}))
        current.update(update.get("$set", {}))


class _Database(dict):
    def __missing__(self, key):
        self[key] = _Collection()
        return self[key]


def test_mongo_external_store_is_idempotent_and_keeps_raw_envelope_separate():
    event = _pinned_event()
    processed = process_external_listing(
        event,
        processed_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
    )
    database = _Database()
    store = ExternalMongoStore(database)
    first = store.persist_listing(event, processed)
    repeated = store.persist_listing(event, processed)
    assert first["stage_statuses"]["RAW_STORED"] is True
    assert repeated["stage_statuses"]["RAW_STORED"] is True
    assert len(database["external_raw_records"].documents) == 1
    raw_record = database["external_raw_records"].documents[0]["record"]
    assert "description" not in raw_record and "name" not in raw_record
    assert len(database["external_derived_records"].documents) == 1
    assert database["external_quarantine_records"].documents[0]["status"] == "open"


class _Cursor:
    def __init__(self, row=None):
        self.row = row

    def fetchone(self):
        return self.row


class _Connection:
    def __init__(self, source):
        self.source = source
        self.calls = []

    def execute(self, query, params=None, **_kwargs):
        assert not _kwargs
        self.calls.append((query, params))
        if "SELECT dataset_id, organization" in query:
            return _Cursor((
                self.source["dataset_id"], self.source["organization"],
                self.source["download_url"], self.source["license"],
                "approved", self.source["approval_reference"],
            ))
        if "SELECT source_id, source_revision" in query:
            return _Cursor((
                self.source["source_id"], self.source["revision"],
                "b" * 64,
            ))
        return _Cursor()


@contextmanager
def _fake_write_transaction(connection):
    yield connection


def test_postgres_external_repository_is_test_only_and_uses_idempotent_keys(monkeypatch):
    development = DatabaseSettings(
        "development", "postgresql://test@127.0.0.1:55432/homenest_dev",
        "homenest_dev", 55432,
    )
    with pytest.raises(SharedDataConfigurationError, match="test"):
        ExternalDataRepository(development)

    event = _pinned_event()
    processed = process_external_listing(
        event,
        processed_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
    )
    test_settings = DatabaseSettings(
        "test", "postgresql://test@127.0.0.1:55433/homenest_test",
        "homenest_test", 55433,
    )
    connection = _Connection(event["source"])
    monkeypatch.setattr(
        "shared_data.external_data.write_transaction",
        lambda _settings: (
            _fake_write_transaction(connection)
            if _settings.target == "test"
            else pytest.fail("Only TEST settings may reach the transaction adapter.")
        ),
    )
    repository = ExternalDataRepository(test_settings)
    record_id = repository.persist_listing(event, processed)
    assert isinstance(record_id, uuid.UUID)
    sql = "\n".join(query for query, _ in connection.calls)
    assert "external_source_records" in sql
    assert "ON CONFLICT (source_id, dataset_id, source_revision, record_fingerprint)" in sql
    assert "external_record_processing_history" in sql
    assert all(
        "synthetic contact" not in json.dumps(params, default=str)
        for _, params in connection.calls
    )
    assert all(
        query.count("%s") == len(params or ())
        for query, params in connection.calls
    )


def test_batch_progress_is_monotonic_in_mongo_and_postgres_test_adapters(monkeypatch):
    source = {
        **_TEST_SOURCE,
        "rights_review_status": "approved",
        "approval_reference": "R2-TEST-ONLY",
    }
    batch_id = str(uuid.uuid4())
    checksum = "b" * 64
    database = _Database()
    store = ExternalMongoStore(database)
    for status, rows_read in (
        ("started", 0), ("partial", 2), ("started", 1),
        ("completed", 5), ("partial", 3),
    ):
        event = build_batch_event(
            source=source,
            batch_id=batch_id,
            snapshot_checksum=checksum,
            status=status,
            counts={
                "rows_read": rows_read,
                "events_published": rows_read,
                "filtered": 0,
                "errors": 0,
            },
        )
        store.persist_batch_event(event)
    mongo_batch = database["external_import_batches"].documents[0]
    assert mongo_batch["status"] == "completed"
    assert mongo_batch["counts"]["rows_read"] == 5

    settings = DatabaseSettings(
        "test", "postgresql://test@127.0.0.1:55433/homenest_test",
        "homenest_test", 55433,
    )
    connection = _Connection(source)
    monkeypatch.setattr(
        "shared_data.external_data.write_transaction",
        lambda _settings: (
            _fake_write_transaction(connection)
            if _settings.target == "test"
            else pytest.fail("Only TEST settings may reach the transaction adapter.")
        ),
    )
    ExternalDataRepository(settings).persist_batch_event(
        build_batch_event(
            source=source,
            batch_id=batch_id,
            snapshot_checksum=checksum,
            status="partial",
            counts={"rows_read": 2, "events_published": 1, "filtered": 1, "errors": 0},
        )
    )
    update = next(
        query for query, _ in connection.calls
        if "UPDATE SET" in query and "external_import_batches.status" in query
    )
    assert "EXCLUDED.status = 'started' THEN 'partial'" in update
    assert all(
        query.count("%s") == len(params or ())
        for query, params in connection.calls
    )


def test_pipeline_routes_external_events_to_separate_test_store_and_checkpoint(
    monkeypatch, make_pipeline,
):
    monkeypatch.setenv("HOMENEST_DATA_TARGET", "test")
    monkeypatch.setenv("HOMENEST_EXTERNAL_INGESTION_ENABLED", "true")
    monkeypatch.setenv("KAFKA_EXTERNAL_TEST_BOOTSTRAP_SERVERS", "127.0.0.1:19092")
    monkeypatch.setenv("MONGO_EXTERNAL_TEST_URI", "mongodb://127.0.0.1:27018")
    monkeypatch.setenv("MONGO_EXTERNAL_TEST_DB", "homenest_external_test")
    pipeline = make_pipeline(kafka_bootstrap_servers="127.0.0.1:19092")
    event = {
        "event_type": "homenest.external_listing",
        "event_id": "a" * 64,
        "record": {},
        "import": {},
        "source": {},
    }
    pipeline.consumer.messages = [Message(json.dumps(event).encode("utf-8"))]
    monkeypatch.setattr(
        pipeline,
        "process_external_event_with_retry",
        lambda payload: {
            "event_id": payload["event_id"],
            "process_status": "REVIEW_REQUIRED",
            "address_mapping_status": "UNRESOLVED",
            "quality_reasons": ["test_only"],
            "stage_statuses": {"REVIEW_REQUIRED": True},
        },
    )
    monkeypatch.setattr(
        pipeline, "process_payload",
        lambda _payload: pytest.fail(
            f"External events must not enter the legacy listing/ML path: {sorted(_payload)}."
        ),
    )
    pipeline.consume_forever(max_messages=1)
    assert pipeline.consumer.commits == [("real_estate_raw", 0, 8)]
    external_db = pipeline.external_mongo_client["homenest_external_test"]
    assert len(external_db["external_offset_checkpoint"].documents) == 1
    assert pipeline.db["offset_checkpoint"].documents == []
    assert pipeline.raw_collection.documents == []
    assert pipeline.feature_collection.documents == []


def test_malformed_external_event_is_hash_audited_not_saved_to_legacy_raw_dlq(
    monkeypatch, make_pipeline,
):
    monkeypatch.setenv("HOMENEST_DATA_TARGET", "test")
    monkeypatch.setenv("HOMENEST_EXTERNAL_INGESTION_ENABLED", "true")
    monkeypatch.setenv("KAFKA_EXTERNAL_TEST_BOOTSTRAP_SERVERS", "127.0.0.1:19092")
    monkeypatch.setenv("MONGO_EXTERNAL_TEST_URI", "mongodb://127.0.0.1:27018")
    monkeypatch.setenv("MONGO_EXTERNAL_TEST_DB", "homenest_external_test")
    pipeline = make_pipeline(kafka_bootstrap_servers="127.0.0.1:19092")
    payload = b'{"event_type":"homenest.external_listing",broken-json'
    persisted = []
    pipeline.external_store.persist_invalid = lambda **values: persisted.append(values)

    class _TestRepository:
        def persist_invalid_event(self, **_values):
            assert _values["error_code"] == "malformed_external_event"
            assert "payload" not in _values
            return None

    monkeypatch.setattr(
        "shared_data.external_data.ExternalDataRepository", _TestRepository
    )
    pipeline.consumer.messages = [Message(payload)]
    pipeline.consume_forever(max_messages=1)
    assert len(persisted) == 1
    assert persisted[0]["payload_sha256"] == hashlib.sha256(payload).hexdigest()
    assert persisted[0]["error_code"] == "malformed_external_event"
    assert "payload" not in persisted[0]
    assert pipeline.dlq_collection.documents == []
    assert pipeline.consumer.commits == [("real_estate_raw", 0, 8)]


def test_shared_data_migration_is_additive_and_keeps_external_entities_separate():
    migrations = migration_files()
    assert [version for version, *_ in migrations] == [1, 2, 3, 4]
    assert migrations[-1][1].name == "0004_external_source_ingestion.sql"
    sql = migrations[-1][3]
    assert "CREATE TABLE external_source_records" in sql
    assert "CREATE TABLE external_duplicate_candidates" in sql
    assert "CREATE TABLE listings (" not in sql
    assert "owner_id UUID NOT NULL" not in sql
