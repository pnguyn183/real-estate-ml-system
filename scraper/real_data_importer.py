"""Rights-gated, bounded Parquet importer for the HomeNest external-data pipeline.

The importer never downloads a dataset. It reads a caller-supplied snapshot only
after a matching, explicit rights approval and TEST-target confirmation.
"""

from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
import logging
import os
from pathlib import Path
import sys
from typing import Any, Iterator, Mapping
import uuid

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from processing.real_data_contract import (
    CLASSIFICATION_TEXT_FIELDS,
    RECORD_IDENTITY_FIELDS,
    R2_SOURCE_SPEC,
    build_batch_event,
    build_listing_event,
)
from processing.external_data_store import validate_external_test_kafka_servers
from scraper.kafka_producer import KafkaDeliveryError, publish_event
from processing.transaction_type_classifier import (
    TRANSACTION_LABELS,
    classify_transaction_type,
    validate_inference_policy,
)


DATASET_ID = R2_SOURCE_SPEC["dataset_id"]
DATASET_REVISION = R2_SOURCE_SPEC["revision"]
SOURCE_ID = R2_SOURCE_SPEC["source_id"]
SOURCE_ORGANIZATION = R2_SOURCE_SPEC["organization"]
DOWNLOAD_URL = R2_SOURCE_SPEC["download_url"]
DECLARED_LICENSE = R2_SOURCE_SPEC["license"]
PINNED_SOURCE = dict(R2_SOURCE_SPEC)
REQUIRED_COLUMNS = {
    "name", "description", "property_type_name", "province_name",
    "district_name", "ward_name", "street_name", "price", "area", "published_at",
}
CHECKPOINT_VERSION = 2
MAX_IMPORT_LIMIT = 1000
MAX_SCAN_ROWS = 1_000_000
MAX_BATCH_SIZE = 2048
logger = logging.getLogger(__name__)


class ImportBlockedError(RuntimeError):
    """A rights, schema, source, or environment precondition blocks ingestion."""


def _aware_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "+00:00")).tzinfo is not None
    except ValueError:
        return False


def _past_aware_timestamp(value: Any) -> bool:
    if not _aware_timestamp(value):
        return False
    try:
        timestamp = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return False
    return timestamp.astimezone().timestamp() <= datetime.now().astimezone().timestamp()


def _outside_workspace(path: Path, label: str) -> Path:
    resolved = path.expanduser().resolve()
    try:
        resolved.relative_to(ROOT)
    except ValueError:
        return resolved
    raise ImportBlockedError(f"{label} must be outside the HomeNest repository.")


def load_approved_source(
    manifest_path: Path,
    expected_source: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    path = _outside_workspace(manifest_path, "Rights approval manifest")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ImportBlockedError("Rights approval manifest is unavailable or invalid.") from error
    spec = PINNED_SOURCE if expected_source is None else dict(expected_source)
    expected = {**spec, "rights_review_status": "approved"}
    if not isinstance(manifest, dict):
        raise ImportBlockedError("Rights approval manifest is unavailable or invalid.")
    if any(manifest.get(key) != value for key, value in expected.items()):
        raise ImportBlockedError("A matching approval for the pinned R1 source and revision is required.")
    if not isinstance(manifest.get("approval_reference"), str) or not manifest["approval_reference"].strip():
        raise ImportBlockedError("A written rights approval reference is required.")
    if not _past_aware_timestamp(manifest.get("reviewed_at")):
        raise ImportBlockedError("The rights review timestamp must be timezone-aware and not in the future.")
    approved = {**expected, "approval_reference": manifest["approval_reference"].strip()}
    policy = manifest.get("transaction_classification_policy")
    if policy is not None:
        try:
            approved["transaction_classification_policy"] = dict(
                validate_inference_policy(policy)
            )
        except (TypeError, ValueError) as error:
            raise ImportBlockedError(
                "Transaction inference requires an approved independent evaluation policy."
            ) from error
    return approved


def parquet_files(snapshot_dir: Path) -> list[Path]:
    path = _outside_workspace(snapshot_dir, "Dataset snapshot")
    if not path.is_dir():
        raise ImportBlockedError("Dataset snapshot path must be a directory outside the repository.")
    files = sorted(
        _outside_workspace(item, "Dataset snapshot shard")
        for item in path.iterdir()
        if item.is_file() and item.suffix.casefold() == ".parquet"
    )
    if not files:
        raise ImportBlockedError("Dataset snapshot contains no Parquet files.")
    return files


def snapshot_checksum(files: list[Path]) -> tuple[str, list[dict[str, Any]]]:
    """Hash local files incrementally; retain only names, sizes, and digests."""
    manifest = []
    for path in files:
        digest = hashlib.sha256()
        try:
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
        except OSError as error:
            raise ImportBlockedError("Unable to read a snapshot file for checksum validation.") from error
        manifest.append({
            "name": path.name,
            "size_bytes": path.stat().st_size,
            "sha256": digest.hexdigest(),
        })
    material = json.dumps(manifest, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(material).hexdigest(), manifest


def _parquet_module():
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError as error:
        raise ImportBlockedError("Install the declared pipeline dependency pyarrow before importing Parquet.") from error
    return pa, pq


def validate_snapshot_schema(files: list[Path]) -> int:
    pa, pq = _parquet_module()
    total_rows = 0
    for path in files:
        try:
            parquet = pq.ParquetFile(path)
            schema = parquet.schema_arrow
        except (OSError, pa.ArrowException) as error:
            raise ImportBlockedError("A Parquet shard could not be opened safely.") from error
        missing = REQUIRED_COLUMNS - set(schema.names)
        if missing:
            raise ImportBlockedError(
                "Pinned source schema lacks required evidence: " + ", ".join(sorted(missing))
            )
        if not (pa.types.is_string(schema.field("price").type)
                or pa.types.is_large_string(schema.field("price").type)):
            raise ImportBlockedError("Source price type changed; re-profile the source before importing.")
        if not (pa.types.is_integer(schema.field("area").type)
                or pa.types.is_floating(schema.field("area").type)):
            raise ImportBlockedError("Source area type changed; re-profile the source before importing.")
        if "transaction_type" in schema.names:
            transaction_type = schema.field("transaction_type").type
            if not (pa.types.is_string(transaction_type) or pa.types.is_large_string(transaction_type)):
                raise ImportBlockedError("Source transaction_type must be a string when present.")
        total_rows += parquet.metadata.num_rows
    return total_rows


def _iter_rows(files: list[Path], batch_size: int, start_offset: int) -> Iterator[tuple[int, dict[str, Any]]]:
    _, pq = _parquet_module()
    global_offset = 0
    for path in files:
        parquet = pq.ParquetFile(path)
        for row_group in range(parquet.metadata.num_row_groups):
            row_count = parquet.metadata.row_group(row_group).num_rows
            group_end = global_offset + row_count
            if group_end <= start_offset:
                global_offset = group_end
                continue
            identity_columns = sorted(
                (RECORD_IDENTITY_FIELDS | CLASSIFICATION_TEXT_FIELDS)
                .intersection(parquet.schema_arrow.names)
            )
            for batch in parquet.iter_batches(
                batch_size=batch_size,
                columns=identity_columns,
                row_groups=[row_group],
            ):
                for row in batch.to_pylist():
                    if global_offset >= start_offset:
                        yield global_offset, row
                    global_offset += 1


def _checkpoint_path(path: Path) -> Path:
    resolved = _outside_workspace(path, "Importer checkpoint")
    if resolved.exists() and not resolved.is_file():
        raise ImportBlockedError("Importer checkpoint must be a file path.")
    return resolved


def _atomic_checkpoint(path: Path, state: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    payload = json.dumps(state, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf-8")
    with temporary.open("wb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def _load_checkpoint(path: Path) -> dict[str, Any]:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ImportBlockedError("Importer checkpoint is invalid; do not overwrite it.") from error
    if not isinstance(state, dict) or state.get("checkpoint_version") != CHECKPOINT_VERSION:
        raise ImportBlockedError("Importer checkpoint version is unsupported.")
    return state


def _validate_checkpoint(
    state: Mapping[str, Any],
    *,
    source: Mapping[str, Any],
    checksum: str,
    source_rows: int,
) -> None:
    if (state.get("dataset_id") != source["dataset_id"]
            or state.get("revision") != source["revision"]
            or state.get("snapshot_checksum") != checksum):
        raise ImportBlockedError("Checkpoint source revision/checksum differs; refusing unsafe resume.")
    try:
        uuid.UUID(str(state.get("batch_id")))
    except (ValueError, TypeError, AttributeError) as error:
        raise ImportBlockedError("Checkpoint batch identity is invalid.") from error
    offset = state.get("next_row_offset")
    counts = state.get("counts")
    if (type(offset) is not int or not 0 <= offset <= source_rows
            or not isinstance(counts, Mapping)
            or any(type(counts.get(key)) is not int or counts[key] < 0
                   for key in ("rows_read", "events_published", "errors"))
            or not isinstance(counts.get("filtered"), Mapping)
            or any(type(value) is not int or value < 0 for value in counts["filtered"].values())
            or type(state.get("started_published")) is not bool
            or type(state.get("completed")) is not bool
            or not isinstance(counts.get("transaction_classification"), Mapping)
            or any(
                type(counts["transaction_classification"].get(label)) is not int
                or counts["transaction_classification"][label] < 0
                for label in TRANSACTION_LABELS
            )):
        raise ImportBlockedError("Checkpoint progress is invalid.")


def _new_progress_counts() -> dict[str, Any]:
    return {
        "rows_read": 0,
        "events_published": 0,
        "filtered": {},
        "errors": 0,
        "transaction_classification": dict.fromkeys(TRANSACTION_LABELS, 0),
    }


def _validate_test_publish_target(environ: Mapping[str, str], topic: str) -> str:
    if environ.get("HOMENEST_DATA_TARGET") != "test":
        raise ImportBlockedError("Publishing requires HOMENEST_DATA_TARGET=test.")
    if topic != "real_estate_raw":
        raise ImportBlockedError("External records must reuse the existing real_estate_raw topic.")
    bootstrap = environ.get("KAFKA_TEST_BOOTSTRAP_SERVERS", "").strip()
    if not bootstrap:
        raise ImportBlockedError("KAFKA_TEST_BOOTSTRAP_SERVERS must identify the isolated Kafka TEST cluster.")
    try:
        return validate_external_test_kafka_servers(bootstrap)
    except RuntimeError as error:
        raise ImportBlockedError(str(error)) from error


def import_snapshot(
    snapshot_dir: Path,
    approval_manifest: Path,
    *,
    limit: int = 100,
    max_scan_rows: int = 100_000,
    batch_size: int = 256,
    publish: bool = False,
    topic: str = "real_estate_raw",
    bootstrap_servers: str | None = None,
    checkpoint_path: Path | None = None,
    producer: Any = None,
    resume: bool = True,
    replay: bool = False,
    environ: Mapping[str, str] | None = None,
    source_spec: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    if type(limit) is not int or not 1 <= limit <= MAX_IMPORT_LIMIT:
        raise ValueError(f"limit must be between 1 and {MAX_IMPORT_LIMIT}.")
    if type(max_scan_rows) is not int or not 1 <= max_scan_rows <= MAX_SCAN_ROWS:
        raise ValueError(f"max_scan_rows must be between 1 and {MAX_SCAN_ROWS}.")
    if type(batch_size) is not int or not 1 <= batch_size <= MAX_BATCH_SIZE:
        raise ValueError(f"batch_size must be between 1 and {MAX_BATCH_SIZE}.")
    source = load_approved_source(approval_manifest, source_spec)
    files = parquet_files(snapshot_dir)
    source_rows = validate_snapshot_schema(files)
    checksum, file_manifest = snapshot_checksum(files)
    if source_rows < 0 or len(file_manifest) != len(files):
        raise ImportBlockedError("Snapshot metadata validation failed.")

    env = os.environ if environ is None else environ
    if publish:
        expected_bootstrap = _validate_test_publish_target(env, topic)
        if bootstrap_servers is not None and bootstrap_servers != expected_bootstrap:
            raise ImportBlockedError("An alternate Kafka endpoint is not allowed for TEST publishing.")
        bootstrap_servers = expected_bootstrap
        if producer is None:
            raise ValueError("A Kafka producer is required when publish=True.")
        if checkpoint_path is None:
            raise ValueError("A durable checkpoint path is required when publish=True.")

    state_path = _checkpoint_path(checkpoint_path) if publish and checkpoint_path else None
    previous_batch_id = None
    if state_path is not None and state_path.exists():
        previous = _load_checkpoint(state_path)
        _validate_checkpoint(
            previous, source=source, checksum=checksum, source_rows=source_rows
        )
        previous_batch_id = previous.get("batch_id")
        if replay:
            state = {
                "checkpoint_version": CHECKPOINT_VERSION,
                "dataset_id": source["dataset_id"],
                "revision": source["revision"],
                "snapshot_checksum": checksum,
                "batch_id": str(uuid.uuid4()),
                "replay_of_batch_id": previous_batch_id,
                "next_row_offset": 0,
                "started_published": False,
                "completed": False,
                "counts": _new_progress_counts(),
            }
        elif not resume:
            raise ImportBlockedError("Existing checkpoint requires resume=True or explicit replay=True.")
        else:
            if previous.get("completed") is True:
                raise ImportBlockedError("Import batch is complete; use replay=True for an audited replay.")
            state = previous
    else:
        if replay:
            raise ImportBlockedError("Replay requires an existing checkpoint to identify its parent batch.")
        state = {
            "checkpoint_version": CHECKPOINT_VERSION,
            "dataset_id": source["dataset_id"],
            "revision": source["revision"],
            "snapshot_checksum": checksum,
            "batch_id": str(uuid.uuid4()),
            "replay_of_batch_id": None,
            "next_row_offset": 0,
            "started_published": False,
            "completed": False,
            "counts": _new_progress_counts(),
        }

    counts = state["counts"]
    report = {
        "source_id": source["source_id"],
        "dataset_id": source["dataset_id"],
        "revision": source["revision"],
        "rights_review_status": source["rights_review_status"],
        "snapshot_checksum": checksum,
        "snapshot_files": len(files),
        "source_rows": source_rows,
        "batch_id": state["batch_id"],
        "replay_of_batch_id": state.get("replay_of_batch_id"),
        "rows_read": int(counts["rows_read"]),
        "events_prepared": 0,
        "events_published": int(counts["events_published"]),
        "filtered": dict(counts.get("filtered", {})),
        "transaction_classification_counts": dict(
            counts["transaction_classification"]
        ),
        "dry_run": not publish,
        "status": "DRY_RUN" if not publish else "RUNNING",
    }
    if not publish:
        for row_offset, row in _iter_rows(files, batch_size, 0):
            if report["rows_read"] >= max_scan_rows or report["events_prepared"] >= limit:
                report["status"] = "DRY_RUN_LIMIT_REACHED"
                break
            report["rows_read"] += 1
            classification = classify_transaction_type(
                name=row.get("name"),
                description=row.get("description"),
                transaction_type_source=row.get("transaction_type"),
                inference_policy=source.get("transaction_classification_policy"),
            )
            category = classification["classification_result"]
            report["transaction_classification_counts"][category] += 1
            event, reason = build_listing_event(
                row, source=source, batch_id=state["batch_id"],
                snapshot_checksum=checksum, snapshot_row_offset=row_offset,
            )
            if event is None:
                reason_key = reason or "filtered"
                report["filtered"][reason_key] = report["filtered"].get(reason_key, 0) + 1
                continue
            report["events_prepared"] += 1
        if report["status"] == "DRY_RUN":
            report["status"] = "DRY_RUN_COMPLETE"
        return report

    if state_path is None:
        raise ValueError("Publishing requires a checkpoint path.")
    _atomic_checkpoint(state_path, state)
    if not state["started_published"]:
        started = build_batch_event(
            source=source,
            batch_id=state["batch_id"],
            snapshot_checksum=checksum,
            status="started",
            counts={
                "rows_read": int(counts["rows_read"]),
                "events_published": int(counts["events_published"]),
                "filtered": sum(counts.get("filtered", {}).values()),
                "errors": int(counts.get("errors", 0)),
            },
            replay_of_batch_id=state.get("replay_of_batch_id"),
        )
        publish_event(producer, topic, state["batch_id"], started, 30)
        state["started_published"] = True
        _atomic_checkpoint(state_path, state)

    reached_limit = False
    scan_limit_reached = False
    start_offset = int(state["next_row_offset"])
    starting_published = int(counts["events_published"])
    starting_read = int(counts["rows_read"])
    for row_offset, row in _iter_rows(files, batch_size, start_offset):
        if int(counts["rows_read"]) - starting_read >= max_scan_rows:
            scan_limit_reached = True
            break
        if int(counts["events_published"]) - starting_published >= limit:
            reached_limit = True
            break
        counts["rows_read"] = int(counts["rows_read"]) + 1
        classification = classify_transaction_type(
            name=row.get("name"),
            description=row.get("description"),
            transaction_type_source=row.get("transaction_type"),
            inference_policy=source.get("transaction_classification_policy"),
        )
        category = classification["classification_result"]
        classification_counts = counts["transaction_classification"]
        classification_counts[category] = int(classification_counts[category]) + 1
        event, reason = build_listing_event(
            row, source=source, batch_id=state["batch_id"],
            snapshot_checksum=checksum, snapshot_row_offset=row_offset,
        )
        next_offset = row_offset + 1
        if event is None:
            reason_key = reason or "filtered"
            filtered = counts.setdefault("filtered", {})
            filtered[reason_key] = int(filtered.get(reason_key, 0)) + 1
            state["next_row_offset"] = next_offset
            _atomic_checkpoint(state_path, state)
            continue
        try:
            publish_event(producer, topic, state["batch_id"], event, 30)
        except KafkaDeliveryError:
            counts["errors"] = int(counts.get("errors", 0)) + 1
            _atomic_checkpoint(state_path, state)
            raise
        counts["events_published"] = int(counts["events_published"]) + 1
        state["next_row_offset"] = next_offset
        _atomic_checkpoint(state_path, state)

    report.update(
        rows_read=int(counts["rows_read"]) - starting_read,
        events_published=int(counts["events_published"]) - starting_published,
        filtered=dict(counts.get("filtered", {})),
        transaction_classification_counts=dict(counts["transaction_classification"]),
    )
    if reached_limit or scan_limit_reached:
        partial = build_batch_event(
            source=source,
            batch_id=state["batch_id"],
            snapshot_checksum=checksum,
            status="partial",
            counts={
                "rows_read": int(counts["rows_read"]),
                "events_published": int(counts["events_published"]),
                "filtered": sum(counts.get("filtered", {}).values()),
                "errors": int(counts.get("errors", 0)),
            },
            replay_of_batch_id=state.get("replay_of_batch_id"),
        )
        publish_event(producer, topic, state["batch_id"], partial, 30)
        report["status"] = "PARTIAL_LIMIT_REACHED" if reached_limit else "PARTIAL_SCAN_LIMIT_REACHED"
        report["checkpointed"] = True
        return report

    completed = build_batch_event(
        source=source,
        batch_id=state["batch_id"],
        snapshot_checksum=checksum,
        status="completed",
        counts={
            "rows_read": int(counts["rows_read"]),
            "events_published": int(counts["events_published"]),
            "filtered": sum(counts.get("filtered", {}).values()),
            "errors": int(counts.get("errors", 0)),
        },
        replay_of_batch_id=state.get("replay_of_batch_id"),
    )
    publish_event(producer, topic, state["batch_id"], completed, 30)
    state["completed"] = True
    _atomic_checkpoint(state_path, state)
    report["status"] = "COMPLETED"
    report["checkpointed"] = True
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Stream a rights-approved local Parquet snapshot to the existing Kafka raw topic."
    )
    parser.add_argument("--snapshot-dir", type=Path, required=True)
    parser.add_argument("--approval-manifest", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=100, help="Maximum sale events per run (1..1000).")
    parser.add_argument("--max-scan-rows", type=int, default=100_000)
    parser.add_argument("--batch-size", type=int, default=256)
    parser.add_argument("--publish", action="store_true", help="Publish to TEST; default is dry-run.")
    parser.add_argument("--checkpoint", type=Path, default=None, help="Required for publish; place outside the repository.")
    parser.add_argument("--replay", action="store_true", help="Start a new audited replay batch from row zero.")
    parser.add_argument("--topic", default="real_estate_raw")
    args = parser.parse_args(argv)
    producer = None
    if args.publish:
        bootstrap = _validate_test_publish_target(os.environ, args.topic)
        from confluent_kafka import Producer

        producer = Producer({
            "bootstrap.servers": bootstrap,
            "client.id": "homenest-real-data-importer",
            "enable.idempotence": True,
            "acks": "all",
            "delivery.timeout.ms": 30000,
        })
    report = import_snapshot(
        args.snapshot_dir,
        args.approval_manifest,
        limit=args.limit,
        max_scan_rows=args.max_scan_rows,
        batch_size=args.batch_size,
        publish=args.publish,
        topic=args.topic,
        checkpoint_path=args.checkpoint,
        producer=producer,
        replay=args.replay,
    )
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
