# HomeNest R2 Data Quality Report

**Review date:** 2026-11-20  
**Disposition:** Real-data import blocked; no row-level quality counts.

## Source evidence

The pinned Hugging Face dataset is revision
`0f1e5586850507e2a1d0ce6d069424d8e6ffd263`. R1 inspected all ten raw Parquet
footers, which report 3,500,744 rows and 19 columns. Raw `price` is a string,
although public dataset metadata describes it as numeric. The schema contains
no explicit transaction type, stable per-row source ID/URL, coordinates,
coordinate accuracy, or verification status. See
[`R1_DATA_SCHEMA_PROFILE.md`](R1_DATA_SCHEMA_PROFILE.md).

The dataset declares CC BY-NC 4.0, but that declaration does not establish
rights in the underlying scraped listings or authorize user display, model
training, or redistribution. No written rights approval was supplied. See
[`R1_SOURCE_PERMISSION_REVIEW.md`](R1_SOURCE_PERMISSION_REVIEW.md).

## Import gates and quality handling

1. `real_data_importer.py` requires a matching approval manifest and checks the
   local Parquet schema before iterating any rows.
2. The importer requires a string `transaction_type`. The current pinned source
   lacks that column, so it is rejected before row processing; sale/rent is not
   guessed from title or description.
3. If a future approved schema passes the gate, only explicit sales in the
   target province and recognized property types are emitted. Unknown/rental
   rows are counted as filtered, not relabeled.
4. The raw price remains text with currency/scale unset. The processing path
   does not parse VND and sets `price_vnd` to null.
5. R1 normalization receives the original administrative text and no invented
   coordinates. Unverified or ambiguous addresses remain unresolved/review
   required.
6. Missing/unverified price units, invalid area, stale dates, unresolved
   addresses, or unavailable source identity prevent model eligibility;
   unverified pricing is quarantined.
7. Record fingerprints use allowlisted non-personal fields and snapshot row
   offset. They do not become source IDs or cross-source duplicate proof.

## Counts

| Measure | Real R2 import | Synthetic test fixture |
|---|---:|---:|
| Real source rows read | 0 | Not applicable |
| Real records published | 0 | Not applicable |
| Real records persisted | 0 | Not applicable |
| Real records mapped / unresolved / quarantined | Not measured | Not applicable |
| Fixture rows scanned by dry-run test | Not applicable | 5 |
| Fixture events prepared | Not applicable | 2 |
| Fixture rows filtered | Not applicable | 3 |

These are workflow/test counts, not statistics about the source dataset.
Because no real batch ran, the number of records that would be eligible,
unresolved, duplicated, or quarantined is unknown. No user-visible or
valuation-ready real-data claim is supported.

## Remaining data requirements

Written source/record rights approval; a versioned schema with explicit
transaction type; stable source identity; documented price currency/scale;
reviewable provenance; verified address crosswalk and, for split boundaries,
trusted coordinates/geometry. Model and valuation use remains separately
blocked even if ingestion permissions are later obtained.
