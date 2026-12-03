# Shared-data integration status

**Status:** TEST-only listing-search integration; legacy remains the default.  
**Reviewed:** 2026-11-19.  
**Not authorized:** Production reads/writes, data migration, authentication cutover, or legacy-store retirement.

## What is connected

The authenticated customer listing search route (`POST /api/v1/customer/listings/search`) supports the environment flag `HOMENEST_CUSTOMER_LISTINGS_BACKEND`:

| Value | Behavior |
|---|---|
| unset or `legacy` | Existing JSON catalog, filters, ordering, totals, pagination, and response contract. |
| `shadow` | Read the guarded PostgreSQL TEST catalog, compare page IDs and totals, log only parity/counts, and return the legacy response. |
| `postgresql` | Return the guarded PostgreSQL TEST catalog for explicit test validation. |

Any non-legacy value requires `HOMENEST_DATA_TARGET=test` and a database URL accepted by the strict loopback/name/port validator. Invalid configuration, a non-TEST target, a target-marker mismatch, or a PostgreSQL error returns HTTP 503; there is no silent fallback to legacy. Authorization and the existing public-field allowlist remain in place.

The shared query:

- Runs in a PostgreSQL `REPEATABLE READ`, `READ ONLY` transaction and verifies the database/environment marker so count and page share one snapshot.
- Requires published listings, active properties, and nonempty source provenance; excludes deleted, synthetic/demo/fixture/stress/test provenance, known synthetic URLs, hidden or unavailable records, and records without a positive integer payload ID.
- Filters transaction, rental period, property type, text, price, area, room count, province/ward administrative codes, and requested order using parameterized SQL.
- Uses stable tie-break ordering and database-side count/limit/offset pagination.
- Uses canonical database price/area and existing payload IDs; it does not convert UUIDs into customer IDs or infer administrative mappings.

Only the customer search endpoint is connected. Listing detail, owner listings, saved searches/notifications, valuations, moderation, Admin operations, scraper, Kafka, MongoDB, and Neo4j retain their existing owners and behavior.

## TEST validation

The implementation was validated with:

- Unit tests for query parameters, public/provenance predicates, pagination/order, read-only transaction setup, and API mode gating.
- Customer API compatibility and privacy tests, with the backend default unchanged.
- A disposable local PostgreSQL TEST container using `tmpfs`; the guarded fixture-only importer inserted its explicitly synthetic fixture. The search was run across default, text/type, administrative-code, price/area/room, rent-period, and sort variants; all returned zero public rows.
- Docker image build and package smoke check, including import of `api`/`customer_portal.api` and verification that `.env`, secrets, SQLite files, and `runtime/` were absent from the image.

The fixture test verifies query execution and synthetic exclusion, not parity with real listings. No root/demo records, credentials, Mongo values, Kafka offsets, or production sources were read or imported. Neo4j was not started for this test.

## Safe local use

Leave `HOMENEST_CUSTOMER_LISTINGS_BACKEND` unset for normal legacy behavior. To run the shared-data integration test, start only an isolated shared-data PostgreSQL TEST service, set `HOMENEST_DATA_TARGET=test` and a TEST URL on `127.0.0.1:55433/homenest_test`, then run:

```powershell
$env:HOMENEST_SHARED_DATA_INTEGRATION = '1'
python -m pytest -q tests/test_shared_data_integration.py -k public_listing_search_excludes_imported_synthetic_fixture
```

Do not use a root/demo/production DSN or run the fixture importer on any source outside `tests/fixtures/shared_data`. The fixture importer remains guarded by both source path and TEST target.

## Remaining gates

- Obtain owner approval and verified source-of-truth/crosswalks before any real-data rehearsal.
- Decide and verify address source/version/mapping evidence; unresolved addresses remain unresolved.
- Add approved real-data reconciliation without changing prices, models, coordinates, ownership, or moderation history.
- Validate parity against an approved, cleaned dataset before enabling even a broader shadow read.
- Keep authentication, non-listing domains, production cutover, backup/rollback, and legacy retirement out of scope until separately approved.

See [`PHASE3_ARCHITECTURE_DECISIONS.md`](./PHASE3_ARCHITECTURE_DECISIONS.md) and [`PHASE3_PROGRESS_AUDIT.md`](../audit/PHASE3_PROGRESS_AUDIT.md) for source ownership and overall completion gates.
