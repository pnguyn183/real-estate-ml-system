# HomeNest Final Completion Status

**Review date:** 2026-11-20  
**Branch observed:** `streamlit`  
Historical completion report from before the React-to-Streamlit migration; its frontend-scope statements do not describe the current UI.
**Overall real-data status:** **BLOCKED** — no source rows were imported or verified.  
**E2E claim:** `REAL_DATA_E2E_VERIFIED` is **not** claimed.  
**ML claim:** `ML_READY` is **not** claimed.

This is a scoped completion report based on the R1/R2 handoffs and the directly related importer, classifier, pipeline, shared-data, customer API, and valuation code. It is not a full-project certification. The repository already had extensive unrelated uncommitted changes; they were preserved. No commit, push, reset, repository/data cleanup, container start, migration, database connection, model training, or real-data import occurred. Temporary pytest directories were removed. The Docker Compose command selected in the editor was not run.

## A. Real data and rights

### Source examined

The source metadata reviewed is [`vduydong/vietnam-real-estates-2`](https://huggingface.co/datasets/vduydong/vietnam-real-estates-2), revision `0f1e5586850507e2a1d0ce6d069424d8e6ffd263`. Its card states CC BY-NC 4.0, identifies the repository as a duplicate of `tinixai/vietnam-real-estates`, and credits TiniX AI with collection/processing. No independent chain-of-title or source-platform permission for every underlying advertisement/database record was found. The known schema has no stable source ID/URL.

| Scope | Current status | Evidence / restriction |
|---|---|---|
| `INTERNAL_SCHEMA_INSPECTION` | `LIMITED_AUDIT_ONLY` | Public metadata and R1 raw-footer schema profile; not a grant to reuse listing content. |
| `ACADEMIC_ANALYSIS` | `BLOCKED_EXTERNAL_APPROVAL` | Obtain written rights to the underlying ad text/database, local sample access, privacy review, and retention conditions. |
| `DERIVED_TRAINING_DATASET` | `BLOCKED_EXTERNAL_APPROVAL` | Obtain explicit permission to create/retain labeled or feature datasets and define access/redistribution limits. |
| `MODEL_TRAINING` | `BLOCKED_EXTERNAL_APPROVAL` | Obtain explicit training/derived-model permission and separate retention, privacy, and release decisions. |
| `AGGREGATE_PUBLICATION` | `BLOCKED_EXTERNAL_APPROVAL` | First establish analysis rights; then review privacy, small-cell, attribution, and methodology. |
| `PUBLIC_LISTING_DISPLAY` | `BLOCKED_EXTERNAL_APPROVAL` | No verified public display/redistribution rights or privacy review. |
| `PUBLIC_IMAGE_DISPLAY` | `BLOCKED_EXTERNAL_APPROVAL` | No image field or image-level provenance/permission is available. |

The reviewed public page response contained viewer-preview material, which was not copied into the repository, classified, or used to produce row-level results. No separate dataset download, scan, or real-row classification was performed. See [R2_RIGHTS_RESOLUTION.md](../real_data/R2_RIGHTS_RESOLUTION.md) for per-scope evidence and a ready-to-send permission request.

### Import results

- Real rows read/imported/classified: **0**.
- Real SALE/RENT/AMBIGUOUS/UNKNOWN counts: **not available**.
- Real records quarantined or reconciled: **not available**; none were processed.
- Real records approved for valuation: **0 in this workflow**.
- No Kafka, MongoDB, PostgreSQL, Neo4j, or production connection was opened.

The R1 footer profile records 3,500,744 source rows as metadata, not imported rows. Raw `price` is string despite the card/viewer describing it as numeric; the source has no transaction type, stable record identity, coordinates, or verification marker. These gaps remain. See [R1_DATA_SCHEMA_PROFILE.md](../real_data/R1_DATA_SCHEMA_PROFILE.md) and [R2_REAL_IMPORT_RESULTS.md](../real_data/R2_REAL_IMPORT_RESULTS.md).

## B. Transaction classifier and independent benchmark

- **IMPLEMENTED:** the conservative classifier separates source labels, text inference, and the combined decision; records short evidence spans and review status; and abstains on ambiguous/unknown text. It never uses price, area, property type, date, or location to infer transaction type.
- **TESTED_WITH_FIXTURES:** the 18 authored synthetic cases currently match their expected combined labels (4 SALE, 4 RENT, 7 AMBIGUOUS, 3 UNKNOWN). They are not independent human labels and do not establish precision or recall.
- **BENCHMARK_PENDING:** added a rights-gated local annotation workflow: [`processing/transaction_annotation.py`](../../processing/transaction_annotation.py) and [`scripts/transaction_annotations.py`](../../scripts/transaction_annotations.py). It requires a scope-specific approval manifest, externally stored redacted JSONL, separate reviewer packets, distinct reviewer IDs, disagreement adjudication, immutable versioned output, and hash-checked evaluation. It rejects likely phone/email text and does not fetch or label data itself. The tool cannot prove that reviewer IDs represent different people; the coordinator must do that.
- No real sample or approved rights manifest was supplied, so the workflow has only been exercised with isolated synthetic fixtures.
- The proposed 200–300 record sample is a pilot only. The current policy requires at least 200 SALE and 200 RENT cases, hence at least 400 held-out labels total (likely more to cover ambiguous cases).

See [R2_TRANSACTION_CLASSIFIER_DESIGN.md](../real_data/R2_TRANSACTION_CLASSIFIER_DESIGN.md) and [R2_TRANSACTION_CLASSIFICATION_EVALUATION.md](../real_data/R2_TRANSACTION_CLASSIFICATION_EVALUATION.md). No source-derived metrics or `POLICY_APPROVED_HEURISTIC` approval exists.

## C. Kafka pipeline

- Existing path: bounded Parquet importer → `real_estate_raw` → `processing/kafka_to_mongo.py` consumer → external Mongo store and PostgreSQL TEST ledger.
- The importer gates publishing on source approval, caller-supplied snapshot, TEST target, and loopback Kafka. The consumer additionally requires its explicit external-ingestion flag, a separate Mongo database, and TEST Kafka configuration.
- Producer acknowledgement/checkpoint and consumer retry/commit paths are present. Persistence uses separate Mongo and PostgreSQL operations with idempotent boundaries; they are not one atomic cross-database transaction. No exactly-once end-to-end guarantee is made.
- Invalid-event audit, review/quarantine, and offset metadata exist in code/schema; live poison-message handling, replay, retries, and cross-store reconciliation were **not tested**.
- Published/consumed events: **0**. E2E TEST: **NOT RUN**.

The pipeline is not enabled. No Docker services were started, and no integration tests requiring live PostgreSQL/Neo4j/Kafka/Mongo were run.

## D. Database status and Admin read adapter

- Migration `0004_external_source_ingestion.sql` defines source, batch, external record, processing history, quarantine, duplicate-candidate, and invalid-event tables. **No migration was run.**
- Existing writers persist external records separately from canonical `properties`/`listings`; no real listing has been promoted into the canonical user catalogue. No live row, ownership, or readback evidence exists.
- Added `ExternalDataRepository.read_admin_status()` and Admin-only `GET /api/v1/admin/external-data/status`. It runs SELECT-only reads for source and batch metadata, returns no listing records, and is restricted by the repository to the isolated shared-data TEST target. It does not fall back to demo/root JSON.
- **TESTED_WITH_FIXTURES:** mocked SELECTs, authorization, route registration, invalid limit, and non-TEST rejection passed. No live database was contacted; this is not a deployed UI or database verification.

The scope is limited to source/batch status. Address-review resolution, duplicate adjudication, canonical promotion, and full Admin UI workflows are not verified for external records.

## E. User/Admin and valuation coverage

| Feature | Role | Current source / implementation | Test evidence in this run | Real-data verification |
|---|---|---|---|---|
| Listing search and filters | User | `customer_portal/api.py`; defaults to legacy storage. Optional PostgreSQL backend is TEST-only and queries canonical `listings`, not external-ingestion tables. | No customer API tests run in this completion batch. | `NOT_TESTED`; external records are not visible through this search. |
| Listing detail / My Listings | User | Customer routes use the existing property store/catalog and owner checks. | No User journey tests run in this completion batch. | `NOT_TESTED`; no external listing ownership or display authorization. |
| Valuation preview/history | User | `customer_portal/services/valuation.py`, `estimator.py`, `CustomerStore`; input comparables come from the existing public catalogue. | Classifier/R1/R2-related tests only; no valuation journey/regression suite run here. | `BLOCKED_MISSING_REAL_COMPARABLES`; no external-data read adapter feeds valuation. |
| Account and listing administration | Admin | Existing routes/services in `api.py`, account store, listing review; no refactor or auth-flow changes made. | Existing tests were not run in this batch. | `NOT_TESTED` against real listings. |
| External source/import status | Admin | New `GET /api/v1/admin/external-data/status`; source/batch metadata only, TEST DB only. | Mocked repository and direct route/auth tests passed. | `TESTED_WITH_FIXTURES`; no DB rows/readback. |
| Address normalization and model eligibility | Pipeline/Admin review | `address_normalization.py`, `model_eligibility.py`, `processing/real_data_pipeline.py`; unresolved records remain in review/quarantine. | R1 address tests and R2 synthetic pipeline tests passed. | `NOT_TESTED_WITH_REAL_RECORDS`; no mapped/unresolved source counts. |
| Map and micro-location valuation | User/Admin | Existing code requires suitable address/coordinate evidence; source schema lacks coordinates and coordinate provenance. | Not run in this batch. | `BLOCKED_MISSING_VERIFIED_LOCATION_DATA`. |
| ML training/model release | Admin/ML | Existing model code/artifacts retained; eligibility checks require verified source, stable identity, permission, canonical address, valid price, and non-duplicate status. | No training or artifact promotion run. | `MODEL_NOT_READY`; no eligible real training candidates or independent metrics. |

The React and Streamlit interfaces were not modified. No User/Admin flow was switched to the external tables; this prevents accidental demo/root fallback and unapproved public display.

## F. Valuation and ML conclusion

- No usable real comparables were established. Asking prices are not verified completed-sale prices.
- Source price text has no approved currency/scale parser; missing stable IDs/URLs, verified transaction labels, coordinates, and row-level provenance prevent eligibility.
- The conservative model eligibility gate prevents unverified data from being counted as approved training data. No model was trained, no artifact was replaced, and no MAE/RMSE/R² is available from real data.
- Do not describe the current output as a real-market valuation model. Any asking-price target would need to be described as asking-price estimation, not completed-transaction valuation.

## G. Test results and environment

Latest focused safe command (Windows PowerShell; project `.venv`):

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp $testTemp `
  tests\test_transaction_type_classifier.py `
  tests\test_transaction_annotation.py `
  tests\test_r2_external_ingestion.py `
  tests\test_r1_address_normalization.py `
  tests\test_shared_data_config.py `
  tests\test_shared_data_repository.py `
  tests\test_external_data_admin_status.py
```

**Result:** `70 passed, 10 subtests passed`; no failures. Annotation and database read tests used only synthetic fixtures or mocked connections. This result is separate from the historical R2 run (`122 passed, 10 subtests passed, 7 integration tests skipped`) and is not added to it.

- Pylance syntax checks: no syntax errors in the changed Python files. The new Admin route and annotation tests have no Pylance diagnostics. The Pylance-selected global Python 3.14 environment does not resolve `confluent_kafka`, although `requirements-pipeline.txt` declares `confluent-kafka>=2.6,<3`; no global or project dependencies were installed.
- VS Code should select the project interpreter `C:\Users\ADMIN\Downloads\gd_Streamlit\.venv\Scripts\python.exe` rather than the global Python 3.14 interpreter when checking pipeline imports.
- `git diff --check`: passed; Git emitted only line-ending conversion warnings in pre-existing changed files.
- Frontend build, full API/User/Admin suite, live integration tests, Docker build, Kafka service, database migration/readback, and model evaluation: **NOT RUN**.

## H. Final acceptance states and owner actions

| Acceptance label | State |
|---|---|
| `IMPLEMENTED` | Conservative classifier; optional source transaction column; rights-gated annotation/export/adjudication/freeze/evaluate tool; Admin-only TEST metadata status read. |
| `TESTED_WITH_FIXTURES` | 70 tests + 10 subtests in the listed focused suite; synthetic and mocked only. |
| `VERIFIED_WITH_REAL_DATA` | **None.** |
| `BLOCKED_EXTERNAL_APPROVAL` | Academic row analysis, real import, model training, aggregate publication, public listing/image display, and valuation use. |
| `BLOCKED_MISSING_LABELED_DATA` | Independent classifier holdout and real ML evaluation. |
| `NOT_TESTED` | Live Kafka → Mongo/PostgreSQL, replay/reconciliation, external User/Admin journeys, canonical readback, valuation against real comparables, and model metrics. |
| `READY_FOR_THESIS_SCOPE` | **Not as a real-data valuation system.** A prototype-only claim would need to explicitly separate its demo/synthetic demonstrations from all real-data findings. |

The owner must provide:

1. Written rights/provenance evidence and an explicit decision for each use scope in [R2_RIGHTS_RESOLUTION.md](../real_data/R2_RIGHTS_RESOLUTION.md).
2. A privacy/retention-approved, externally stored, redacted sample and two independent human reviewers plus a separate adjudicator. Start with a 200–300 record pilot; collect at least 200 true SALE and 200 true RENT cases for the current held-out gate.
3. Authorization and confirmed isolation details for TEST Kafka, MongoDB, and PostgreSQL before any live integration run. The selected README Compose command was deliberately not executed.
4. A separate approval for any canonical listing promotion, User display, valuation use, or model training.

`docs/handoff/R2_HANDOFF.md` was not present when checked; the current R2 state is documented in [R2_BLOCKER_RESOLUTION.md](./R2_BLOCKER_RESOLUTION.md). No missing real-data result was fabricated.
