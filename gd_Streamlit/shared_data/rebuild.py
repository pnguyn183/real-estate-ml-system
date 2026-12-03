"""Rebuild and compare the owned Neo4j projection from canonical TEST data."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from shared_data.config import DatabaseSettings, database_settings, graph_settings
from shared_data.db import write_transaction
from shared_data.graph import Neo4jProjection


_LABELS = {
    "app_users": "HomeNestUser",
    "locations": "Location",
    "properties": "Property",
    "listings": "Listing",
    "valuations": "Valuation",
    "agent_runs": "AgentRun",
}
_SUBJECT_LABELS = {
    "user": "HomeNestUser",
    "location": "Location",
    "property": "Property",
    "listing": "Listing",
    "valuation": "Valuation",
}
_STATE_FIELDS = {
    "HomeNestUser": ("role", "active", "version"),
    "Location": ("admin_level", "admin_code", "canonical_name", "version"),
    "Property": ("address_status", "legacy_property_id", "property_status", "version"),
    "Listing": (
        "publication_status", "transaction_type", "property_type", "is_synthetic",
        "deleted", "version",
    ),
    "Valuation": ("method", "status", "sample_count", "version"),
    "AgentRun": ("agent_type", "status", "subject_type", "version"),
}


@dataclass(frozen=True)
class LabelReport:
    expected: int
    actual: int
    missing: tuple[str, ...]
    mismatched: tuple[str, ...]
    unexpected: tuple[str, ...]


@dataclass(frozen=True)
class ProjectionReport:
    labels: dict[str, LabelReport]
    missing_relationships: tuple[tuple[str, str, str, str, str], ...]
    unexpected_relationships: tuple[tuple[str, str, str, str, str], ...]
    relationships_checked: bool = True

    @property
    def is_consistent(self) -> bool:
        return (
            all(not (item.missing or item.mismatched or item.unexpected)
                for item in self.labels.values())
            and not self.missing_relationships
            and not self.unexpected_relationships
        )

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["is_consistent"] = self.is_consistent
        return result


def _load_projection(settings: DatabaseSettings):
    states: dict[str, dict[str, dict[str, Any]]] = {
        label: {} for label in _LABELS.values()
    }
    relationships: set[tuple[str, str, str, str, str]] = set()
    events: list[tuple[str, str, dict[str, Any]]] = []
    with write_transaction(settings) as connection:
        for row in connection.execute(
            "SELECT user_id, role, is_active, version FROM app_users"
        ).fetchall():
            entity_id, role, active, version = row
            entity_id = str(entity_id)
            events.append(("user.upserted", entity_id, {
                "id": entity_id, "role": role, "active": active, "version": version,
            }))
            states["HomeNestUser"][entity_id] = {
                "role": role, "active": active, "version": version,
            }

        for row in connection.execute(
            """SELECT location_id, admin_level, admin_code, canonical_name,
                      parent_location_id, version FROM locations"""
        ).fetchall():
            entity_id, level, code, name, parent_id, version = row
            entity_id = str(entity_id)
            parent_id = str(parent_id) if parent_id else None
            events.append(("location.upserted", entity_id, {
                "id": entity_id, "admin_level": level, "admin_code": code,
                "canonical_name": name, "parent_location_id": parent_id,
                "version": version,
            }))
            states["Location"][entity_id] = {
                "admin_level": level, "admin_code": code,
                "canonical_name": name, "version": version,
            }
            if parent_id:
                relationships.add(("Location", parent_id, "PARENT_OF", "Location", entity_id))

        for row in connection.execute(
            """SELECT property_id, location_id, legacy_property_id, address_status,
                      property_status, version FROM properties"""
        ).fetchall():
            entity_id, location_id, legacy_id, address_status, status, version = row
            entity_id = str(entity_id)
            location_id = str(location_id) if location_id else None
            events.append(("property.upserted", entity_id, {
                "id": entity_id, "location_id": location_id,
                "legacy_property_id": legacy_id, "address_status": address_status,
                "property_status": status, "version": version,
            }))
            states["Property"][entity_id] = {
                "address_status": address_status, "legacy_property_id": legacy_id,
                "property_status": status, "version": version,
            }
            if location_id:
                relationships.add(("Property", entity_id, "LOCATED_IN", "Location", location_id))

        for row in connection.execute(
            """SELECT listing_id, property_id, owner_id, location_id,
                      publication_status, transaction_type, property_type,
                      is_synthetic, version
               FROM listings"""
        ).fetchall():
            (entity_id, property_id, owner_id, location_id, status, transaction,
             property_type, synthetic, version) = row
            entity_id = str(entity_id)
            property_id = str(property_id)
            owner_id = str(owner_id)
            location_id = str(location_id) if location_id else None
            if status == "deleted":
                events.append(("listing.deleted", entity_id, {
                    "id": entity_id, "version": version,
                }))
                states["Listing"][entity_id] = {
                    "publication_status": "deleted", "deleted": True, "version": version,
                }
            else:
                events.append(("listing.upserted", entity_id, {
                    "id": entity_id, "property_id": property_id, "owner_id": owner_id,
                    "location_id": location_id, "publication_status": status,
                    "transaction_type": transaction, "property_type": property_type,
                    "is_synthetic": synthetic, "version": version,
                }))
                states["Listing"][entity_id] = {
                    "publication_status": status, "transaction_type": transaction,
                    "property_type": property_type, "is_synthetic": synthetic,
                    "version": version,
                }
                relationships.add(("Listing", entity_id, "REPRESENTS", "Property", property_id))
                relationships.add(("Listing", entity_id, "OWNED_BY", "HomeNestUser", owner_id))
                if location_id:
                    relationships.add(("Listing", entity_id, "LOCATED_IN", "Location", location_id))

        for row in connection.execute(
            """SELECT v.valuation_id, v.requested_by, v.method, v.status,
                      v.sample_count, v.version,
                      COALESCE(array_agg(s.listing_id) FILTER (WHERE s.listing_id IS NOT NULL),
                               ARRAY[]::uuid[])
               FROM valuations AS v
               LEFT JOIN valuation_samples AS s USING (valuation_id)
               GROUP BY v.valuation_id"""
        ).fetchall():
            entity_id, user_id, method, status, sample_count, version, sample_ids = row
            entity_id = str(entity_id)
            user_id = str(user_id)
            samples = [str(item) for item in sample_ids]
            events.append(("valuation.upserted", entity_id, {
                "id": entity_id, "requested_by": user_id, "method": method,
                "status": status, "sample_count": sample_count,
                "sample_listing_ids": samples, "version": version,
            }))
            states["Valuation"][entity_id] = {
                "method": method, "status": status,
                "sample_count": sample_count, "version": version,
            }
            relationships.add(("Valuation", entity_id, "REQUESTED_BY", "HomeNestUser", user_id))
            relationships.update(
                ("Valuation", entity_id, "USED_SAMPLE", "Listing", item) for item in samples
            )

        for row in connection.execute(
            """SELECT run_id, agent_type, subject_type, subject_id, status, version
               FROM agent_runs"""
        ).fetchall():
            entity_id, agent_type, subject_type, subject_id, status, version = row
            entity_id = str(entity_id)
            subject_id = str(subject_id) if subject_id else None
            events.append(("agent_run.upserted", entity_id, {
                "id": entity_id, "agent_type": agent_type,
                "subject_type": subject_type, "subject_id": subject_id,
                "status": status, "version": version,
            }))
            states["AgentRun"][entity_id] = {
                "agent_type": agent_type, "status": status,
                "subject_type": subject_type, "version": version,
            }
            subject_label = _SUBJECT_LABELS.get(subject_type)
            if subject_id and subject_label:
                relationships.add(
                    ("AgentRun", entity_id, "ABOUT", subject_label, subject_id)
                )
    return states, relationships, events


def reconcile_projection(
    *,
    settings: DatabaseSettings | None = None,
    graph: Neo4jProjection | None = None,
) -> ProjectionReport:
    selected = settings or database_settings()
    if selected.target != "test":
        raise ValueError("Graph reconciliation is restricted to the TEST target.")
    projection = graph or Neo4jProjection(graph_settings())
    if projection.settings.target != selected.target:
        raise ValueError("PostgreSQL and Neo4j test targets must match.")
    expected, expected_relationships, _ = _load_projection(selected)
    actual: dict[str, dict[str, dict[str, Any]]] = {}
    for label in _LABELS.values():
        nodes: dict[str, dict[str, Any]] = {}
        after_id = None
        while True:
            page = projection.projection_nodes(label, after_id=after_id)
            if not page:
                break
            for state in page:
                if isinstance(state.get("id"), str):
                    nodes[state["id"]] = state
            after_id = str(page[-1].get("id", ""))
            if len(page) < 500 or not after_id:
                break
        actual[label] = nodes

    reports = {}
    for label in _LABELS.values():
        expected_nodes = expected[label]
        actual_nodes = actual[label]
        missing = sorted(expected_nodes.keys() - actual_nodes.keys())
        unexpected = sorted(actual_nodes.keys() - expected_nodes.keys())
        mismatched = []
        for entity_id in expected_nodes.keys() & actual_nodes.keys():
            expected_state = expected_nodes[entity_id]
            actual_state = actual_nodes[entity_id]
            fields = (
                ("publication_status", "deleted", "version")
                if label == "Listing" and expected_state.get("deleted")
                else _STATE_FIELDS[label]
            )
            if any(actual_state.get(field) != expected_state.get(field) for field in fields):
                mismatched.append(entity_id)
        reports[label] = LabelReport(
            len(expected_nodes), len(actual_nodes), tuple(missing),
            tuple(sorted(mismatched)), tuple(unexpected),
        )
    actual_relationships = set(projection.projection_relationships())
    return ProjectionReport(
        labels=reports,
        missing_relationships=tuple(sorted(expected_relationships - actual_relationships)),
        unexpected_relationships=tuple(sorted(actual_relationships - expected_relationships)),
    )


def rebuild_projection(
    *,
    settings: DatabaseSettings | None = None,
    graph: Neo4jProjection | None = None,
) -> ProjectionReport:
    selected = settings or database_settings()
    if selected.target != "test":
        raise ValueError("Graph rebuild is restricted to the TEST target.")
    projection = graph or Neo4jProjection(graph_settings())
    if projection.settings.target != selected.target:
        raise ValueError("PostgreSQL and Neo4j test targets must match.")
    projection.verify_target()
    _, _, events = _load_projection(selected)
    for event_type, entity_id, payload in events:
        projection.apply_event(event_type, entity_id, payload)
    return reconcile_projection(settings=selected, graph=projection)
