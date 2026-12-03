"""Fixture-only, resumable import into an isolated PostgreSQL test target."""

from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from shared_data.config import DatabaseSettings, database_settings
from shared_data.db import write_transaction
from shared_data.migrations import apply_migrations
from shared_data.repository import _enqueue, _json_object


_SOURCE_NAME = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}\Z")
_MIGRATION_NAMESPACE = uuid.UUID("88a52ff8-52b1-42b9-a22e-9eb3d97d10ce")
_PUBLICATION_STATUSES = {"draft", "pending_review", "published", "rejected", "archived"}
_ADDRESS_FIELDS = (
    "address", "location", "province", "province_code", "ward", "ward_code",
    "district", "street", "house_number", "apartment_number", "unit_number",
)


class LegacyFixtureError(ValueError):
    """Raised when an import is not a valid, explicitly synthetic test fixture."""


class LegacyImportConflict(RuntimeError):
    """Raised when an existing crosswalk points at changed source content."""


@dataclass(frozen=True)
class FixtureSummary:
    source_count: int
    importable_count: int
    quarantined_count: int
    source_fingerprint: str


def _fixture_file(path: str | Path) -> Path:
    candidate = Path(path).resolve()
    fixtures_root = (Path(__file__).resolve().parent.parent
                     / "tests" / "fixtures" / "shared_data").resolve()
    try:
        candidate.relative_to(fixtures_root)
    except ValueError as error:
        raise LegacyFixtureError(
            "Fixture imports are restricted to tests/fixtures/shared_data."
        ) from error
    if not candidate.is_file() or candidate.suffix.lower() != ".json":
        raise LegacyFixtureError("The fixture source must be an existing JSON file.")
    return candidate


def _source_name(value: str) -> str:
    if not isinstance(value, str) or not _SOURCE_NAME.fullmatch(value):
        raise LegacyFixtureError("source_system must be a short lowercase identifier.")
    return value


def _canonical_json(value: Any) -> str:
    try:
        return json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
    except (TypeError, ValueError) as error:
        raise LegacyFixtureError("The fixture must contain finite JSON values.") from error


def _read_fixture(path: str | Path, source_system: str) -> tuple[list[Any], str]:
    selected = _fixture_file(path)
    _source_name(source_system)
    try:
        content = json.loads(selected.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise LegacyFixtureError("Could not read the JSON fixture.") from error
    if not isinstance(content, list):
        raise LegacyFixtureError("The fixture root must be a JSON array.")
    fingerprint = hashlib.sha256(_canonical_json(content).encode("utf-8")).hexdigest()
    return content, fingerprint


def _source_key(record: Any, index: int) -> str:
    if isinstance(record, dict):
        value = record.get("id")
        if isinstance(value, (str, int)) and not isinstance(value, bool) and str(value).strip():
            return str(value).strip()
    return f"row:{index}"


def _record_fingerprint(record: Any) -> str:
    return hashlib.sha256(_canonical_json(record).encode("utf-8")).hexdigest()


def _validate_record(record: Any) -> str | None:
    if not isinstance(record, dict):
        return "record_not_object"
    if record.get("fixture_only") is not True:
        return "not_fixture_only"
    if not (record.get("is_synthetic") is True
            and record.get("synthetic") is True
            and record.get("is_demo") is True):
        return "not_explicitly_synthetic"
    if (not isinstance(record.get("id"), (str, int))
            or isinstance(record.get("id"), bool) or not str(record["id"]).strip()):
        return "missing_listing_id"
    if (not isinstance(record.get("user_id"), (str, int))
            or isinstance(record.get("user_id"), bool) or not str(record["user_id"]).strip()):
        return "missing_owner_id"
    for field in ("property_type", "transaction_type", "publication_status"):
        if not isinstance(record.get(field), str) or not record[field].strip():
            return f"missing_{field}"
    if record["transaction_type"] not in {"sale", "rent"}:
        return "invalid_transaction_type"
    if record["publication_status"] not in _PUBLICATION_STATUSES:
        return "invalid_publication_status"
    area = record.get("area")
    if (isinstance(area, bool) or not isinstance(area, (int, float))
            or not math.isfinite(area) or area <= 0):
        return "invalid_area"
    price = record.get("price")
    if price is not None and (
        isinstance(price, bool) or not isinstance(price, int) or price <= 0
    ):
        return "invalid_price"
    property_uid = record.get("property_uid")
    if property_uid is not None and (
        not isinstance(property_uid, str) or not property_uid.strip()
    ):
        return "invalid_property_uid"
    return None


def inspect_fixture(path: str | Path, source_system: str) -> FixtureSummary:
    records, fingerprint = _read_fixture(path, source_system)
    keys = [_source_key(record, index) for index, record in enumerate(records)]
    duplicates = {key for key, count in Counter(keys).items() if count > 1}
    reasons = [
        "duplicate_source_key" if key in duplicates else _validate_record(record)
        for key, record in zip(keys, records)
    ]
    quarantined = sum(reason is not None for reason in reasons)
    return FixtureSummary(
        source_count=len(records),
        importable_count=len(records) - quarantined,
        quarantined_count=quarantined,
        source_fingerprint=fingerprint,
    )


def _entity_id(source_system: str, entity_type: str, source_key: str) -> uuid.UUID:
    return uuid.uuid5(_MIGRATION_NAMESPACE, f"{source_system}:{entity_type}:{source_key}")


def _crosswalk_id(connection, source_system: str, source_key: str, entity_type: str):
    return connection.execute(
        """SELECT canonical_id, source_fingerprint FROM legacy_record_crosswalk
           WHERE source_system = %s AND source_key = %s AND entity_type = %s""",
        (source_system, source_key, entity_type),
    ).fetchone()


def _ensure_crosswalk(
    connection,
    *,
    source_system: str,
    source_key: str,
    entity_type: str,
    canonical_id: uuid.UUID,
    fingerprint: str,
    batch_id: uuid.UUID,
) -> None:
    previous = _crosswalk_id(connection, source_system, source_key, entity_type)
    if previous is not None:
        if previous[0] != canonical_id or previous[1] != fingerprint:
            raise LegacyImportConflict(
                f"Source {entity_type} {source_key!r} changed after its first import."
            )
        return
    connection.execute(
        """INSERT INTO legacy_record_crosswalk
           (source_system, source_key, entity_type, canonical_id, source_fingerprint, batch_id)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (source_system, source_key, entity_type, canonical_id, fingerprint, batch_id),
    )


def _import_record(
    connection,
    *,
    record: dict[str, Any],
    source_system: str,
    source_key: str,
    fingerprint: str,
    batch_id: uuid.UUID,
) -> None:
    listing_id = _entity_id(source_system, "listing", source_key)
    previous_listing = _crosswalk_id(connection, source_system, source_key, "listing")
    if previous_listing is not None:
        if previous_listing[0] != listing_id or previous_listing[1] != fingerprint:
            raise LegacyImportConflict(
                f"Source listing {source_key!r} changed after its first import."
            )
        return

    owner_key = str(record["user_id"]).strip()
    user_id = _entity_id(source_system, "user", owner_key)
    property_key = (
        record["property_uid"].strip()
        if isinstance(record.get("property_uid"), str)
        else f"listing:{source_key}"
    )
    property_id = _entity_id(source_system, "property", property_key)

    owner = connection.execute(
        "SELECT user_id, version FROM app_users WHERE user_id = %s", (user_id,)
    ).fetchone()
    if owner is None:
        connection.execute(
            """INSERT INTO app_users(user_id, role, display_name, is_active)
               VALUES (%s, 'User', 'Synthetic fixture owner', TRUE)""",
            (user_id,),
        )
        _enqueue(
            connection, "user", user_id, "user.upserted", 1,
            {"id": str(user_id), "role": "User", "active": True, "version": 1},
        )
    issuer = f"homenest-fixture:{source_system}"
    identity = connection.execute(
        "SELECT user_id FROM auth_identities WHERE issuer = %s AND subject = %s",
        (issuer, owner_key),
    ).fetchone()
    if identity is not None and identity[0] != user_id:
        raise LegacyImportConflict("Fixture owner identity maps to a different canonical user.")
    connection.execute(
        """INSERT INTO auth_identities(issuer, subject, user_id)
           VALUES (%s, %s, %s) ON CONFLICT (issuer, subject) DO NOTHING""",
        (issuer, owner_key, user_id),
    )
    _ensure_crosswalk(
        connection, source_system=source_system, source_key=owner_key, entity_type="user",
        canonical_id=user_id, fingerprint=hashlib.sha256(owner_key.encode()).hexdigest(),
        batch_id=batch_id,
    )

    legacy_address = {key: record[key] for key in _ADDRESS_FIELDS if key in record}
    property_fingerprint = hashlib.sha256(
        _canonical_json(legacy_address).encode("utf-8")
    ).hexdigest()
    previous_property = _crosswalk_id(connection, source_system, property_key, "property")
    if previous_property is not None and (
        previous_property[0] != property_id or previous_property[1] != property_fingerprint
    ):
        raise LegacyImportConflict("Fixture property address changed across listings.")
    if previous_property is None:
        connection.execute(
            """INSERT INTO properties
               (property_id, legacy_property_id, address_status, canonical_address,
                legacy_address, property_status)
               VALUES (%s, %s, 'unresolved', '{}'::jsonb, %s::jsonb, 'active')""",
            (
                property_id, f"{source_system}:{property_key}",
                _json_object(legacy_address, "legacy_address"),
            ),
        )
        connection.execute(
            """INSERT INTO property_versions(property_id, version, snapshot)
               VALUES (%s, 1, %s::jsonb)""",
            (
                property_id,
                _json_object(
                    {"id": str(property_id), "address_status": "unresolved",
                     "canonical_address": {}, "legacy_address": legacy_address,
                     "version": 1},
                    "property snapshot",
                ),
            ),
        )
        _enqueue(
            connection, "property", property_id, "property.upserted", 1,
            {"id": str(property_id), "location_id": None,
             "legacy_property_id": f"{source_system}:{property_key}",
             "address_status": "unresolved", "property_status": "active", "version": 1},
        )
        _ensure_crosswalk(
            connection, source_system=source_system, source_key=property_key,
            entity_type="property", canonical_id=property_id,
            fingerprint=property_fingerprint, batch_id=batch_id,
        )

    price = record.get("price")
    listing_payload = _canonical_json(record)
    listing_snapshot = {
        "id": str(listing_id), "property_id": str(property_id), "owner_id": str(user_id),
        "location_id": None, "publication_status": record["publication_status"],
        "transaction_type": record["transaction_type"],
        "property_type": record["property_type"], "is_synthetic": True, "version": 1,
        "payload": record,
    }
    connection.execute(
        """INSERT INTO listings
           (listing_id, legacy_listing_id, property_id, owner_id, publication_status,
            transaction_type, property_type, price_vnd, area_m2, is_synthetic,
            source_type, source_record_id, payload)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE,
                   'legacy_fixture', %s, %s::jsonb)""",
        (
            listing_id, f"{source_system}:{source_key}", property_id, user_id,
            record["publication_status"], record["transaction_type"],
            record["property_type"].strip(), price, record["area"],
            source_key, listing_payload,
        ),
    )
    connection.execute(
        """INSERT INTO listing_versions(listing_id, version, changed_by, snapshot)
           VALUES (%s, 1, %s, %s::jsonb)""",
        (listing_id, user_id, _json_object(listing_snapshot, "listing snapshot")),
    )
    _enqueue(
        connection, "listing", listing_id, "listing.upserted", 1,
        {key: value for key, value in listing_snapshot.items() if key != "payload"},
    )
    _ensure_crosswalk(
        connection, source_system=source_system, source_key=source_key,
        entity_type="listing", canonical_id=listing_id,
        fingerprint=fingerprint, batch_id=batch_id,
    )


def import_fixture(
    path: str | Path,
    source_system: str,
    *,
    batch_size: int = 100,
    settings: DatabaseSettings | None = None,
) -> FixtureSummary:
    selected = settings or database_settings()
    if selected.target != "test":
        raise LegacyFixtureError("Fixture imports may write only to HOMENEST_DATA_TARGET=test.")
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or not 1 <= batch_size <= 1000:
        raise LegacyFixtureError("batch_size must be between 1 and 1000.")
    source_name = _source_name(source_system)
    records, source_fingerprint = _read_fixture(path, source_name)
    summary = inspect_fixture(path, source_name)
    apply_migrations(selected)

    with write_transaction(selected) as connection:
        connection.execute(
            """INSERT INTO legacy_import_batches
               (batch_id, source_system, source_fingerprint, source_count, status)
               VALUES (%s, %s, %s, %s, 'running')
               ON CONFLICT (source_system, source_fingerprint) DO NOTHING""",
            (uuid.uuid4(), source_name, source_fingerprint, len(records)),
        )
        batch = connection.execute(
            """SELECT batch_id, source_count FROM legacy_import_batches
               WHERE source_system = %s AND source_fingerprint = %s""",
            (source_name, source_fingerprint),
        ).fetchone()
        if batch is None or batch[1] != len(records):
            raise LegacyImportConflict("The existing migration batch metadata does not match.")
        batch_id = batch[0]

    keys = [_source_key(record, index) for index, record in enumerate(records)]
    duplicate_keys = {key for key, count in Counter(keys).items() if count > 1}
    for start in range(0, len(records), batch_size):
        with write_transaction(selected) as connection:
            for index in range(start, min(start + batch_size, len(records))):
                record = records[index]
                key = keys[index]
                fingerprint = _record_fingerprint(record)
                reason = (
                    "duplicate_source_key" if key in duplicate_keys
                    else _validate_record(record)
                )
                if reason is None:
                    try:
                        with connection.transaction():
                            _import_record(
                                connection, record=record, source_system=source_name,
                                source_key=key, fingerprint=fingerprint, batch_id=batch_id,
                            )
                    except LegacyImportConflict:
                        reason = "source_crosswalk_conflict"
                if reason is not None:
                    connection.execute(
                        """INSERT INTO legacy_record_quarantine
                           (batch_id, source_system, source_key, source_fingerprint,
                            reason, record_payload)
                           VALUES (%s, %s, %s, %s, %s, %s::jsonb)
                           ON CONFLICT (batch_id, source_key, source_fingerprint)
                           DO UPDATE SET reason = EXCLUDED.reason, last_seen_at = now()""",
                        (batch_id, source_name, key, fingerprint, reason,
                         _canonical_json(record)),
                    )
            counts = connection.execute(
                """SELECT
                     (SELECT count(DISTINCT source_key) FROM legacy_record_crosswalk
                       WHERE batch_id = %s AND entity_type = 'listing'),
                     (SELECT count(*) FROM legacy_record_quarantine WHERE batch_id = %s)""",
                (batch_id, batch_id),
            ).fetchone()
            if counts is None:
                raise LegacyImportConflict("Migration batch counters are unavailable.")
            connection.execute(
                """UPDATE legacy_import_batches SET
                     processed_count = %s, imported_count = %s, quarantined_count = %s,
                     updated_at = now()
                   WHERE batch_id = %s""",
                (min(start + batch_size, len(records)), counts[0], counts[1], batch_id),
            )
    with write_transaction(selected) as connection:
        connection.execute(
            """UPDATE legacy_import_batches SET status = 'completed', completed_at = now(),
                 updated_at = now() WHERE batch_id = %s""",
            (batch_id,),
        )
    with write_transaction(selected) as connection:
        counts = connection.execute(
            """SELECT imported_count, quarantined_count
               FROM legacy_import_batches WHERE batch_id = %s""",
            (batch_id,),
        ).fetchone()
    if counts is None:
        raise LegacyImportConflict("Completed migration batch counters are unavailable.")
    return FixtureSummary(
        source_count=summary.source_count,
        importable_count=int(counts[0]),
        quarantined_count=int(counts[1]),
        source_fingerprint=summary.source_fingerprint,
    )
