# Listing integrity and duplicate review

The Listing Integrity Agent is an Admin-only workflow for finding possible
duplicate listings, material conflicts, and incomplete or inconsistent records.
It preserves source listings and presents deterministic evidence for a human
decision; it does not determine fraud, ownership, or whether an advertised price
is true.

## Open and run a review

In the Streamlit app, sign in as an Admin and open **Duyệt & rà soát → Rà soát
tin đăng**. The group queue, pair-by-pair evidence, market references and group
decision now share one dossier; see [the unified workflow](UNIFIED_LISTING_REVIEW.md).
Catalog screening is always enabled while the API is running. A
background monitor checks every 15 seconds, reuses successful results for the
same source/policy/day, and retries failed scans. It runs even when the Admin
page is closed. Select a source:

- **Tin trong HomeNest (`catalog`)** — the current local property catalog.
- **Module dữ liệu MongoDB (`pipeline`)** — the configured training pipeline
  source.
- **HomeNest + module dữ liệu (`combined`)** — both sources in a separate
  snapshot.
- **Bộ tình huống kiểm thử (`sample`)** — isolated fictional records with
  scenario expectations and negative controls; never public or training data.

The catalog is scanned automatically. Use **Quét lại ngay** to request a fresh
bounded scan, or select a supplementary source for analysis. Active scan results
refresh automatically. Reads,
filters, details, decisions, audit history, and export stay scoped to the
selected snapshot. If the source changes, new evidence must finish scanning
before the Admin can make a decision. A stale snapshot cannot be mutated.

The scan is deterministic and local: it does not call an LLM, map provider, or
paid external API. It uses normalized URLs, numbered addresses, apartment
identifiers, compatible listing fields, image references, and supporting text
signals. Price is not identity evidence. Similarity scores are rule scores, not
probabilities. Reused contact or images do not establish ownership or
duplication. The workflow does not infer alley depth/width, flood risk, apartment
view, or other unavailable facts from coordinates.

## Admin decisions and training policy

The Admin records a reason, confirms the review, and chooses an action. Source
records are never merged, deleted, or overwritten; review state and append-only
audit entries are stored separately in SQLite. A review is bound to the current
group fingerprint and review version, and repeated submissions use an
idempotency key.

Every group remains out of training until it has a current Admin disposition:

- **Link as duplicate** excludes all references and can release only the
  selected canonical listing. Every training-critical conflict must be
  explicitly confirmed as resolved. The note records the Admin's explanation;
  the system does not validate attached evidence or claim causal truth.
- **Mark as not duplicate** releases members only if each independently passes
  the normal candidate checks. This is an Admin decision, not an automatic
  conclusion.
- **Exclude from training**, **request verification**, **manual review**, or
  **keep a provisional canonical** do not release an unresolved group.

The training gate recomputes the scan from source records, ignores
user-supplied `integrity_*` claims, checks the saved algorithm/policy and group
fingerprints, and requires the persisted review state to match the current
group. Partial or truncated scans fail closed. It does not change original
records.

`RealEstatePriceModel.train()` applies this gate, so the automated and manual
model trainers that use it cannot bypass screening. `evaluate_feature_variants`
and `evaluate_micro_location_variants` also use only eligible records. The
explicit micro-location evaluation/candidate CLI applies the same screening;
its default read-only audit does not fit a model.
Mongo-backed trainers consume no more than 5,001 rows per attempt; the extra
row detects truncation and prevents that partial input from being trained.
`processing/export_training_dataset.py` screens exports and writes an aggregate
report to `artifacts/training_dataset_integrity_report.json` by default; use
`--integrity-report PATH` to choose another report location.

Training and feature evaluation use a grouped holdout. Stable property
identifiers are kept together. When every record has explicit precise
coordinates (`coordinate_accuracy_m <= 30` or a supported precise
`coordinate_precision`), nearby records are grouped in 0.02-degree cells and a
300 m buffer removes adjacent train examples around the test set. Otherwise,
the split falls back to property/listing groups and reports that spatial
validation was unavailable. The split is not a temporal validation.

## API

All routes require an authenticated Admin and use the `/api/v1/admin/duplicates`
prefix:

| Method and route | Purpose |
| --- | --- |
| `GET /summary?source=...` | Source-specific scan summary and freshness |
| `GET /groups?source=...` | Filtered/paginated review queue |
| `GET /groups/{group_id}?source=...` | Group evidence and current review state |
| `POST /scan` | Queue a scan; JSON body accepts `source` and `force` |
| `GET /jobs/{job_id}` | Background scan status |
| `POST /groups/{group_id}/review?source=...` | Record an Admin disposition and resolved conflict codes |
| `GET /audit-logs?source=...` | Source-scoped decision history |
| `POST /actions/{action_id}/revert?source=...` | Revert the latest eligible action with a reason |
| `GET /export?source=...` | Export a privacy-filtered integrity report |

Supported `source` values are `catalog`, `pipeline`, and `combined`. Review
requests include the expected group fingerprint and review version; stale writes
return a conflict instead of silently applying to newer evidence.

The standalone integrity SQLite file defaults to
`<HOMENEST_DATA_DIR>/listing_integrity.sqlite3`, or the directory next to the
existing storage file when `HOMENEST_DATA_DIR` is unset. Set
`HOMENEST_INTEGRITY_DB` to override the file location. Existing listing
collections/files are not migrated or rewritten.

## Limits and validation

The analysis engine considers at most 500 records and 500 groups per snapshot,
with an input-consumption cap of 5,000. The pipeline scanner currently loads at
most 500 records. A capped scan is marked incomplete and cannot release
training data. The gate reports eligible/excluded counts and exclusion reasons;
it does not report valuation-quality metrics.

Run focused tests from the repository root:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests\test_listing_integrity_ui.py tests\test_listing_integrity_guard.py tests\test_listing_integrity_store.py
```

No real-data model comparison is claimed by this module. Price-model metrics are
available only after enough complete, eligible real records remain. Do not
promote a candidate model based on synthetic test fixtures or integrity scores.
