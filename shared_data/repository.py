"""Small canonical write API; every graph event shares the domain transaction."""

from __future__ import annotations

import json
import math
import uuid
from datetime import datetime, timezone
from typing import Any, Mapping

from shared_data.config import DatabaseSettings, database_settings
from shared_data.db import read_transaction, write_transaction


class SharedDataValidationError(ValueError):
    """Raised when canonical data fails a repository-level validation."""


def _listing_search_options(
    filters: Mapping[str, Any], page: int, page_size: int
) -> dict[str, Any]:
    if not isinstance(filters, Mapping):
        raise SharedDataValidationError("filters must be an object.")
    allowed_fields = {
        "query", "transaction", "property_type", "province_code", "ward_code",
        "rental_period", "min_price", "max_price", "min_area", "max_area",
        "bedrooms", "bathrooms", "order",
    }
    if set(filters) - allowed_fields:
        raise SharedDataValidationError("filters contains unsupported fields.")
    if (isinstance(page, bool) or not isinstance(page, int) or page < 1
            or isinstance(page_size, bool) or not isinstance(page_size, int)
            or not 1 <= page_size <= 27):
        raise SharedDataValidationError("page must be positive and page_size must be 1..27.")

    text_fields = {
        "query": (200, ""),
        "property_type": (80, ""),
        "province_code": (2, ""),
        "ward_code": (5, ""),
    }
    options: dict[str, Any] = {}
    for field, (limit, default) in text_fields.items():
        value = filters.get(field, default)
        if not isinstance(value, str) or len(value) > limit:
            raise SharedDataValidationError(f"{field} is invalid.")
        options[field] = value.strip()

    choices = {
        "transaction": {"all", "sale", "rent"},
        "rental_period": {"month", "day", "year"},
        "order": {"newest", "price_asc", "price_desc", "area_asc", "area_desc"},
    }
    for field, allowed in choices.items():
        value = filters.get(field, "all" if field == "transaction" else
                            "month" if field == "rental_period" else "newest")
        if not isinstance(value, str) or value not in allowed:
            raise SharedDataValidationError(f"{field} is invalid.")
        options[field] = value

    numeric_fields = {
        "min_price": (0.0, 1e16),
        "max_price": (0.0, 1e16),
        "min_area": (0.0, 1e9),
        "max_area": (0.0, 1e9),
    }
    for field, (default, maximum) in numeric_fields.items():
        value = filters.get(field, default)
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or value < 0 or value > maximum or not math.isfinite(value)):
            raise SharedDataValidationError(f"{field} is invalid.")
        options[field] = float(value)

    for field in ("bedrooms", "bathrooms"):
        value = filters.get(field, 0)
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100:
            raise SharedDataValidationError(f"{field} is invalid.")
        options[field] = value

    if options["ward_code"] and not options["province_code"]:
        raise SharedDataValidationError("province_code is required with ward_code.")
    if (options["max_price"] and options["max_price"] < options["min_price"]
            or options["max_area"] and options["max_area"] < options["min_area"]
            or options["transaction"] == "all"
            and (options["min_price"] or options["max_price"])):
        raise SharedDataValidationError("Search ranges are inconsistent.")
    options["page"] = page
    options["page_size"] = page_size
    return options


def _public_listing_conditions() -> list[str]:
    conditions = [
        "l.publication_status = 'published'",
        "l.deleted_at IS NULL",
        "p.property_status = 'active'",
        "l.is_synthetic IS FALSE",
        "trim(l.source_type) <> ''",
        "jsonb_typeof(l.payload -> 'id') = 'number'",
        "(l.payload ->> 'id') ~ '^[1-9][0-9]*$'",
        "lower(trim(COALESCE(l.payload ->> 'moderation_status', ''))) "
        "IN ('', 'published', 'approved', 'accepted', 'verified', 'passed')",
        "lower(trim(COALESCE(l.payload ->> 'visibility', ''))) IN ('', 'public')",
        "NOT (COALESCE(l.payload ->> 'url', '') LIKE "
        "'https://synthetic.invalid/%%' OR COALESCE(l.payload ->> 'url', '') "
        "LIKE 'http://synthetic.invalid/%%')",
    ]
    false_flags = (
        "is_public", "is_active", "active", "is_visible", "visible",
        "is_available", "available",
    )
    true_flags = (
        "is_demo", "is_synthetic", "synthetic", "demo", "is_fixture",
        "test_fixture", "is_stress_test", "is_hidden", "hidden", "is_deleted",
        "deleted", "is_removed", "removed", "closed", "is_closed",
        "is_archived", "archived",
    )
    for field in false_flags:
        conditions.append(
            f"lower(COALESCE(l.payload ->> '{field}', '')) NOT IN ('false', '0', 'no')"
        )
    for field in true_flags:
        conditions.append(
            f"lower(COALESCE(l.payload ->> '{field}', '')) NOT IN ('true', '1', 'yes')"
        )

    blocked_sources = (
        "'demo', 'fixture', 'generated', 'legacy fixture', 'review fixture', "
        "'stress', 'stress agent', 'synthetic', 'test'"
    )
    source_fields = (
        "l.source_type", "l.payload ->> 'source_type'", "l.payload ->> 'source'",
        "l.payload ->> 'generated_by'", "l.payload ->> 'dataset_type'",
        "l.payload ->> 'data_origin'", "l.payload ->> 'data_source'",
        "l.payload ->> 'source_kind'", "l.payload ->> 'origin'",
    )
    for field in source_fields:
        normalized = (
            f"regexp_replace(lower(trim(COALESCE({field}, ''))), '[_-]+', ' ', 'g')"
        )
        conditions.append(f"{normalized} NOT IN ({blocked_sources})")
    return conditions


def _uuid(value: str | uuid.UUID, field: str) -> uuid.UUID:
    try:
        return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError) as error:
        raise SharedDataValidationError(f"{field} must be a UUID.") from error


def _json_object(value: Mapping[str, Any], field: str) -> str:
    if not isinstance(value, Mapping):
        raise SharedDataValidationError(f"{field} must be an object.")
    try:
        return json.dumps(dict(value), ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise SharedDataValidationError(f"{field} must contain finite JSON values.") from error


def _enqueue(
    connection,
    entity_type: str,
    entity_id: uuid.UUID,
    event_type: str,
    version: int,
    payload: Mapping[str, Any],
) -> None:
    connection.execute(
        """INSERT INTO shared_data_outbox
           (event_id, entity_type, entity_id, event_type, entity_version, payload)
           VALUES (%s, %s, %s, %s, %s, %s::jsonb)
           ON CONFLICT (entity_type, entity_id, event_type, entity_version) DO NOTHING""",
        (uuid.uuid4(), entity_type, entity_id, event_type, version, _json_object(payload, "payload")),
    )


class SharedDataRepository:
    def __init__(self, settings: DatabaseSettings | None = None):
        self.settings = settings or database_settings()

    def create_user(
        self,
        user_id: str | uuid.UUID,
        *,
        issuer: str,
        subject: str,
        role: str,
        display_name: str = "",
        is_active: bool = True,
    ) -> uuid.UUID:
        identity = _uuid(user_id, "user_id")
        if not isinstance(role, str) or role not in {"User", "Manager", "Admin", "Agent"}:
            raise SharedDataValidationError("Unsupported role.")
        if (not isinstance(issuer, str) or not issuer.strip()
                or not isinstance(subject, str) or not subject.strip()):
            raise SharedDataValidationError("issuer and subject are required.")
        if not isinstance(is_active, bool):
            raise SharedDataValidationError("is_active must be boolean.")
        with write_transaction(self.settings) as connection:
            row = connection.execute(
                """INSERT INTO app_users(user_id, role, display_name, is_active)
                   VALUES (%s, %s, %s, %s)
                   ON CONFLICT (user_id) DO UPDATE SET role = EXCLUDED.role,
                     display_name = EXCLUDED.display_name, is_active = EXCLUDED.is_active,
                     version = app_users.version + 1, updated_at = now()
                   RETURNING version""",
                (identity, role, display_name, is_active),
            ).fetchone()
            existing_identity = connection.execute(
                "SELECT user_id FROM auth_identities WHERE issuer = %s AND subject = %s",
                (issuer.strip(), subject.strip()),
            ).fetchone()
            if existing_identity is not None and existing_identity[0] != identity:
                raise SharedDataValidationError(
                    "This external identity is already mapped to a different user."
                )
            connection.execute(
                """INSERT INTO auth_identities(issuer, subject, user_id)
                   VALUES (%s, %s, %s) ON CONFLICT (issuer, subject) DO NOTHING""",
                (issuer.strip(), subject.strip(), identity),
            )
            mapped_user = connection.execute(
                "SELECT user_id FROM auth_identities WHERE issuer = %s AND subject = %s",
                (issuer.strip(), subject.strip()),
            ).fetchone()
            if mapped_user is None or mapped_user[0] != identity:
                raise SharedDataValidationError(
                    "This external identity is already mapped to a different user."
                )
            _enqueue(
                connection, "user", identity, "user.upserted", int(row[0]),
                {"id": str(identity), "role": role, "active": is_active,
                 "version": int(row[0])},
            )
        return identity

    def create_location(
        self,
        location_id: str | uuid.UUID,
        *,
        admin_level: str,
        canonical_name: str,
        admin_code: str | None = None,
        parent_location_id: str | uuid.UUID | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        source_name: str = "",
        source_version: str = "",
    ) -> uuid.UUID:
        identity = _uuid(location_id, "location_id")
        parent_id = _uuid(parent_location_id, "parent_location_id") if parent_location_id else None
        if (not isinstance(admin_level, str)
                or admin_level not in {"country", "province", "ward", "other"}
                or not isinstance(canonical_name, str) or not canonical_name.strip()):
            raise SharedDataValidationError("A supported admin level and canonical name are required.")
        if (latitude is None) != (longitude is None):
            raise SharedDataValidationError("latitude and longitude must be supplied together.")
        if latitude is not None:
            if (isinstance(latitude, bool) or isinstance(longitude, bool)
                    or not isinstance(latitude, (int, float))
                    or not isinstance(longitude, (int, float))
                    or not math.isfinite(latitude) or not math.isfinite(longitude)
                    or not -90 <= latitude <= 90 or not -180 <= longitude <= 180):
                raise SharedDataValidationError("Coordinates are outside WGS84 bounds.")
        payload = {
            "id": str(identity),
            "admin_level": admin_level,
            "canonical_name": canonical_name,
            "admin_code": admin_code,
            "parent_location_id": str(parent_id) if parent_id else None,
            "latitude": latitude,
            "longitude": longitude,
        }
        with write_transaction(self.settings) as connection:
            row = connection.execute(
                """INSERT INTO locations
                   (location_id, admin_level, admin_code, canonical_name,
                    parent_location_id, point, source_name, source_version)
                   VALUES (%s, %s, %s, %s, %s,
                     CASE WHEN %s::double precision IS NULL THEN NULL
                       ELSE ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography END,
                     %s, %s)
                   ON CONFLICT (location_id) DO UPDATE SET
                     admin_level = EXCLUDED.admin_level,
                     admin_code = EXCLUDED.admin_code,
                     canonical_name = EXCLUDED.canonical_name,
                     parent_location_id = EXCLUDED.parent_location_id,
                     point = EXCLUDED.point,
                     source_name = EXCLUDED.source_name,
                     source_version = EXCLUDED.source_version,
                     version = locations.version + 1, updated_at = now()
                   RETURNING version""",
                (
                    identity, admin_level, admin_code, canonical_name, parent_id,
                    latitude, longitude, latitude, source_name, source_version,
                ),
            ).fetchone()
            payload["version"] = int(row[0])
            _enqueue(connection, "location", identity, "location.upserted", int(row[0]), payload)
        return identity

    def create_property(
        self,
        property_id: str | uuid.UUID,
        *,
        location_id: str | uuid.UUID | None,
        address_status: str,
        canonical_address: Mapping[str, Any],
        legacy_address: Mapping[str, Any] | None = None,
        legacy_property_id: str | None = None,
        property_status: str = "active",
        changed_by: str | uuid.UUID | None = None,
    ) -> uuid.UUID:
        identity = _uuid(property_id, "property_id")
        location = _uuid(location_id, "location_id") if location_id else None
        actor_id = _uuid(changed_by, "changed_by") if changed_by else None
        canonical_json = _json_object(canonical_address, "canonical_address")
        legacy_json = _json_object(legacy_address or {}, "legacy_address")
        legacy_value = json.loads(legacy_json)
        canonical_value = json.loads(canonical_json)
        if (not isinstance(address_status, str)
                or address_status not in {"verified", "unresolved", "legacy"}):
            raise SharedDataValidationError("Unsupported address_status.")
        if (not isinstance(property_status, str)
                or property_status not in {"active", "deleted"}):
            raise SharedDataValidationError("Unsupported property_status.")
        payload = {
            "id": str(identity),
            "location_id": str(location) if location else None,
            "legacy_property_id": legacy_property_id,
            "address_status": address_status,
            "property_status": property_status,
        }
        with write_transaction(self.settings) as connection:
            row = connection.execute(
                """INSERT INTO properties
                   (property_id, legacy_property_id, location_id, canonical_address,
                    legacy_address, address_status, property_status, deleted_at)
                   VALUES (%s, %s, %s, %s::jsonb, %s::jsonb, %s, %s,
                     CASE WHEN %s = 'deleted' THEN now() END)
                   ON CONFLICT (property_id) DO UPDATE SET
                     legacy_property_id = EXCLUDED.legacy_property_id,
                     location_id = EXCLUDED.location_id,
                     canonical_address = EXCLUDED.canonical_address,
                     legacy_address = EXCLUDED.legacy_address,
                     address_status = EXCLUDED.address_status,
                     property_status = EXCLUDED.property_status,
                     deleted_at = EXCLUDED.deleted_at,
                     version = properties.version + 1, updated_at = now()
                   RETURNING version""",
                (
                    identity, legacy_property_id, location, canonical_json, legacy_json,
                    address_status, property_status, property_status,
                ),
            ).fetchone()
            version = int(row[0])
            version_snapshot = {
                **payload,
                "version": version,
                "canonical_address": canonical_value,
                "legacy_address": legacy_value,
            }
            connection.execute(
                """INSERT INTO property_versions(property_id, version, changed_by, snapshot)
                   VALUES (%s, %s, %s, %s::jsonb)""",
                (identity, version, actor_id, _json_object(version_snapshot, "snapshot")),
            )
            _enqueue(
                connection, "property", identity, "property.upserted", version,
                {**payload, "version": version},
            )
        return identity

    def soft_delete_property(self, property_id: str | uuid.UUID) -> int:
        identity = _uuid(property_id, "property_id")
        with write_transaction(self.settings) as connection:
            row = connection.execute(
                """UPDATE properties SET property_status = 'deleted', deleted_at = now(),
                     updated_at = now(), version = version + 1
                   WHERE property_id = %s AND property_status <> 'deleted'
                   RETURNING location_id, legacy_property_id, address_status, version,
                             canonical_address, legacy_address""",
                (identity,),
            ).fetchone()
            if row is None:
                raise SharedDataValidationError("Property does not exist or is already deleted.")
            version = int(row[3])
            version_snapshot = {
                "id": str(identity),
                "location_id": str(row[0]) if row[0] else None,
                "legacy_property_id": row[1],
                "address_status": row[2],
                "property_status": "deleted",
                "version": version,
                "canonical_address": row[4],
                "legacy_address": row[5],
            }
            connection.execute(
                """INSERT INTO property_versions(property_id, version, snapshot)
                   VALUES (%s, %s, %s::jsonb)""",
                (identity, version, _json_object(version_snapshot, "snapshot")),
            )
            _enqueue(
                connection, "property", identity, "property.upserted", version,
                {
                    "id": str(identity),
                    "location_id": str(row[0]) if row[0] else None,
                    "legacy_property_id": row[1],
                    "address_status": row[2],
                    "property_status": "deleted",
                    "version": version,
                },
            )
        return version

    def record_valuation(
        self,
        valuation_id: str | uuid.UUID,
        *,
        requested_by: str | uuid.UUID,
        property_id: str | uuid.UUID | None,
        method: str,
        status: str,
        price_vnd: int | None,
        low_vnd: int | None,
        high_vnd: int | None,
        model_version: str | None,
        input_snapshot: Mapping[str, Any],
        samples: list[Mapping[str, Any]],
    ) -> tuple[uuid.UUID, int]:
        identity = _uuid(valuation_id, "valuation_id")
        user_id = _uuid(requested_by, "requested_by")
        property_identity = _uuid(property_id, "property_id") if property_id else None
        if (not isinstance(method, str) or not method.strip()
                or not isinstance(status, str)
                or status not in {"success", "insufficient_data", "failed"}):
            raise SharedDataValidationError("Valuation method and status are required.")
        for field, amount in (("price_vnd", price_vnd), ("low_vnd", low_vnd),
                              ("high_vnd", high_vnd)):
            if amount is not None and (
                isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0
            ):
                raise SharedDataValidationError(f"{field} must be a positive integer or None.")
        if (status == "success") != (price_vnd is not None):
            raise SharedDataValidationError("Only successful valuations may contain a price.")
        if low_vnd is not None and high_vnd is not None and low_vnd > high_vnd:
            raise SharedDataValidationError("low_vnd cannot exceed high_vnd.")
        snapshot_json = _json_object(input_snapshot, "input_snapshot")
        if not isinstance(samples, list):
            raise SharedDataValidationError("samples must be a list.")
        sample_rows = []
        for sample in samples:
            if not isinstance(sample, Mapping):
                raise SharedDataValidationError("Each valuation sample must be an object.")
            sample_id = _uuid(sample.get("listing_id"), "sample listing_id")
            unit_price = sample.get("unit_price_vnd")
            if (isinstance(unit_price, bool) or not isinstance(unit_price, (int, float))
                    or not math.isfinite(unit_price) or unit_price <= 0):
                raise SharedDataValidationError("Sample unit price must be positive and finite.")
            sample_rows.append((sample_id, unit_price, _json_object(
                sample.get("source_snapshot", {}), "sample source_snapshot"
            )))
        if len({item[0] for item in sample_rows}) != len(sample_rows):
            raise SharedDataValidationError("Valuation samples must use distinct listings.")
        with write_transaction(self.settings) as connection:
            row = connection.execute(
                """INSERT INTO valuations
                   (valuation_id, requested_by, property_id, method, status, price_vnd,
                    low_vnd, high_vnd, sample_count, model_version, input_snapshot)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                   ON CONFLICT (valuation_id) DO UPDATE SET
                    requested_by = EXCLUDED.requested_by,
                    property_id = EXCLUDED.property_id,
                    method = EXCLUDED.method, status = EXCLUDED.status,
                    price_vnd = EXCLUDED.price_vnd, low_vnd = EXCLUDED.low_vnd,
                    high_vnd = EXCLUDED.high_vnd, sample_count = EXCLUDED.sample_count,
                    model_version = EXCLUDED.model_version,
                    input_snapshot = EXCLUDED.input_snapshot,
                    version = valuations.version + 1
                   RETURNING version""",
                (
                    identity, user_id, property_identity, method.strip(), status, price_vnd,
                    low_vnd, high_vnd, len(sample_rows), model_version, snapshot_json,
                ),
            ).fetchone()
            version = int(row[0])
            connection.execute("DELETE FROM valuation_samples WHERE valuation_id = %s", (identity,))
            for listing_id, unit_price, source_snapshot in sample_rows:
                connection.execute(
                    """INSERT INTO valuation_samples
                       (valuation_id, listing_id, unit_price_vnd, source_snapshot)
                       VALUES (%s, %s, %s, %s::jsonb)""",
                    (identity, listing_id, unit_price, source_snapshot),
                )
            _enqueue(
                connection, "valuation", identity, "valuation.upserted", version,
                {
                    "id": str(identity),
                    "requested_by": str(user_id),
                    "method": method.strip(),
                    "status": status,
                    "sample_count": len(sample_rows),
                    "sample_listing_ids": [str(item[0]) for item in sample_rows],
                    "version": version,
                },
            )
        return identity, version

    def upsert_agent_run(
        self,
        run_id: str | uuid.UUID,
        *,
        agent_type: str,
        subject_type: str,
        subject_id: str | uuid.UUID | None,
        status: str,
        input_snapshot: Mapping[str, Any],
        output_snapshot: Mapping[str, Any],
        error_code: str | None = None,
    ) -> tuple[uuid.UUID, int]:
        identity = _uuid(run_id, "run_id")
        subject = _uuid(subject_id, "subject_id") if subject_id else None
        if not isinstance(agent_type, str) or not agent_type.strip():
            raise SharedDataValidationError("agent_type is required.")
        if not isinstance(subject_type, str) or not subject_type.strip():
            raise SharedDataValidationError("subject_type is required.")
        if (not isinstance(status, str)
                or status not in {"queued", "running", "succeeded", "failed", "needs_review"}):
            raise SharedDataValidationError("Unsupported agent run status.")
        input_json = _json_object(input_snapshot, "input_snapshot")
        output_json = _json_object(output_snapshot, "output_snapshot")
        with write_transaction(self.settings) as connection:
            row = connection.execute(
                """INSERT INTO agent_runs
                   (run_id, agent_type, subject_type, subject_id, status,
                    input_snapshot, output_snapshot, error_code)
                   VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s)
                   ON CONFLICT (run_id) DO UPDATE SET
                    agent_type = EXCLUDED.agent_type,
                    subject_type = EXCLUDED.subject_type,
                    subject_id = EXCLUDED.subject_id, status = EXCLUDED.status,
                    input_snapshot = EXCLUDED.input_snapshot,
                    output_snapshot = EXCLUDED.output_snapshot,
                    error_code = EXCLUDED.error_code,
                    version = agent_runs.version + 1
                   RETURNING version""",
                (
                    identity, agent_type.strip(), subject_type.strip(), subject,
                    status, input_json, output_json, error_code,
                ),
            ).fetchone()
            version = int(row[0])
            _enqueue(
                connection, "agent_run", identity, "agent_run.upserted", version,
                {
                    "id": str(identity),
                    "agent_type": agent_type.strip(),
                    "subject_type": subject_type.strip(),
                    "subject_id": str(subject) if subject else None,
                    "status": status,
                    "version": version,
                },
            )
        return identity, version

    def upsert_listing(
        self,
        listing_id: str | uuid.UUID,
        *,
        property_id: str | uuid.UUID,
        owner_id: str | uuid.UUID,
        location_id: str | uuid.UUID | None,
        publication_status: str,
        transaction_type: str,
        property_type: str,
        price_vnd: int | None,
        area_m2: float,
        payload: Mapping[str, Any] | None = None,
        is_synthetic: bool = False,
        legacy_listing_id: str | None = None,
        source_type: str = "user",
        source_record_id: str | None = None,
        changed_by: str | uuid.UUID | None = None,
    ) -> tuple[uuid.UUID, int]:
        identity = _uuid(listing_id, "listing_id")
        property_identity = _uuid(property_id, "property_id")
        owner_identity = _uuid(owner_id, "owner_id")
        location_identity = _uuid(location_id, "location_id") if location_id else None
        actor_identity = _uuid(changed_by, "changed_by") if changed_by else owner_identity
        if not isinstance(publication_status, str) or publication_status not in {
            "draft", "pending_review", "published", "rejected", "archived"
        }:
            raise SharedDataValidationError("Use soft_delete_listing() for deletion.")
        if (not isinstance(transaction_type, str) or transaction_type not in {"sale", "rent"}
                or not isinstance(property_type, str) or not property_type.strip()):
            raise SharedDataValidationError("Transaction and property types are required.")
        if (price_vnd is not None
                and (isinstance(price_vnd, bool) or not isinstance(price_vnd, int)
                     or price_vnd <= 0)):
            raise SharedDataValidationError("price_vnd must be a positive integer or None.")
        if (isinstance(area_m2, bool) or not isinstance(area_m2, (int, float))
                or not math.isfinite(area_m2) or not area_m2 > 0):
            raise SharedDataValidationError("area_m2 must be positive.")
        if not isinstance(is_synthetic, bool):
            raise SharedDataValidationError("is_synthetic must be boolean.")
        record_json = _json_object(payload if payload is not None else {}, "payload")
        with write_transaction(self.settings) as connection:
            row = connection.execute(
                """INSERT INTO listings
                   (listing_id, legacy_listing_id, property_id, owner_id, location_id,
                    publication_status, transaction_type, property_type, price_vnd,
                    area_m2, is_synthetic, source_type, source_record_id, payload,
                    published_at, deleted_at)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s::jsonb, CASE WHEN %s = 'published' THEN now() END, NULL)
                   ON CONFLICT (listing_id) DO UPDATE SET
                    property_id = EXCLUDED.property_id,
                    owner_id = EXCLUDED.owner_id,
                    location_id = EXCLUDED.location_id,
                    publication_status = EXCLUDED.publication_status,
                    transaction_type = EXCLUDED.transaction_type,
                    property_type = EXCLUDED.property_type,
                    price_vnd = EXCLUDED.price_vnd,
                    area_m2 = EXCLUDED.area_m2,
                    is_synthetic = EXCLUDED.is_synthetic,
                    source_type = EXCLUDED.source_type,
                    source_record_id = EXCLUDED.source_record_id,
                    payload = EXCLUDED.payload,
                    version = listings.version + 1,
                    published_at = CASE WHEN EXCLUDED.publication_status = 'published'
                      THEN COALESCE(listings.published_at, now()) ELSE NULL END,
                    deleted_at = NULL,
                    updated_at = now()
                   RETURNING version""",
                (
                    identity, legacy_listing_id, property_identity, owner_identity,
                    location_identity, publication_status, transaction_type, property_type.strip(),
                    price_vnd, area_m2, is_synthetic, source_type, source_record_id,
                    record_json, publication_status,
                ),
            ).fetchone()
            version = int(row[0])
            snapshot = {
                "id": str(identity),
                "property_id": str(property_identity),
                "owner_id": str(owner_identity),
                "location_id": str(location_identity) if location_identity else None,
                "publication_status": publication_status,
                "transaction_type": transaction_type,
                "property_type": property_type.strip(),
                "is_synthetic": is_synthetic,
                "version": version,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            connection.execute(
                """INSERT INTO listing_versions(listing_id, version, changed_by, snapshot)
                   VALUES (%s, %s, %s, %s::jsonb)""",
                (
                    identity, version, actor_identity,
                    _json_object(snapshot | {"payload": json.loads(record_json)}, "snapshot"),
                ),
            )
            _enqueue(connection, "listing", identity, "listing.upserted", version, snapshot)
        return identity, version

    def soft_delete_listing(
        self,
        listing_id: str | uuid.UUID,
        *,
        changed_by: str | uuid.UUID | None = None,
    ) -> int:
        identity = _uuid(listing_id, "listing_id")
        actor_identity = _uuid(changed_by, "changed_by") if changed_by else None
        with write_transaction(self.settings) as connection:
            row = connection.execute(
                """UPDATE listings SET publication_status = 'deleted', deleted_at = now(),
                     updated_at = now(), version = version + 1
                   WHERE listing_id = %s AND publication_status <> 'deleted'
                   RETURNING version""",
                (identity,),
            ).fetchone()
            if row is None:
                raise SharedDataValidationError("Listing does not exist or is already deleted.")
            version = int(row[0])
            snapshot = connection.execute(
                """SELECT property_id, owner_id, location_id, transaction_type,
                          property_type, is_synthetic, payload
                   FROM listings WHERE listing_id = %s""",
                (identity,),
            ).fetchone()
            version_payload = {
                "id": str(identity),
                "property_id": str(snapshot[0]),
                "owner_id": str(snapshot[1]),
                "location_id": str(snapshot[2]) if snapshot[2] else None,
                "publication_status": "deleted",
                "transaction_type": snapshot[3],
                "property_type": snapshot[4],
                "is_synthetic": snapshot[5],
                "version": version,
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "payload": snapshot[6],
            }
            connection.execute(
                """INSERT INTO listing_versions(listing_id, version, changed_by, snapshot)
                   VALUES (%s, %s, %s, %s::jsonb)""",
                (identity, version, actor_identity or snapshot[1],
                 _json_object(version_payload, "snapshot")),
            )
            _enqueue(
                connection, "listing", identity, "listing.deleted", version,
                {"id": str(identity), "version": version},
            )
        return version

    def search_public_listings(
        self,
        filters: Mapping[str, Any],
        *,
        page: int = 1,
        page_size: int = 9,
    ) -> tuple[list[dict[str, Any]], int]:
        options = _listing_search_options(filters, page, page_size)
        conditions = _public_listing_conditions()
        parameters: list[Any] = []

        if options["query"]:
            conditions.append(
                "strpos(lower(concat_ws(' ', l.payload ->> 'title', "
                "l.payload ->> 'location', l.payload ->> 'description')), lower(%s)) > 0"
            )
            parameters.append(options["query"])
        if options["transaction"] != "all":
            conditions.append("l.transaction_type = %s")
            parameters.append(options["transaction"])
            if options["transaction"] == "rent":
                conditions.append("COALESCE(l.payload ->> 'rental_period', 'unknown') = %s")
                parameters.append(options["rental_period"])
        if options["property_type"]:
            conditions.append(
                "COALESCE(NULLIF(l.payload ->> 'type', ''), l.property_type) = %s"
            )
            parameters.append(options["property_type"])
        if options["province_code"]:
            conditions.append(
                "COALESCE(NULLIF(l.payload ->> 'province_code', ''), "
                "province.admin_code) = %s"
            )
            parameters.append(options["province_code"])
        if options["ward_code"]:
            conditions.append(
                "COALESCE(NULLIF(l.payload ->> 'ward_code', ''), "
                "CASE WHEN location.admin_level = 'ward' THEN location.admin_code END) = %s"
            )
            parameters.append(options["ward_code"])
        if options["min_price"]:
            conditions.append("l.price_vnd >= %s")
            parameters.append(options["min_price"])
        if options["max_price"]:
            conditions.append("l.price_vnd <= %s")
            parameters.append(options["max_price"])
        if options["min_area"]:
            conditions.append("l.area_m2 >= %s")
            parameters.append(options["min_area"])
        if options["max_area"]:
            conditions.append("l.area_m2 <= %s")
            parameters.append(options["max_area"])
        for field in ("bedrooms", "bathrooms"):
            if options[field]:
                conditions.append(
                    f"CASE WHEN jsonb_typeof(l.payload -> '{field}') = 'number' "
                    f"THEN (l.payload ->> '{field}')::numeric END >= %s"
                )
                parameters.append(options[field])

        source = """FROM listings AS l
                    JOIN properties AS p ON p.property_id = l.property_id
                    LEFT JOIN locations AS location
                      ON location.location_id = COALESCE(l.location_id, p.location_id)
                    LEFT JOIN locations AS province
                      ON province.location_id = CASE
                        WHEN location.admin_level = 'province' THEN location.location_id
                        WHEN location.admin_level = 'ward' THEN location.parent_location_id
                      END"""
        where = " WHERE " + " AND ".join(conditions)
        sort = {
            "newest": "COALESCE(l.published_at, l.created_at) DESC, l.listing_id",
            "price_asc": (
                "l.transaction_type, CASE WHEN l.transaction_type = 'rent' "
                "THEN COALESCE(l.payload ->> 'rental_period', 'unknown') ELSE '' END, "
                "l.price_vnd ASC NULLS LAST, l.listing_id"
            ),
            "price_desc": (
                "l.transaction_type, CASE WHEN l.transaction_type = 'rent' "
                "THEN COALESCE(l.payload ->> 'rental_period', 'unknown') ELSE '' END, "
                "l.price_vnd DESC NULLS LAST, l.listing_id"
            ),
            "area_asc": "l.area_m2 ASC, l.listing_id",
            "area_desc": "l.area_m2 DESC, l.listing_id",
        }[options["order"]]
        offset = (page - 1) * page_size

        with read_transaction(self.settings) as connection:
            count = connection.execute(
                "SELECT count(*) " + source + where, tuple(parameters)
            ).fetchone()
            rows = connection.execute(
                """SELECT l.payload, l.publication_status, l.transaction_type,
                          l.property_type, l.price_vnd, l.area_m2, l.is_synthetic,
                          l.source_type, l.published_at, l.created_at """
                + source + where + f" ORDER BY {sort} LIMIT %s OFFSET %s",
                tuple(parameters + [page_size, offset]),
            ).fetchall()

        if count is None:
            raise RuntimeError("The shared-data listing count was unavailable.")
        records = []
        for row in rows:
            payload = row[0]
            if not isinstance(payload, dict):
                raise SharedDataValidationError("A listing payload is not an object.")
            record = dict(payload)
            record.update({
                "publication_status": row[1],
                "transaction_type": row[2],
                "type": record.get("type") or row[3],
                "price": row[4],
                "area": float(row[5]),
                "status": "Bán" if row[2] == "sale" else "Cho thuê",
                "is_synthetic": row[6],
                "source_type": row[7],
                "published_at": row[8].isoformat() if row[8] else None,
                "created_at": row[9].isoformat() if row[9] else None,
            })
            records.append(record)
        return records, int(count[0])
