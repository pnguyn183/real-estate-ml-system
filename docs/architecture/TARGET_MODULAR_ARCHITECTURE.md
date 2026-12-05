# HomeNest — target modular architecture

**Status:** Feature package structure implemented; this document also records the longer-term architecture direction.  
**Constraint:** Preserve the existing User/Admin features, API contracts, valuation behavior, agent behavior, data ownership, launchers, and deployed entrypoints. No database migration or production cutover is part of this proposal.

## 1. Target shape

```text
api.py / app.py / web.py                  # Stable FastAPI and Streamlit entrypoints
run_local.py / deployment_check.py        # Local launcher and deployment smoke check
homenest/
  auth/ admin/ pages/                     # Identity, administration and UI pages
  listings/ review/                       # Listing lifecycle and moderation
  valuation/ graph/                       # Valuation, micro-location and graph
  community/ media/ recommendations/      # Community, user media and suggestions
  government_land/ national_price/         # Government evidence and national pricing
  data/ integrations/ common/              # Persistence, API integrations and shared code
customer_portal/ shared_data/             # Existing independent package boundaries
modeling/ agents/ scraper/ processing/     # ML, workers and ingestion
airflow/ monitoring/ tests/ docs/
```

The `homenest/` feature packages are implemented, not empty placeholders. Existing data files and SQLite stores remain outside those packages; `HOMENEST_DATA_DIR` and `homenest.paths.PROJECT_ROOT` preserve their existing locations. Future refactoring must still be bounded and test-backed; package placement does not authorize merging stores or changing domain behavior.

## 2. Layer responsibilities

| Layer | Responsibility | Must not own |
|---|---|---|
| Presentation | Streamlit views, FastAPI request/response parsing | Persistence policy, valuation algorithms, authorization decisions hidden in UI |
| API/application adapters | Route registration, auth dependencies, request orchestration, response serialization | Duplicate business rules or direct writes across unrelated stores |
| Domain/application services | Use cases and business rules for one domain | UI rendering, transport details, hidden global database selection |
| Repository interfaces/adapters | Domain-owned storage operations and query constraints | Cross-domain authorization or unreviewed source-of-truth changes |
| External integrations | Kafka, Mongo, PostgreSQL, Neo4j, email, model serving | Implicit writes on module import or coupling to Streamlit session state |
| Operations | CLI, Docker, Airflow, deployment checks, monitoring | Data migrations that run implicitly during app startup |

Authorization remains checked by FastAPI/application services for every protected operation. User and Admin may reuse a service only when role and ownership checks are explicit and covered by tests.

## 3. Domain ownership and non-merger rules

| Domain | Current owner to preserve | Target direction |
|---|---|---|
| Accounts/Identity | `auth_store.py`, `identity.py`, `oidc.py`, `session_auth.py`, registration/reset state stores | A single account authority only after a separately approved identity migration; do not merge OIDC, internal accounts, model-service accounts, OTP, sessions, or recovery grants by filename similarity. |
| Listings/Properties | JSON catalog and `customer_portal/services/catalog.py`; customer listing state in its own SQLite store | Keep adapters explicit; consider a read repository only behind existing contracts and TEST gates. |
| Valuation | `estimator.py`/`valuation.py`, `prediction.py`, micro-location engine, customer snapshot service, `modeling/` | Reuse the existing baseline estimator where already shared. Preserve separate micro-location evidence/cohort logic and model-serving contract. |
| Administrative location | Current address catalog, address form/view, listing address resolver | Preserve original address evidence and canonical-code validation; do not replace identifiers or coordinates through string rewrite. |
| Moderation/integrity/publication | Separate integrity store, publication state/history, manual pair-review history | Share pure normalization only after parity tests. Decisions, audit trail, revert behavior, and queues stay domain-specific. |
| Government land/national price | Versioned government document store and national evidence/coverage agent | Share verified source metadata where identical; do not merge government schedule validity with market evidence or completeness scoring. |
| Feedback/community | Feedback/forum and customer contact/report stores | Keep privacy/retention and access rules attached to their own application services. |
| Agents | Existing `agents/` event consumers and result handlers | Keep storage-only worker boundaries and separate event/idempotency logic from user-facing use cases. |
| Data integration | `scraper/`, `processing/`, `shared_data/`, Airflow | Preserve Kafka/Mongo/PG/Neo4j ownership and replay/transaction semantics. No silent dual-writer or automatic data migration. |

## 4. Compatibility strategy

1. Keep `api.py`, `web.py`, and `app.py` importable and launchable. Do not rename their routes, request/response schemas, Streamlit page keys, CLI commands, or Docker commands as a first step.
2. The approved feature move migrated internal callers to `homenest.*` package imports. Keep root entrypoints and any externally consumed compatibility interfaces stable; do not add redundant alias modules without a known caller.
3. Preserve router factory signatures, Streamlit dispatch values, package resources, and test fixture paths; update subprocess and dynamic references when their implementation module moves.
4. Keep configuration defaults and external contract models in their current location until all consumers are proven. Avoid a `utils.py`/`services.py` catch-all.
5. For backend alternatives, default to the current legacy behavior. Any alternate DB path must fail explicitly on invalid target/configuration and stay behind existing TEST-only guards.

## 5. Incremental implementation gates

| Gate | Candidate work | Exit evidence |
|---|---|---|
| A — Packaging/configuration | Resolve interpreter/dependency declaration drift; document supported launch modes; retain current imports and defaults | Clean import smoke in actual launcher interpreter; requirements/install parity; deployment check and Docker context validated |
| B — One business module | Select an independent leaf with local tests and no cross-store writes | Before/after contract tests, import compatibility, no caller behavior change, rollback patch clearly isolated |
| C — API/UI separation | Extract one bounded business operation from `api.py` or `app.py` | Same route schemas/status/auth and same page dispatch; user/admin journey tests pass |
| D — Shared logic | Extract only identical pure behavior, not merely similar domain names | Differential/parity tests across all old callers, special cases included |
| E — Cleanup review | Reassess generated/candidate paths after import, CLI, tests, Docker, and dynamic references | Owner approval for deletion; never include runtime data, stores, model artifacts, or active browser test fixtures by default |

Do not process many files as one mechanical move. Complete one gate slice, review its diff, run the focused regression, then update the progress ledger.

## 6. Rollback and non-goals

- Source-only move rollback: restore the compatibility facade/import path and revert only the isolated code patch; do not revert unrelated worktree changes.
- Store/schema rollback requires a backup and explicit data-owner plan; a code revert cannot undo persisted mutations. This proposal authorizes no schema changes, migration execution, copy, seed, dual-write, or source-of-truth switch.
- Model rollback means retaining and selecting the previously approved artifact through the existing deployment configuration; never delete or overwrite artifacts during refactoring.
- Docker rollback means retain old entrypoints and image build contexts until packaging tests pass; do not reset containers or volumes.
- This target does not declare the current project fully modular or clean. It is an incremental direction, not a completion claim.

## 7. Current implementation status

The `homenest/` package move and caller updates have been applied. Targeted compile, launcher and packaging checks pass; the full regression suite, real app startup, Docker build, and data-preservation comparison remain pending. See [`REFACTORING_PROGRESS.md`](./REFACTORING_PROGRESS.md) for the current gate status. The historical baseline in [`REFACTORING_TEST_RESULTS.md`](./REFACTORING_TEST_RESULTS.md) predates the package move.
