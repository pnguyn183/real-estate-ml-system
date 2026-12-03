# HomeNest R2 Handoff

**Date:** 2026-11-20  
**Status:** Safe ingestion foundation implemented; real-data use blocked.

## Implemented

- Versioned external listing and batch contracts with source/revision,
  checksum, privacy exclusions, sale-only classification, and safe
  batch/record identity.
- Local-only, bounded Parquet importer with rights-manifest/schema gates,
  dry-run default, loopback-only TEST publishing, acknowledged Kafka delivery,
  resume/replay checkpoint, and partial/completed batch events.
- Separate external Mongo collections and additive PostgreSQL migration for
  source/batch/record/history/quarantine/duplicate-candidate/invalid-event
  ledgers.
- R1 address normalization and conservative per-engine eligibility in a
  separate external processing path.
- Consumer routing that bypasses legacy listing/ML collections, persists
  before committing offsets, and hash-audits malformed external messages
  without storing their raw bytes in the legacy DLQ.
- Synthetic-only tests for importer gates, fingerprints, replay, batch
  progression, database adapter contracts, and consumer routing.

## Blockers and non-claims

- No written permission for underlying scraped listings; no public display,
  valuation, or model-training use is authorized.
- The pinned source has no explicit transaction field, per-record source
  identity, coordinates, or verified price units. The importer refuses its
  schema before row iteration.
- No real rows were downloaded, processed, published, persisted, reconciled,
  or model-tested. No database or Kafka services were touched, and migration 4
  was not applied.
- No Admin/API review screen, user listing flow, production valuation
  integration, cross-source duplicate matcher, or real-data E2E proof was
  delivered.
- R2 is **not** `REAL_DATA_E2E_VERIFIED`.

## Validation

Focused synthetic/regression suite: **122 passed, 10 subtests passed, 7
integration tests skipped**. The skipped tests require an opt-in isolated
PostgreSQL/Neo4j environment. `git diff --check` passed. Pylance reports no
type diagnostics in the new contract, store, repository, or test modules;
its current selected Python is the global 3.14 interpreter and reports
`confluent_kafka`, `pymongo`, `prometheus_client`, and `psycopg` unresolved in
the importer/consumer. The `.venv` package inventory contains these modules,
and the focused tests ran successfully under that interpreter.

## Next gates

1. Obtain written rights approval and a legally reviewed retention/display/
   training policy.
2. Obtain a pinned source revision with explicit transaction type, trustworthy
   source identity, price units, and sufficient provenance.
3. Validate administrative mapping evidence; do not infer split territories
   without verified geometry and coordinates.
4. Provision or identify isolated loopback Kafka, Mongo, and PostgreSQL TEST
   services; verify the TEST environment marker.
5. Apply migration 4 only to TEST, then run Kafka-to-Mongo/PostgreSQL
   readback, replay/idempotency, quarantine, and offset checks.
6. Keep all external records outside user listings, valuation, and ML until
   separate product, legal, data-quality, and model acceptance gates pass.

See [`R2_PIPELINE_RUNBOOK.md`](R2_PIPELINE_RUNBOOK.md) for conditional TEST
commands and [`R2_REAL_IMPORT_RESULTS.md`](R2_REAL_IMPORT_RESULTS.md) for the
observed import disposition.
