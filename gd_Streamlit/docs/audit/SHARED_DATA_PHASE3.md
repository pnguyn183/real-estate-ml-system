# HomeNest Shared Data — Phase 3

## Status and safety boundary

This report began with the Phase 3.1 audit before architecture changes. The
implementation performed afterward remains limited to synthetic fixtures,
isolated TEST PostgreSQL/Neo4j, and a customer listing search path that defaults
to legacy and refuses any PostgreSQL target except TEST. No existing root or
demo records were copied or changed. Final query verification imported only the
checked-in synthetic fixture into a disposable PostgreSQL TEST database backed
by tmpfs. No crawl, training, application restart or production operation was
run. Existing Compose services and volumes were left untouched.

The working tree already contains many unrelated tracked edits and untracked
files. They were preserved. Environment files, credential values and legacy
record contents were not read. SQLite inventory used read-only connections and
printed only table names, column names and row counts. MongoDB inventory
printed only database/collection names and estimated counts.

**Phase 3.1: Completed.** Phase 3.2 has a tested fixture-only importer and
Phase 3.4 has a TEST-only rebuild/reconciliation path. Phase 3.3 is partial:
one listing-search endpoint can read TEST PostgreSQL behind a flag, with legacy
still the default. Phase 3.5 remains partial. Nothing here is production-ready.

## 1. Current architecture

The repository has two application delivery shapes and a separate collection
and training pipeline:

1. The root Streamlit app (`app.py`) uses `api_client.py`/FastAPI (`api.py`) for
   API-backed operations and also calls domain/store modules. Streamlit and API
   functionality is not uniformly behind a single repository boundary.
2. The Streamlit valuation page optionally calls the separate authenticated
   `modeling.api` service. The `compose.yaml` stack starts HomeNest API/web;
   `docker-compose.yml` describes the Kafka/Mongo/ML pipeline. These Compose files are distinct. Bare `docker compose` selects
   `compose.yaml` and warns that multiple supported Compose filenames exist.
3. Scraper → Kafka → processor → MongoDB is the current pipeline. Real and
   stress/synthetic data use separate Mongo databases. Airflow/training reads
   eligible Mongo data and writes model artifacts; prediction services load
   those artifacts.
4. User accounts, listings, customer data, moderation and other features also
   use SQLite and JSON files. Neo4j demo services are separate from the Phase 2
   shared-data graph.

### Current data-flow diagram

```mermaid
flowchart LR
    Streamlit["Streamlit app"] --> API
    Streamlit --> MLAPI["modeling.api · separate ML identity"]
    Streamlit --> Stores["Legacy domain/store modules"]
    API --> Stores
    Stores --> JSON["JSON files<br/>properties, profiles, forum"]
    Stores --> SQLite["Multiple SQLite stores<br/>auth, customer, moderation, references"]
    Scraper["Scraper"] --> Kafka["Kafka topics"]
    Kafka --> Processor["Processing workers"]
    Processor --> Mongo["MongoDB<br/>real + stress databases"]
    Mongo --> Trainer["Training pipeline"]
    Trainer --> Model["Model artifacts"]
    Model --> API
    DemoGraph["Existing Neo4j demo<br/>7474/7687"] -. separate demo .-> Streamlit
    API -. TEST-only customer listing search; default legacy .-> SharedPG["PostgreSQL/PostGIS"]
    SharedPG --> SharedLayer["shared_data repository + outbox"]
    SharedLayer -. projection when configured .-> SharedGraph["Phase 2 Neo4j<br/>ports 7480/7481"]
```

### Broader target architecture (not implemented)

```mermaid
flowchart LR
    UI["Streamlit"] --> API["FastAPI / application services"]
    API --> DAL["Shared Data Layer<br/>per-module repositories"]
    DAL --> PG["PostgreSQL/PostGIS<br/>canonical writes and reads"]
    PG --> Outbox["Transactional outbox"]
    Outbox --> Worker["Projection worker"]
    Worker --> Neo["Neo4j<br/>owned projection only"]
    Legacy["JSON / SQLite / MongoDB"] --> Importer["Explicit, resumable migration"]
    Importer --> PG
    Legacy -. retained until reconciliation and cutover approval .-> API
    Kafka["Kafka ingestion"] --> Importer
```

Until a module is explicitly cut over, its existing store remains authoritative.
There must be no independent PostgreSQL and Neo4j writes: all canonical writes
go to PostgreSQL in a transaction with an outbox event; Neo4j is derived.

## 2. Phase 2 implementation review

Reviewed `shared_data/`, `compose.shared-data.yaml`,
`requirements-shared-data.txt`, `tests/test_shared_data_*` and the Phase 2
implementation note.

- PostgreSQL schema v1 contains users/external identities, locations and
  aliases, properties, listings, observations, government price data,
  valuations/samples, agent runs, admin actions, favorites and an outbox.
- `SharedDataRepository` currently exposes writes for users, locations,
  properties, listings, valuations and agent runs. It is not imported by the
  application modules and does not provide production-facing read/query
  repositories.
- PostgreSQL transactions verify the exact local Development/Test target and
  environment marker. The database config allows only loopback ports 55432 and
  55433. The graph config allows only loopback ports 7480 and 7481.
- The worker leases outbox events, retries graph availability errors, and
  projects versioned nodes/relationships. Listing soft deletion has a graph
  tombstone. Phase 3 adds a projection-owner marker and TEST-only rebuild and
  reconciliation. It never clears nodes; unrelated/colliding nodes are not
  overwritten. Operational metrics and production rebuild are not implemented.
- A pre-existing empty `0002_legacy_import_control.sql` was preserved. The
  import ledger is added in `0003_legacy_import_ledger.sql`.
- `app_users` has no password credential, browser-session, local account
  subject/email or session-version fields. Credentials must not be copied into
  the graph. The present schema alone cannot replace the existing login flow.
- Existing integer listing IDs, string user IDs and `property_uid` values do
  not automatically map to the new UUIDs. Explicit deterministic crosswalks
  and ownership rules are required before import.
- Prior Phase 2 validation recorded 10 isolated integration tests passing.
  Phase 3's focused suite has now passed with 15 tests against fresh, isolated
  TEST PostgreSQL/PostGIS and Neo4j services. The services used `tmpfs` and
  were removed afterward. The running graph on 7474/7687 is the separate demo
  and was not inspected or modified.

## 3. Observed data sources and metadata inventory

Counts below describe the local workspace at audit time, not production
completeness. SQLite counts are exact read-only table counts. MongoDB counts
are `estimatedDocumentCount()` metadata and may be approximate. No row or
document values were printed.

| Source | Observed shape/count | Migration considerations |
|---|---|---|
| `properties.json` | 195 records; integer `id` and `user_id` on all records. `property_uid`, address components and publication fields on 181. 180 records explicitly have `is_synthetic=true`, `synthetic=true`, and `is_demo=true`; the remaining 15 lack those markers and cannot be presumed real. Coordinate fields appear on only one record and are null. | Preserve source IDs and payload; quarantine the 15 unclassified rows until verified. Do not treat coordinates or address normalization as known. Do not feed synthetic rows to market valuation/training. |
| Root `accounts.sqlite3` | `accounts` 9, `account_audit` 6, `browser_sessions` 3. Columns include password salt/hash, role, activity and session version. | Credential values were not inspected. Preserve the existing PBKDF2/session flow until a separately reviewed authentication migration and rollback exist. Sessions should not be migrated as bearer credentials. |
| `runtime/homenest_demo/accounts.sqlite3` | `accounts` 14, `account_audit` 1, `browser_sessions` 3. Same broad schema as root store. | This is a separate dataset from the root account DB; do not merge by file presence or assume the demo accounts are canonical. |
| Root `customer_portal.sqlite3` | 10 customer documents, 0 matches, 10 rate events. | Payloads can contain personal data; field mapping and retention need review before import. |
| `runtime/homenest_demo/customer_portal.sqlite3` | 11 customer documents, 0 matches, 11 rate events. | Separate demo copy; not interchangeable with the root DB. |
| Root `listing_integrity.sqlite3` | 9 snapshots, 34 duplicate groups, 70 group members, 113 conflict rows, 591 quality scores, 24 audit rows; no admin actions. | Snapshots/conflicts carry listing payloads and audit state. Preserve source snapshot/version IDs and decisions; do not auto-merge or delete records. |
| `runtime/homenest_demo/listing_integrity.sqlite3` | 7 snapshots, 1,260 quality scores, 14 audit rows; no duplicate groups/actions. | Distinct demo database; never combine counts or review states with the root store. |
| Root `publication_submissions.sqlite3` | 22 submission-history records and 6 owner metadata records. | Owner/address identity and snapshots require privacy review and a stable listing crosswalk. |
| `runtime/homenest_demo/publication_submissions.sqlite3` | 38 history records and 5 owner metadata records. | Separate data copy with different history counts. |
| Micro-location SQLite (root and demo) | `verified_micro_location_features` and audit tables exist; 0 feature/audit rows in both files. | Schema exists but no feature evidence was observed in these local files. |
| Publication/government-reference SQLite | Root publication references: 0 rows. Runtime demo publication references: 0; government documents/rows: 0. | No local reference records were observed in these files. Verify any other configured store before deciding the domain is empty. |
| Feedback SQLite (root and demo) | 0 feedback rows in each; schedules have 1 and 2 rows. | Schedules are not feedback history; keep their owner/privacy semantics explicit. |
| MongoDB `real_estate_db` | Collections `offset_checkpoint`, `price_anomaly_thresholds`, `invalid_records`, `listings_raw`, `training_features`; all estimated counts 0. | Currently no Mongo documents to migrate from this local container. Pipeline containers are running, so re-check and freeze/coordinate writes before any future import. |
| MongoDB `real_estate_stress_db` | Same five collection names; all estimated counts 0. | Keep stress data separate and explicitly synthetic. Do not import into market observations. |
| Kafka and model pipeline | Kafka, three processors, scraper, trainer, predictor and related containers were running. Topic offsets/counts and model contents were not inspected. | The pipeline is live; do not pause, replay or migrate it as part of this audit. Obtain a consistent offset/snapshot plan before importing future pipeline data. |
| Neo4j demo | Existing demo container on 7474/7687 was running. No graph contents were inspected. | Leave this graph untouched. It is not the Phase 2 projection target. |

The user-tagged `runtime/homenest_demo/demo_credentials.json` and local `.env`
files were not opened. Database schema includes credential fields, but no
credential values were queried or copied.

## 4. Module and identity audit

### User, authentication and Admin

- Internal authentication uses `AccountStore` in `auth_store.py`, with PBKDF2
  password hashes, browser-session digest/expiry/revocation, account status and
  audit history in SQLite. OIDC is a separate external-identity path.
- Authorization is checked in FastAPI (`require_roles`) and Streamlit views.
  Existing API response and view logic must retain role checks on any repository
  cutover.
- Account profile/preferences/favorites and activity are spread across
  `users.json`, `properties.json`, `forum.json`, `messages.json`, and SQLite.
- Publication and integrity moderation use different IDs, fingerprints,
  schemas and audit histories. A PostgreSQL `admin_actions` row cannot be
  populated safely until actor and target UUID crosswalks are established.

### Listings, valuation and AI/ML

- The listing catalog is JSON with integer listing IDs, string owner IDs,
  optional `property_uid`, denormalized address/moderation fields and synthetic
  flags. The shared schema splits properties from listings and uses UUIDs.
- Customer valuations/saved documents are in `customer_portal.sqlite3`.
  Existing estimator and micro-location code consume the legacy catalog and
  evidence stores. Valuation snapshots are not yet written to PostgreSQL.
- Demo admission is guarded by a manifest and dedicated data directory.
  Synthetic/test rows are excluded from production catalog/training paths;
  micro-location and duplicate agents reject synthetic data. Preserve these
  fail-closed rules at repository/query boundaries, not only in UI filters.
- Agents recommend review; publication/integrity decisions require an Admin.
  No agent should gain direct delete or sensitive-field update authority.
- Do not change valuation algorithms, sample eligibility, or model artifacts
  as part of a storage migration. Compare pre/post valuation fixtures before
  any feature-specific cutover.

### Ingestion and API

- Scraper messages use a versioned source contract and canonical source URL.
  Kafka feeds manual-commit processing workers; Mongo uses URL idempotency
  indexes and separate real/stress databases.
- Processor DB writes, Kafka offsets and clean-topic publication are not one
  distributed transaction. Replays and duplicate deliveries must remain safe;
  do not dual-write Mongo and PostgreSQL without an explicit outbox/checkpoint
  protocol.
- API routers include customer portal, feedback, password reset, integrity,
  relationship graph and government-land functionality. Multiple smaller
  SQLite stores are outside Phase 2's current schema/repository surface.
- Actual live Mongo collection counts were zero at audit time, but the
  containers were running. This observation is not a guarantee that future
  writes will be zero.

## 5. Migration mapping and design constraints

The user selected **isolated synthetic fixtures only** for Phase 3.2. No
mapping/import from root or `runtime/homenest_demo` data is approved or applied.

1. Build a source manifest per physical file/database and environment. The root
   and `runtime/homenest_demo` DBs must remain separate until the owner selects
   a source or a merge rule.
2. Use a migration ledger/crosswalk for each source record:
   `(source_system, source_key) -> canonical UUID`, with uniqueness, retained
   legacy keys, batch/checkpoint and source fingerprint. Use stable IDs only
   when their namespace and collision behavior are explicit.
3. Map `property_uid` to physical `properties`; map the old integer listing ID
   separately to `listings`. Preserve raw source payload and source provenance.
   Never infer that two listings are the same property from address text alone.
4. Map owners/actors before listings/audit records. Do not merge root and demo
   accounts by display name. Preserve auth SQLite as the login authority until
   credential migration and session invalidation behavior are designed and
   tested.
5. Keep original address, canonical address, administrative dataset/version,
   mapping evidence and resolution state distinct. Unverified/missing location
   data remains unresolved; never synthesize administrative IDs or coordinates.
6. Quarantine invalid, conflicting, or unclassified records with source key and
   reason. The fixture importer implements deterministic UUID crosswalks,
   source fingerprints, resumable batches and quarantine. It rejects all
   non-fixture paths, requires explicit synthetic markers, and writes only when
   `HOMENEST_DATA_TARGET=test`. It is not yet a general importer for legacy
   databases or real user/listing data.
7. Test-only Graph reconciliation compares projection-owned node fields,
   versions and relationships against PostgreSQL. Rebuild uses `MERGE` and
   never deletes nodes. Unexpected projection nodes are reported, not removed.
   The production/demo graph and cross-database sources are outside scope.
8. Mongo is empty in the local snapshot; if future Mongo data is migrated,
   map real `training_features` to an explicitly reviewed observation/training
   domain. Never treat invalid, raw, stress or synthetic collections as market
   observations.

## 6. Ordered implementation plan and gates

| Phase | Intended work | Gate/current status |
|---|---|---|
| 3.1 Audit & architecture | Read current flows/Phase 2, inventory local schemas and draw current/target data flows. | **Completed.** Reported before code changes. |
| 3.2 Data migration | Source manifests, deterministic crosswalks, dry-run, batch/resume, quarantine and reconciliation. | **Partial.** Synthetic fixture importer only; no existing JSON/SQLite/Mongo data imported. |
| 3.3 Shared-layer integration | Add repository contracts and module-scoped flags; keep legacy as default. | **Partial.** Customer listing search has a TEST-only read path; legacy remains the default. No production module cutover. |
| 3.4 Graph synchronization | Incremental outbox plus safe rebuild/reconciliation. | **TEST implemented.** Namespaced projection owner and node/version/relationship reconciliation; no production graph operation or deletion. |
| 3.5 Integration testing | Isolated DB tests, CRUD/role tests, failures, valuation regression and rollback rehearsal. | **Partial.** Focused API/repository/config tests, deployment tests, and isolated PostgreSQL synthetic-exclusion query passed; full app/Neo4j/valuation parity and rollback remain untested. |

Before any real migration, resolve the source selection, capture a consistent
read-only snapshot, stop or coordinate concurrent writes only with explicit
approval, and rehearse against isolated copies. No production cutover, schema
drop, volume removal, or legacy-store deletion is part of this work.

### Phase 3 files changed

| File | Change |
|---|---|
| `SHARED_DATA_PHASE3.md` | Audit, architecture/data-flow diagrams, inventory, gates and validation status |
| `shared_data/migrations/0003_legacy_import_ledger.sql` | Adds import batch, deterministic ID crosswalk and quarantine tables |
| `shared_data/legacy_migration.py` | Synthetic-fixture-only dry-run and resumable TEST importer |
| `shared_data/rebuild.py` | TEST-only canonical Graph rebuild and node/relationship reconciliation |
| `shared_data/graph.py` | Adds projection ownership, schema marker v2, safe upserts and projection enumeration |
| `shared_data/db.py` | Adds typed connection/cursor protocols and guarded repeatable-read/read-only transactions |
| `shared_data/repository.py` | Adds parameterized, filtered and paginated public listing reads with visibility/provenance guards |
| `customer_portal/api.py` | Adds default-legacy, TEST-only `shadow`/`postgresql` search modes |
| `Dockerfile`, `.dockerignore` | Copies application/shared-data packages, installs shared-data dependencies, excludes local secrets/data |
| `tests/test_customer_portal_api.py`, `tests/test_shared_data_repository.py`, `tests/test_shared_data_integration.py`, `tests/test_deployment.py` | Adds search mode, query safety, TEST integration, and package regressions |
| `docs/architecture/PHASE3_ARCHITECTURE_DECISIONS.md` | Records current owners, source-of-truth decisions, proposals and approval gates |
| `docs/architecture/SHARED_DATA_INTEGRATION.md` | Documents guarded search scope, validation and remaining gates |
| `shared_data/cli.py` | Adds `migrate-fixture`, `rebuild-graph`, and `reconcile-graph` commands |
| `tests/test_shared_data_legacy_migration.py` | Adds fixture preview, path guard and target guard tests |
| `tests/fixtures/shared_data/legacy_listings_v1.json` | Synthetic migration fixture with two importable and two quarantined rows |
| `tests/fixtures/shared_data/legacy_listings_conflict_v1.json` | Changed-source fixture for crosswalk-conflict quarantine |
| `tests/test_shared_data_integration.py` | Verifies migrations, resumability, quarantine, Graph ownership/rebuild/reconciliation |

The pre-existing empty `shared_data/migrations/0002_legacy_import_control.sql`
was not changed. Its version is recorded as a no-op migration before version 3.

## 7. Running and configuration observations

- Current default `compose.yaml` has API and Streamlit web services and shares
  `/app/data`; `docker-compose.yml` separately defines pipeline, Kafka and
  MongoDB services. Select files explicitly with `docker compose -f ...`.
- `compose.shared-data.yaml` defines dedicated Development and Test ports and
  persistent Development volumes versus Test `tmpfs`. The TEST profile was
  started with ephemeral process-only passwords, health-checked, exercised, and
  removed. No password was written to a file.
- Existing pipeline, app frontend/API, MongoDB, Kafka and Neo4j demo containers
  were left running. The persistent Development services were not started.
- `HOMENEST_CUSTOMER_LISTINGS_BACKEND` defaults to `legacy`; `shadow` and
  `postgresql` are restricted to the guarded TEST database. No other module
  uses shared-data reads.

### TEST-only commands

Set `HOMENEST_DATA_TARGET=test`, `HOMENEST_DATABASE_URL` for
`127.0.0.1:55433/homenest_test`, `HOMENEST_GRAPH_TARGET=test`,
`HOMENEST_GRAPH_URL=http://127.0.0.1:7481`, and the test graph credentials in
the current PowerShell process. Start the isolated services using the TEST
profile described in `docs/SHARED_DATA_PHASE2.md`.

Preview the checked-in synthetic fixture (dry-run is the default):

```powershell
.\.venv\Scripts\python.exe -m shared_data.cli migrate-fixture tests\fixtures\shared_data\legacy_listings_v1.json --source-system phase3-fixture-v1
```

Apply only to the isolated TEST database:

```powershell
.\.venv\Scripts\python.exe -m shared_data.cli migrate-fixture tests\fixtures\shared_data\legacy_listings_v1.json --source-system phase3-fixture-v1 --batch-size 1 --apply
.\.venv\Scripts\python.exe -m shared_data.cli rebuild-graph
.\.venv\Scripts\python.exe -m shared_data.cli reconcile-graph
```

The importer accepts only files below `tests/fixtures/shared_data`, requires
`fixture_only`, `is_synthetic`, `synthetic`, and `is_demo` to be true, and
quarantines missing/invalid/conflicting records. It preserves unresolved
addresses and does not infer a location or coordinate. Applied rows, crosswalks
and outbox writes share a batch transaction. Re-running an unchanged fixture
does not create duplicate listings or new outbox events. A changed record with
an existing source key is quarantined as a crosswalk conflict.

Graph schema marker version 2 identifies the `homenest-shared-data` projection.
An older or unmarked graph is refused; no automatic adoption or cleanup is
performed. Rebuild and reconciliation require `HOMENEST_DATA_TARGET=test` and a
matching TEST graph. Reconciliation checks managed nodes, projected fields,
versions and relationships; it reports mismatches but does not delete data.
An existing Phase 2 graph with marker version 1 is not upgraded by this code;
it requires a separately reviewed migration. The existing demo graph is never
used as a target.

## 8. Required final status table

| Component | Status | Tests | Notes |
|---|---|---|---|
| PostgreSQL/PostGIS | Foundation, migration ledger and one TEST-only listing-search read path | 26 focused API/repository/config tests; 1 isolated PostgreSQL query test passed | Only marked synthetic fixture imported in disposable `tmpfs`; no existing legacy records imported |
| Neo4j | Incremental projection plus TEST-only rebuild/reconciliation | 15 isolated shared-data tests passed | Projection-owner namespace; existing demo graph untouched |
| Data migration | Fixture-only importer | Dry-run, resumability, quarantine/conflict tests passed | No root/demo/real data imported |
| User/Auth | Legacy SQLite remains active | Existing tests reviewed, not run here | Password/session migration not designed |
| Admin | Legacy API/SQLite/JSON remains active | Existing tests reviewed, not run here | Cross-store actor/target audit mapping pending |
| Valuation | Legacy catalog/SQLite/model paths remain active | Existing tests reviewed, not run here | No algorithm/model changes; synthetic guards must be preserved |
| Agent AI | Legacy stores and review workflows remain active | Existing tests reviewed, not run here | Review-only decisions; no direct destructive authority |
| Streamlit | Legacy app paths remain active | Not run | No repository integration or UI change |
| FastAPI | Legacy routers/stores remain active; one TEST-only search switch | API compatibility tests passed | Default remains legacy; production target refused |
| Docker | Existing stacks left running; isolated TEST database removed | Build/deployment check passed; final image imports API packages and contains psycopg | No existing container/volume changes; `.env`, secrets, SQLite and `runtime/` absent |

## 9. Remaining risks and unknowns

- Root versus demo database source-of-truth is unresolved; observed counts
  differ. This is a data-selection decision and must not be guessed.
- Mongo counts may change because pipeline containers are running. Kafka offsets,
  source-topic backlog, model artifacts and Neo4j demo graph contents were not
  inspected.
- Several JSON/SQLite stores contain personal, credential, moderation or audit
  payloads. Schema/count inspection does not establish legal retention,
  consent, completeness or safe field-level mapping.
- Shared Phase 2 schema does not yet model every customer, feedback, password
  reset, micro-location, publication reference, scraper checkpoint, or pipeline
  state domain. Extending it requires explicit ownership and retention rules.
- The search flag has tested legacy-default and TEST-target guards, but no real
  data parity or production rollback rehearsal. Other modules are not switched.
