# R1 Data Schema Profile

**Review date:** 2026-11-20  
**Dataset:** `vduydong/vietnam-real-estates-2`, revision `0f1e5586850507e2a1d0ce6d069424d8e6ffd263`

## File-level inspection

The ten raw Parquet footers were read over HTTP byte ranges; no shard was downloaded or scanned row-by-row. The footers sum to 3,500,744 rows and 1,669,244,898 bytes. Each footer reports the same columns and types:

| Column | Raw Parquet type |
|---|---|
| `name` | string |
| `description` | string |
| `property_type_name` | string |
| `province_name` | string |
| `district_name` | string |
| `ward_name` | string |
| `street_name` | string |
| `project_name` | string |
| `price` | string |
| `area` | double |
| `floor_count` | double |
| `frontage_width` | double |
| `house_depth` | double |
| `road_width` | double |
| `bedroom_count` | double |
| `bathroom_count` | double |
| `house_direction` | string |
| `balcony_direction` | string |
| `published_at` | string |

**Material schema discrepancy:** the dataset card, viewer, and dataset-server statistics describe `price` as `float64`, but all ten raw shard footers declare it as `string`. Any importer must treat the raw value as untrusted text, parse it under an explicit locale/currency rule, and quarantine parse failures. R1 did not read or parse price records.

## Aggregate statistics

The following are the Hugging Face dataset-server statistics for 3,500,744 rows, not a local scan. The full-address count is a joint statistic and cannot be derived by adding or subtracting these marginal missing counts.

| Field | Missing rows | Missing % |
|---|---:|---:|
| `name` | 0 | 0.00% |
| `description` | 0 | 0.00% |
| `property_type_name` | 0 | 0.00% |
| `province_name` | 0 | 0.00% |
| `district_name` | 101,933 | 2.91% |
| `ward_name` | 496,716 | 14.19% |
| `street_name` | 1,376,860 | 39.33% |
| `project_name` | 2,499,891 | 71.41% |
| `price` | 218,494 | 6.24% |
| `area` | 4 | <0.01% |
| `floor_count` | 2,691,982 | 76.90% |
| `frontage_width` | 1,726,424 | 49.32% |
| `house_depth` | 3,432,288 | 98.04% |
| `road_width` | 2,830,873 | 80.86% |
| `bedroom_count` | 1,600,361 | 45.71% |
| `bathroom_count` | 1,720,974 | 49.16% |
| `house_direction` | 2,414,214 | 68.96% |
| `balcony_direction` | 2,933,342 | 83.79% |
| `published_at` | 0 | 0.00% |

Other source-reported aggregates:

- TP.HCM: 1,357,526 rows (38.78%); the province-frequency statistic and publisher card agree.
- Property type counts: `Nhà` 1,575,536; `Căn hộ chung cư` 762,800; `Đất` 832,766; `Biệt thự/Nhà liền kề` 269,782; `Shophouse` 59,860.
- Numeric statistics service reports `price` min 0, median 7,300,000,000 VND, max 26,597,191,000,000,000; `area` min 1, median 80, max 82,000,000 m². These extremes require anomaly screening, and the `price` type mismatch prevents treating the statistics as a validated price profile.

## Valuation-relevant gaps

- No raw column provides a stable source listing ID, source URL, transaction type (sale/rent), explicit verification status, latitude, longitude, or coordinate accuracy.
- The publisher says the data includes both sale and rental advertisements, but the schema has no transaction field. Do not infer sale/rent from title or description for production valuation.
- The publisher's time range is June 2025–March 2026, while the province/district labels include the older 63-province administrative vocabulary. No source administrative-version field is present. Publication date alone cannot establish which address standard a record used.
- Marginal counts show incomplete district, ward, and street fields, but R1 could not establish the exact count of records with a complete address, nor the TP.HCM-specific complete-address count. The filtered aggregate API request failed with HTTP 500.
- The dataset's “WGS 84 / EPSG:4326” description is not supported by any coordinate column in the raw schema.

## R1 data disposition

No listing rows were imported, transformed, counted as normalized, or admitted to a model. R1 reports **zero records processed** and **zero records approved for valuation**; this is a workflow result, not a claim that the source contains no real listings. The dataset remains unverified at record level.
