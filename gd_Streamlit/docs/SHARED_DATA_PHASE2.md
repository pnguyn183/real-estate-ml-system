# HomeNest shared-data foundation — Phase 2

## Scope and safety

This phase adds an empty PostgreSQL/PostGIS canonical schema, explicit versioned
migrations, a transaction-scoped repository API, and an at-least-once Neo4j
projection worker. It does not import existing JSON/SQLite/MongoDB records,
change application reads/writes, seed demo records, crawl, train, or alter
production services. Existing SQLite and MongoDB components remain untouched.

All commands require `HOMENEST_DATA_TARGET=development` or `test`. PostgreSQL
connections are restricted to loopback ports 55432/55433 and the exact database
names `homenest_dev`/`homenest_test`. Neo4j connections are restricted to
loopback ports 7480/7481 and must contain a matching `HomeNestEnvironment`
marker. Graph initialization refuses a non-empty unmarked database. PostgreSQL
also stores a singleton environment marker; every write transaction validates
the URL, connected database name, and marker before yielding a write connection.

## Canonical schema

Migration `0001_canonical_core.sql` establishes:

- `app_users` and `auth_identities`, separated from credential material.
- `locations`, versioned administrative codes, optional PostGIS points, parent
  relationships, and a GiST spatial index.
- `administrative_location_aliases` with source/version provenance and explicit
  verified/candidate/unresolved/conflict mapping states; verified mappings
  require a target location and reviewer evidence.
- `properties` with distinct canonical/legacy address JSON and an explicit
  verified/unresolved/legacy state.
- `property_versions` for address edits.
- `listings` with owner/property/location foreign keys, publication and
  transaction states, VND integer prices, decimal area, provenance, synthetic
  marker, soft deletion, and a version number.
- `listing_versions`, `price_observations`, `valuations`, and exact
  `valuation_samples`.
- staged/verified/active `government_documents` and keyed
  `government_price_rows`.
- `agent_runs`, `admin_actions`, and owner-scoped `favorites`.
- `shared_data_outbox`, uniquely keyed by entity/type/version and indexed for
  concurrent `SKIP LOCKED` delivery.

Entity identifiers are UUIDs in PostgreSQL and are copied unchanged to Neo4j.
Existing integer/username/source IDs are represented as nullable legacy or
source identifiers; no existing ID is rewritten in this phase.

## Graph projection and failure behavior

The outbox row is inserted in the same PostgreSQL transaction as each
repository write. The worker claims rows with a lease, then applies idempotent
Neo4j `MERGE` operations for User, Location, Property, Listing, Valuation and
AgentRun nodes under uniqueness constraints and a graph schema
version marker. Per-entity versions prevent a delayed older event from
overwriting newer state. It acknowledges only
after Neo4j commits. A crash between graph commit and acknowledgement replays
the same event safely. Transient graph/target errors retain the event and use
exponential backoff capped at 300 seconds; malformed event types are marked
failed for investigation. The canonical database never waits for Neo4j.

The Graph projection intentionally excludes exact addresses and prices from
listing nodes; it stores stable IDs, relationships, state, and type metadata.
Neo4j is non-authoritative. A full rebuild/reconciliation command is not part
of this phase; canonical PostgreSQL writes continue while Graph is unavailable.

## Local Development/Test services

The separate `compose.shared-data.yaml` file does not alter existing Compose
files or services. Development uses persistent, uniquely named volumes.
Test services use separate loopback ports and `tmpfs` data directories.

Set the four required password variables in the current PowerShell process
(`HOMENEST_DEV_DB_PASSWORD`, `HOMENEST_TEST_DB_PASSWORD`,
`HOMENEST_DEV_GRAPH_PASSWORD`, `HOMENEST_TEST_GRAPH_PASSWORD`) without writing
them to `.env` or source control. Install the optional driver and start only
the test services:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-shared-data.txt
docker compose -p homenest-shared-data-test -f compose.shared-data.yaml --profile test up -d --wait --wait-timeout 240 shared-postgres-test shared-neo4j-test
```

Set the test-only connection variables in the same process, then run:

```powershell
$env:HOMENEST_DATA_TARGET = "test"
$env:HOMENEST_DATABASE_URL = "postgresql://homenest_test:<password>@127.0.0.1:55433/homenest_test"
$env:HOMENEST_GRAPH_TARGET = "test"
$env:HOMENEST_GRAPH_URL = "http://127.0.0.1:7481"
$env:HOMENEST_GRAPH_USER = "neo4j"
$env:HOMENEST_GRAPH_PASSWORD = "<test-password>"
.\.venv\Scripts\python.exe -m shared_data.cli migrate
.\.venv\Scripts\python.exe -m shared_data.cli initialize-graph
$env:HOMENEST_SHARED_DATA_INTEGRATION = "1"
.\.venv\Scripts\python.exe -m pytest tests\test_shared_data_config.py tests\test_shared_data_repository.py tests\test_shared_data_integration.py -q
```

Never use production credentials or a non-loopback endpoint. Do not run these
commands against the existing Graph demo container (port 7474), MongoDB, or the
existing application/pipeline services.

## Verification performed

- Applied migration version 1 to an isolated `homenest_test` PostGIS container;
  verified a second migration run is a no-op and the environment marker blocks a
  mismatched target.
- Exercised PostgreSQL constraints/indexes, identity crosswalk rollback,
  transactional outbox writes, retry/requeue, and listing soft deletion.
- Delivered User, Property, Listing and AgentRun events to a separate Neo4j
  test container; verified stable IDs, graph schema marker and stale-event
  protection.
- Focused suite: `10 passed`. The test services were removed afterward; their
  data directories were `tmpfs`. No demo seed, crawler, training, production
  migration, or existing service was run.

## Not included; Phase 3 gate

No HomeNest user/admin/agent/valuation/Streamlit/API flow reads from this new
schema yet. No legacy data mapping, ID crosswalk population, online dual-write,
read cutover, rollback of existing stores, or production deployment is included.
Those are Phase 3 work and require a separate review of the schema, source
mappings, ownership behavior, and migration rehearsal before execution.
