# HomeNest R2 Reconciliation Report

**Review date:** 2026-11-20  
**Result:** No real batch exists to reconcile.

## Available reconciliation keys

- Source identity is pinned by dataset ID and revision.
- Snapshot identity is a SHA-256 manifest over sorted local Parquet shard
  names, sizes, and content hashes.
- A record fingerprint hashes allowlisted non-personal listing fields plus
  the snapshot-global row offset. The row offset distinguishes otherwise
  identical rows within one checksum-pinned snapshot.
- Event IDs and database upserts are deterministic for the same source,
  revision, fingerprint, and batch. Batch replay gets a new batch ID and
  records `replay_of_batch_id`.
- Kafka and persistence progress can be compared using the batch event counts,
  source-record ledger, per-batch link table, and external offset checkpoint.

These keys do **not** establish publisher identity or cross-source
property-level deduplication. No automatic duplicate decision is made.
`external_duplicate_candidates` is only a schema for later review; R2 does not
populate or adjudicate it.

## Required counters for a future approved batch

Reconcile source rows examined against emitted listing events, filtered
categories, persisted records, per-batch record links, quarantine rows, invalid
event digests, and Kafka offsets. Explain any difference between published and
persisted counts; do not treat retries as new source rows. The batch status
must remain partial until resume reaches the snapshot end and publishes a
completed event.

## Current counts

| Reconciliation measure | Current result |
|---|---:|
| Real batch IDs | 0 |
| Real rows read / events emitted | 0 / 0 |
| Real records persisted / quarantined | 0 / 0 |
| Real duplicates confirmed | 0 |
| Unresolved records from a real batch | Not measured |

Zero activity is not a finding that the dataset contains zero unresolved or
duplicate records. No real batch was imported, and no reconciliation query was
run against a database.
