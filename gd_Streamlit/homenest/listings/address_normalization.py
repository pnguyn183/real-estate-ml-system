"""Provenance-preserving administrative address normalization.

The service consumes an explicitly supplied crosswalk. Rows are candidates by
default; only individually reviewed, complete-territory mappings can be applied
without an independently verified spatial resolver.
"""

from __future__ import annotations

import csv
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timezone
import math
from pathlib import Path
import unicodedata
from typing import Any

from homenest.listings.listing_address import (
    address_catalog_metadata,
    compose_address,
    resolve_province,
    resolve_ward,
)


_REQUIRED_CROSSWALK_COLUMNS = {
    "ma_xa_cu",
    "ten_xa_cu",
    "quan_huyen_cu",
    "tinh_cu",
    "ma_xa_moi",
    "ten_xa_moi",
    "ma_tinh",
    "ten_tinh",
    "pham_vi",
}
SpatialResolver = Callable[
    [Mapping[str, Any], Sequence[Mapping[str, Any]]],
    Mapping[str, Any] | None,
]


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _first_text(record: Mapping[str, Any], *fields: str) -> str:
    for field in fields:
        value = _text(record.get(field))
        if value:
            return value
    return ""


def _name_key(value: Any) -> str:
    normalized = unicodedata.normalize("NFKD", _text(value).casefold()).replace("đ", "d")
    return " ".join("".join(char for char in normalized if not unicodedata.combining(char)).split())


def _row_value(row: Mapping[str, Any], *fields: str) -> Any:
    for field in fields:
        value = row.get(field)
        if value is not None and value != "":
            return value
    return None


def _row_text(row: Mapping[str, Any], *fields: str) -> str:
    return _text(_row_value(row, *fields))


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if math.isfinite(parsed) else None


def _aware_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        timestamp = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if timestamp.tzinfo is None:
        return None
    return timestamp.astimezone(timezone.utc)


def _coordinate_details(record: Mapping[str, Any]) -> tuple[str, str | None, Any]:
    latitude_value = record.get("latitude", record.get("lat"))
    longitude_value = record.get("longitude", record.get("lon", record.get("lng")))
    if latitude_value in (None, "") and longitude_value in (None, ""):
        return "MISSING", None, None

    latitude = _finite_number(latitude_value)
    longitude = _finite_number(longitude_value)
    if (latitude is None or longitude is None
            or not -90 <= latitude <= 90 or not -180 <= longitude <= 180):
        return "INVALID", None, None

    provenance = record.get("coordinate_provenance")
    provenance = provenance if isinstance(provenance, Mapping) else {}
    source = _first_text(record, "coordinate_source") or _text(provenance.get("source")) or None
    accuracy_value = record.get(
        "coordinate_accuracy_m", record.get("coordinate_accuracy", provenance.get("accuracy_m"))
    )
    accuracy = _finite_number(accuracy_value)
    status = _text(record.get("coordinate_verification_status") or provenance.get("status")).casefold()
    reviewer = _first_text(record, "coordinate_verified_by") or _text(provenance.get("verified_by"))
    verified_at = _first_text(record, "coordinate_verified_at") or _text(provenance.get("verified_at"))
    if status == "verified" and source and accuracy is not None and accuracy >= 0 and reviewer and verified_at:
        return "VERIFIED", source, accuracy_value
    return "UNVERIFIED", source, accuracy_value


def _legacy_fields(record: Mapping[str, Any]) -> tuple[str, str, str, str, str, Any, Any]:
    original_codes = record.get("original_admin_codes")
    original_codes = original_codes if isinstance(original_codes, Mapping) else {}
    province_code = record.get("province_code")
    ward_code = record.get("ward_code")
    if province_code is None:
        province_code = original_codes.get("province_code", original_codes.get("ma_tinh_cu"))
    if ward_code is None:
        ward_code = original_codes.get("ward_code", original_codes.get("ma_xa_cu"))
    return (
        _first_text(record, "original_address", "address", "location"),
        _first_text(record, "original_province", "province", "province_name"),
        _first_text(record, "original_district", "district", "district_name"),
        _first_text(record, "original_ward", "ward", "ward_name"),
        _first_text(record, "source_admin_version", "admin_catalog_version"),
        province_code,
        ward_code,
    )


def _catalog_target(province_code: Any, ward_code: Any) -> dict[str, Any]:
    if not isinstance(province_code, str) or not isinstance(ward_code, str):
        return {"valid": False, "reason": "codes_must_be_strings"}
    province = resolve_province(province_code)
    ward = resolve_ward(province.code, ward_code) if province else None
    if province is None or ward is None:
        return {"valid": False, "reason": "target_not_in_current_catalog"}
    return {
        "valid": True,
        "province_code": province.code,
        "province": province.name,
        "ward_code": ward.code,
        "ward": ward.name,
    }


def _crosswalk_target(row: Mapping[str, Any]) -> dict[str, Any]:
    province_code = _row_value(row, "ma_tinh", "canonical_province_code", "new_province_code")
    ward_code = _row_value(row, "ma_xa_moi", "canonical_ward_code", "new_ward_code")
    target = _catalog_target(province_code, ward_code)
    if target.get("valid") is True:
        source_province_name = _row_value(row, "ten_tinh", "canonical_province_name", "new_province_name")
        source_ward_name = _row_value(row, "ten_xa_moi", "canonical_ward_name", "new_ward_name")
        province = resolve_province(source_province_name) if isinstance(source_province_name, str) else None
        ward = (
            resolve_ward(target["province_code"], source_ward_name)
            if isinstance(source_ward_name, str) else None
        )
        if ((source_province_name and (province is None or province.code != target["province_code"]))
                or (source_ward_name and (ward is None or ward.code != target["ward_code"]))):
            target.update(valid=False, reason="target_code_name_conflict")
    target["scope"] = _row_value(row, "pham_vi", "scope")
    target["legacy_code"] = _row_value(row, "ma_xa_cu", "legacy_code", "legacy_ward_code")
    target["legacy_name"] = _row_value(row, "ten_xa_cu", "legacy_name", "legacy_ward")
    target["legacy_district"] = _row_value(row, "quan_huyen_cu", "legacy_district")
    target["legacy_province"] = _row_value(row, "tinh_cu", "legacy_province")
    target["alternate_legacy_name"] = _row_value(row, "ten_danh_muc_cu", "alternate_legacy_name")
    target["evidence"] = _row_value(row, "mapping_evidence", "evidence")
    target["verified_by"] = _row_value(row, "verified_by")
    target["verified_at"] = _row_value(row, "verified_at")
    target["mapping_status"] = _row_value(row, "mapping_status", "status")
    target["source_legal_reference"] = _row_value(row, "legal_reference")
    target["legacy_admin_version"] = _row_value(row, "legacy_admin_version", "source_admin_version")
    return target


def _is_full_territory(scope: Any) -> bool:
    return _name_key(scope) in {"toan bo", "full", "entire", "whole unit"}


def _has_review_evidence(row: Mapping[str, Any], as_of: datetime) -> bool:
    target = _crosswalk_target(row)
    evidence = target["evidence"]
    evidence_present = isinstance(evidence, Mapping) and bool(evidence) or _text(evidence) != ""
    timestamp = _aware_timestamp(target["verified_at"])
    return (
        _text(target["mapping_status"]).casefold() == "verified"
        and bool(_text(target["verified_by"]))
        and timestamp is not None
        and timestamp <= as_of
        and evidence_present
    )


def _row_context_matches(
    target: Mapping[str, Any],
    *,
    province: str,
    district: str,
    ward: str,
    source_admin_version: str,
    require_province: bool,
) -> bool:
    row_province = _text(target.get("legacy_province"))
    row_district = _text(target.get("legacy_district"))
    row_ward_names = {
        _name_key(target.get("legacy_name")),
        _name_key(target.get("alternate_legacy_name")),
    } - {""}
    if require_province and (not province or not row_province):
        return False
    row_source_version = _row_text(target, "legacy_admin_version", "source_admin_version")
    if row_source_version and row_source_version != source_admin_version:
        return False
    if province and row_province and _name_key(province) != _name_key(row_province):
        return False
    if district and row_district and _name_key(district) != _name_key(row_district):
        return False
    if ward and row_ward_names and _name_key(ward) not in row_ward_names:
        return False
    return True


def _candidate_locations(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    candidates: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        target = _crosswalk_target(row)
        candidate = {
            key: target.get(key)
            for key in ("province_code", "province", "ward_code", "ward", "scope", "valid")
        }
        candidate["valid"] = target.get("valid", False)
        if not candidate["province_code"] or not candidate["ward_code"]:
            key = (str(candidate["province_code"] or ""), str(candidate["ward_code"] or ""))
        else:
            key = (str(candidate["province_code"]), str(candidate["ward_code"]))
        candidates[key] = candidate
    return [candidates[key] for key in sorted(candidates)]


def _base_result(
    record: Mapping[str, Any],
    *,
    original_address: str,
    original_province: str,
    original_district: str,
    original_ward: str,
    source_admin_version: str,
    province_code: Any,
    ward_code: Any,
    mapping_source: str,
    mapping_version: str,
    legal_reference: str,
    processed_at: str,
) -> dict[str, Any]:
    catalog = address_catalog_metadata()
    coordinate_status, coordinate_source, coordinate_accuracy = _coordinate_details(record)
    original_codes = record.get("original_admin_codes")
    if isinstance(original_codes, Mapping):
        original_admin_codes = dict(original_codes)
    else:
        original_admin_codes = {}
        if province_code is not None:
            original_admin_codes["province_code"] = province_code
        if ward_code is not None:
            original_admin_codes["ward_code"] = ward_code
    return {
        "original_address": original_address,
        "original_province": original_province,
        "original_district": original_district,
        "original_ward": original_ward,
        "original_admin_codes": original_admin_codes,
        "source_date": record.get("source_date", record.get("published_at")),
        "source_admin_version": source_admin_version or None,
        "source_dataset_id": record.get("source_dataset_id", record.get("dataset_id")),
        "source_record_id": record.get("source_record_id", record.get("record_id")),
        "canonical_address": None,
        "canonical_province": None,
        "canonical_ward": None,
        "canonical_province_code": None,
        "canonical_ward_code": None,
        "catalog_version": catalog.get("dataset_version"),
        "mapping_status": "UNRESOLVED",
        "mapping_method": "none",
        "mapping_source": mapping_source or None,
        "mapping_version": mapping_version or None,
        "legal_reference": legal_reference or None,
        "mapping_evidence": [],
        "candidate_locations": [],
        "mapping_reason": None,
        "coordinate_source": coordinate_source,
        "coordinate_accuracy": coordinate_accuracy,
        "coordinate_status": coordinate_status,
        "processed_at": processed_at,
    }


def _attach_target(result: dict[str, Any], target: Mapping[str, Any], record: Mapping[str, Any]) -> None:
    if target.get("valid") is not True:
        raise ValueError("Cannot attach a target outside the current administrative catalog.")
    address_values = dict(record)
    address_values.update(
        province=target["province"],
        ward=target["ward"],
        street=record.get("street", record.get("street_name", "")),
        house_number=record.get("house_number", ""),
    )
    result.update(
        canonical_address=compose_address(address_values),
        canonical_province=target["province"],
        canonical_ward=target["ward"],
        canonical_province_code=target["province_code"],
        canonical_ward_code=target["ward_code"],
    )


def _spatial_mapping(
    record: Mapping[str, Any],
    candidates: Sequence[Mapping[str, Any]],
    spatial_resolver: SpatialResolver | None,
    coordinate_status: str,
    as_of: datetime,
) -> tuple[Mapping[str, Any], Mapping[str, Any]] | None:
    if spatial_resolver is None or coordinate_status != "VERIFIED":
        return None
    resolution = spatial_resolver(record, candidates)
    if not isinstance(resolution, Mapping) or resolution.get("verified") is not True:
        return None
    province_code = resolution.get("province_code")
    ward_code = resolution.get("ward_code")
    candidate = next(
        (
            item for item in candidates
            if item.get("province_code") == province_code
            and item.get("ward_code") == ward_code
            and item.get("valid") is True
        ),
        None,
    )
    source = _text(resolution.get("geometry_source"))
    version = _text(resolution.get("geometry_version"))
    reviewer = _text(resolution.get("verified_by"))
    verified_at = _text(resolution.get("verified_at"))
    evidence = resolution.get("mapping_evidence")
    accuracy = _finite_number(resolution.get("geometry_accuracy_m"))
    if (candidate is None or not source or not version or resolution.get("geometry_srid") != 4326
            or accuracy is None or accuracy < 0 or not reviewer or not verified_at
            or not isinstance(evidence, Mapping) or not evidence):
        return None
    timestamp = _aware_timestamp(verified_at)
    if timestamp is None or timestamp > as_of:
        return None
    return candidate, {
        "geometry_source": source,
        "geometry_version": version,
        "geometry_srid": 4326,
        "geometry_accuracy_m": accuracy,
        "verified_by": reviewer,
        "verified_at": verified_at,
        "evidence": dict(evidence),
    }


def load_crosswalk_csv(path: str | Path) -> tuple[dict[str, str], ...]:
    """Read the published ``xa-cu-moi.csv`` schema without coercing codes."""
    source_path = Path(path)
    with source_path.open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        headers = set(reader.fieldnames or ())
        missing = _REQUIRED_CROSSWALK_COLUMNS - headers
        if missing:
            raise ValueError(f"Crosswalk is missing required columns: {', '.join(sorted(missing))}")
        return tuple(dict(row) for row in reader)


def normalize_address(
    record: Mapping[str, Any],
    crosswalk_rows: Iterable[Mapping[str, Any]],
    *,
    mapping_source: str = "",
    mapping_version: str = "",
    legal_reference: str = "",
    processed_at: str | datetime | None = None,
    spatial_resolver: SpatialResolver | None = None,
) -> dict[str, Any]:
    """Normalize a record without mutating it or inferring a location from names.

    Crosswalk rows are not trusted merely because they exist: automatic exact
    mapping requires a unique full-territory row with reviewer, timestamp, and
    evidence. Split/partial rows stay unresolved unless a verified spatial
    resolver proves a candidate against validated coordinates and geometry.
    """
    if not isinstance(record, Mapping):
        raise ValueError("Address input must be a mapping.")
    rows = tuple(crosswalk_rows)
    if any(not isinstance(row, Mapping) for row in rows):
        raise ValueError("Every crosswalk row must be a mapping.")
    if isinstance(processed_at, datetime):
        stamp = processed_at if processed_at.tzinfo else processed_at.replace(tzinfo=timezone.utc)
        processed_at_text = stamp.astimezone(timezone.utc).isoformat()
    elif processed_at is None:
        processed_at_text = datetime.now(timezone.utc).isoformat()
    elif isinstance(processed_at, str) and processed_at.strip():
        processed_at_text = processed_at.strip()
    else:
        raise ValueError("processed_at must be a non-empty ISO string or datetime.")
    as_of = _aware_timestamp(processed_at_text)
    if as_of is None:
        raise ValueError("processed_at must include a valid timezone.")

    (
        original_address,
        original_province,
        original_district,
        original_ward,
        source_admin_version,
        province_code,
        ward_code,
    ) = _legacy_fields(record)
    result = _base_result(
        record,
        original_address=original_address,
        original_province=original_province,
        original_district=original_district,
        original_ward=original_ward,
        source_admin_version=source_admin_version,
        province_code=province_code,
        ward_code=ward_code,
        mapping_source=mapping_source,
        mapping_version=mapping_version,
        legal_reference=legal_reference,
        processed_at=processed_at_text,
    )
    catalog = address_catalog_metadata()
    coordinate_status = result["coordinate_status"]
    if any(
        isinstance(code, str) and code and not (code.isascii() and code.isdigit())
        for code in (province_code, ward_code)
    ):
        result.update(
            mapping_status="INVALID",
            mapping_reason="administrative_codes_must_use_ascii_digits",
        )
        return result

    current_province = resolve_province(province_code) if isinstance(province_code, str) else None
    current_ward = resolve_ward(current_province.code, ward_code) if current_province and isinstance(ward_code, str) else None
    if current_province and current_ward:
        province_matches = not original_province or (
            (resolved_province := resolve_province(original_province)) is not None
            and resolved_province.code == current_province.code
        )
        ward_matches = not original_ward or (
            (resolved_ward := resolve_ward(current_province.code, original_ward)) is not None
            and resolved_ward.code == current_ward.code
        )
        if province_matches and ward_matches:
            target = {
                "valid": True,
                "province_code": current_province.code,
                "province": current_province.name,
                "ward_code": current_ward.code,
                "ward": current_ward.name,
            }
            _attach_target(result, target, record)
            result.update(
                mapping_status="ALREADY_CURRENT",
                mapping_method="current_catalog",
                mapping_source=catalog.get("official_catalog"),
                mapping_version=catalog.get("dataset_version"),
                legal_reference=catalog.get("official_baseline"),
                mapping_evidence=[{
                    "catalog_version": catalog.get("dataset_version"),
                    "catalog_effective_date": catalog.get("effective_date"),
                }],
            )
            result["candidate_locations"] = _candidate_locations([{
                "ma_tinh": current_province.code,
                "ten_tinh": current_province.name,
                "ma_xa_moi": current_ward.code,
                "ten_xa_moi": current_ward.name,
                "pham_vi": "current catalog",
            }])
            return result
        result.update(
            mapping_status="REVIEW_REQUIRED",
            mapping_method="current_code_name_conflict",
            mapping_reason="current_codes_conflict_with_legacy_names",
        )
        result["candidate_locations"] = _candidate_locations([{
            "ma_tinh": current_province.code,
            "ten_tinh": current_province.name,
            "ma_xa_moi": current_ward.code,
            "ten_xa_moi": current_ward.name,
            "pham_vi": "current catalog",
        }])
        return result

    has_any_code = province_code not in (None, "") or ward_code not in (None, "")
    if has_any_code and (
        province_code not in (None, "") and not isinstance(province_code, str)
        or ward_code not in (None, "") and not isinstance(ward_code, str)
    ):
        result.update(mapping_status="INVALID", mapping_reason="administrative_codes_must_be_strings")
        return result

    if current_province:
        result.update(
            mapping_status="REVIEW_REQUIRED",
            mapping_method="mixed_administrative_versions",
            mapping_reason="partial_current_code_pair",
        )
        return result

    code_rows = []
    context_rows = []
    if isinstance(ward_code, str) and ward_code:
        code_rows = [
            row for row in rows
            if _row_text(row, "ma_xa_cu", "legacy_code", "legacy_ward_code") == ward_code
        ]
        context_rows = [
            row for row in code_rows
            if _row_context_matches(
                _crosswalk_target(row),
                province=original_province,
                district=original_district,
                ward=original_ward,
                source_admin_version=source_admin_version,
                require_province=True,
            )
        ]
        matched_rows = context_rows
        if code_rows and not context_rows:
            result.update(
                mapping_status="REVIEW_REQUIRED",
                mapping_method="administrative_code_context_conflict",
                mapping_reason="legacy_code_missing_or_conflicting_parent_context",
            )
            result["candidate_locations"] = _candidate_locations(code_rows)
            return result
        if not code_rows:
            matched_rows = []
    else:
        matched_rows = []

    name_rows = []
    if not matched_rows and original_ward:
        name_rows = [
            row for row in rows
            if _row_context_matches(
                _crosswalk_target(row),
                province=original_province,
                district=original_district,
                ward=original_ward,
                source_admin_version=source_admin_version,
                require_province=False,
            )
        ]
        matched_rows = name_rows

    if not matched_rows:
        result.update(
            mapping_status="UNRESOLVED",
            mapping_reason="no_exact_crosswalk_candidate",
        )
        return result

    candidates = _candidate_locations(matched_rows)
    result["candidate_locations"] = candidates
    unique_targets = {
        (candidate.get("province_code"), candidate.get("ward_code"))
        for candidate in candidates
    }
    if any(candidate.get("valid") is not True for candidate in candidates):
        result.update(
            mapping_status="INVALID",
            mapping_method="crosswalk_target_validation",
            mapping_reason="crosswalk_target_not_in_current_catalog",
        )
        return result

    unique_row_targets = {_row_text(row, "ma_xa_moi", "canonical_ward_code", "new_ward_code")
                          for row in matched_rows}
    can_map_exactly = (
        bool(code_rows)
        and len(unique_targets) == 1
        and len(unique_row_targets) == 1
        and all(_is_full_territory(_row_value(row, "pham_vi", "scope")) for row in matched_rows)
        and all(_has_review_evidence(row, as_of) for row in matched_rows)
        and bool(mapping_source.strip())
        and bool(mapping_version.strip())
        and bool(legal_reference.strip())
    )
    if can_map_exactly:
        target = _crosswalk_target(matched_rows[0])
        _attach_target(result, target, record)
        result.update(
            mapping_status="MAPPED_EXACT",
            mapping_method="reviewed_administrative_code",
            mapping_evidence=[{
                "scope": _row_value(row, "pham_vi", "scope"),
                "verified_by": _row_value(row, "verified_by"),
                "verified_at": _row_value(row, "verified_at"),
                "evidence": _row_value(row, "mapping_evidence", "evidence"),
            } for row in matched_rows],
        )
        return result

    spatial_match = _spatial_mapping(
        record, candidates, spatial_resolver, coordinate_status, as_of
    )
    if spatial_match is not None:
        target, spatial_evidence = spatial_match
        _attach_target(result, target, record)
        result.update(
            mapping_status="MAPPED_SPATIAL_VERIFIED",
            mapping_method="verified_boundary_intersection",
            mapping_evidence=[spatial_evidence],
        )
        return result

    is_ambiguous = len(unique_targets) > 1
    result.update(
        mapping_status="AMBIGUOUS" if is_ambiguous else "REVIEW_REQUIRED",
        mapping_method="administrative_code" if code_rows else "name_candidate",
        mapping_reason=(
            "legacy_unit_has_multiple_current_targets"
            if is_ambiguous else (
                "mapping_requires_review_or_full_territory_evidence"
                if code_rows else "name_match_is_candidate_only"
            )
        ),
    )
    return result


__all__ = ["SpatialResolver", "load_crosswalk_csv", "normalize_address"]
