"""Idempotent Neo4j projection guarded by an explicit local target marker."""

from __future__ import annotations

from typing import Any, Mapping

import requests

from shared_data.config import (
    GraphSettings,
    graph_settings,
    validate_graph_settings,
)

GRAPH_SCHEMA_VERSION = 2
PROJECTION_OWNER = "homenest-shared-data"


class GraphTargetError(RuntimeError):
    """Raised when the Neo4j endpoint is not the selected isolated target."""


class GraphUnavailable(RuntimeError):
    """Raised when Neo4j cannot safely complete a projection transaction."""


class GraphProjectionError(ValueError):
    """Raised for an unsupported or malformed outbox event."""


_CONSTRAINTS = (
    "CREATE CONSTRAINT homenest_environment_id IF NOT EXISTS "
    "FOR (n:HomeNestEnvironment) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT homenest_user_id IF NOT EXISTS "
    "FOR (n:HomeNestUser) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT homenest_location_id IF NOT EXISTS "
    "FOR (n:Location) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT homenest_property_id IF NOT EXISTS "
    "FOR (n:Property) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT homenest_listing_id IF NOT EXISTS "
    "FOR (n:Listing) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT homenest_valuation_id IF NOT EXISTS "
    "FOR (n:Valuation) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT homenest_agent_run_id IF NOT EXISTS "
    "FOR (n:AgentRun) REQUIRE n.id IS UNIQUE",
)


class Neo4jProjection:
    def __init__(self, settings: GraphSettings | None = None, session=None):
        self.settings = settings or graph_settings()
        validate_graph_settings(self.settings)
        self._session = session or requests.Session()
        self._endpoint = f"{self.settings.url}/db/{self.settings.database}/tx/commit"

    def _transaction(self, statements: list[dict[str, Any]]) -> list[dict[str, Any]]:
        try:
            response = self._session.post(
                self._endpoint,
                auth=(self.settings.user, self.settings.password),
                json={"statements": statements},
                headers={"Accept": "application/json"},
                timeout=(3, 15),
                allow_redirects=False,
            )
            if response.status_code in {401, 403}:
                raise GraphTargetError("Neo4j rejected the configured local credentials.")
            if not 200 <= response.status_code < 300:
                raise GraphUnavailable(f"Neo4j returned HTTP {response.status_code}.")
            body = response.json()
        except (requests.RequestException, ValueError) as error:
            raise GraphUnavailable("Neo4j transaction failed.") from error
        if (not isinstance(body, Mapping)
                or not isinstance(body.get("errors"), list)
                or not isinstance(body.get("results"), list)):
            raise GraphUnavailable("Neo4j returned an invalid transaction response.")
        if body["errors"]:
            raise GraphProjectionError("Neo4j rejected a projection statement.")
        if len(body["results"]) != len(statements):
            raise GraphUnavailable("Neo4j returned an unexpected result count.")
        return body["results"]

    @staticmethod
    def _statement(query: str, **parameters: Any) -> dict[str, Any]:
        return {
            "statement": query,
            "parameters": parameters,
            "resultDataContents": ["row"],
        }

    def verify_target(self) -> None:
        results = self._transaction([
            self._statement(
                "MATCH (e:HomeNestEnvironment {id: 'shared-data'}) "
                "RETURN e.target AS target, e.schema_version AS schema_version, "
                "e.projection_owner AS projection_owner"
            )
        ])
        rows = results[0].get("data", [])
        values = rows[0].get("row", [None, None, None]) if rows else [None, None, None]
        target, schema_version, owner = values[0], values[1], values[2]
        if (target != self.settings.target or schema_version != GRAPH_SCHEMA_VERSION
                or owner != PROJECTION_OWNER):
            raise GraphTargetError(
                "Neo4j target marker or graph schema version does not match this environment."
            )

    def initialize_target(self) -> None:
        """Mark only an empty local graph; never adopts or clears existing data."""
        results = self._transaction([
            self._statement("MATCH (n) RETURN count(n) AS node_count")
        ])
        rows = results[0].get("data", [])
        count = rows[0].get("row", [None])[0] if rows else None
        if count != 0:
            self.verify_target()
            return
        self._transaction([self._statement(query) for query in _CONSTRAINTS])
        self._transaction([self._statement(
            "CREATE (e:HomeNestEnvironment {id: 'shared-data', target: $target, "
            "schema_version: $schema_version, projection_owner: $projection_owner, "
            "initialized_at: datetime()}) "
            "RETURN e.target AS target",
            target=self.settings.target, schema_version=GRAPH_SCHEMA_VERSION,
            projection_owner=PROJECTION_OWNER,
        )])
        self.verify_target()

    def ensure_constraints(self) -> None:
        self.verify_target()
        self._transaction([self._statement(query) for query in _CONSTRAINTS])

    def contains_node(self, label: str, entity_id: str) -> bool:
        labels = {
            "HomeNestUser", "Location", "Property", "Listing", "Valuation", "AgentRun",
        }
        if label not in labels:
            raise GraphProjectionError("Unsupported graph label.")
        self.verify_target()
        result = self._transaction([self._statement(
            f"MATCH (n:{label} {{id: $id, projection: $projection}}) "
            "RETURN count(n) AS count",
            projection=PROJECTION_OWNER,
            id=entity_id,
        )])[0]
        rows = result.get("data", [])
        count = rows[0].get("row", [0])[0] if rows else 0
        return count == 1

    def node_state(self, label: str, entity_id: str) -> dict[str, Any] | None:
        labels = {
            "HomeNestUser", "Location", "Property", "Listing", "Valuation", "AgentRun",
        }
        if label not in labels:
            raise GraphProjectionError("Unsupported graph label.")
        self.verify_target()
        result = self._transaction([self._statement(
            f"MATCH (n:{label} {{id: $id, projection: $projection}}) "
            "RETURN properties(n) AS state",
            projection=PROJECTION_OWNER,
            id=entity_id,
        )])[0]
        rows = result.get("data", [])
        if not rows:
            return None
        state = rows[0].get("row", [None])[0]
        return dict(state) if isinstance(state, Mapping) else None

    def projection_nodes(
        self, label: str, *, after_id: str | None = None, limit: int = 500
    ) -> list[dict[str, Any]]:
        labels = {
            "HomeNestUser", "Location", "Property", "Listing", "Valuation", "AgentRun",
        }
        if label not in labels:
            raise GraphProjectionError("Unsupported graph label.")
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000.")
        self.verify_target()
        if after_id is None:
            query = (
                f"MATCH (n:{label} {{projection: $projection}}) "
                "RETURN properties(n) AS state ORDER BY n.id LIMIT $limit"
            )
        else:
            query = (
                f"MATCH (n:{label} {{projection: $projection}}) WHERE n.id > $after_id "
                "RETURN properties(n) AS state ORDER BY n.id LIMIT $limit"
            )
        result = self._transaction([self._statement(
            query, projection=PROJECTION_OWNER, after_id=after_id, limit=limit
        )])[0]
        states = []
        for item in result.get("data", []):
            state = item.get("row", [None])[0]
            if isinstance(state, Mapping):
                states.append(dict(state))
        return states

    def projection_relationships(self, limit: int = 500) -> list[tuple[str, str, str, str, str]]:
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000.")
        self.verify_target()
        relationships = []
        offset = 0
        while True:
            result = self._transaction([self._statement(
                "MATCH (a)-[r]->(b) "
                "WHERE a.projection = $projection AND b.projection = $projection "
                "RETURN labels(a)[0] AS source_label, a.id AS source_id, "
                "type(r) AS relationship, labels(b)[0] AS target_label, b.id AS target_id "
                "ORDER BY source_label, source_id, relationship, target_label, target_id "
                "SKIP $offset LIMIT $limit",
                projection=PROJECTION_OWNER, offset=offset, limit=limit,
            )])[0]
            page = [
                tuple(item.get("row", []))
                for item in result.get("data", [])
                if len(item.get("row", [])) == 5
            ]
            relationships.extend(page)
            if len(page) < limit:
                break
            offset += limit
        return relationships

    def apply_event(self, event_type: str, entity_id: str, payload: Mapping[str, Any]) -> None:
        if not isinstance(payload, Mapping) or payload.get("id", entity_id) != entity_id:
            raise GraphProjectionError("Outbox event identity does not match its payload.")
        self.verify_target()
        try:
            statements = self._projection_statements(event_type, entity_id, payload)
        except KeyError as error:
            raise GraphProjectionError("Outbox event payload is incomplete.") from error
        self._transaction(statements)

    def _projection_statements(
        self, event_type: str, entity_id: str, payload: Mapping[str, Any]
    ) -> list[dict[str, Any]]:
        if event_type == "user.upserted":
            return [self._statement(
                "MERGE (n:HomeNestUser {id: $id, projection: $projection}) "
                "SET n.version = coalesce(n.version, 0) "
                "WITH n WHERE n.version <= $version "
                "SET n.role = $role, n.active = $active, n.version = $version",
                id=entity_id, role=payload["role"], active=payload["active"],
                version=payload["version"], projection=PROJECTION_OWNER,
            )]
        if event_type == "location.upserted":
            statements = [self._statement(
                "MERGE (n:Location {id: $id, projection: $projection}) "
                "SET n.version = coalesce(n.version, 0) "
                "WITH n WHERE n.version <= $version "
                "SET n.admin_level = $admin_level, n.admin_code = $admin_code, "
                "n.canonical_name = $canonical_name, n.version = $version",
                id=entity_id,
                admin_level=payload["admin_level"],
                admin_code=payload.get("admin_code"),
                canonical_name=payload["canonical_name"],
                version=payload["version"], projection=PROJECTION_OWNER,
            ), self._statement(
                "MATCH (n:Location {id: $id, projection: $projection, version: $version})"
                "-[r:PARENT_OF]->() DELETE r",
                id=entity_id, version=payload["version"], projection=PROJECTION_OWNER,
            )]
            parent_id = payload.get("parent_location_id")
            if parent_id:
                statements.append(self._statement(
                    "MATCH (child:Location {id: $id, projection: $projection, version: $version}) "
                    "MERGE (parent:Location {id: $parent_id, projection: $projection}) "
                    "MERGE (parent)-[:PARENT_OF]->(child)",
                    parent_id=parent_id, id=entity_id, version=payload["version"],
                    projection=PROJECTION_OWNER,
                ))
            return statements
        if event_type == "property.upserted":
            statements = [self._statement(
                "MERGE (n:Property {id: $id, projection: $projection}) "
                "SET n.version = coalesce(n.version, 0) "
                "WITH n WHERE n.version <= $version "
                "SET n.address_status = $address_status, "
                "n.legacy_property_id = $legacy_property_id, "
                "n.property_status = $property_status, n.version = $version",
                id=entity_id,
                address_status=payload["address_status"],
                legacy_property_id=payload.get("legacy_property_id"),
                property_status=payload["property_status"],
                version=payload["version"], projection=PROJECTION_OWNER,
            ), self._statement(
                "MATCH (n:Property {id: $id, projection: $projection, version: $version})"
                "-[r:LOCATED_IN]->() DELETE r",
                id=entity_id, version=payload["version"], projection=PROJECTION_OWNER,
            )]
            location_id = payload.get("location_id")
            if location_id:
                statements.append(self._statement(
                    "MATCH (p:Property {id: $id, projection: $projection, version: $version}) "
                    "MERGE (l:Location {id: $location_id, projection: $projection}) "
                    "MERGE (p)-[:LOCATED_IN]->(l)",
                    id=entity_id, location_id=location_id, version=payload["version"],
                    projection=PROJECTION_OWNER,
                ))
            return statements
        if event_type == "listing.upserted":
            required = {
                "property_id", "owner_id", "publication_status",
                "transaction_type", "property_type", "is_synthetic", "version",
            }
            if not required.issubset(payload):
                raise GraphProjectionError("Listing projection payload is incomplete.")
            statements = [self._statement(
                "MERGE (n:Listing {id: $id, projection: $projection}) "
                "SET n.version = coalesce(n.version, 0) "
                "WITH n WHERE n.version <= $version SET "
                "n.publication_status = $publication_status, "
                "n.transaction_type = $transaction_type, n.property_type = $property_type, "
                "n.is_synthetic = $is_synthetic, n.version = $version",
                id=entity_id,
                publication_status=payload["publication_status"],
                transaction_type=payload["transaction_type"],
                property_type=payload["property_type"],
                is_synthetic=payload["is_synthetic"],
                version=payload["version"], projection=PROJECTION_OWNER,
            ), self._statement(
                "MATCH (n:Listing {id: $id, projection: $projection, version: $version})"
                "-[r:REPRESENTS|OWNED_BY|LOCATED_IN]->() DELETE r",
                id=entity_id, version=payload["version"], projection=PROJECTION_OWNER,
            ), self._statement(
                "MATCH (n:Listing {id: $id, projection: $projection, version: $version}) "
                "MERGE (p:Property {id: $property_id, projection: $projection}) "
                "MERGE (n)-[:REPRESENTS]->(p)",
                id=entity_id, property_id=payload["property_id"], version=payload["version"],
                projection=PROJECTION_OWNER,
            ), self._statement(
                "MATCH (n:Listing {id: $id, projection: $projection, version: $version}) "
                "MERGE (u:HomeNestUser {id: $owner_id, projection: $projection}) "
                "MERGE (n)-[:OWNED_BY]->(u)",
                id=entity_id, owner_id=payload["owner_id"], version=payload["version"],
                projection=PROJECTION_OWNER,
            )]
            location_id = payload.get("location_id")
            if location_id:
                statements.append(self._statement(
                    "MATCH (n:Listing {id: $id, projection: $projection, version: $version}) "
                    "MERGE (l:Location {id: $location_id, projection: $projection}) "
                    "MERGE (n)-[:LOCATED_IN]->(l)",
                    id=entity_id, location_id=location_id, version=payload["version"],
                    projection=PROJECTION_OWNER,
                ))
            return statements
        if event_type == "listing.deleted":
            return [self._statement(
                "MERGE (n:Listing {id: $id, projection: $projection}) "
                "SET n.version = coalesce(n.version, 0) "
                "WITH n WHERE n.version <= $version "
                "SET n.version = $version, n.publication_status = 'deleted', n.deleted = true",
                id=entity_id, version=payload["version"], projection=PROJECTION_OWNER,
            ), self._statement(
                "MATCH (n:Listing {id: $id, projection: $projection, version: $version})"
                "-[r:REPRESENTS|OWNED_BY|LOCATED_IN]->() DELETE r",
                id=entity_id, version=payload["version"], projection=PROJECTION_OWNER,
            )]
        if event_type == "valuation.upserted":
            statements = [self._statement(
                "MERGE (n:Valuation {id: $id, projection: $projection}) "
                "SET n.version = coalesce(n.version, 0) "
                "WITH n WHERE n.version <= $version "
                "SET n.method = $method, n.status = $status, "
                "n.sample_count = $sample_count, n.version = $version",
                id=entity_id, method=payload["method"], status=payload["status"],
                sample_count=payload["sample_count"],
                version=payload["version"], projection=PROJECTION_OWNER,
            ), self._statement(
                "MATCH (n:Valuation {id: $id, projection: $projection, version: $version})"
                "-[r:REQUESTED_BY|USED_SAMPLE]->() DELETE r",
                id=entity_id, version=payload["version"], projection=PROJECTION_OWNER,
            )]
            requested_by = payload.get("requested_by")
            if requested_by:
                statements.append(self._statement(
                    "MATCH (n:Valuation {id: $id, projection: $projection, version: $version}) "
                    "MERGE (u:HomeNestUser {id: $user_id, projection: $projection}) "
                    "MERGE (n)-[:REQUESTED_BY]->(u)",
                    id=entity_id, user_id=requested_by, version=payload["version"],
                    projection=PROJECTION_OWNER,
                ))
            for listing_id in payload.get("sample_listing_ids", []):
                statements.append(self._statement(
                    "MATCH (n:Valuation {id: $id, projection: $projection, version: $version}) "
                    "MERGE (l:Listing {id: $listing_id, projection: $projection}) "
                    "MERGE (n)-[:USED_SAMPLE]->(l)",
                    id=entity_id, listing_id=listing_id, version=payload["version"],
                    projection=PROJECTION_OWNER,
                ))
            return statements
        if event_type == "agent_run.upserted":
            statements = [self._statement(
                "MERGE (n:AgentRun {id: $id, projection: $projection}) "
                "SET n.version = coalesce(n.version, 0) "
                "WITH n WHERE n.version <= $version "
                "SET n.agent_type = $agent_type, n.status = $status, "
                "n.subject_type = $subject_type, n.version = $version",
                id=entity_id,
                agent_type=payload["agent_type"],
                status=payload["status"],
                subject_type=payload["subject_type"],
                version=payload["version"], projection=PROJECTION_OWNER,
            ), self._statement(
                "MATCH (n:AgentRun {id: $id, projection: $projection, version: $version})"
                "-[r:ABOUT]->() DELETE r",
                id=entity_id, version=payload["version"], projection=PROJECTION_OWNER,
            )]
            subject_label = {
                "user": "HomeNestUser",
                "location": "Location",
                "property": "Property",
                "listing": "Listing",
                "valuation": "Valuation",
            }.get(payload["subject_type"])
            subject_id = payload.get("subject_id")
            if subject_label and subject_id:
                statements.append(self._statement(
                    f"MATCH (n:AgentRun {{id: $id, projection: $projection, version: $version}}) "
                    f"MERGE (s:{subject_label} {{id: $subject_id, projection: $projection}}) "
                    "SET s.version = coalesce(s.version, 0) "
                    "MERGE (n)-[:ABOUT]->(s)",
                    id=entity_id, version=payload["version"], subject_id=subject_id,
                    projection=PROJECTION_OWNER,
                ))
            return statements
        raise GraphProjectionError(f"Unsupported graph event type: {event_type}")
