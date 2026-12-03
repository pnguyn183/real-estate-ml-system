# HomeNest — feature refactoring progress

**Status:** Feature-based package move and documentation reorganization are complete; verification results and remaining failures are recorded below.

## 1. Implemented organization

- Moved 98 root-level Python feature modules into 15 packages under `homenest/`.
- Organized features into `admin/`, `auth/`, `common/`, `community/`, `data/`, `government_land/`, `graph/`, `integrations/`, `listings/`, `media/`, `national_price/`, `pages/`, `recommendations/`, `review/`, and `valuation/`.
- Retained six root Python files as entrypoints or deployment/compatibility tools: `api.py`, `app.py`, `web.py`, `run_local.py`, `create_account.py`, and `deployment_check.py`.
- Updated imports and test references across the Python source tree to use `homenest.*`.
- Added `homenest.paths.PROJECT_ROOT` so moved code resolves project resources independently of the current working directory.
- Kept JSON catalogs, SQLite stores, uploaded images, model artifacts, `.env` files, and runtime data in place. The storage adapter still resolves its default data directory to the project root unless `HOMENEST_DATA_DIR` is configured.
- Updated module-based subprocess calls, local launcher source watching, Docker packaging, and packaging regression tests.
- Moved the five remaining root-level guides into `docs/`, `docs/architecture/`, and `docs/audit/`; updated their inbound relative links. `README.md` remains at root as the project landing page.

### Original 98 modules by destination

The names below are the root-level feature modules relocated into their new packages.

| Destination | Relocated modules |
|---|---|
| `homenest/admin/` | `admin_accounts.py`, `admin_agent_view.py`, `admin_dashboard.py`, `admin_ui.py` |
| `homenest/auth/` | `account_settings.py`, `auth_store.py`, `browser_auth.py`, `identity.py`, `internal_auth.py`, `oidc.py`, `password_reset_api.py`, `password_reset_mail.py`, `password_reset_store.py`, `password_reset_view.py`, `registration_mail.py`, `registration_profile.py`, `registration_verification_api.py`, `registration_verification_store.py`, `registration_verification_view.py`, `session_auth.py` |
| `homenest/common/` | `csv_export.py` |
| `homenest/community/` | `feedback_activity.py`, `feedback_api.py`, `feedback_mail.py`, `feedback_store.py`, `feedback_view.py`, `forum_view.py` |
| `homenest/data/` | `storage.py` |
| `homenest/government_land/` | `government_land_api.py`, `government_land_collection.py`, `government_land_hcm.py`, `government_land_import.py`, `government_land_price.py`, `government_land_sources.py`, `government_land_store.py`, `government_land_view.py` |
| `homenest/graph/` | `graph_demo_data.py`, `graph_highlighting.py`, `graph_store.py`, `graph_vietnamese.py`, `graph_view.py`, `relationship_graph.py`, `relationship_graph_api.py`, `relationship_graph_demo.py`, `relationship_graph_service.py`, `relationship_graph_view.py` |
| `homenest/integrations/` | `api_client.py` |
| `homenest/listings/` | `address_normalization.py`, `listing_address.py`, `listing_address_view.py`, `listing_integrity_api.py`, `listing_integrity_engine.py`, `listing_integrity_service.py`, `listing_integrity_store.py`, `listing_integrity_view.py`, `listing_review.py`, `publication_duplicate_history.py`, `publication_moderation_view.py`, `publication_price_review.py`, `publication_price_view.py`, `publication_reference_store.py`, `publication_review_agent.py`, `publication_service.py`, `publication_visibility.py`, `property_map.py`, `property_map_view.py` |
| `homenest/media/` | `account_media.py`, `forum_media.py`, `image_media.py`, `listing_media.py` |
| `homenest/national_price/` | `national_price_agent.py`, `national_price_import.py`, `national_price_view.py` |
| `homenest/pages/` | `design_view.py`, `landing.py`, `services_view.py` |
| `homenest/recommendations/` | `recommendation_engine.py`, `recommendation_preferences.py`, `recommendation_view.py` |
| `homenest/review/` | `review_case_graph.py`, `review_case_view.py`, `review_explanation.py`, `review_sample_data.py`, `review_service.py`, `review_sources.py`, `review_view.py`, `unified_review.py`, `unified_review_view.py` |
| `homenest/valuation/` | `estimator.py`, `micro_location_engine.py`, `micro_location_store.py`, `micro_location_view.py`, `ml_prediction_client.py`, `ml_prediction_view.py`, `model_eligibility.py`, `prediction.py`, `valuation.py`, `valuation_view.py` |

No domain stores were merged, no data migration or seeding was run, and no commit or push was made. The worktree had substantial pre-existing changes; those were preserved.

## 2. Verification completed

| Check | Result |
|---|---|
| `compileall` for `homenest/`, `customer_portal/`, `shared_data/`, and `tests/` | **PASS** |
| `tests/test_run_local_backend.py` and `tests/test_deployment.py` | **PASS** — 16 tests and 12 subtests |
| Deployment smoke check using a temporary package subset | **PASS** — detects missing `homenest/`, `customer_portal/`, and `shared_data/` |
| Full pytest suite | **PARTIAL** — 1866 passed, 7 skipped, 4 failed; 1838 subtests |
| Recheck of two full-suite timeout cases in isolation | **PASS** — both pass when run outside the full-suite load |
| Recheck of relationship graph UI failure | **FAIL** — Admin graph page does not expose `arrow_vega_lite_chart` in AppTest |
| Recheck of scraper delivery failure | **FAIL** — implementation wraps synchronous `BufferError` in `KafkaDeliveryError`, while the test expects raw `BufferError` |
| Relative links to moved documentation | **PASS** — checked links in and to the five relocated guides |

Pytest emitted environment warnings about the installed pytest deprecation and a shared `.pytest_cache` path; they did not fail the selected checks.

## 3. Remaining issues and limits

- The two 20-second publication integration timeouts from the full run passed individually; treat them as full-suite resource/time-limit failures unless reproduced under normal isolated load.
- The graph AppTest chart assertion and scraper exception-shape test still fail in isolation. They were not changed because they are not established as consequences of moving modules; both require separate behavior decisions/fixes.
- No Docker image was built. The Dockerfile and temporary package smoke check were updated and validated, but image-build success is not claimed.
- Live PostgreSQL/PostGIS, Neo4j, Kafka, MongoDB, email, geocoder, and production-model checks were not run.
- A documentation link scan also finds pre-existing references to the removed `frontend/README.md`; those historical frontend documents were not rewritten as part of this refactor.

The worktree was already dirty before this refactor. Preserve those unrelated modifications; do not use reset/clean operations or treat the entire current diff as refactor-owned.
