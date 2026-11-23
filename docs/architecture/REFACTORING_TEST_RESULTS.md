# HomeNest — refactoring baseline test results

**Baseline date:** 2026-11-20.  
Historical baseline before removal of the React frontend; React lint/build results below do not describe the current Streamlit application.
**Scope:** Safe, focused API/Streamlit/storage/package tests only; no refactor code was changed.  
**Git context:** Dirty branch `streamlit`; results apply to the current working tree, not a clean commit.  
**Data safety:** Tests ran with a temporary `HOMENEST_DATA_DIR`; pre/post size and modification-time metadata was unchanged for 199 protected root JSON/SQLite, `runtime/`, and `artifacts/` paths.

## 1. Python environment and dependency evidence

| Environment | Evidence | Assessment |
|---|---|---|
| VS Code/Pylance selected | Global `C:\Users\ADMIN\AppData\Local\Python\pythoncore-3.14-64\python.exe` | Selected interpreter, Python 3.14.7. Pylance import scan under this interpreter reported optional/project dependencies unresolved: `pdfplumber`, `openpyxl`, `networkx`, `prometheus_client`, `pymongo`, `confluent_kafka`, `airflow`, `psycopg`, `parsel`. |
| Project `.venv` | Explicit interpreter inspection | Python 3.14.7; includes FastAPI, Streamlit, HTTPX, pytest, Mongo/Kafka/Postgres clients, PDF/Excel, NetworkX, scientific/ML packages used by the source dependencies. The focused tests used this interpreter. |
| Project `venv` | Explicit interpreter inspection; `run_app.ps1` and `run_app.bat` select it | Python 3.14.7; package inventory differs from `.venv` and lacks several optional modules, including PDF/Excel, NetworkX, SciPy/joblib, and psycopg-related packages. This is a launch/test reproducibility risk for commands that touch those areas. |

No environment was installed, upgraded, or removed. The root requirements separate UI/API requirements from the optional pipeline requirements; the launcher/test environment should be documented and made consistent in a separate approved Gate A.

## 2. Focused Python baseline

Selected test modules:

- `tests/test_app.py`
- `tests/test_api.py`
- `tests/test_auth.py`
- `tests/test_storage.py`
- `tests/test_deployment.py`
- `tests/test_shared_data_config.py`
- `tests/test_customer_portal_api.py`
- `tests/test_customer_portal_store.py`

Final unique outcome: **130 test cases passed; 0 assertion failures**. The first run completed 111 tests but had 19 pytest fixture-setup errors because pytest could not enumerate the shared default temp root (`PermissionError: C:\Users\ADMIN\AppData\Local\Temp\pytest-of-ADMIN`). The affected customer-portal modules were rerun under a unique `--basetemp` with pytest cache disabled: **23 passed**. Four of those had already passed in the first attempt; therefore the selected set has 130 unique cases, all passed after the environment-specific retry.

| Check | Result | Notes |
|---|---|---|
| User/Admin Streamlit/API flows | **PASS** | `tests/test_app.py` exercised AppTest interactions and in-process API paths with temporary stores. |
| API auth/valuation contracts | **PASS** | `tests/test_api.py`, `tests/test_auth.py`; tests cover auth roles, response shapes, validation, and error cases. |
| Customer Portal API/store | **PASS after isolated-temp retry** | 23 tests passed in the rerun; the earlier setup errors were from shared temp directory permissions, not assertion failures. |
| JSON storage safety | **PASS** | `tests/test_storage.py` uses temporary files and verifies preservation on failed writes. |
| Package/deployment smoke | **PASS** | `tests/test_deployment.py` exercises a temporary source subset and first-page startup smoke check. No Docker image was built. |
| Shared-data target guards | **PASS** | `tests/test_shared_data_config.py`; no database connection or write. |
| Protected data/artifact metadata | **PASS — unchanged** | 199 protected paths compared by existence, length, and modification time; `changed_count=0`. |

The first attempt also emitted a Starlette `TestClient`/HTTPX deprecation warning and warnings that repository `.pytest_cache` was not writable. The isolated retry disabled the cache plugin and emitted one Starlette deprecation warning. Neither warning was changed as part of this audit.

## 3. Not run / not claimed

| Check | Status | Reason |
|---|---|---|
| Full Python test suite (all 144 test modules) | **NOT RUN** | Broad suite includes integration/runtime areas outside the selected safe baseline; no full-suite pass is claimed. |
| PostgreSQL/PostGIS, Neo4j, Kafka, MongoDB live integration | **NOT RUN** | No containers were started; shared-data integration is explicitly opt-in via `HOMENEST_SHARED_DATA_INTEGRATION`. |
| Docker build | **NOT RUN** | Dockerfiles and build contexts were inspected only; no container or volume operation was performed. |
| React `lint`/`build`/typecheck | **NOT RUN** | No frontend source change; `frontend/dist` already exists and was preserved. |
| Model artifact load against deployed service | **NOT RUN** | No training, serving process, or artifact mutation. Input/output contract evidence is referenced through existing modeling tests and needs a separately isolated runtime check before a refactor. |
| End-to-end external email, geocoder, or real scraper run | **NOT RUN** | Would contact external services or write pipeline data; not required for this audit. |
| Full circular-import/dead-code proof | **NOT RUN** | Import/dispatch references were inspected, but no complete static SCC/dead-code analyzer was run. |

## 4. Contract and packaging baseline

- API paths and router registrations were inventoried in `api.py`; User/Admin authorization is enforced in API dependencies/routes and covered by the selected API/auth tests. No route/schema edits were made.
- Streamlit uses `web.py` as the browser-session wrapper around `app.py`; `run_local.py` starts the API and Streamlit together. The deployment smoke test checks the packaged source subset and first-page startup.
- Root `Dockerfile` packages root Python modules plus `customer_portal/`, `shared_data/`, assets, and Streamlit config. The separate React image builds with Node and proxies `/api/` to the API service. Contexts were inspected; build success is **not** claimed.
- The pipeline Compose context has distinct Kafka/Mongo/AI/ML/Airflow services, while shared-data Compose is separate. No runtime source authority, model I/O, or data migration was changed.
- Model-serving, basic valuation, and micro-location contracts have separate callers/tests. The modeling API accepts a `properties` object with validated positive area/width and non-negative integer room/floor fields, optional `include_confidence`, and typed single/batch responses containing prediction values, confidence/quality, explanations, timestamps/latency, and indexed batch failures (`modeling/api.py:57-142,481-573`). The legacy predictor instead accepts an object/list and returns `{"predictions":[...]}` (`modeling/predict_service.py:62-88`). Tests for artifact-backed HTTP predictions, role gates, batch indices/failures, readiness on missing/corrupt artifacts, and the legacy response are in `tests/pipeline/test_model_api_integration.py:56-220`; those modeling tests were inspected but **not run** in the focused baseline. No trained artifact was loaded or modified by this audit.
- No valuation regression measurement was run beyond the selected API/AppTest cases.

## 5. Reproduction command

Run from the repository root in PowerShell, using unique temporary data and pytest directories; do not point this at root/demo databases:

```powershell
$testData = Join-Path $env:TEMP ('homenest-test-data-' + [guid]::NewGuid().ToString('N'))
$pytestBase = Join-Path $env:TEMP ('homenest-pytest-base-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $testData | Out-Null
$env:HOMENEST_DATA_DIR = $testData
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp $pytestBase `
  tests\test_app.py tests\test_api.py tests\test_auth.py tests\test_storage.py `
  tests\test_deployment.py tests\test_shared_data_config.py `
  tests\test_customer_portal_api.py tests\test_customer_portal_store.py
```

The baseline selected customer modules required an isolated `--basetemp` because the default shared pytest temp root was inaccessible in this environment. Remove only the two exact temporary paths created by the command after their processes have exited. The focused result is a baseline, not a claim that every HomeNest feature or integration is fully validated.
