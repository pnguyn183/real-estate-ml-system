# R2 Blocker Resolution Handoff

**Date:** 2026-11-20  
**Overall status:** Both original blockers remain unresolved for real-data ingestion. The classifier implementation is ready for synthetic regression only; dataset rights and independent evaluation are not approved.

## Blocker A — Dataset permissions

The Hugging Face card for the pinned revision states CC BY-NC 4.0, identifies the repository as duplicated from `tinixai/vietnam-real-estates`, and credits TiniX AI with collection/processing. The public license requires attribution and non-commercial use but grants only rights the licensor has authority to grant. No independent evidence proves permission to redistribute every underlying scraped listing, text, or database record. The source lacks record IDs/URLs needed to establish that provenance individually.

**Result:** Metadata/schema inspection was documented; row analysis, model training, public display, aggregate publication, and real-data ingestion have not been approved. See [R2_RIGHTS_RESOLUTION.md](../real_data/R2_RIGHTS_RESOLUTION.md).

## Blocker B — Missing transaction type

The pinned Parquet schema has no `transaction_type`. A conservative phrase-rule classifier now separates:

- `transaction_type_source`: recognized source-provided value, marked unverified;
- `transaction_type_inferred`: text-only label;
- `classification_result`: combined SALE/RENT/AMBIGUOUS/UNKNOWN decision.

Inference is review-required by default. Import event preparation requires an approved independent holdout policy; unknown, ambiguous, and unapproved inference are filtered for review instead of becoming SALE. Full implementation and limitations are in [R2_TRANSACTION_CLASSIFIER_DESIGN.md](../real_data/R2_TRANSACTION_CLASSIFIER_DESIGN.md).

**Evaluation result:** 18 synthetic functional fixtures produce a 4/4 SALE, 4/4 RENT, 7/7 AMBIGUOUS, 3/3 UNKNOWN confusion matrix. These labels are not independently reviewed or representative. No real-dataset performance metric is available. The acceptance gates are not met; see [R2_TRANSACTION_CLASSIFICATION_EVALUATION.md](../real_data/R2_TRANSACTION_CLASSIFICATION_EVALUATION.md).

## Code and verification

Implemented or updated:

- `processing/transaction_type_classifier.py` — rule engine, provenance, independent-evaluation policy checks, and confusion-matrix helper.
- `processing/transaction_annotation.py` and `scripts/transaction_annotations.py` — rights-gated external CSV packets, independent labels, disagreement/adjudication, immutable versioned benchmark, and integrity-checked evaluation. No real sample was supplied or processed.
- `processing/real_data_contract.py` — classifier integration, separate source/inferred/result fields, and event validation.
- `scraper/real_data_importer.py` — optional source transaction column, bounded classification counts, and inference-policy gate.
- `processing/real_data_pipeline.py` — review-required propagation.
- `shared_data/external_data.py` — persistence of approved classification-policy metadata and read-only source/batch status queries.
- `api.py` — Admin-only `/api/v1/admin/external-data/status`, restricted to the isolated shared-data TEST target and returning source/batch metadata only.
- `tests/test_transaction_type_classifier.py` and `tests/test_r2_external_ingestion.py` — synthetic functional/contract tests, including no-column inference holdback.
- `tests/test_transaction_annotation.py` and `tests/test_external_data_admin_status.py` — synthetic annotation/adjudication and mocked read-only/Admin authorization tests.

Focused validation: `70 passed, 10 subtests passed` across classifier, annotation, R1 normalization, R2 external-ingestion, Admin status, and safe shared-data unit tests. Repository reads were mocked; no database was accessed. Pylance syntax checks reported no syntax errors. The Pylance-selected global Python 3.14 environment could not resolve `confluent_kafka`, although `confluent-kafka>=2.6,<3` is declared in `requirements-pipeline.txt`; Kafka publishing and services were not exercised and no dependency was installed. No real rows were used. This does not constitute end-to-end verification.

## Counts and disposition

- Real source rows classified: **0**.
- Real SALE/RENT/AMBIGUOUS/UNKNOWN counts: **not available**.
- Real records quarantined: **not available**; none were imported or processed.
- Synthetic row without source `transaction_type`: dry-run classified a single synthetic “Cần bán nhà” fixture as SALE and filtered it with `inferred_transaction_policy_not_approved`. This is a gate test, not a dataset count or quarantine action.

## Conditions before Kafka real-data TEST

1. Record written rights approval for the pinned source/revision, underlying ads/database, retention, permitted research/model/display scope, and attribution.
2. Complete a rights-cleared, independently labeled held-out benchmark with >=200 SALE and >=200 RENT examples.
3. Meet the proposed minimum SALE/RENT precision (>=0.99), recall (>=0.95), and 95% Wilson precision lower bound (>=0.97); document adjudication and benchmark provenance.
4. Use the annotation CLI only with a scope-approved, privacy-reviewed manifest and an already redacted external JSONL sample; have the coordinator verify distinct human reviewers. Never label from synthetic fixtures or mark inferred labels as ground truth.
5. Obtain an authorized reviewer to approve a manifest matching the pinned source and classifier version. Keep rights and classifier approvals as separate gates. Passing one cannot override the other.
6. Use only a caller-supplied snapshot outside the repository and explicit `HOMENEST_DATA_TARGET=test` with isolated loopback Kafka. Review checkpoint/output, quarantine, and consumer reconciliation before any claim of E2E success.

## What is not verified

- No written upstream permission or license-chain evidence was obtained.
- No independent benchmark or calibrated confidence exists.
- No real-data rows were downloaded, imported, or counted.
- No Kafka, MongoDB, PostgreSQL, Neo4j, or production database integration was run.
- Do not report `REAL_DATA_E2E_VERIFIED`.
