# HomeNest Phase R1 Handoff

**Handoff date:** 2026-11-20  
**Status:** R1 foundation complete; real-data onboarding and full acceptance remain blocked.

## Completed

1. Inspected public source metadata and exact pinned revisions.
2. Read the actual raw Parquet footers for all ten listing shards using HTTP byte ranges, without downloading listing rows or committing any dataset.
3. Read the complete public crosswalk CSV in memory for schema and aggregate checks; no copy was saved to HomeNest.
4. Implemented the standalone, provenance-preserving [`address_normalization.py`](../../homenest/listings/address_normalization.py) and conservative [`model_eligibility.py`](../../homenest/valuation/model_eligibility.py).
5. Added isolated tests and verified **17 passed, 10 subtests passed**; the R1 suite plus existing address-catalog regressions passed **25 tests and 29 subtests**.
6. Created the source, permission, schema, crosswalk, model compatibility, and normalization reports in `docs/real_data/`.

## Blocking evidence

- The listing dataset declares CC BY-NC 4.0 and is attributed to TiniX AI, but per-record source IDs/URLs are absent and ownership/redistribution rights for the underlying scraped ads are not established. Do not display or train on the records before approval.
- Raw `price` is `string`, despite the card/viewer/statistics describing it as numeric. No transaction type, source ID/URL, coordinates, or verification field exists in the schema.
- The source-reported extrema include `price = 0`, a maximum above VND 26 quadrillion, and `area = 82,000,000 m²`; source statistics need controlled validation and anomaly quarantine.
- The crosswalk source includes partial/split cases and no geometry; 463 old ward codes have multiple target ward codes. The community mapping is not legal proof.
- The exact number of TP.HCM records with complete administrative address was not available because the filtered statistics request failed with HTTP 500. The verified source statistic is 1,357,526 total TP.HCM rows, not the complete-address subset.
- No production listing rows were normalized or adjudicated; no record is approved for valuation from this R1 run.

## Phase R2 prerequisites

1. Obtain written permission/rights review for the listing dataset and define allowed research, training, retention, and display use. Resolve the Mendeley license separately if it is considered.
2. Obtain an approved source snapshot with stable per-record IDs, explicit sale/rent, documented price units/parsing rules, publication/observation time, and source provenance.
3. Have a legal reviewer validate the crosswalk version and applicable administrative resolutions; supplement rows with auditable reviewer, timestamp, evidence, source version, and legal references.
4. Obtain versioned old/current boundary geometry for split territories, validate SRID and accuracy, and implement a server-side spatial resolver. Coordinates must remain record points, not ward centroids.
5. Re-run a controlled schema/profile sample under an approved permission scope, independently count TP.HCM complete addresses, then report mapped, ambiguous, unresolved, invalid, and quarantined rows separately.
6. Keep imports read-only until approval. Then use an isolated staging path, backups, idempotency, rollback, and a user-approved data source; do not target the HomeNest demo or root stores.
7. Compare candidate eligibility and valuation contracts before any model experiment. A mapping success is not a model approval; do not retrain or deploy an artifact in R2 without a separate evaluation gate.

## Safe test command

From the repository root:

```powershell
$testTemp = Join-Path $env:TEMP ('homenest-r1-' + [guid]::NewGuid().ToString('N'))
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp $testTemp tests\test_r1_address_normalization.py
$testExit = $LASTEXITCODE
if (Test-Path $testTemp) { Remove-Item -LiteralPath $testTemp -Recurse -Force }
if ($testExit -ne 0) { exit $testExit }
```

No database, crawler, model training, migration, Docker operation, commit, or push was performed in R1.
