# R1 Source Registry

**Review date:** 2026-11-20  
**Scope:** Public-source metadata and schema inspection only. No listing rows were imported into HomeNest, a database, or a model.

## Registry

| Source | Revision / date | License stated by source | What was verified | R1 disposition |
|---|---|---|---|---|
| [Vietnam Real Estate Listings 2025-2026](https://huggingface.co/datasets/vduydong/vietnam-real-estates-2) | Dataset revision `0f1e5586850507e2a1d0ce6d069424d8e6ffd263`; last modified 2026-04-15; duplicated from `tinixai/vietnam-real-estates` | CC BY-NC 4.0 in the dataset card | 10 raw Parquet shards, 1,669,244,898 bytes total; 3,500,744 rows from the shard footers; all 10 footers have the same 19-column schema. The raw Parquet footer, not a row sample, was read using HTTP byte ranges. | Research candidate only. Do not ingest, display, or train until rights, transaction type, record identity, and quality are resolved. |
| [Vietnam Real Estate Data, Mendeley](https://data.mendeley.com/datasets/5477zhnmn2/1) | Version 1; published 2021-01-12; DOI `10.17632/5477zhnmn2.1` | The page's Licence link has no license text/value | Publisher describes 10,000 real-estate posts. No files were downloaded or inspected in R1. | Not approved for use until the data license and record schema are established. Its age also makes direct 2026 valuation use inappropriate without a time-adjustment study. |
| [Vietnam administrative units, HuyChuong](https://github.com/HuyChuong/vietnam-administrative-units/tree/17bc7dd44aa71b1aff671664c6ccb2bd21ed5e32) | Commit `17bc7dd44aa71b1aff671664c6ccb2bd21ed5e32`, committed 2026-11-02; `meta.json` says built 2026-11-02 and laws effective through 2026-09-20 | CC BY 4.0; see repository `NOTICE` | Read `data/meta.json`, `NOTICE`, and the complete 1,352,560-byte `data/xa-cu-moi.csv` in memory. The actual CSV has 10,618 rows and the documented 10-column header. No copy was retained in the repository. | Mapping evidence candidate only. The source is not an official legal ruling and has no boundary geometry for partial territories. |
| [National Statistics Office administrative catalog](https://danhmuchanhchinh.nso.gov.vn/) and [update list](https://danhmuchanhchinh.nso.gov.vn/NghiDinh.aspx) | Latest listed effective update observed: 2026-09-20 | Official government source; no separate data license assessed | The update list includes 2026 changes for Bắc Ninh, Quảng Ninh, and Đồng Nai, with the latest listed effective date 2026-09-20. | Legal source of truth for administrative-unit status; a legal reviewer must still verify any row-level crosswalk evidence. |
| Bundled HomeNest current-address catalog, [`assets/data/vn_administrative_units.json`](../../assets/data/vn_administrative_units.json) | `v5.2.0`, effective 2026-09-20; retrieved 2026-11-03 | MIT mirror data, with attribution/license retained beside the file | 34 province-level units and 3,321 commune-level units; codes are strings. The catalog is for current-address validation, not a historical old-to-new crosswalk. | Retained unchanged. R1 code uses its resolver only to validate current codes and crosswalk targets. |

## Inspection limits and evidence

- The Hugging Face dataset API reports 3,500,744 examples and 63 province labels. Its province frequency reports 1,357,526 records labeled `Hồ Chí Minh` (38.78%); this count is also stated in the dataset card.
- The publisher describes the time range as 2025-06-01 through 2026-03-31. This is a publisher claim; R1 did not scan every `published_at` value.
- The Parquet shards were not downloaded. Only file metadata and footer byte ranges were read. No listing title, description, or contact content was put into a report.
- The dataset's displayed/statistics schema and raw Parquet schema disagree for `price`; see [R1_DATA_SCHEMA_PROFILE.md](./R1_DATA_SCHEMA_PROFILE.md).
- The dataset-server filtered query for the joint TP.HCM-and-complete-address count returned HTTP 500 twice. The exact joint count is therefore not reported.
- No local/root listing, HomeNest demo, MongoDB, Kafka, PostgreSQL, Neo4j, or model-artifact data was read for source profiling. Prior audited data classifications are in [`DATA_READINESS_REPORT.md`](../audit/DATA_READINESS_REPORT.md) and [`DATABASE_AND_DATA_FLOW.md`](../audit/DATABASE_AND_DATA_FLOW.md).

## Use policy for R1

The source registry is not an approval to use the listing records. The dataset may be studied for academic research only after the rights and data-governance review documented in [R1_SOURCE_PERMISSION_REVIEW.md](./R1_SOURCE_PERMISSION_REVIEW.md). No source files or records were added to HomeNest.
