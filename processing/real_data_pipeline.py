"""Pure normalization, quality, and eligibility decisions for external events."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime, timezone
import math
from typing import Any

from homenest.listings.address_normalization import normalize_address
from homenest.valuation.model_eligibility import assess_listing_eligibility
from processing.real_data_contract import (
    BATCH_EVENT_TYPE,
    LISTING_EVENT_TYPE,
    ExternalDataContractError,
    validate_r2_source,
    validate_batch_event,
    validate_listing_event,
)


_RESOLVED_ADDRESS = {"ALREADY_CURRENT", "MAPPED_EXACT", "MAPPED_SPATIAL_VERIFIED"}
_STALE_AFTER_DAYS = 90


def _finite_positive(value: Any, maximum: float) -> bool:
    if isinstance(value, bool):
        return False
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(parsed) and 0 < parsed <= maximum


def _published_date(value: Any) -> date | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def process_external_listing(
    event: Mapping[str, Any],
    *,
    crosswalk_rows: Iterable[Mapping[str, Any]] = (),
    mapping_source: str = "",
    mapping_version: str = "",
    legal_reference: str = "",
    processed_at: datetime | None = None,
) -> dict[str, Any]:
    """Derive a quarantinable external document without changing legacy listings."""
    validate_listing_event(event)
    record = event["record"]
    source = event["source"]
    imported = event["import"]
    validate_r2_source(source)
    now = processed_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("processed_at must include a timezone.")
    now = now.astimezone(timezone.utc)

    address_record = {
        "original_address": record.get("original_address") or "",
        "original_province": record.get("province_raw") or "",
        "original_district": record.get("district_raw") or "",
        "original_ward": record.get("ward_raw") or "",
        "source_admin_version": record.get("source_admin_version") or "",
        "latitude": None,
        "longitude": None,
        "coordinate_verification_status": "unverified",
    }
    address = normalize_address(
        address_record,
        crosswalk_rows,
        mapping_source=mapping_source,
        mapping_version=mapping_version,
        legal_reference=legal_reference,
        processed_at=now,
    )
    reasons = []
    area = record.get("area_m2")
    if not _finite_positive(area, 10_000):
        reasons.append("area_missing_invalid_or_out_of_range")
    price_raw = record.get("price_raw")
    if not isinstance(price_raw, str) or not price_raw.strip():
        reasons.append("price_missing")
    else:
        reasons.append("price_currency_and_scale_unverified")
    published = _published_date(record.get("published_at_raw"))
    if published is None:
        reasons.append("published_date_unverified")
    elif (now.date() - published).days > _STALE_AFTER_DAYS:
        reasons.append("source_listing_stale")
    if address.get("mapping_status") not in _RESOLVED_ADDRESS:
        reasons.append("administrative_address_unresolved")
    if record.get("source_record_id") is None:
        reasons.append("source_record_identity_unavailable")
    if record.get("review_required") is True:
        reasons.append("transaction_classification_requires_review")

    eligibility_input = {
        "mapping_status": address.get("mapping_status"),
        "catalog_version": address.get("catalog_version"),
        "canonical_province_code": address.get("canonical_province_code"),
        "canonical_ward_code": address.get("canonical_ward_code"),
        "canonical_province": address.get("canonical_province"),
        "canonical_ward": address.get("canonical_ward"),
        "canonical_address": address.get("canonical_address"),
        "transaction_type": "sale",
        "property_type": record.get("property_type"),
        "area_m2": area,
        "price_vnd": None,
        "source_permission_status": "approved",
        "source_verification_status": "unverified",
        "source_record_id": None,
        "duplicate_status": "unassessed",
    }
    eligibility = assess_listing_eligibility(eligibility_input)
    engine_status = eligibility["engines"]
    address_resolved = address.get("mapping_status") in _RESOLVED_ADDRESS
    hard_quarantine = any(
        reason in reasons for reason in (
            "area_missing_invalid_or_out_of_range",
            "price_missing",
            "price_currency_and_scale_unverified",
        )
    )
    process_status = (
        "QUARANTINED" if hard_quarantine
        else "REVIEW_REQUIRED" if reasons
        else "SCHEMA_VALID"
    )
    processed_at_text = now.isoformat()
    result = {
        "record_key": {
            "source_id": source["source_id"],
            "dataset_id": source["dataset_id"],
            "revision": source["revision"],
            "record_fingerprint": record["record_fingerprint"],
        },
        "event_id": event["event_id"],
        "import_batch_id": imported["batch_id"],
        "snapshot_checksum": imported["snapshot_checksum"],
        "source_record_id": None,
        "source_identity_kind": record["fingerprint_kind"],
        "source_verified": False,
        "source_permission_status": source["rights_review_status"],
        "source_license": source["license"],
        "transaction_type": record["transaction_type"],
        "property_type": record["property_type"],
        "area_m2": area if _finite_positive(area, 10_000) else None,
        "price_raw": price_raw,
        "price_currency": None,
        "price_scale": None,
        "price_vnd": None,
        "published_at_raw": record.get("published_at_raw"),
        "published_at": published.isoformat() if published else None,
        "observed_at": record["observed_at"],
        "raw_payload_reference": dict(record["raw_payload_reference"]),
        "original_address": record.get("original_address"),
        "address": address,
        "address_mapping_status": address.get("mapping_status"),
        "quality_reasons": reasons,
        "process_status": process_status,
        "stage_statuses": {
            "RAW_STORED": False,
            "SCHEMA_VALID": True,
            "ADDRESS_RESOLVED": address_resolved,
            "CATALOG_ELIGIBLE": address_resolved,
            "VALUATION_ELIGIBLE": bool(engine_status["basic_median"]["eligible"]),
            "ML_TRAINING_ELIGIBLE": bool(engine_status["price_prediction_ml"]["eligible"]),
            "MICRO_LOCATION_ELIGIBLE": bool(engine_status["micro_location_comparable"]["eligible"]),
            "QUARANTINED": hard_quarantine,
            "REVIEW_REQUIRED": (
                address.get("mapping_status") not in _RESOLVED_ADDRESS
                or record.get("source_record_id") is None
                or record.get("review_required") is True
            ),
        },
        "model_eligibility": eligibility,
        "duplicate_status": "source_fingerprint_only",
        "processed_at": processed_at_text,
        "raw_data_modified": False,
        "assigned_homeowner_id": None,
    }
    return result


def validate_external_event(event: Mapping[str, Any]) -> str:
    """Validate either supported event variant and return its event type."""
    if not isinstance(event, Mapping):
        raise ExternalDataContractError("event_must_be_object")
    event_type = event.get("event_type")
    if event_type == LISTING_EVENT_TYPE:
        validate_listing_event(event)
    elif event_type == BATCH_EVENT_TYPE:
        validate_batch_event(event)
    else:
        raise ExternalDataContractError("unsupported_event_type")
    return str(event_type)
