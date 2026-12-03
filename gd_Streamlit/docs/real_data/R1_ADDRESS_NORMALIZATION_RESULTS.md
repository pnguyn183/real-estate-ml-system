# R1 Address Normalization Results

**Review date:** 2026-11-20  
**Outcome:** Safe normalization foundation implemented; no real listing batch normalized.

## Implementation

Added:

- [`address_normalization.py`](../../homenest/listings/address_normalization.py): pure-Python service with no Streamlit session, database, network, or model dependency. It reads a caller-supplied crosswalk CSV, keeps administrative codes as strings, validates targets against the current catalog, preserves source-address/date/version/identity fields, records mapping provenance, and emits candidates without assigning canonical fields when the evidence is insufficient.
- [`model_eligibility.py`](../../homenest/valuation/model_eligibility.py): engine-specific conservative prechecks, including explicit demo/synthetic quarantine.
- [`tests/test_r1_address_normalization.py`](../../tests/test_r1_address_normalization.py): isolated fixtures only; no runtime demo or production data is used.

Supported statuses: `ALREADY_CURRENT`, `MAPPED_EXACT`, `MAPPED_SPATIAL_VERIFIED`, `AMBIGUOUS`, `REVIEW_REQUIRED`, `UNRESOLVED`, and `INVALID`.

The function is not yet wired into Kafka, scraping, FastAPI, Admin review, valuation, or model training. The community crosswalk is not shipped with the application and no database schema or current address catalog was changed. This avoids silently making unreviewed mappings operational.

## Results

| Measure | Result |
|---|---:|
| Real listing rows imported or normalized | 0 |
| Listing rows assigned a canonical ward in R1 | 0 |
| Listing rows explicitly unresolved by a production batch | Not measured; no production batch was run |
| Listing rows approved for real valuation in R1 | 0 |
| Community crosswalk rows inspected | 10,618 |
| Crosswalk rows independently verified against legal/geospatial evidence | 0 |

The crosswalk inspection found 463 old codes with multiple target ward codes, 780 rows labeled `một phần`, 130 labeled exactly `phần còn lại`, and 132 other descriptive scope values. No geometry was available. These are source-row statistics, not counts of listings that can be mapped.

## Tests and checks

- Executed with a unique, private `--basetemp` directory and cache provider disabled to avoid the shared pytest temp/cache permissions seen in the prior audit.
- Isolated R1 suite: **17 passed, 10 subtests passed**.
- R1 plus existing address-catalog regressions: **25 passed, 29 subtests passed**.
- Pylance diagnostics: no diagnostics in the two new modules or the new test file.
- Parquet metadata: all 10 raw file footers inspected using byte-range requests; no full shard or listing row was downloaded.
- Filtered joint count for TP.HCM records with complete administrative address: not available; the dataset-server filter returned HTTP 500. No derived or estimated joint count is presented.

## Safety and integration limits

- No database, Kafka, MongoDB, Neo4j, SQLite/JSON listing store, demo data, model artifact, or Docker service was changed or operated.
- No migration or backfill was executed.
- The current User address catalog remains unchanged. Existing Admin confirmation continues to use the current catalog; it is not an automated old-to-new crosswalk review path.
- The importer must not call `normalize_address` with unreviewed community rows and then treat `candidate_locations` as canonical.
- No result supports the claim that real-data coverage is ready for production valuation.
