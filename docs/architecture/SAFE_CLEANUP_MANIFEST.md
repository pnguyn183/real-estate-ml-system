# HomeNest — safe cleanup manifest

**Status:** The inventory below was completed on 2026-11-20. On 2026-11-21, five verified non-runtime artifacts were removed under the owner's cleanup request; see section 6. No application source, data, environment, runtime, artifact, container, or volume was removed.  
This is a historical cleanup snapshot. The React frontend was subsequently removed as part of the migration to the existing Streamlit valuation page; its `KEEP` classification below is no longer current.
**Git context:** The initial audit found a broadly dirty `streamlit` worktree. After this cleanup, Git reports 375 changed/untracked paths, including 280 untracked paths and the three tracked deletions listed in section 6. All other pre-existing changes were preserved.

## 1. Classification key

| Class | Meaning for this audit |
|---|---|
| `KEEP` | Active entrypoint, domain implementation, API/UI contract, migration, test, integration, or deployment file. |
| `MOVE` | Proven source relocation with all callers identified. None approved in this turn. |
| `MERGE_CANDIDATE` | Potential shared pure helper only; not permission to combine stateful/domain implementations. |
| `GENERATED` | Re-creatable output/cache. Do not remove automatically; preserve until a separately approved cleanup and ignore check. |
| `UNUSED_CANDIDATE` | No runtime, dynamic, CLI, test, package, or Docker dependency found. No source/runtime candidate remains pending. |
| `ARCHIVE_CANDIDATE` | Historical material with owner/retention decision required. None approved. |
| `DELETE_CANDIDATE` | Deletion evidence complete and owner approval exists. Five non-runtime artifact deletions are recorded in section 6. |
| `DATA_PRESERVE` | User/domain data, database state, runtime state, graph state, or model artifacts; never code-cleanup material. |
| `NEEDS_REVIEW` | Dynamic use, user ownership, interpreter usage, or provenance not settled. Keep until reviewed. |

## 2. Path classification

| Paths | Class | Evidence / decision |
|---|---|---|
| `app.py`, `api.py`, `web.py`, `run_local.py`, `run_app.ps1`, `run_app.bat` | `KEEP` | Streamlit dispatch, FastAPI app, browser session wrapper, local launcher, API/web subprocess startup. The launcher scripts directly select `venv\Scripts\python.exe`; keep import/command compatibility. |
| Root domain modules (`auth_*`, `identity.py`, `oidc.py`, `valuation.py`, `estimator.py`, `prediction.py`, `review_*`, `publication_*`, `government_land_*`, `graph_*`, `listing_integrity_*`, `recommendation_*`, etc.) | `KEEP` | Current `app.py`/`api.py`, tests, dynamic dispatch, API router registrations, stores, and CLIs depend on them. Root-level placement alone is not evidence of dead code. |
| `customer_portal/` | `KEEP` | Existing bounded API/services/repositories/UI package with route registration and focused tests; reuse rather than duplicate. |
| `shared_data/` and `shared_data/migrations/` | `KEEP` | Explicit DB config, repositories, migrations, outbox/projection, CLI, and test-target guards. Not evidence of production cutover. |
| `agents/`, `scraper/`, `processing/`, `modeling/`, `airflow/`, `monitoring/`, `scripts/` | `KEEP` | Runtime commands, Docker services, Kafka/Mongo/ML orchestration, training, monitoring, and tests depend on these boundaries. |
| `frontend/` | `KEEP` | Separate React/Nginx client with API proxy and independent build/lint/typecheck. It is not redundant with Streamlit. |
| Pure shared normalization/source helpers identified by the duplicate audit | `MERGE_CANDIDATE` | Only after direct behavioral parity tests. No module merge approved. See [`DUPLICATE_CODE_AUDIT.md`](./DUPLICATE_CODE_AUDIT.md). |
| `scraper/listing_feature_scraper.py`, `homedy_scraper.py` | `NEEDS_REVIEW` | Legacy/standalone paths lack a found production Compose caller in the reviewed dispatch, but test or CLI references remain. No deletion until complete reference proof and owner review. |
| `.pytest_cache/`, `__pycache__/`, `frontend/node_modules/`, `frontend/dist/` | `GENERATED` | Ignored by `.gitignore` or `frontend/.gitignore`; counts below. Cleanup not executed. Build outputs can still be useful evidence and are not source-code cleanup targets by default. |
| `.browser-review/`, `.ui-review/`, `.tools/` | `NEEDS_REVIEW` | Ignored local test/review tooling and browser profile areas. Browser-review contents were not opened; do not expose, copy, or remove. |
| `.venv/`, `venv/` | `NEEDS_REVIEW` | Both environments exist. VS Code currently selects a global Python 3.14 interpreter; project launchers explicitly use `venv`, and `.venv` has a different/ fuller dependency set. Do not remove either. |
| `runtime/`, `artifacts/` | `DATA_PRESERVE` | Runtime stores/logs/checkpoints and model artifacts; 155 files / 89,766,422 bytes and 33 files / 1,932,660 bytes were counted respectively. No contents were audited for this inventory and none were changed. |
| Root JSON/SQLite stores, uploaded images/media, `runtime/`, model/graph stores | `DATA_PRESERVE` | Data-bearing persistence or generated artifacts with operational ownership. `.dockerignore` excludes local state from the image; that is not permission to delete. |
| `docs/~$ong_dan_chi_tiet_HomeNest_User_Admin_Agents_Graph.docx` | `NEEDS_REVIEW` | An untracked Office lock/temp-looking file; not opened or deleted. Confirm ownership and whether Office still uses it. |
| `docs/architecture/` and `docs/audit/` | `KEEP` | User-requested architecture and existing audit material. The five new architecture reports are deliverables, currently untracked. |
| All other untracked source/config/test/docs files | `NEEDS_REVIEW` until owner establishes intended baseline | Many are current features and may be in-progress user work. Do not classify as disposable because Git marks them untracked. |

## 3. Local generated/environment inventory

Metadata-only counts; no browser cookies, credentials, personal database contents, or model payloads were read.

| Path | Files | Approx. bytes | Git state |
|---|---:|---:|---|
| `.browser-review/` | 2,216 | 252,993,458 | ignored |
| `.ui-review/` | 408 | 59,680,906 | ignored |
| `.tools/` | 2,824 | 163,102,871 | ignored |
| `.pytest_cache/` | 0 | 0 | ignored |
| `.venv/` | 21,348 | 677,227,645 | ignored |
| `venv/` | 18,511 | 615,078,514 | ignored |
| `frontend/node_modules/` | 17,841 | 138,065,427 | ignored by `frontend/.gitignore` |
| `frontend/dist/` | 3 | 232,482 | ignored by `frontend/.gitignore` |
| `__pycache__/` | 100 | 2,320,502 | ignored |
| `runtime/` | 155 | 89,766,422 | ignored; preserve |
| `artifacts/` | 33 | 1,932,660 | ignored; preserve |

The ignore rules exist in `.gitignore` and `frontend/.gitignore` for these paths. No ignore-rule change is proposed: the current rules already distinguish local environments, browser/review folders, runtime, artifacts, and frontend build outputs.

## 4. File/package inventory rules

- **Root Python modules:** classify as `KEEP` by default until call-site, dynamic import, test, CLI, Docker, and data ownership checks are complete. There are 100 root `.py` files in this current filesystem.
- **Domain package files:** `KEEP` for the current packages and their entrypoints; per-package dependency maps are in [`CURRENT_DEPENDENCY_MAP.md`](./CURRENT_DEPENDENCY_MAP.md).
- **Tests:** 144 Python test modules across `tests/` (116) and `tests/pipeline/` (28). `KEEP`; test-only references are still references.
- **Requirements and deployment files:** `KEEP`; the app has separate HomeNest API/Streamlit compose, pipeline Compose, shared-data Compose, root Docker, and React Docker contexts.
- **Migrations and schemas:** `KEEP`; never infer unused from the absence of a local PostgreSQL service.
- No application source, deployment configuration, data, model, or runtime file is approved for deletion. Five confirmed non-runtime artifacts were removed under the owner's explicit request; see section 6. No source move, merge, or archive was performed.

## 5. Safe future cleanup gates

1. Establish a clean owner-approved baseline or isolate the in-progress changes in a separate worktree/branch before structural edits.
2. For every candidate, search Python imports, `importlib`/`runpy`, route registration, Streamlit page keys, test fixtures, CLI/entrypoints, Docker build contexts, docs/runbooks, and runtime file paths.
3. Check environment ownership and selected launcher before cleaning a virtual environment.
4. Preserve runtime/database/media/model/graph state; handle any retention or backup change as a separate approved data operation.
5. Delete only individually approved, resolved paths; never bulk-delete by name or glob.
6. Record before/after status and the focused regression results. If runtime references are ambiguous, retain the file.

## 6. Cleanup completed (2026-11-21)

| Removed path | Evidence |
|---|---|
| `docker` | Empty tracked file; no code or deployment configuration consumed this path. The actual container configuration remains in `Dockerfile`, `compose.yaml`, and `docker-compose.yml`. |
| `fasdas` | Tracked file contained only an old ANSI-colored Git diff summary; no runtime or test dependency. It was mentioned only in the retained historical snapshot. |
| `test_app_refresh.log` | Tracked output from an October 2026 test run; no app or test consumer. It was mentioned only in the retained historical snapshot. |
| `tree.txt` | Untracked, 7 MB generated filesystem-tree snapshot; no consumer/reference and readily regenerable. |
| Root `package-lock.json` | Untracked empty lockfile with no root `package.json`; the active React package and lockfile remain under `frontend/`. |

The historical `PROJECT_FULL_CONTEXT_FOR_REPORT.txt` was retained because `README.md` and other project documentation link to it. Databases, environments, browser/review folders, runtime state, model artifacts, and frontend build outputs were not touched.
