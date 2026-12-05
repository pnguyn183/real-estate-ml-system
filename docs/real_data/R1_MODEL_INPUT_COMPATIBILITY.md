# R1 Model Input Compatibility

**Review date:** 2026-11-20  
**Scope:** Source/code contract inspection only. No model was trained, loaded, or changed.

## Existing engine contracts

| Engine | Required inputs / location contract | Samples, duplicates, and time | Compatibility with candidate dataset |
|---|---|---|---|
| Basic comparable median (`estimator.estimate`) | Positive `area`; exact `location` text; `type`; `status == "Bán"`. Uses asking `price / area`; it does not use administrative codes or coordinates. | Returns insufficient data when no comps. Deduplicates by normalized title, price, area, and contact. No explicit age cut-off in this estimator. | **Not eligible now.** Candidate schema lacks explicit sale/rent and stable source identity; published address text cannot be treated as a verified current code. |
| Customer Portal basic valuation (`customer_portal/services/valuation.py`) | Same basic fields; when a listing ID is supplied, current address validation is required before using the listing as the subject. | Uses the existing public catalog and visibility behavior; do not change this contract in R1. | **Not eligible now** for the same missing transaction/provenance and address-verification reasons. |
| Micro-location comparable engine (`micro_location_engine.py`) | Property type, area, transaction and rental period; current province/ward codes or an explicit location; optional verified micro-features. Coordinates alone do not prove accessibility or local conditions. | `MIN_MICRO_SAMPLES = 3` independent, verified, context-matching samples. The engine enforces recency using `MAX_SAMPLE_AGE_DAYS`, duplicate checks, transaction/period matching, and feature evidence. | **Not eligible now.** Transaction, coordinates, source identity, and verified micro-feature provenance are absent. A current ward mapping alone is insufficient. |
| Optional validated micro-location ML (`modeling/micro_location_model.py`) | Validated model manifest; area, property type, transaction, province, latitude/longitude, model-required micro-features, and matching model cohort/coverage. | Runtime rejects missing required features, unsupported cohorts, area/coordinate out-of-range values, or dependency mismatch. Artifact version is manifest-bound; R1 did not inspect or alter artifacts. | **Not eligible now.** The source has no coordinate columns, explicit transaction, per-record source ID, or verified micro-feature evidence. |
| Price prediction ML (`modeling/price_model.py`) | Target `price_vnd`; model features include area, bedroom/bathroom/floor counts, frontage/road width, property type, direction, legal, listing type, province/district/ward slugs, project hint, optional coordinates/grid, and enriched text. | `DEFAULT_MIN_TRAINING_RECORDS = 200`; training also uses integrity/anomaly filtering and leakage-aware validation paths. Current feature names do not consume administrative codes directly. | **Research-only schema adapter candidate.** Price is a string in all raw Parquet footers; `listing_type`/transaction is absent; the source has no current location codes or coordinates. Do not train or reuse current artifacts. |
| GIS / geographic feature enrichment (`processing/feature_engineering.py`) | Valid coordinate pair for `latitude`, `longitude`, and `geo_grid_2dp`. | Coordinates are range-checked; the module explicitly does not infer a point from district text. No verified road-network, flood, or elevation source is present in this path. | **Not eligible for spatial features.** The candidate schema contains no coordinate columns; the card's EPSG:4326 statement does not supply a point. |

## Conservative executable gate

[`model_eligibility.py`](../../homenest/valuation/model_eligibility.py) implements a record-level precheck for those existing contracts. In addition to basic engine fields, R1 real-data candidates require:

- a successful current-address normalization status and valid current code pair;
- explicit transaction type, positive price, and area;
- stable record identity and `source_verification_status == "verified"`;
- approved source permission and no duplicate marker;
- for micro/GIS features, verified coordinate provenance and the required engine-specific evidence.

The gate is a conservative screening helper, not a replacement for engine validation, model manifests, sample-selection rules, or training review. No source record in the candidate dataset was evaluated by the gate.

## R1 recommendation

Keep all models and artifacts unchanged. Before a model experiment, obtain rights approval, source IDs, explicit sale/rent, parseable price values, current address evidence, a duplicate policy, and a time-aware validation plan. Micro-location or GIS use additionally requires independently verified coordinates and supported feature evidence.
