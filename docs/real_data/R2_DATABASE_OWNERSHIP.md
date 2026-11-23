# HomeNest R2 Database Ownership

**Review date:** 2026-11-20  
**Migration state:** Added to source; not applied.

## Ownership boundaries

| Store | R2 responsibility | Isolation |
|---|---|---|
| Kafka `real_estate_raw` | Transport external listing and import-batch events through the existing pipeline | External publisher accepts only explicit TEST settings and loopback brokers |
| Mongo external database | Immutable source envelope, derived record, quarantine, batch ledger, invalid-event digest, external offset checkpoint | Must be `homenest_external_test` at loopback port `27018`; distinct from the existing real and stress databases |
| Shared PostgreSQL | Approved source registry, batch and source-record ledger, processing history, quarantine, duplicate-candidate workflow, invalid-event audit | `shared_data` configuration restricts TEST to loopback port `55433` and `homenest_test` |
| Existing `real_estate_db` Mongo collections | Existing raw listings, training features, and legacy DLQ | External records are routed around these collections |
| User-owned `listings` / shared domain entities | No R2 writes | External records have no owner and are not promoted to user listings |

Mongo collection creation and unique idempotency indexes are defined in
[`external_data_store.py`](../../processing/external_data_store.py). PostgreSQL
ownership is implemented in
[`external_data.py`](../../shared_data/external_data.py). Migration
[`0004_external_source_ingestion.sql`](../../shared_data/migrations/0004_external_source_ingestion.sql)
creates separate `external_*` tables; it does not alter `listings` or assign
owners. The common TEST/Development endpoint guards are in
[`config.py`](../../shared_data/config.py).

## Write and replay behavior

The consumer writes the external Mongo and PostgreSQL representations before
committing the Kafka offset. Both adapters use source/dataset/revision/internal
fingerprint keys or batch IDs for idempotent upserts. Replayed batch counts
cannot decrease, and completed batches cannot regress to partial/started.
Malformed external payloads persist only a payload digest, event identity,
Kafka position, and safe error code.

## Current database impact

- Migration 4 was not applied.
- No Kafka, Mongo, PostgreSQL, or graph service was started or queried.
- No Mongo collection/index was created and no record was written.
- No external record was copied into existing user listing or ML collections.

The schema includes duplicate-candidate and quarantine tables, but no
Admin/API read-write workflow for those tables is implemented in R2. Their
presence is not evidence that moderation or reconciliation works end to end.
