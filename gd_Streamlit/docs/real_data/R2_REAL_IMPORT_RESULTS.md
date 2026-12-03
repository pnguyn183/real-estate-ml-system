# HomeNest R2 Real Import Results

**Review date:** 2026-11-20  
**Status:** `BLOCKED_NOT_IMPORTED`  
**End-to-end status:** `REAL_DATA_E2E_VERIFIED` is **not** claimed.

## Actual real-data activity

| Operation | Result |
|---|---|
| Dataset download or shard read | Not performed |
| Real rows scanned | 0 |
| Real listing events prepared or published | 0 |
| Kafka / Mongo / PostgreSQL connections | Not opened |
| Migration or database write | Not performed |
| Real records normalized, reconciled, or model-tested | 0 |

No source row count or quality distribution was measured by R2. The source
metadata and file-footer figures in R1 are not R2 import results.

## Why import is blocked

1. Written permission for the scraped advertisements and their display,
   research, retention, and model-training uses is not available.
2. The pinned source revision has no `transaction_type` field. The current
   importer permits that column to be absent but requires a validated
   transaction decision before event preparation. Inferred labels remain
   blocked unless a separate held-out evaluation policy is approved; the
   current policy has no independent benchmark.
3. There is no per-row verified source ID/URL, coordinate, or verification
   status; raw price is text without a validated currency/scale.

Therefore no data was downloaded to test the importer against the real
snapshot, and no data was loaded into HomeNest.

## Synthetic validation only

The isolated synthetic fixture contains five rows. Its dry-run path prepares
two source-labeled sale events and filters three rows (one rental, one
out-of-scope province, one unsupported property type). A separate no-column
fixture infers SALE from synthetic text but is filtered with
`inferred_transaction_policy_not_approved`; it does not produce an event.
Other synthetic tests cover checkpoint resume and stale-checksum refusal,
partial batch events, hash-only malformed-event audit, separate Mongo/
PostgreSQL adapters, and consumer routing.

The earlier R2 suite passed **122 tests, 10 subtests**, with **7 integration
tests skipped** before the current blocker-resolution changes. The current
safe regression command covering classifier, annotation, R1 normalization,
R2 ingestion, shared-data config/repository, and Admin status tests passed
**70 tests and 10 subtests**. This is a separate run, not an addition to the
earlier result. Annotation and repository tests used synthetic cases/mocked
connections. No external service was started. The result does not verify
Kafka-to-database readback, replay against a live broker, or real-data
correctness.
