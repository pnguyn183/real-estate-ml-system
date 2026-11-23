"""Conservative record-level eligibility checks for existing valuation engines."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import math
import unicodedata
from typing import Any

from homenest.listings.listing_address import (
    is_current_address_record,
    resolve_province,
    resolve_ward,
)


_RESOLVED_ADDRESS_STATUSES = {
    "ALREADY_CURRENT",
    "MAPPED_EXACT",
    "MAPPED_SPATIAL_VERIFIED",
}
_TRUE_VALUES = {"1", "true", "yes", "y"}


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _is_truthy_marker(value: Any) -> bool:
    return value is True or type(value) is int and value == 1 or (
        isinstance(value, str) and value.strip().casefold() in _TRUE_VALUES
    )


def _is_non_real(record: Mapping[str, Any]) -> bool:
    for field in ("is_demo", "is_synthetic", "synthetic", "demo", "is_fixture", "is_stress_test"):
        if _is_truthy_marker(record.get(field)):
            return True
    if record.get("demo_dataset_id"):
        return True
    for field in ("source_type", "source", "dataset_type", "data_mode"):
        value = record.get(field)
        if isinstance(value, str) and value.strip().casefold().replace("_", " ") in {
            "demo", "synthetic", "fixture", "stress", "stress test",
        }:
            return True
    return False


def _transaction(record: Mapping[str, Any]) -> str | None:
    for field in ("transaction", "transaction_type", "listing_type", "status"):
        value = record.get(field)
        if not isinstance(value, str):
            continue
        normalized = unicodedata.normalize("NFKD", value.casefold()).replace("đ", "d")
        key = " ".join(
            "".join(char for char in normalized if not unicodedata.combining(char)).split()
        )
        if key in {"sale", "sell", "ban"}:
            return "sale"
        if key in {"rent", "rental", "cho thue"}:
            return "rent"
    return None


def _current_address(record: Mapping[str, Any]) -> bool:
    status = str(record.get("mapping_status") or "").upper()
    if status not in _RESOLVED_ADDRESS_STATUSES:
        return False
    province_code = record.get("canonical_province_code", record.get("province_code"))
    ward_code = record.get("canonical_ward_code", record.get("ward_code"))
    if not isinstance(province_code, str) or not isinstance(ward_code, str):
        return False
    province = resolve_province(province_code)
    ward = resolve_ward(province.code, ward_code) if province else None
    if province is None or ward is None or not record.get("canonical_address"):
        return False
    address_record = {
        **record,
        "address_catalog_version": (
            record.get("catalog_version")
            or record.get("address_catalog_version")
        ),
        "province_code": province_code,
        "ward_code": ward_code,
        "province": record.get("canonical_province", record.get("province")),
        "ward": record.get("canonical_ward", record.get("ward")),
    }
    return is_current_address_record(address_record)


def _coordinate_verified(record: Mapping[str, Any]) -> bool:
    provenance = record.get("coordinate_provenance")
    provenance = provenance if isinstance(provenance, Mapping) else {}
    latitude = _number(record.get("latitude", record.get("lat")))
    longitude = _number(record.get("longitude", record.get("lon", record.get("lng"))))
    if (latitude is None or longitude is None or not -90 <= latitude <= 90
            or not -180 <= longitude <= 180):
        return False
    status = record.get("coordinate_verification_status", provenance.get("status"))
    source = record.get("coordinate_source", provenance.get("source"))
    accuracy = _number(record.get("coordinate_accuracy_m", provenance.get("accuracy_m")))
    verified_by = record.get("coordinate_verified_by", provenance.get("verified_by"))
    verified_at = record.get("coordinate_verified_at", provenance.get("verified_at"))
    return (
        status == "verified"
        and isinstance(source, str) and bool(source.strip())
        and accuracy is not None and accuracy >= 0
        and isinstance(verified_by, str) and bool(verified_by.strip())
        and isinstance(verified_at, str) and bool(verified_at.strip())
    )


def _engine_result(eligible: bool, missing: Sequence[str], reason: str | None = None) -> dict[str, Any]:
    return {"eligible": eligible, "missing_requirements": list(missing), "reason": reason}


def assess_listing_eligibility(
    record: Mapping[str, Any],
    *,
    independent_micro_sample_count: int = 0,
    training_record_count: int = 0,
    model_manifest: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Check evidence and engine contracts without making a prediction.

    Eligibility is intentionally stricter than the engines' raw input validators:
    an address match, a positive number, or an unmarked record does not establish
    source rights, record identity, or authenticity.
    """
    if not isinstance(record, Mapping):
        raise ValueError("Listing eligibility input must be a mapping.")
    if (type(independent_micro_sample_count) is not int or type(training_record_count) is not int
            or independent_micro_sample_count < 0 or training_record_count < 0):
        raise ValueError("Sample counts cannot be negative.")
    if _is_non_real(record):
        quarantined = _engine_result(False, ["non_synthetic_source_required"], "demo_or_synthetic")
        return {
            "status": "QUARANTINE",
            "is_synthetic_or_demo": True,
            "engines": {
                key: dict(quarantined)
                for key in (
                    "basic_median",
                    "micro_location_comparable",
                    "micro_location_ml",
                    "price_prediction_ml",
                    "gis_distance_features",
                )
            },
        }

    transaction = _transaction(record)
    area = _number(record.get("area_m2", record.get("area")))
    price = _number(record.get("price_vnd", record.get("price")))
    property_type = record.get("property_type", record.get("property_type_name", record.get("type")))
    address_ok = _current_address(record)
    source_id = record.get("source_record_id", record.get("record_id"))
    source_url = record.get("source_url", record.get("url"))
    identity_ok = any(isinstance(value, str) and value.strip() for value in (source_id, source_url))
    source_verified = record.get("source_verification_status") == "verified" and identity_ok
    permission_approved = record.get("source_permission_status") in {"approved", "research_approved"}
    duplicate = record.get("duplicate_status") == "duplicate"
    base_missing = []
    for field, valid in (
        ("current_verified_address", address_ok),
        ("property_type", isinstance(property_type, str) and bool(property_type.strip())),
        ("area_m2", area is not None and area > 0),
        ("explicit_transaction_type", transaction is not None),
        ("positive_asking_price", price is not None and price > 0),
        ("stable_source_record_identity", identity_ok),
        ("verified_source_provenance", source_verified),
        ("approved_source_permission", permission_approved),
        ("non_duplicate_record", not duplicate),
    ):
        if not valid:
            base_missing.append(field)

    basic_ready = not base_missing
    engines: dict[str, dict[str, Any]] = {
        "basic_median": _engine_result(basic_ready, base_missing),
    }

    micro_missing = list(base_missing)
    if independent_micro_sample_count < 3:
        micro_missing.append("at_least_3_independent_verified_micro_samples")
    engines["micro_location_comparable"] = _engine_result(not micro_missing, micro_missing)

    manifest = model_manifest if isinstance(model_manifest, Mapping) else {}
    required_micro_features = manifest.get("required_micro_features", [])
    required_micro_features = required_micro_features if isinstance(required_micro_features, list) else []
    micro_ml_missing = list(base_missing)
    if not _coordinate_verified(record):
        micro_ml_missing.append("verified_coordinates_with_provenance")
    if manifest.get("validated") is not True or not _text_value(manifest.get("model_version")):
        micro_ml_missing.append("validated_micro_model_manifest")
    micro_features = record.get("micro_features")
    micro_features = micro_features if isinstance(micro_features, Mapping) else {}
    for feature in required_micro_features:
        if not isinstance(feature, str) or micro_features.get(feature) in (None, ""):
            micro_ml_missing.append(f"micro_feature:{feature}")
    engines["micro_location_ml"] = _engine_result(not micro_ml_missing, micro_ml_missing)

    price_ml_missing = list(base_missing)
    if training_record_count < 200:
        price_ml_missing.append("at_least_200_compatible_training_records")
    if manifest.get("price_model_schema_compatible") is not True:
        price_ml_missing.append("validated_price_model_schema")
    engines["price_prediction_ml"] = _engine_result(not price_ml_missing, price_ml_missing)

    gis_provenance = record.get("gis_geometry_provenance")
    gis_provenance = gis_provenance if isinstance(gis_provenance, Mapping) else {}
    gis_missing = []
    gis_accuracy = _number(gis_provenance.get("accuracy_m"))
    if not _coordinate_verified(record):
        gis_missing.append("verified_coordinates_with_provenance")
    if (gis_provenance.get("status") != "verified"
            or not _text_value(gis_provenance.get("source"))
            or not _text_value(gis_provenance.get("version"))
            or gis_provenance.get("srid") != 4326
            or gis_accuracy is None
            or gis_accuracy < 0
            or not _text_value(gis_provenance.get("verified_by"))
            or not _text_value(gis_provenance.get("verified_at"))):
        gis_missing.append("verified_geometry_source_version_srid_and_accuracy")
    engines["gis_distance_features"] = _engine_result(not gis_missing, gis_missing)

    return {
        "status": "ELIGIBLE_CANDIDATE" if basic_ready else "REVIEW_REQUIRED",
        "is_synthetic_or_demo": False,
        "engines": engines,
    }


def _text_value(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


__all__ = ["assess_listing_eligibility"]
