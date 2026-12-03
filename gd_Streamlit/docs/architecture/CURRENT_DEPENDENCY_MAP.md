# HomeNest — pre-refactor dependency map (audit snapshot)

**Review status:** Historical read-only architecture audit, 2026-11-20. The package reorganization happened afterward; this file records the pre-move dependency evidence. For the current package layout and refactor status, see [`README.md`](../../README.md) and [`REFACTORING_PROGRESS.md`](./REFACTORING_PROGRESS.md).  
**Git context at audit time:** branch `streamlit`; 87 tracked files modified, 257 paths untracked, no staged changes. The working tree was not a clean baseline.  
**Safety:** No source, configuration, test, database, model, or runtime file was changed by this audit. No credentials or private record contents were inspected.
The inventory and UI-service references below are a 2026-11-20 snapshot. The separate SPA was subsequently removed and its ML workflow moved into the existing Streamlit valuation page.

## 1. Scope and evidence

Inventory covered the user-named entrypoints, package roots, route registrations, runtime launchers, dependency manifests, Compose/Docker wiring, test locations, existing architecture/audit reports, and dynamic dispatch patterns. At the audit snapshot, the repository contained 100 root-level Python files and these package inventories:

| Area | Files | Python files | Tests |
|---|---:|---:|---:|
| `customer_portal/` | 30 | 28 | 0 in-package |
| `agents/` | 11 | 11 | 0 in-package |
| `shared_data/` | 14 | 11 | 0 in-package |
| `scraper/` | 12 | 11 | 0 in-package |
| `processing/` | 10 | 9 | 0 in-package |
| `modeling/` | 13 | 9 | 0 in-package |
| `frontend/` | 27 | 0 | no frontend test files found |
| `airflow/` | 5 | 3 | tests are under `tests/pipeline/` |
| `monitoring/` | 10 | 0 | no package-local test directory |
| `scripts/` | 20 | 16 | tests are under `tests/` and `tests/pipeline/` |
| `tests/` | 133 | 131 | 116 test modules |
| `utils/` | 38 | 32 | 28 test modules |

Counts were filesystem inventory counts at the audit snapshot, excluding virtual environments, caches, `frontend/node_modules`, and `frontend/dist`. There were 144 Python test modules across `tests/` and `tests/pipeline/`. They are not equivalent to 144 independently runnable end-to-end flows.

## 2. Runtime and presentation entrypoints

```mermaid
flowchart TD
    Launcher[run_app.ps1 / run_app.bat] --> Local[run_local.py]
    Local --> API[api.py : FastAPI app]
    Local --> Web[web.py : Streamlit app]
    Web --> App[app.py : Streamlit page dispatcher]
    App --> PortalUI[customer_portal UI/services]
    App --> Features[homenest feature packages]
    API --> FeatureRouters[homenest API adapters and routers]
    API --> PortalAPI[customer_portal/api.py]
    PortalAPI --> PortalServices[customer_portal/services]
    API --> LegacyStores[JSON / SQLite adapters]
    PortalAPI --> LegacyStores
    PortalAPI -. optional TEST listing search .-> Shared[shared_data repository]
    Shared --> PG[(PostgreSQL/PostGIS)]
    Shared --> Outbox[Outbox / projection worker]
    Outbox --> Neo[(Neo4j shared-data projection)]
```

- `run_app.ps1` and `run_app.bat` select `venv\Scripts\python.exe`; `run_local.py` starts `uvicorn api:app` and Streamlit `web.py` (`run_app.ps1:1-21`; `run_local.py:328-382`).
- `web.py` creates the Streamlit application around `app.py` and adds same-origin browser-session routes/middleware (`web.py:45-97`). This wrapper is not interchangeable with direct `streamlit run app.py` if browser session routes are needed.
- `app.py` dispatches views by session state and role. Its User/Admin rendering paths include listing/catalog, profile, valuation, recommendations, support, integrity/review, publication, graph, reports, and settings (`app.py:161-256`, `app.py:1650-1708`, `app.py:1811-1875`).
- `api.py` is the primary FastAPI application. It contains account/auth, valuation, admin, and domain routes and registers router factories for feedback, password reset, listing integrity, customer portal, relationship graph, and government land (`api.py:341-955`). Route registration includes both direct decorators and `include_router` calls.
- The customer portal keeps its API, schemas, repository, services, router, and UI modules together (`customer_portal/api.py:7-21`; `customer_portal/api.py` route declarations). This is an existing boundary to reuse, not a reason to duplicate a root-level `services.py`.
- `deployment_check.py` dynamically imports `api` and `web` and exercises first-page startup; import/file-name searches alone would not reveal that runtime dependency (`deployment_check.py`).

## 3. Domain and persistence edges

| Caller/domain | Current boundary | Evidence and constraints |
|---|---|---|
| Streamlit catalog/account | `storage.py` JSON files; account/session and feature-specific SQLite stores | `storage.py:11-16` resolves the JSON data root through `HOMENEST_DATA_DIR`; current audit confirms separate account, customer portal, feedback, micro-location, integrity, and publication SQLite stores. Keep legacy stores intact during transition. |
| User/Admin API | `api.py` -> auth/identity, domain services, router factories | API authorization is backend-side (`api.py:84-107`); do not rely on UI visibility as the only access control. |
| Customer listings and valuations | `customer_portal/api.py` -> catalog, customer store, valuation/contact/report services | Legacy JSON is default. PostgreSQL listing search is opt-in and TEST-guarded; it does not imply other domains have migrated (`docs/architecture/SHARED_DATA_INTEGRATION.md`). |
| Shared canonical data | `shared_data` config/db/repository/migrations/outbox | PostgreSQL is a distinct canonical candidate/test boundary. The repository owns canonical writes; migrations are explicit CLI operations. No production cutover is implied (`shared_data/repository.py:178`; `shared_data/cli.py:17-94`). |
| Shared graph | PostgreSQL outbox -> Neo4j projection | Derived projection/rebuild path; distinct from UI/demo graph stores and review-case graphs (`shared_data/outbox.py:127-148`; `shared_data/rebuild.py:216-287`). |
| Pipeline data | Scraper -> Kafka -> Processor -> MongoDB; agent worker uses Kafka/Mongo; trainer consumes features and writes model artifacts | Distinct from HomeNest JSON/SQLite and shared PostgreSQL. Do not unify stores because they have different owners, identities, replay semantics, and synthetic/stress boundaries (`scraper/kafka_producer.py:68`; `processing/kafka_to_mongo.py:399-519`; `agents/worker.py:96-107`; `scripts/auto_train.py:38-81`). |
| ML serving | Training artifacts -> `modeling` API/predictor; HomeNest API and customer portal also have valuation paths | Model loading/serving must remain separate from the legacy estimator and micro-location evidence rules. The authenticated modeling API accepts validated `properties` with optional confidence and returns typed single/batch responses; the separate legacy predictor wraps values in `{"predictions":[...]}` (`modeling/api.py:57-142,481-573`; `modeling/predict_service.py:62-88`). Artifact paths are durable data, not generated cache eligible for cleanup. |
| ML Streamlit UI | `valuation.py` -> `ml_prediction_view.py` -> `ml_prediction_client.py` -> authenticated `modeling` API | ML service token/roles remain separate from HomeNest identity. The interface does not use the legacy predictor. |

## 4. Data/event and container map

```mermaid
flowchart LR
    Scraper[Scraper adapters] -->|publish| Kafka[(Kafka topics)]
    Kafka --> Processor[Processor consumers]
    Processor -->|raw/features/checkpoints| Mongo[(MongoDB)]
    Kafka --> Agent[AI worker]
    Agent -->|results / DLQ| Kafka
    Mongo --> Trainer[Trainer / Airflow]
    Trainer -->|joblib + metrics| Artifacts[(artifacts/)]
    Artifacts --> Predictor[modeling API / predictor]
    Streamlit[web.py + app.py] --> API
    Streamlit -->|ML_PREDICTION_API_URL + ML bearer token| Predictor[modeling API]
    API --> Legacy[JSON / SQLite]
    API -. TEST-only listing option .-> PG[(Shared PostgreSQL)]
    PG --> Outbox[Outbox worker] --> Neo[(Shared Neo4j)]
```

- `docker-compose.yml` wires Kafka brokers to Zookeeper and `kafka-init`; processor replicas depend on Kafka initialization and Mongo; trainer and API depend on Mongo; scraper depends on Kafka initialization; AI and stress workers have separate commands/data boundaries (`docker-compose.yml:13-122`, `202-206`, `257-434`, `477-570`).
- `compose.yaml` separately defines the HomeNest API (`uvicorn api:app`) and Streamlit web service from the root Docker build context (`compose.yaml:1-55`). It is not the same service graph as the larger Kafka/Mongo/ML compose file.
- Root `Dockerfile` copies root Python modules plus `customer_portal`, `shared_data`, `assets`, and `.streamlit`; it runs `deployment_check.py` and defaults to `web.py` (`Dockerfile:1-16`).
- Shared-data PostgreSQL/Neo4j development/test compose is separate (`compose.shared-data.yaml:1-66`); its existence is not evidence that these services are active or production-backed.
- Airflow orchestrates scraper, processing barrier, and trainer (`airflow/dags/real_estate_pipeline.py:51-72`); do not move orchestration code into the application process.

## 5. Dynamic dispatch, hidden coupling, and unresolved edges

- Confirmed runtime dispatch includes Streamlit `session_state.view`, role-dependent route rendering, `api.py` router factories, scraper adapter registry, provider selection, Kafka-topic branches in the agent worker, and CLI entrypoints.
- `micro_location_engine.py` dynamically imports optional model components; `review_sources.py` imports `pymongo` lazily. Such modules can be runtime dependencies even if import-only scans consider them optional.
- Scraper adapters are registered in `scraper/sources/__init__.py`; the Guland adapter is registered but disabled. The older `scraper/listing_feature_scraper.py` has test references but no production caller was found in the reviewed production dispatch. `homedy_scraper.py` retains a standalone CLI while production dispatch uses `scraper/sources/homedy.py`. Both are **NEEDS_REVIEW**, not deletion candidates.
- A complete, machine-verified import graph/SCC cycle check was not run. No claim that circular imports or all dead code are absent is made. Pylance import scan under the currently selected global interpreter reports optional names unresolved; the project `.venv` contains the pipeline/scientific dependencies while the separate `venv` is less complete. See test-results report.
- `api.py` has both direct route handlers and router factories, and `app.py` imports many root modules directly. This creates hidden coupling and makes root-module moves unsafe without compatibility imports and caller tests.

## 6. Test coverage map

| Boundary | Representative tests |
|---|---|
| Streamlit User/Admin journeys and route-backed UI | `tests/test_app.py`, `tests/test_customer_portal_ui.py`, `tests/test_admin_dashboard.py` |
| FastAPI auth/valuation/admin contracts | `tests/test_api.py`, `tests/test_auth.py`, `tests/test_customer_portal_api.py`, domain API tests |
| JSON/SQLite behavior | `tests/test_storage.py`, `tests/test_customer_portal_store.py`, feature-specific `*_store.py` tests |
| Shared PostgreSQL/Neo4j guards and repositories | `tests/test_shared_data_config.py`, `tests/test_shared_data_repository.py`; `tests/test_shared_data_integration.py` is explicitly opt-in |
| Scraper, Kafka/Mongo worker and Airflow | `tests/pipeline/test_scraper_runtime.py`, `test_multi_source_runtime.py`, `test_agent_pipeline.py`, `test_airflow_runtime.py` |
| ML Streamlit interface | `tests/test_ml_prediction_view.py`, `tests/test_ml_prediction_client.py` |
| Packaged application | `tests/test_deployment.py` copies the packaged source subset into a temporary directory and runs the deployment check |

Test presence demonstrates a protection point, not complete end-to-end operation. The baseline outcomes and skips are recorded in [`REFACTORING_TEST_RESULTS.md`](./REFACTORING_TEST_RESULTS.md).

## 7. Immediate architecture conclusions

1. Retain `app.py`, `api.py`, and `web.py` as compatibility entrypoints. Treat them as composition roots/facades, not as evidence that all business logic should remain in root modules.
2. Keep the legacy HomeNest store, customer portal store, shared PostgreSQL/Neo4j, and Kafka/Mongo/ML pipeline as separate ownership domains.
3. Keep valuation and admin review variants distinct unless behavior and persistence parity tests prove an extraction safe.
4. No files are marked unused/deletable based only on static imports. Dynamic dispatch, tests, Docker, and CLI references must all be checked.
5. No refactor has been marked complete; the selected scope for this turn was read-only audit/reporting due pre-existing worktree changes.
