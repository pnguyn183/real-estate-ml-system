"""Strict, privacy-minimizing event contract for external listing imports."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, timezone
import hashlib
import json
import math
import re
import unicodedata
from typing import Any
import uuid
from urllib.parse import urlsplit

from processing.transaction_type_classifier import (
    TRANSACTION_CLASSIFIER_VERSION,
    TRANSACTION_LABELS,
    classify_transaction_type,
    validate_inference_policy,
)


LISTING_EVENT_TYPE = "homenest.external_listing"
BATCH_EVENT_TYPE = "homenest.external_import_batch"
EXTERNAL_EVENT_SCHEMA_VERSION = 1
R2_SOURCE_SPEC = {
    "source_id": "huggingface:vduydong/vietnam-real-estates-2",
    "dataset_id": "vduydong/vietnam-real-estates-2",
    "organization": "TiniX AI",
    "download_url": "https://huggingface.co/datasets/vduydong/vietnam-real-estates-2",
    "revision": "0f1e5586850507e2a1d0ce6d069424d8e6ffd263",
    "license": "CC BY-NC 4.0",
}
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_PROPERTY_TYPES = {
    "nha": "house",
    "can ho chung cu": "apartment",
    "dat": "land",
    "biet thu/nha lien ke": "villa_townhouse",
    "shophouse": "shophouse",
}
_PROVINCE_HO_CHI_MINH = {
    "ho chi minh",
    "thanh pho ho chi minh",
    "tp ho chi minh",
    "tp. ho chi minh",
}
_FORBIDDEN_RECORD_FIELDS = {
    "contact", "description", "email", "name", "phone", "telephone",
    "title", "user_id", "owner_id", "url", "source_url",
}
RECORD_IDENTITY_FIELDS = {
    "property_type_name", "province_name", "district_name", "ward_name",
    "street_name", "project_name", "price", "area", "floor_count",
    "frontage_width", "house_depth", "road_width", "bedroom_count",
    "bathroom_count", "house_direction", "balcony_direction",
    "published_at", "transaction_type",
}
CLASSIFICATION_TEXT_FIELDS = {"name", "description"}


class ExternalDataContractError(ValueError):
    """A permanent external-event contract failure with a non-sensitive code."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _text(value: Any) -> str | None:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if value is None:
        return None
    if isinstance(value, str):
        cleaned = " ".join(unicodedata.normalize("NFC", value).split())
        return cleaned or None
    return None


def _label(value: Any) -> str:
    normalized = unicodedata.normalize("NFKD", (_text(value) or "").casefold()).replace("đ", "d")
    return " ".join("".join(char for char in normalized if not unicodedata.combining(char)).split())


def _json_safe(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if hasattr(value, "as_py"):
        return _json_safe(value.as_py())
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if hasattr(value, "item"):
        return _json_safe(value.item())
    return str(value)


def record_fingerprint(
    row: Mapping[str, Any],
    *,
    snapshot_row_offset: int | None = None,
) -> str:
    """Hash non-personal source fields and an optional snapshot locator."""
    if (snapshot_row_offset is not None
            and (type(snapshot_row_offset) is not int or snapshot_row_offset < 0)):
        raise ExternalDataContractError("invalid_snapshot_row_offset")
    material = {
        key: _json_safe(row[key])
        for key in sorted(RECORD_IDENTITY_FIELDS.intersection(row))
    }
    if snapshot_row_offset is not None:
        material["snapshot_row_offset"] = snapshot_row_offset
    try:
        encoded = json.dumps(
            material, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, OverflowError) as error:
        raise ExternalDataContractError("source_row_not_fingerprintable") from error
    return hashlib.sha256(encoded).hexdigest()


def event_identity(source_id: str, dataset_id: str, revision: str, fingerprint: str) -> str:
    fields = (source_id, dataset_id, revision, fingerprint)
    if any(not isinstance(value, str) or not value.strip() for value in fields):
        raise ExternalDataContractError("invalid_event_identity")
    if not _SHA256.fullmatch(fingerprint):
        raise ExternalDataContractError("invalid_record_fingerprint")
    material = "\x1f".join(fields).encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def _property_type(value: Any) -> str | None:
    return _PROPERTY_TYPES.get(_label(value))


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _province_is_target(value: Any) -> bool:
    return _label(value) in _PROVINCE_HO_CHI_MINH


def _address_component(row: Mapping[str, Any], key: str) -> str | None:
    return _text(row.get(key))


def build_listing_event(
    row: Mapping[str, Any],
    *,
    source: Mapping[str, Any],
    batch_id: str,
    snapshot_checksum: str,
    ingested_at: datetime | None = None,
    snapshot_row_offset: int | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """Build a bounded event only for accepted HCMC sale/type evidence.

    Titles and descriptions are deliberately not copied to Kafka. The raw
    snapshot remains addressable by revision and internal fingerprint.
    """
    if not isinstance(row, Mapping):
        raise ExternalDataContractError("source_row_must_be_object")
    if not isinstance(source, Mapping):
        raise ExternalDataContractError("source_registry_entry_required")
    if source.get("rights_review_status") != "approved":
        raise ExternalDataContractError("source_rights_not_approved")
    if not _SHA256.fullmatch(snapshot_checksum):
        raise ExternalDataContractError("invalid_snapshot_checksum")
    try:
        batch_uuid = str(uuid.UUID(batch_id))
    except (ValueError, TypeError, AttributeError) as error:
        raise ExternalDataContractError("invalid_import_batch_id") from error

    province = _address_component(row, "province_name")
    if not _province_is_target(province):
        return None, "outside_target_province"
    classification = classify_transaction_type(
        name=row.get("name"),
        description=row.get("description"),
        transaction_type_source=row.get("transaction_type"),
        inference_policy=source.get("transaction_classification_policy"),
    )
    transaction = classification["transaction_type"]
    category = classification["classification_result"]
    if transaction is None:
        reason = (
            "inferred_transaction_policy_not_approved"
            if category in {"SALE", "RENT"}
            else "transaction_type_ambiguous_or_unknown"
        )
        return None, reason
    if transaction != "sale":
        return None, "not_a_sale"
    property_type = _property_type(row.get("property_type_name"))
    if property_type is None:
        return None, "unsupported_property_type"

    fingerprint = record_fingerprint(row, snapshot_row_offset=snapshot_row_offset)
    source_id = _text(source.get("source_id"))
    dataset_id = _text(source.get("dataset_id"))
    revision = _text(source.get("revision"))
    if not source_id or not dataset_id or not revision:
        raise ExternalDataContractError("source_registry_identity_incomplete")
    event_id = event_identity(source_id, dataset_id, revision, fingerprint)
    street = _address_component(row, "street_name")
    ward = _address_component(row, "ward_name")
    district = _address_component(row, "district_name")
    address_parts = [part for part in (street, ward, district, province) if part]
    raw_price = _text(row.get("price"))
    area = _number(row.get("area"))
    timestamp = ingested_at or datetime.now(timezone.utc)
    if timestamp.tzinfo is None:
        raise ExternalDataContractError("ingestion_timestamp_must_be_timezone_aware")

    record = {
        "record_fingerprint": fingerprint,
        "fingerprint_kind": "internal_sha256_not_source_record_id",
        "source_record_id": None,
        "published_at_raw": _text(row.get("published_at")),
        "transaction_type": transaction,
        "classification_result": classification["classification_result"],
        "transaction_type_source": classification["transaction_type_source"],
        "transaction_type_inferred": classification["transaction_type_inferred"],
        "classification_method": classification["classification_method"],
        "evidence_fields": list(classification["evidence_fields"]),
        "evidence_spans": list(classification["evidence_spans"]),
        "classification_confidence": classification["confidence"],
        "classification_quality_status": classification["quality_status"],
        "classifier_version": classification["classifier_version"],
        "review_required": classification["review_required"],
        "property_type": property_type,
        "property_type_raw": _text(row.get("property_type_name")),
        "price_raw": raw_price,
        "price_currency": None,
        "price_scale": None,
        "area_m2": area,
        "area_raw": _json_safe(row.get("area")),
        "street_raw": street,
        "ward_raw": ward,
        "district_raw": district,
        "province_raw": province,
        "original_address": ", ".join(address_parts) or None,
        "raw_payload_reference": {
            "dataset_id": dataset_id,
            "revision": revision,
            "record_fingerprint": fingerprint,
            **(
                {"snapshot_row_offset": snapshot_row_offset}
                if snapshot_row_offset is not None else {}
            ),
        },
        "observed_at": timestamp.astimezone(timezone.utc).isoformat(),
    }
    if any(field in record for field in _FORBIDDEN_RECORD_FIELDS):
        raise ExternalDataContractError("personal_or_unapproved_record_field")

    event = {
        "event_type": LISTING_EVENT_TYPE,
        "schema_version": EXTERNAL_EVENT_SCHEMA_VERSION,
        "event_id": event_id,
        "source": {
            "source_id": source_id,
            "dataset_id": dataset_id,
            "organization": _text(source.get("organization")),
            "download_url": _text(source.get("download_url")),
            "revision": revision,
            "license": _text(source.get("license")),
            "rights_review_status": "approved",
            "approval_reference": _text(source.get("approval_reference")),
            **_classification_policy_source(source),
        },
        "import": {
            "batch_id": batch_uuid,
            "snapshot_checksum": snapshot_checksum,
        },
        "record": record,
    }
    validate_listing_event(event)
    return event, None


def build_batch_event(
    *,
    source: Mapping[str, Any],
    batch_id: str,
    snapshot_checksum: str,
    status: str,
    counts: Mapping[str, int],
    ingested_at: datetime | None = None,
    replay_of_batch_id: str | None = None,
) -> dict[str, Any]:
    if status not in {"started", "partial", "completed"}:
        raise ExternalDataContractError("invalid_batch_status")
    if source.get("rights_review_status") != "approved":
        raise ExternalDataContractError("source_rights_not_approved")
    try:
        batch_uuid = str(uuid.UUID(batch_id))
        replay_uuid = str(uuid.UUID(replay_of_batch_id)) if replay_of_batch_id else None
    except (ValueError, TypeError, AttributeError) as error:
        raise ExternalDataContractError("invalid_import_batch_id") from error
    if not _SHA256.fullmatch(snapshot_checksum):
        raise ExternalDataContractError("invalid_snapshot_checksum")
    clean_counts: dict[str, int] = {}
    for key in ("rows_read", "events_published", "filtered", "errors"):
        value = counts.get(key, 0)
        if type(value) is not int or value < 0:
            raise ExternalDataContractError("invalid_batch_counts")
        clean_counts[key] = value
    timestamp = ingested_at or datetime.now(timezone.utc)
    if timestamp.tzinfo is None:
        raise ExternalDataContractError("ingestion_timestamp_must_be_timezone_aware")
    source_id = _text(source.get("source_id"))
    dataset_id = _text(source.get("dataset_id"))
    revision = _text(source.get("revision"))
    if not source_id or not dataset_id or not revision:
        raise ExternalDataContractError("source_registry_identity_incomplete")
    event_id = hashlib.sha256(
        f"{source_id}\x1f{dataset_id}\x1f{revision}\x1f{snapshot_checksum}\x1f{batch_uuid}\x1f{status}".encode()
    ).hexdigest()
    event = {
        "event_type": BATCH_EVENT_TYPE,
        "schema_version": EXTERNAL_EVENT_SCHEMA_VERSION,
        "event_id": event_id,
        "source": {
            "source_id": source_id,
            "dataset_id": dataset_id,
            "organization": _text(source.get("organization")),
            "download_url": _text(source.get("download_url")),
            "revision": revision,
            "license": _text(source.get("license")),
            "rights_review_status": "approved",
            "approval_reference": _text(source.get("approval_reference")),
            **_classification_policy_source(source),
        },
        "import": {
            "batch_id": batch_uuid,
            "snapshot_checksum": snapshot_checksum,
            "status": status,
            "counts": clean_counts,
            "replay_of_batch_id": replay_uuid,
            "observed_at": timestamp.astimezone(timezone.utc).isoformat(),
        },
    }
    validate_batch_event(event)
    return event


def _validate_source(source: Any) -> None:
    if not isinstance(source, Mapping):
        raise ExternalDataContractError("source_registry_entry_required")
    required = ("source_id", "dataset_id", "organization", "download_url", "revision", "license", "approval_reference")
    if any(not _text(source.get(field)) for field in required):
        raise ExternalDataContractError("source_registry_identity_incomplete")
    parts = urlsplit(str(source["download_url"]))
    if parts.scheme != "https" or not parts.netloc:
        raise ExternalDataContractError("invalid_source_download_url")
    if source.get("rights_review_status") != "approved":
        raise ExternalDataContractError("source_rights_not_approved")
    policy = source.get("transaction_classification_policy")
    if policy is not None:
        try:
            validate_inference_policy(policy)
        except ValueError as error:
            raise ExternalDataContractError("invalid_transaction_classification_policy") from error


def _classification_policy_source(source: Mapping[str, Any]) -> dict[str, Any]:
    policy = source.get("transaction_classification_policy")
    if policy is None:
        return {}
    if not isinstance(policy, Mapping):
        raise ExternalDataContractError("invalid_transaction_classification_policy")
    return {"transaction_classification_policy": dict(policy)}


def validate_r2_source(source: Mapping[str, Any]) -> None:
    _validate_source(source)
    if any(source.get(field) != value for field, value in R2_SOURCE_SPEC.items()):
        raise ExternalDataContractError("source_does_not_match_pinned_r2_revision")


def validate_listing_event(event: Any) -> None:
    if not isinstance(event, Mapping):
        raise ExternalDataContractError("event_must_be_object")
    if event.get("event_type") != LISTING_EVENT_TYPE:
        raise ExternalDataContractError("unsupported_event_type")
    if event.get("schema_version") != EXTERNAL_EVENT_SCHEMA_VERSION:
        raise ExternalDataContractError("unsupported_event_schema")
    if not isinstance(event.get("event_id"), str) or not _SHA256.fullmatch(event["event_id"]):
        raise ExternalDataContractError("invalid_event_id")
    _validate_source(event.get("source"))
    imported = event.get("import")
    record = event.get("record")
    if not isinstance(imported, Mapping) or not isinstance(record, Mapping):
        raise ExternalDataContractError("event_sections_must_be_objects")
    if not isinstance(imported.get("batch_id"), str):
        raise ExternalDataContractError("invalid_import_batch_id")
    try:
        uuid.UUID(imported["batch_id"])
    except (ValueError, TypeError, AttributeError) as error:
        raise ExternalDataContractError("invalid_import_batch_id") from error
    checksum = imported.get("snapshot_checksum")
    fingerprint = record.get("record_fingerprint")
    if not isinstance(checksum, str) or not _SHA256.fullmatch(checksum):
        raise ExternalDataContractError("invalid_snapshot_checksum")
    if not isinstance(fingerprint, str) or not _SHA256.fullmatch(fingerprint):
        raise ExternalDataContractError("invalid_record_fingerprint")
    if record.get("fingerprint_kind") != "internal_sha256_not_source_record_id":
        raise ExternalDataContractError("invalid_fingerprint_kind")
    if record.get("source_record_id") is not None:
        raise ExternalDataContractError("unverified_source_record_id")
    if record.get("transaction_type") != "sale":
        raise ExternalDataContractError("transaction_type_must_be_classified_sale")
    source_type = record.get("transaction_type_source")
    inferred_type = record.get("transaction_type_inferred")
    classification_result = record.get("classification_result")
    if (source_type not in {None, "SALE", "RENT"}
            or inferred_type not in TRANSACTION_LABELS
            or classification_result not in TRANSACTION_LABELS):
        raise ExternalDataContractError("transaction_classification_provenance_missing")
    if (record.get("classifier_version") != TRANSACTION_CLASSIFIER_VERSION
            or not isinstance(record.get("classification_method"), str)
            or not isinstance(record.get("evidence_fields"), list)
            or any(field not in CLASSIFICATION_TEXT_FIELDS for field in record["evidence_fields"])
            or not isinstance(record.get("evidence_spans"), list)
            or type(record.get("review_required")) is not bool
            or not isinstance(record.get("classification_quality_status"), str)):
        raise ExternalDataContractError("transaction_classification_provenance_invalid")
    for span in record["evidence_spans"]:
        if (not isinstance(span, Mapping)
                or span.get("field") not in CLASSIFICATION_TEXT_FIELDS
                or type(span.get("start")) is not int or span["start"] < 0
                or type(span.get("end")) is not int or span["end"] <= span["start"]
                or not isinstance(span.get("cue"), str)
                or span.get("label") not in {*TRANSACTION_LABELS, None}
                or type(span.get("negated")) is not bool
                or type(span.get("quoted")) is not bool):
            raise ExternalDataContractError("transaction_classification_evidence_invalid")
    confidence = record.get("classification_confidence")
    if confidence is not None and (
        isinstance(confidence, bool) or not isinstance(confidence, (int, float))
        or not math.isfinite(float(confidence)) or not 0 <= confidence <= 1
    ):
        raise ExternalDataContractError("invalid_transaction_classification_confidence")
    if source_type == "SALE":
        if (classification_result != "SALE"
                or record["classification_method"] != "source_field"
                or not record["review_required"]
                or record["classification_quality_status"] != "SOURCE_FIELD_UNVERIFIED"):
            raise ExternalDataContractError("unverified_source_transaction_type")
    else:
        policy = event["source"].get("transaction_classification_policy")
        try:
            validate_inference_policy(policy)
        except ValueError as error:
            raise ExternalDataContractError("inferred_transaction_policy_not_approved") from error
        if (classification_result != "SALE" or inferred_type != "SALE"
                or record["review_required"]
                or record["classification_method"] != "deterministic_phrase_rules"):
            raise ExternalDataContractError("inferred_transaction_requires_review")
    if record.get("property_type") not in {"house", "apartment", "land", "villa_townhouse", "shophouse"}:
        raise ExternalDataContractError("unsupported_property_type")
    if record.get("price_currency") is not None or record.get("price_scale") is not None:
        raise ExternalDataContractError("unverified_price_unit")
    for field in _FORBIDDEN_RECORD_FIELDS:
        if field in record:
            raise ExternalDataContractError("personal_or_unapproved_record_field")
    if record.get("price_raw") is not None and not isinstance(record.get("price_raw"), str):
        raise ExternalDataContractError("price_raw_must_remain_text")
    area = record.get("area_m2")
    if area is not None and (
        isinstance(area, bool) or not isinstance(area, (int, float)) or not math.isfinite(float(area))
    ):
        raise ExternalDataContractError("area_must_be_finite_or_missing")
    if not isinstance(record.get("raw_payload_reference"), Mapping):
        raise ExternalDataContractError("raw_payload_reference_required")
    reference = record["raw_payload_reference"]
    if (reference.get("dataset_id") != event["source"]["dataset_id"]
            or reference.get("revision") != event["source"]["revision"]
            or reference.get("record_fingerprint") != fingerprint):
        raise ExternalDataContractError("raw_payload_reference_mismatch")
    row_offset = reference.get("snapshot_row_offset")
    if row_offset is not None and (type(row_offset) is not int or row_offset < 0):
        raise ExternalDataContractError("invalid_snapshot_row_offset")
    if not isinstance(record.get("observed_at"), str) or not _aware_timestamp(record["observed_at"]):
        raise ExternalDataContractError("missing_or_invalid_observed_at")
    expected = event_identity(
        str(event["source"]["source_id"]),
        str(event["source"]["dataset_id"]),
        str(event["source"]["revision"]),
        fingerprint,
    )
    if event["event_id"] != expected:
        raise ExternalDataContractError("event_identity_mismatch")

def validate_batch_event(event: Any) -> None:
    if not isinstance(event, Mapping):
        raise ExternalDataContractError("event_must_be_object")
    if event.get("event_type") != BATCH_EVENT_TYPE:
        raise ExternalDataContractError("unsupported_event_type")
    if event.get("schema_version") != EXTERNAL_EVENT_SCHEMA_VERSION:
        raise ExternalDataContractError("unsupported_event_schema")
    if not isinstance(event.get("event_id"), str) or not _SHA256.fullmatch(event["event_id"]):
        raise ExternalDataContractError("invalid_event_id")
    _validate_source(event.get("source"))
    imported = event.get("import")
    if not isinstance(imported, Mapping) or imported.get("status") not in {
        "started", "partial", "completed",
    }:
        raise ExternalDataContractError("invalid_batch_status")
    try:
        batch_id = str(uuid.UUID(str(imported.get("batch_id"))))
    except (ValueError, TypeError, AttributeError) as error:
        raise ExternalDataContractError("invalid_import_batch_id") from error
    if not isinstance(imported.get("snapshot_checksum"), str) or not _SHA256.fullmatch(imported["snapshot_checksum"]):
        raise ExternalDataContractError("invalid_snapshot_checksum")
    replay_id = imported.get("replay_of_batch_id")
    if replay_id is not None:
        try:
            uuid.UUID(str(replay_id))
        except (ValueError, TypeError, AttributeError) as error:
            raise ExternalDataContractError("invalid_replay_batch_id") from error
    counts = imported.get("counts")
    if not isinstance(counts, Mapping) or any(
        type(counts.get(key)) is not int or counts[key] < 0
        for key in ("rows_read", "events_published", "filtered", "errors")
    ):
        raise ExternalDataContractError("invalid_batch_counts")
    if not isinstance(imported.get("observed_at"), str) or not _aware_timestamp(imported["observed_at"]):
        raise ExternalDataContractError("missing_or_invalid_observed_at")
    expected = hashlib.sha256(
        "\x1f".join((
            str(event["source"]["source_id"]),
            str(event["source"]["dataset_id"]),
            str(event["source"]["revision"]),
            str(imported["snapshot_checksum"]),
            batch_id,
            str(imported["status"]),
        )).encode()
    ).hexdigest()
    if event["event_id"] != expected:
        raise ExternalDataContractError("batch_event_identity_mismatch")


def _aware_timestamp(value: str) -> bool:
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "+00:00")).tzinfo is not None
    except (TypeError, ValueError, AttributeError):
        return False
