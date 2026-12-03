# HomeNest R2 Pipeline Runbook

**Review date:** 2026-11-20  
**Use only after legal approval and a compatible, versioned source is provided.**

## 0. Current stop condition

Do not download or import the pinned dataset now. The rights review is
incomplete and the source schema has no explicit transaction type. The current
importer will reject it before reading rows. No Kafka, Mongo, PostgreSQL,
Docker, migration, or model service was started for this handoff.

## 1. Required approvals and artifacts

Before any run, obtain written approval covering the underlying listing
records, permitted research/display/training, retention, attribution, and
redaction. Pin the exact source revision and provide a schema with explicit
sale/rent classification, documented price currency/scale, stable per-row
source identity where available, and provenance. Address mapping requires
reviewed evidence; split boundaries require verified coordinates and geometry.

The approval manifest must match the pinned source fields in
[`real_data_importer.py`](../../scraper/real_data_importer.py), set
`rights_review_status` to `approved`, contain a non-empty
`approval_reference`, and include an aware, non-future `reviewed_at` timestamp.
Store the manifest, snapshot, and checkpoint outside the repository. Do not
create a fictitious approval manifest.

## 2. Dry run after gates pass

Use an isolated local TEST broker and local snapshot paths. The endpoint must
be loopback; the code rejects non-loopback Kafka hosts.

```powershell
$snapshot = "C:\approved-data\snapshot"
$approval = "C:\approved-data\rights-approval.json"
.\.venv\Scripts\python.exe scraper\real_data_importer.py `
  --snapshot-dir $snapshot `
  --approval-manifest $approval `
  --limit 50 `
  --max-scan-rows 1000
```

Default behavior is dry-run and never downloads a dataset or publishes to
Kafka. Review the printed counts, filtered categories, snapshot checksum, and
source/revision before an operator decides whether to proceed.

## 3. Optional TEST publishing (not authorized for the current source)

Publishing requires an isolated local Kafka TEST service and an external
checkpoint path. Set only after confirming the service is the intended test
broker:

```powershell
$env:HOMENEST_DATA_TARGET = "test"
$env:KAFKA_TEST_BOOTSTRAP_SERVERS = "127.0.0.1:19092"
$checkpoint = Join-Path $env:TEMP "homenest-r2-import-checkpoint.json"
.\.venv\Scripts\python.exe scraper\real_data_importer.py `
  --snapshot-dir $snapshot `
  --approval-manifest $approval `
  --limit 50 `
  --max-scan-rows 1000 `
  --publish `
  --checkpoint $checkpoint
```

Use `--replay` only for an explicitly audited full replay. A completed
checkpoint requires replay; a changed snapshot checksum or revision is
refused. Do not place checkpoints in the repository.

## 4. Consumer TEST configuration

The external processor path defaults disabled. Enable it only against a
dedicated local TEST broker, Mongo database, and shared PostgreSQL TEST target:

```powershell
$env:HOMENEST_DATA_TARGET = "test"
$env:HOMENEST_EXTERNAL_INGESTION_ENABLED = "true"
$env:KAFKA_BOOTSTRAP_SERVERS = "127.0.0.1:19092"
$env:KAFKA_EXTERNAL_TEST_BOOTSTRAP_SERVERS = "127.0.0.1:19092"
$env:MONGO_EXTERNAL_TEST_URI = "mongodb://127.0.0.1:27018"
$env:MONGO_EXTERNAL_TEST_DB = "homenest_external_test"
```

`HOMENEST_DATABASE_URL` must pass the existing shared-data TEST guard:
loopback port `55433`, database `homenest_test`, plus the existing TEST
environment marker. The processor also needs the existing Kafka raw topic
`real_estate_raw`. Migration 4 is additive but has not been applied; do not run
it until the target is positively verified as the isolated TEST database.

After an approved test run, verify the batch and record counts in both stores,
quarantine/invalid-event counts, offset checkpoint, replay idempotency, and
that legacy `listings_raw`/`training_features` remain untouched. No live
end-to-end result should be claimed without those readback checks.
