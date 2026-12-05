"""TEST-only PostgreSQL ledger for external-source ingestion and review state."""

from __future__ import annotations

from collections.abc import Mapping
import json
import uuid
from typing import Any

from shared_data.config import DatabaseSettings, SharedDataConfigurationError, database_settings
from shared_data.db import read_transaction, write_transaction


class ExternalDataValidationError(ValueError):
    """Raised when an external event cannot be safely persisted."""


def _json_object(value: Mapping[str, Any], field: str) -> str:
    if not isinstance(value, Mapping):
        raise ExternalDataValidationError(f"{field} must be an object.")
    try:
        return json.dumps(dict(value), ensure_ascii=False, allow_nan=False, sort_keys=True)
    except (TypeError, ValueError, OverflowError) as error:
        raise ExternalDataValidationError(f"{field} must contain finite JSON values.") from error


def _record_uuid(source_id: str, dataset_id: str, revision: str, fingerprint: str) -> uuid.UUID:
    return uuid.uuid5(
        uuid.NAMESPACE_URL,
        "\x1f".join((source_id, dataset_id, revision, fingerprint)),
    )


def _outcome(processed: Mapping[str, Any]) -> str:
    if processed.get("process_status") == "QUARANTINED":
        return "quarantined"
    if processed.get("process_status") == "REVIEW_REQUIRED":
        return "review_required"
    return "stored"


class ExternalDataRepository:
    """Persist external source status only to the loopback shared-data TEST DB."""

    def __init__(self, settings: DatabaseSettings | None = None):
        self.settings = settings or database_settings()
        if self.settings.target != "test":
            raise SharedDataConfigurationError(
                "External listing persistence requires HOMENEST_DATA_TARGET=test."
            )

    def read_admin_status(self, *, limit: int = 50) -> dict[str, Any]:
        """Return source/batch metadata only; never expose listing records here."""
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ExternalDataValidationError("Admin status limit must be between 1 and 100.")
        with read_transaction(self.settings) as connection:
            source_rows = connection.execute(
                """SELECT source_id, dataset_id, organization, download_url,
                          source_revision, license, rights_review_status,
                          approval_reference, created_at, updated_at
                   FROM external_data_sources
                   ORDER BY updated_at DESC, source_id
                   LIMIT %s""",
                (limit,),
            ).fetchall()
            batch_rows = connection.execute(
                """SELECT batch_id::text, source_id, source_revision,
                          snapshot_checksum, status, replay_of_batch_id::text,
                          rows_read, events_published, filtered_count,
                          persisted_count, quarantined_count, error_count,
                          started_at, completed_at, updated_at
                   FROM external_import_batches
                   ORDER BY started_at DESC, batch_id
                   LIMIT %s""",
                (limit,),
            ).fetchall()
        return {
            "sources": [
                {
                    "source_id": row[0],
                    "dataset_id": row[1],
                    "organization": row[2],
                    "download_url": row[3],
                    "revision": row[4],
                    "license": row[5],
                    "rights_review_status": row[6],
                    "approval_reference": row[7],
                    "created_at": row[8],
                    "updated_at": row[9],
                }
                for row in source_rows
            ],
            "batches": [
                {
                    "batch_id": row[0],
                    "source_id": row[1],
                    "revision": row[2],
                    "snapshot_checksum": row[3],
                    "status": row[4],
                    "replay_of_batch_id": row[5],
                    "rows_read": row[6],
                    "events_published": row[7],
                    "filtered_count": row[8],
                    "persisted_count": row[9],
                    "quarantined_count": row[10],
                    "error_count": row[11],
                    "started_at": row[12],
                    "completed_at": row[13],
                    "updated_at": row[14],
                }
                for row in batch_rows
            ],
        }

    @staticmethod
    def _source_parameters(source: Mapping[str, Any]) -> tuple[Any, ...]:
        required = (
            "source_id", "dataset_id", "organization", "download_url",
            "revision", "license", "rights_review_status", "approval_reference",
        )
        if any(not isinstance(source.get(field), str) or not source[field].strip() for field in required):
            raise ExternalDataValidationError("Approved source registry metadata is incomplete.")
        if source["rights_review_status"] != "approved":
            raise ExternalDataValidationError("Source rights are not approved.")
        return tuple(source[field].strip() for field in required)

    def _upsert_source(self, connection, source: Mapping[str, Any]) -> None:
        parameters = self._source_parameters(source)
        connection.execute(
            """INSERT INTO external_data_sources
                 (source_id, dataset_id, organization, download_url, source_revision,
                  license, rights_review_status, approval_reference, source_metadata)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
               ON CONFLICT (source_id) DO UPDATE SET
                 source_revision = EXCLUDED.source_revision,
                 rights_review_status = CASE
                   WHEN external_data_sources.rights_review_status = 'rejected' THEN 'rejected'
                   ELSE EXCLUDED.rights_review_status END,
                 approval_reference = EXCLUDED.approval_reference,
                 source_metadata = EXCLUDED.source_metadata,
                 updated_at = now()
               WHERE external_data_sources.dataset_id = EXCLUDED.dataset_id
                 AND external_data_sources.organization = EXCLUDED.organization
                 AND external_data_sources.download_url = EXCLUDED.download_url
                 AND external_data_sources.license = EXCLUDED.license""",
            (*parameters, _json_object({
                "approval_reference": source["approval_reference"],
                **(
                    {"transaction_classification_policy": source["transaction_classification_policy"]}
                    if isinstance(source.get("transaction_classification_policy"), Mapping)
                    else {}
                ),
            }, "source_metadata")),
        )
        row = connection.execute(
            """SELECT dataset_id, organization, download_url, license,
                      rights_review_status, approval_reference
               FROM external_data_sources WHERE source_id = %s""",
            (source["source_id"],),
        ).fetchone()
        if row is None or tuple(row) != (
            source["dataset_id"], source["organization"], source["download_url"],
            source["license"], "approved", source["approval_reference"],
        ):
            raise ExternalDataValidationError("Source registry conflicts with the approved event.")

    def persist_batch_event(self, event: Mapping[str, Any]) -> None:
        from processing.real_data_contract import validate_batch_event

        validate_batch_event(event)
        source = event["source"]
        imported = event["import"]
        batch_id = uuid.UUID(imported["batch_id"])
        counts = imported["counts"]
        status = imported["status"]
        replay_id = imported.get("replay_of_batch_id")
        observed_at = imported["observed_at"]
        filtered_count = int(counts.get("filtered", 0))
        with write_transaction(self.settings) as connection:
            self._upsert_source(connection, source)
            connection.execute(
                """INSERT INTO external_import_batches
                     (batch_id, source_id, source_revision, snapshot_checksum, status,
                      replay_of_batch_id, rows_read, events_published, filtered_count,
                      error_count, started_at, completed_at, updated_at)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                           CASE WHEN %s = 'completed' THEN %s::timestamptz ELSE NULL END,
                           now())
                   ON CONFLICT (batch_id) DO UPDATE SET
                     status = CASE
                       WHEN external_import_batches.status = 'completed' THEN 'completed'
                       WHEN external_import_batches.status = 'partial'
                         AND EXCLUDED.status = 'started' THEN 'partial'
                       ELSE EXCLUDED.status END,
                     rows_read = GREATEST(external_import_batches.rows_read, EXCLUDED.rows_read),
                     events_published = GREATEST(external_import_batches.events_published, EXCLUDED.events_published),
                     filtered_count = GREATEST(external_import_batches.filtered_count, EXCLUDED.filtered_count),
                     error_count = GREATEST(external_import_batches.error_count, EXCLUDED.error_count),
                     completed_at = COALESCE(external_import_batches.completed_at, EXCLUDED.completed_at),
                     updated_at = now()
                   WHERE external_import_batches.source_id = EXCLUDED.source_id
                     AND external_import_batches.source_revision = EXCLUDED.source_revision
                     AND external_import_batches.snapshot_checksum = EXCLUDED.snapshot_checksum""",
                (
                    batch_id, source["source_id"], source["revision"],
                    imported["snapshot_checksum"], status, replay_id,
                    counts["rows_read"], counts["events_published"],
                    filtered_count, counts["errors"], observed_at,
                    status, observed_at,
                ),
            )
            matching = connection.execute(
                """SELECT source_id, source_revision, snapshot_checksum
                   FROM external_import_batches WHERE batch_id = %s""",
                (batch_id,),
            ).fetchone()
            if matching is None or tuple(matching) != (
                source["source_id"], source["revision"], imported["snapshot_checksum"],
            ):
                raise ExternalDataValidationError("Import batch identity conflicts with persisted history.")
            if status == "completed":
                connection.execute(
                    """UPDATE external_import_batches SET
                         persisted_count = (SELECT count(*) FROM external_import_records
                                            WHERE batch_id = %s),
                         quarantined_count = (SELECT count(*) FROM external_import_records
                                              WHERE batch_id = %s AND outcome = 'quarantined'),
                         updated_at = now()
                       WHERE batch_id = %s""",
                    (batch_id, batch_id, batch_id),
                )

    def persist_listing(
        self,
        event: Mapping[str, Any],
        processed: Mapping[str, Any],
    ) -> uuid.UUID:
        from processing.real_data_contract import validate_listing_event

        validate_listing_event(event)
        if not isinstance(processed, Mapping) or not isinstance(processed.get("record_key"), Mapping):
            raise ExternalDataValidationError("Processed external listing is incomplete.")
        source = event["source"]
        imported = event["import"]
        record = event["record"]
        key = processed["record_key"]
        fingerprint = key.get("record_fingerprint")
        if fingerprint != record.get("record_fingerprint"):
            raise ExternalDataValidationError("Processed fingerprint does not match the source event.")
        record_id = _record_uuid(
            source["source_id"], source["dataset_id"], source["revision"], fingerprint,
        )
        batch_id = uuid.UUID(imported["batch_id"])
        outcome = _outcome(processed)
        normalized_json = _json_object(processed, "normalized_record")
        reference_json = _json_object(record["raw_payload_reference"], "raw_payload_reference")
        published = processed.get("published_at")
        if published is not None and not isinstance(published, str):
            raise ExternalDataValidationError("published_at must be an ISO date.")

        with write_transaction(self.settings) as connection:
            self._upsert_source(connection, source)
            connection.execute(
                """INSERT INTO external_import_batches
                     (batch_id, source_id, source_revision, snapshot_checksum, status)
                   VALUES (%s, %s, %s, %s, 'started')
                   ON CONFLICT (batch_id) DO NOTHING""",
                (
                    batch_id, source["source_id"], source["revision"],
                    imported["snapshot_checksum"],
                ),
            )
            connection.execute(
                """INSERT INTO external_source_records
                     (record_id, source_id, dataset_id, source_revision, record_fingerprint,
                      source_record_id, source_identity_kind, transaction_type, property_type,
                      area_m2, price_raw, price_currency, price_scale, published_at,
                      address_mapping_status, process_status, quality_reasons,
                      raw_payload_reference, normalized_record)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                           %s::date, %s, %s, %s, %s::jsonb, %s::jsonb)
                   ON CONFLICT (source_id, dataset_id, source_revision, record_fingerprint)
                   DO UPDATE SET
                     process_status = EXCLUDED.process_status,
                     quality_reasons = EXCLUDED.quality_reasons,
                     address_mapping_status = EXCLUDED.address_mapping_status,
                     normalized_record = EXCLUDED.normalized_record,
                     last_seen_at = now()""",
                (
                    record_id, source["source_id"], source["dataset_id"], source["revision"],
                    fingerprint, processed.get("source_record_id"),
                    processed["source_identity_kind"], processed.get("transaction_type"),
                    processed.get("property_type"), processed.get("area_m2"),
                    processed.get("price_raw"), processed.get("price_currency"),
                    processed.get("price_scale"), published,
                    processed.get("address_mapping_status") or "UNRESOLVED",
                    processed.get("process_status"), processed.get("quality_reasons") or [],
                    reference_json, normalized_json,
                ),
            )
            connection.execute(
                """INSERT INTO external_import_records
                     (batch_id, record_id, outcome, reason_codes)
                   VALUES (%s, %s, %s, %s)
                   ON CONFLICT (batch_id, record_id) DO UPDATE SET
                     outcome = EXCLUDED.outcome,
                     reason_codes = EXCLUDED.reason_codes,
                     processed_at = now()""",
                (batch_id, record_id, outcome, processed.get("quality_reasons") or []),
            )
            mapping_version = (
                processed.get("address", {}).get("mapping_version")
                if isinstance(processed.get("address"), Mapping) else None
            ) or "unconfigured"
            connection.execute(
                """INSERT INTO external_record_processing_history
                     (record_id, batch_id, processing_version, outcome, record_snapshot)
                   VALUES (%s, %s, %s, %s, %s::jsonb)
                   ON CONFLICT (record_id, batch_id, processing_version) DO UPDATE SET
                     outcome = EXCLUDED.outcome,
                     record_snapshot = EXCLUDED.record_snapshot,
                     processed_at = now()""",
                (record_id, batch_id, mapping_version, outcome, normalized_json),
            )
            if processed.get("stage_statuses", {}).get("QUARANTINED") or processed.get(
                "stage_statuses", {}
            ).get("REVIEW_REQUIRED"):
                connection.execute(
                    """INSERT INTO external_quarantine_records
                         (record_id, status, reason_codes)
                       VALUES (%s, 'open', %s)
                       ON CONFLICT (record_id) DO UPDATE SET
                         status = 'open',
                         reason_codes = EXCLUDED.reason_codes,
                         updated_at = now()""",
                    (record_id, processed.get("quality_reasons") or []),
                )
            else:
                connection.execute(
                    """UPDATE external_quarantine_records SET
                         status = 'released', updated_at = now()
                       WHERE record_id = %s AND status = 'open'""",
                    (record_id,),
                )
        return record_id

    def persist_invalid_event(
        self,
        *,
        event_id: str,
        payload_sha256: str,
        error_code: str,
        topic: str,
        partition: int,
        offset: int,
    ) -> None:
        if (not isinstance(event_id, str) or not isinstance(payload_sha256, str)
                or len(event_id) != 64 or len(payload_sha256) != 64
                or any(char not in "0123456789abcdef" for char in event_id + payload_sha256)
                or not isinstance(error_code, str) or not error_code.isascii()
                or not error_code.replace("_", "").isalnum()
                or not isinstance(topic, str) or topic != "real_estate_raw"
                or type(partition) is not int or partition < 0
                or type(offset) is not int or offset < 0):
            raise ExternalDataValidationError("Invalid-event audit metadata is malformed.")
        with write_transaction(self.settings) as connection:
            connection.execute(
                """INSERT INTO external_invalid_events
                     (event_id, payload_sha256, error_code, topic, kafka_partition, message_offset)
                   VALUES (%s, %s, %s, %s, %s, %s)
                   ON CONFLICT (event_id) DO UPDATE SET
                     last_seen_at = now()""",
                (event_id, payload_sha256, error_code, topic, partition, offset),
            )
