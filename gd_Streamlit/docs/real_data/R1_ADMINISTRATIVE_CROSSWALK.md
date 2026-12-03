# R1 Administrative Crosswalk Review

**Review date:** 2026-11-20  
**Community source:** [HuyChuong/vietnam-administrative-units](https://github.com/HuyChuong/vietnam-administrative-units/tree/17bc7dd44aa71b1aff671664c6ccb2bd21ed5e32)

## Current administrative baseline

- The National Statistics Office update page lists administrative changes effective through 2026-09-20, including 2026 changes for Bắc Ninh, Quảng Ninh, and Đồng Nai.
- HomeNest's existing [`listing_address.py`](../../homenest/listings/listing_address.py) validates province/ward code parentage against the bundled `v5.2.0` catalog. The catalog contains 34 provinces and 3,321 wards, is effective 2026-09-20, and is not an old-to-new history table.
- The listing form and write path already use the current code catalog. Admin confirmation calls `confirm_listing_address` from [`app.py`](../../app.py); this is a manual current-catalog confirmation path, not a historical crosswalk review console.
- [`scripts/migrate_administrative_addresses.py`](../../scripts/migrate_administrative_addresses.py) is explicitly restricted to an isolated synthetic demo store. It is not a real-data migration tool and was not run.

## Source file inspected

Pinned source commit: `17bc7dd44aa71b1aff671664c6ccb2bd21ed5e32` (2026-11-02). `data/meta.json` reports 10,618 old-to-new rows, 34 provinces, and 3,321 current communes/wards.

The complete `data/xa-cu-moi.csv` was read in memory and its actual headers matched:

`ma_xa_cu, ten_xa_cu, quan_huyen_cu, tinh_cu, ma_xa_moi, ten_xa_moi, ma_tinh, ten_tinh, pham_vi, ten_danh_muc_cu`

Aggregate observations from that file:

| Observation | Count |
|---|---:|
| Total crosswalk rows | 10,618 |
| Exact `toàn bộ` scope label | 9,576 |
| Exact `một phần` scope label | 780 |
| Exact `phần còn lại` scope label | 130 |
| Other/descriptive scope labels | 132 |
| Rows without old ward code | 32 |
| Rows without old district | 32 |
| Rows without target commune/province code | 0 |
| Old ward codes with more than one distinct target ward code | 463 |

The source README explains that one old unit can have multiple rows for partial territories. These rows cannot safely be reduced to one target by selecting the first row or matching names. The CSV contains no polygon/geometry fields, geometry source/version/SRID, or point-in-polygon evidence.

## Safe mapping rules implemented

The standalone [`address_normalization.py`](../../homenest/listings/address_normalization.py) service:

1. Reads the published CSV header and keeps all codes as strings, including leading zeroes.
2. Validates every proposed target code and target name against the current HomeNest catalog.
3. Matches old codes only with old province context; district and ward text are additional conflict checks. Accent-insensitive name matching produces candidates only.
4. Automatically emits `MAPPED_EXACT` only for a single target supported by a full-territory row with explicit reviewer, timestamp, evidence, mapping source/version, and legal reference. The published community CSV does not supply these review fields, so loading it alone does not authorize automatic mapping.
5. Returns `AMBIGUOUS` for split targets and `REVIEW_REQUIRED` for partial or inadequately evidenced rows. It never uses publication date or fuzzy name score to assign a ward.
6. Allows `MAPPED_SPATIAL_VERIFIED` only through an injected resolver that returns a current candidate plus verified coordinates and auditable geometry source/version/SRID/accuracy evidence. No such geometry source is bundled or activated in R1.
7. Leaves `canonical_*` fields null unless the address is already valid in the current catalog or the mapping passes the required evidence gates.

The service does not seed `shared_data.administrative_location_aliases`; that schema is not a complete split-crosswalk store and no database migration or write was authorized.

## Remaining verification

- Independently verify source rows against the actual legal resolutions and the relevant pre-2025 administrative version.
- Obtain/version trusted old and current boundaries for partial changes, validate coordinate accuracy and SRID, and implement a reviewed spatial resolver before resolving split wards.
- Add an Admin review workflow with actor, timestamp, evidence, and rollback history before applying reviewed crosswalk rows to listings.
- Do not infer that a record is normalized merely because its ward name appears in this CSV.
