"""Leakage-aware, dependency-free feature and data quality boundary.

Coordinates never manufacture alley, network, flood or elevation attributes.
This module deliberately does not import the optional ML dependencies.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
import math
import random
import re
import unicodedata
from urllib.parse import urlsplit, urlunsplit

BASE_NUMERIC = ("area_m2", "bedroom_count", "bathroom_count", "floor_count", "front_width_m", "road_width_m", "latitude", "longitude")
BASE_CATEGORICAL = ("property_type", "province", "district", "ward", "legal", "transaction", "rental_period")
MICRO_NUMERIC = ("main_road_distance_m", "alley_width_m", "alley_depth_m", "elevation_m", "amenity_distance_m", "floor", "internal_amenity_distance_m")
MICRO_CATEGORICAL = ("access_type", "car_access", "flood_risk", "terrain", "road_surface", "project_id", "building_id", "orientation", "view", "noise_level", "furnishing")
MICRO_FEATURES = MICRO_NUMERIC + MICRO_CATEGORICAL
ENUMS = {
    "access_type": {"frontage", "alley", "internal_road"},
    "flood_risk": {"low", "medium", "high"},
    "terrain": {"flat", "slope", "low_lying"},
    "road_surface": {"paved", "unpaved"},
    "orientation": {"n", "ne", "e", "se", "s", "sw", "w", "nw"},
    "view": {"river", "park", "internal", "city", "other"},
    "noise_level": {"quiet", "moderate", "noisy"},
    "furnishing": {"none", "basic", "full"},
}


def text_key(value):
    value = unicodedata.normalize("NFKD", str(value or "").strip().lower()).replace("đ", "d")
    return re.sub(r"\s+", " ", "".join(c for c in value if not unicodedata.combining(c)))


def finite_number(value, low=None, high=None):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    if not math.isfinite(number) or (low is not None and number < low) or (high is not None and number > high):
        return None
    return number


def _pick(record, *names):
    return next((record[name] for name in names if record.get(name) is not None and record.get(name) != ""), None)


def normalize_property_type(value):
    key = text_key(value).replace("_", " ").replace("-", " ")
    aliases = {
        "can ho": "apartment", "chung cu": "apartment", "apartment": "apartment", "flat": "apartment",
        "nha pho": "house", "nha rieng": "house", "house": "house", "townhouse": "house",
        "dat nen": "land", "dat": "land", "land": "land", "biet thu": "villa", "villa": "villa",
    }
    return aliases.get(key)


def normalize_transaction(value):
    return {"ban": "sale", "sale": "sale", "sell": "sale", "cho thue": "rent", "rent": "rent", "rental": "rent"}.get(text_key(value))


def normalize_period(value):
    return {"day": "day", "ngay": "day", "week": "week", "tuan": "week", "month": "month", "thang": "month", "year": "year", "nam": "year"}.get(text_key(value))


def _verified_feature_evidence(detail):
    if not isinstance(detail, dict):
        return False
    status = detail.get("provenance", detail.get("status"))
    verified_by = detail.get("verified_by")
    verified_at = detail.get("verified_at")
    source = detail.get("source")
    if (status != "verified" or not isinstance(verified_by, str) or not verified_by.strip()
            or not source or not isinstance(verified_at, str)):
        return False
    try:
        stamp = datetime.fromisoformat(verified_at.replace("Z", "+00:00"))
    except ValueError:
        return False
    return stamp.tzinfo is not None and stamp.astimezone(timezone.utc) <= datetime.now(timezone.utc)


def normalize_subject(record):
    """Normalize known values only; absent/invalid values stay None."""
    micro = record.get("micro_features") if isinstance(record.get("micro_features"), dict) else {}
    provenance = record.get("feature_provenance") if isinstance(record.get("feature_provenance"), dict) else {}
    row = {
        "area_m2": finite_number(_pick(record, "area_m2", "area"), 0.01, 1e7),
        "property_type": normalize_property_type(_pick(record, "property_type", "type")),
        "transaction": normalize_transaction(_pick(record, "transaction", "listing_type", "status")),
        "rental_period": None,
    }
    if row["transaction"] == "rent":
        row["rental_period"] = normalize_period(_pick(record, "rental_period", "price_period"))
    for key, aliases in {"bedroom_count": ("bedroom_count", "bedrooms"), "bathroom_count": ("bathroom_count", "bathrooms"), "floor_count": ("floor_count",), "front_width_m": ("front_width_m",), "road_width_m": ("road_width_m",)}.items():
        row[key] = finite_number(_pick(record, *aliases), 0, 10000)
    for key, aliases in {"province": ("province", "province_slug"), "district": ("district", "district_slug"), "ward": ("ward", "ward_slug"), "legal": ("legal",)}.items():
        row[key] = text_key(_pick(record, *aliases)) or None
    lat = finite_number(_pick(record, "latitude", "lat"), -90, 90)
    lon = finite_number(_pick(record, "longitude", "lng", "lon"), -180, 180)
    row.update(latitude=lat if lon is not None else None, longitude=lon if lat is not None else None)
    for key in MICRO_NUMERIC:
        low, high = (-500, 9000) if key == "elevation_m" else ((-10, 200) if key == "floor" else (0, 1e6))
        row[key] = finite_number(micro.get(key, record.get(key)), low, high)
        if key == "floor" and row[key] is not None and not row[key].is_integer():
            row[key] = None
    for key in MICRO_CATEGORICAL:
        value = micro.get(key, record.get(key))
        if key == "car_access":
            value = {True: "true", False: "false"}.get(value) if isinstance(value, bool) else {"true": "true", "false": "false", "1": "true", "0": "false"}.get(text_key(value))
        else:
            value = text_key(value) or None
            if key in ENUMS and value not in ENUMS[key]:
                value = None
            if value is not None and len(value) > 200:
                value = None
        row[key] = value
    row["feature_provenance"] = {}
    for key in MICRO_FEATURES + ("latitude", "longitude"):
        detail = provenance.get(key)
        verified = _verified_feature_evidence(detail)
        row["feature_provenance"][key] = "missing" if row.get(key) is None else ("verified" if verified else "declared")
    return row


def cohort_key(row):
    return (row.get("property_type"), row.get("transaction"), row.get("rental_period") if row.get("transaction") == "rent" else None)


def observed_timestamp(record):
    value = _pick(record, "observed_at", "scraped_at", "collected_at")
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        stamp = stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None
    if stamp.year < 2000 or stamp > datetime.now(timezone.utc):
        return None
    return stamp.isoformat()


def canonical_source_url(record):
    value = str(_pick(record, "source_url", "url") or "")
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in {"http", "https"} or not host or host in {"localhost", "example.com", "example.org", "example.net"} or host.endswith((".invalid", ".example", ".test")) or parsed.username or parsed.password:
            return None
        return urlunsplit((parsed.scheme, parsed.netloc.lower(), parsed.path.rstrip("/"), parsed.query, ""))
    except ValueError:
        return None


def identity_tokens(record, normalized=None):
    """Strong property keys plus source listing keys; never incorporate price."""
    row = normalized or normalize_subject(record)
    tokens = []
    for key in ("property_uid", "canonical_property_id", "property_id"):
        if record.get(key):
            tokens.append("property:" + text_key(record[key]))
    url = canonical_source_url(record)
    if url:
        tokens.append("source:" + url)
    address = [row.get("province"), row.get("ward"), text_key(record.get("street")), text_key(record.get("house_number"))]
    if all(address):
        unit = text_key(_pick(record, "unit_id", "room_number", "apartment_number"))
        if row.get("property_type") != "apartment" or unit:
            tokens.append("address:" + "|".join(address + [unit, row.get("property_type") or ""]))
    micro = record.get("micro_features") if isinstance(record.get("micro_features"), dict) else {}
    building = micro.get("building_id", record.get("building_id"))
    unit = text_key(_pick(record, "unit_id", "room_number", "apartment_number"))
    if building and unit and row.get("province"):
        tokens.append("unit:" + "|".join([row["province"], text_key(building), unit]))
    return tokens


def _synthetic_or_excluded(record):
    from agents.safety import is_synthetic_record
    return bool(is_synthetic_record(record) or record.get("training_excluded") or record.get("is_demo") or record.get("test_fixture") or text_key(record.get("source_type")) in {"demo", "sample", "fixture"})


def prepare_training_records(records):
    """Validate and deduplicate trusted training rows while keeping reports aggregate-only."""
    accepted, rejected, coverage = [], Counter(), Counter()
    total = 0
    for record in records:
        total += 1
        if not isinstance(record, dict):
            rejected["invalid_record"] += 1
            continue
        row = normalize_subject(record)
        for name in MICRO_FEATURES + ("latitude", "longitude"):
            coverage[name] += int(row.get(name) is not None)
        reasons = []
        if _synthetic_or_excluded(record):
            reasons.append("synthetic_or_excluded")
        if "schema_version" in record and (record["schema_version"] != 2 or record.get("is_model_candidate") is not True or record.get("validation_errors")):
            reasons.append("invalid_pipeline_candidate")
        if row["area_m2"] is None:
            reasons.append("invalid_area")
        price = finite_number(_pick(record, "price_vnd", "price"), 1, 1e16)
        if price is None:
            reasons.append("invalid_price")
        if not row["property_type"] or not row["transaction"] or (row["transaction"] == "rent" and not row["rental_period"]):
            reasons.append("unknown_property_or_price_period")
        if not row["province"]:
            reasons.append("missing_province")
        stamp = observed_timestamp(record)
        if not stamp:
            reasons.append("missing_or_invalid_observed_at")
        if record.get("source_verified") is not True or not canonical_source_url(record) or not _pick(record, "source_name", "source"):
            reasons.append("missing_verified_market_source")
        if text_key(record.get("source_type")) in {"government_land_table", "statutory_land_table", "administrative_land_price"}:
            reasons.append("government_land_table_is_not_market_target")
        tokens = identity_tokens(record, row)
        if not any(not token.startswith("source:") for token in tokens):
            reasons.append("missing_stable_property_identity")
        if reasons:
            rejected.update(reasons)
            continue
        accepted.append({
            **record, **row,
            "province_slug": row["province"], "district_slug": row["district"],
            "ward_slug": row["ward"], "listing_type": row["transaction"],
            "feature_provenance": record.get("feature_provenance", row["feature_provenance"]),
            "verified_micro_features": [
                name for name in MICRO_FEATURES
                if row["feature_provenance"].get(name) == "verified"
            ],
            "price_vnd": price, "observed_at": stamp, "_identity_tokens": tokens,
        })
    deduped, duplicates = collapse_reposts(accepted)
    counts = Counter("/".join(str(part or "-") for part in cohort_key(row)) for row in deduped)
    report = {
        "input_records": total, "eligible_records_before_deduplication": len(accepted),
        "eligible_unique_properties": len(deduped), "duplicate_or_reposted_records_removed": duplicates,
        "rejected_records": total - len(accepted), "rejection_reasons": dict(sorted(rejected.items())),
        "raw_feature_nonmissing_counts": dict(coverage), "cohorts": dict(sorted(counts.items())),
        "verified_micro_feature_records": sum(
            bool(row.get("verified_micro_features"))
            for row in deduped
        ),
        "source_policy": "Explicit verified market source, observation date and stable property identity required; source authenticity still requires operator review.",
        "production_model_evaluation": {"status": "not_evaluated", "metrics": None},
    }
    return deduped, report


def collapse_reposts(rows):
    """Union overlapping identities; retain the latest observation per property."""
    parent = list(range(len(rows)))

    def find(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    owner = {}
    for index, row in enumerate(rows):
        for token in row.get("_identity_tokens", []):
            if token in owner:
                parent[find(index)] = find(owner[token])
            else:
                owner[token] = index
    groups = {}
    for index, row in enumerate(rows):
        group = find(index)
        if group not in groups or row["observed_at"] > groups[group]["observed_at"]:
            groups[group] = row
    result = []
    group_tokens = {}
    for index, original in enumerate(rows):
        group_tokens.setdefault(find(index), set()).update(original.get("_identity_tokens", []))
    for group, row in groups.items():
        # Hash only for grouping; no private identities appear in the report/artifact.
        row = dict(row)
        identity = "\n".join(sorted(group_tokens[group])) or str(group)
        row["_property_group"] = hashlib.sha256(identity.encode()).hexdigest()[:16]
        result.append(row)
    return result, len(rows) - len(result)


def haversine_m(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (a["latitude"], a["longitude"], b["latitude"], b["longitude"]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371008.8 * 2 * math.asin(min(1, math.sqrt(h)))


def leakage_safe_split(rows, seed=42, test_fraction=0.2, buffer_m=300):
    """Whole-property/spatial-cell holdout and an explicit geographic buffer.

    Distances here only protect evaluation; they are not travel/access distances.
    Coordinates missing on ANY row trigger a property-group fallback, never a
    fabricated coordinate. The fallback cannot pass spatial promotion criteria.
    """
    if not 0 < test_fraction < 1 or buffer_m < 0:
        raise ValueError("Invalid split parameters")
    spatial = bool(rows) and all(row.get("latitude") is not None and row.get("longitude") is not None for row in rows)
    groups = {}
    for index, row in enumerate(rows):
        key = (math.floor(row["latitude"] / 0.02), math.floor(row["longitude"] / 0.02)) if spatial else row["_property_group"]
        groups.setdefault(key, []).append(index)
    keys = sorted(groups, key=str)
    if len(keys) < 2:
        raise ValueError("At least two independent property/spatial groups are required")
    random.Random(seed).shuffle(keys)
    held = set(keys[:max(1, min(len(keys) - 1, math.ceil(len(keys) * test_fraction)))])
    test = [index for key in held for index in groups[key]]
    train = [index for key in keys if key not in held for index in groups[key]]
    removed = 0
    if spatial and buffer_m:
        # Simple exact comparison prioritizes correctness for evaluation batches.
        # No routing/access claims are made from this great-circle distance.
        kept = []
        for index in train:
            if any(haversine_m(rows[index], rows[other]) < buffer_m for other in test):
                removed += 1
            else:
                kept.append(index)
        train = kept
    train_properties = {rows[index]["_property_group"] for index in train}
    test_properties = {rows[index]["_property_group"] for index in test}
    if train_properties & test_properties:
        raise ValueError("Property leakage detected")
    return train, test, {
        "strategy": "spatial_cell_holdout_with_buffer" if spatial else "property_group_holdout_no_coordinates",
        "spatial_validation": spatial, "spatial_cell_degrees": 0.02 if spatial else None,
        "buffer_m": buffer_m if spatial else None, "buffer_removed_train_records": removed,
        "total_groups": len(keys), "held_out_groups": len(held),
        "train_records": len(train), "test_records": len(test), "seed": seed,
        "property_overlap": 0,
    }
