"""Mongo persistence adapters for external ingestion; callers enforce TEST mode."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
import hashlib
import ipaddress
from typing import Any
from urllib.parse import urlsplit


def event_key(event: Mapping[str, Any]) -> dict[str, Any]:
    source = event.get("source")
    imported = event.get("import")
    record = event.get("record")
    if not isinstance(source, Mapping) or not isinstance(imported, Mapping):
        raise ValueError("External event identity is incomplete.")
    if isinstance(record, Mapping):
        fingerprint = record.get("record_fingerprint")
    else:
        fingerprint = None
    if fingerprint:
        return {
            "source_id": source["source_id"],
            "dataset_id": source["dataset_id"],
            "revision": source["revision"],
            "record_fingerprint": fingerprint,
        }
    return {"batch_id": imported["batch_id"]}


def payload_digest(payload: bytes | None) -> str:
    return hashlib.sha256(payload or b"").hexdigest()


class ExternalMongoStore:
    """Keep immutable source envelopes and update only derived/quarantine state."""

    def __init__(self, database):
        self.raw = database["external_raw_records"]
        self.derived = database["external_derived_records"]
        self.quarantine = database["external_quarantine_records"]
        self.batches = database["external_import_batches"]
        self.invalid = database["external_invalid_events"]
        self.offset_checkpoint = database["external_offset_checkpoint"]
        record_index = [
            ("source_id", 1), ("dataset_id", 1), ("revision", 1), ("record_fingerprint", 1),
        ]
        self.raw.create_index(record_index, unique=True, name="external_raw_identity_unique")
        self.derived.create_index(record_index, unique=True, name="external_derived_identity_unique")
        self.quarantine.create_index(record_index, unique=True, name="external_quarantine_identity_unique")
        self.batches.create_index("batch_id", unique=True, name="external_batch_id_unique")
        self.invalid.create_index("event_id", unique=True, name="external_invalid_event_unique")
        self.offset_checkpoint.create_index(
            [("group_id", 1), ("topic", 1), ("partition", 1)],
            unique=True,
            name="external_offset_checkpoint_unique",
        )

    def persist_listing(
        self,
        event: Mapping[str, Any],
        processed: Mapping[str, Any],
    ) -> dict[str, Any]:
        source = event["source"]
        imported = event["import"]
        record = event["record"]
        key = event_key(event)
        now = processed["processed_at"]
        self.raw.update_one(
            key,
            {
                "$setOnInsert": {
                    **key,
                    "event_id": event["event_id"],
                    "batch_id": imported["batch_id"],
                    "source": dict(source),
                    "record": dict(record),
                    "first_seen_at": now,
                },
                "$set": {"last_seen_at": now},
            },
            upsert=True,
        )
        stored = dict(processed)
        stored["stage_statuses"] = {
            **dict(processed.get("stage_statuses") or {}),
            "RAW_STORED": True,
        }
        self.derived.update_one(
            key,
            {
                "$set": {
                    **key,
                    "event_id": event["event_id"],
                    "batch_id": imported["batch_id"],
                    "record": stored,
                    "updated_at": now,
                }
            },
            upsert=True,
        )
        statuses = stored.get("stage_statuses") or {}
        if statuses.get("QUARANTINED") or statuses.get("REVIEW_REQUIRED"):
            self.quarantine.update_one(
                key,
                {
                    "$set": {
                        **key,
                        "batch_id": imported["batch_id"],
                        "status": "open",
                        "reason_codes": list(stored.get("quality_reasons") or []),
                        "updated_at": now,
                    },
                    "$setOnInsert": {"first_quarantined_at": now},
                },
                upsert=True,
            )
        else:
            self.quarantine.update_one(
                key,
                {"$set": {"status": "released", "updated_at": now}},
                upsert=False,
            )
        return stored

    def persist_batch_event(self, event: Mapping[str, Any]) -> None:
        imported = event["import"]
        key = {"batch_id": imported["batch_id"]}
        current = self.batches.find_one(key) or {}
        current_status = current.get("status")
        incoming_status = imported["status"]
        status = (
            "completed" if current_status == "completed"
            else "partial" if current_status == "partial" and incoming_status == "started"
            else incoming_status
        )
        incoming_counts = imported["counts"]
        current_counts = current.get("counts") or {}
        counts = {
            key: max(int(current_counts.get(key, 0)), value)
            for key, value in incoming_counts.items()
        }
        self.batches.update_one(
            key,
            {
                "$setOnInsert": {
                    **key,
                    "source": dict(event["source"]),
                    "source_revision": event["source"]["revision"],
                    "snapshot_checksum": imported["snapshot_checksum"],
                    "replay_of_batch_id": imported.get("replay_of_batch_id"),
                    "started_at": imported["observed_at"],
                },
                "$set": {
                    "status": status,
                    "counts": counts,
                    "updated_at": imported["observed_at"],
                    **(
                        {"completed_at": imported["observed_at"]}
                        if incoming_status == "completed" else {}
                    ),
                },
            },
            upsert=True,
        )

    def persist_invalid(
        self,
        *,
        event_id: str,
        payload_sha256: str,
        error_code: str,
        topic: str,
        partition: int,
        offset: int,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        self.invalid.update_one(
            {"event_id": event_id},
            {
                "$setOnInsert": {
                    "event_id": event_id,
                    "payload_sha256": payload_sha256,
                    "error_code": error_code,
                    "topic": topic,
                    "partition": partition,
                    "offset": offset,
                    "first_seen_at": now,
                },
                "$set": {"last_seen_at": now},
            },
            upsert=True,
        )

    def commit_offset_checkpoint(self, message, group_id: str) -> None:
        topic = message.topic()
        partition = message.partition()
        offset = message.offset()
        self.offset_checkpoint.update_one(
            {"group_id": group_id, "topic": topic, "partition": partition},
            {
                "$set": {
                    "last_processed_offset": offset,
                    "committed_offset": offset + 1,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }
            },
            upsert=True,
        )
def external_mongo_config(environ: Mapping[str, str]) -> tuple[str, str]:
    """Require a dedicated loopback Mongo TEST endpoint and database name."""
    from urllib.parse import urlsplit

    if environ.get("HOMENEST_DATA_TARGET") != "test":
        raise RuntimeError("External Mongo persistence requires HOMENEST_DATA_TARGET=test.")
    uri = environ.get("MONGO_EXTERNAL_TEST_URI", "").strip()
    database = environ.get("MONGO_EXTERNAL_TEST_DB", "").strip()
    try:
        parsed = urlsplit(uri)
        hostname = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError as error:
        raise RuntimeError("MONGO_EXTERNAL_TEST_URI is invalid.") from error
    if (parsed.scheme != "mongodb" or hostname not in {"127.0.0.1", "localhost", "::1"}
            or port != 27018 or parsed.path not in {"", "/"}
            or parsed.query or parsed.fragment or database != "homenest_external_test"):
        raise RuntimeError(
            "External Mongo TEST must use loopback:27018 and database homenest_external_test."
        )
    return uri, database


def validate_external_test_kafka_servers(bootstrap_servers: str) -> str:
    """Reject non-loopback Kafka endpoints on the external TEST ingestion path."""
    brokers = [value.strip() for value in bootstrap_servers.split(",")]
    if not brokers or any(not broker for broker in brokers):
        raise RuntimeError("External Kafka TEST bootstrap servers are invalid.")
    for broker in brokers:
        try:
            parsed = urlsplit("//" + broker)
            hostname = (parsed.hostname or "").lower()
            port = parsed.port
            loopback = hostname == "localhost" or ipaddress.ip_address(hostname).is_loopback
        except ValueError as error:
            raise RuntimeError(
                "External Kafka TEST brokers must use explicit loopback hosts and ports."
            ) from error
        if (not loopback or port is None or not 1 <= port <= 65535
                or parsed.path or parsed.query or parsed.fragment
                or parsed.username is not None or parsed.password is not None):
            raise RuntimeError(
                "External Kafka TEST brokers must use explicit loopback hosts and ports."
            )
    return ",".join(brokers)
