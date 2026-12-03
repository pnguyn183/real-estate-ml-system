# Phase 3 architecture decisions

**Status:** Development/test decisions only. No production migration, write cutover, credential migration, or source merge is authorized by this document.  
**Evidence:** Current HomeNest source, shared-data schema/repository, Phase 2/3 notes, and current audit reports.  
**Reviewed:** 2026-11-19.
This decision record predates removal of the React UI; its React references are historical, while the separate ML API and data boundaries remain.

## 1. Verified decisions

| ID | Decision | Evidence / rationale | Scope |
|---|---|---|---|
| D-01 | `AccountStore` remains the authentication and credential authority. | Current API login/session path uses SQLite `AccountStore`; shared `app_users` has no password/session equivalent. | Applies until a separately reviewed auth migration. |
| D-02 | PostgreSQL is not a runtime source for existing application flows by default. | No current call site uses `SharedDataRepository`; legacy JSON/SQLite and the ML stack remain active. | Default behavior stays unchanged. |
| D-03 | Neo4j remains a derived projection of PostgreSQL outbox events, not a second write authority. | Shared-data worker is at-least-once and idempotent; canonical changes and outbox records share a transaction. | Applies to shared-data graph only. |
| D-04 | The demo graph and shared-data graph remain separate. | Demo service uses `7474/7687`; shared-data TEST uses `7481` and DEV uses `7480`, with target markers. | No adoption, merge, or marker upgrade on an existing graph. |
| D-05 | The existing fixture importer remains restricted to synthetic fixture files and TEST. | `shared_data/legacy_migration.py` validates fixture path, explicit synthetic flags, and `target == "test"`. | Do not weaken its guard to enable real-source ingestion. |
| D-06 | Root, demo, and pipeline sources are distinct namespaces. | IDs and row counts differ; listing/user IDs use different types; pipeline has independent Kafka/Mongo identity and offsets. | Never merge by matching ID, email, address, or price alone. |
| D-07 | A read-only catalog shadow path may be evaluated only against TEST PostgreSQL. | Customer listing search has an existing authenticated request/response contract and can retain the legacy response during comparison. | Any implementation must default to legacy and never send production reads to the shared-data DB. |
| D-08 | Missing address evidence remains unresolved; synthetic/unclassified listings are not real market evidence. | Canonical schema has address status/provenance; source snapshot includes synthetic and unclassified records with limited coordinates. | No coordinate, ID, or address inference by string replacement. |

## 2. Source-of-truth and ownership matrix

“Mục tiêu” dưới đây là quyết định có thể xác minh hoặc đề xuất giới hạn; không biểu thị rằng domain đã chuyển sang PostgreSQL.

| Domain | Nguồn hiện tại | Canonical target / writer | Đọc và đồng bộ | Rollback | Synthetic/real policy | Rủi ro / trạng thái |
|---|---|---|---|---|---|---|
| User identity | `AccountStore` SQLite; OIDC identity từ provider | `AccountStore` tiếp tục sở hữu auth; `app_users` chỉ là identity projection/test model cho tới khi crosswalk được duyệt | HomeNest API và Streamlit đọc qua auth helpers; chưa đồng bộ sang PostgreSQL | Giữ nguyên SQLite; không xóa identity/session | Không link root/demo identities tự động | `VERIFIED` authority hiện tại; PostgreSQL auth cutover `NOT APPROVED`. |
| Authentication credentials | `accounts.sqlite3` (hash/salt, reset/verification state) | `AccountStore` | API auth flows | Không di chuyển credentials; restore SQLite backup nếu hỏng | Không đọc/ghi credentials trong migration rehearsal | Shared schema cố ý không có password material. |
| Sessions | `AccountStore` SQLite (browser/API sessions) | `AccountStore` | API middleware/client | Session revocation/invalidation chỉ theo chính sách auth riêng | Không migrate bearer/session tokens | PostgreSQL schema không thay thế session lifecycle. |
| User roles | `AccountStore`, OIDC role policy | `AccountStore` và API role guards | FastAPI/Streamlit checks | Giữ role policy và SQLite state | Synthetic fixture owners không phải production identities | Admin/Manager escalation risk nếu crosswalk sai. |
| Properties | `properties.json` và domain helpers | Chưa chuyển; PostgreSQL `properties` là target candidate | HomeNest UI/API đọc JSON; không dual-read/write hiện tại | Legacy JSON là rollback path | Synthetic, demo, unresolved phải được đánh dấu/quarantine | Canonical address/owner/`property_uid` mapping chưa được duyệt. |
| Listings | `properties.json` catalog | Chưa chuyển; PostgreSQL `listings` candidate | Customer Portal search/detail đang đọc JSON; pipeline là nguồn riêng | Legacy search mặc định | Public query phải loại synthetic/demo/stress; thiếu provenance không tự thành real | Integer listing ID khác UUID, visibility rules phức tạp. |
| Locations | Bundled address catalog, listing JSON/geocoder fields, domain helpers | Chưa có official dataset approval; PostgreSQL `locations` là cấu trúc target | Form/map/catalog; chưa có sync thống nhất | Giữ address nguyên gốc; PostgreSQL mode chỉ TEST | Unverified/missing coordinate remains unresolved | Nguồn/version địa giới và split/merge chưa xác minh. |
| Price observations | Listing prices trong JSON; Mongo training features trong pipeline | Không có một canonical price-observation writer thống nhất hiện nay; PostgreSQL table chỉ là schema | Estimator và trainer có logic riêng | Legacy source/model retained | Chỉ asking-price evidence hợp lệ; loại synthetic/invalid | Có thể đổi sample set và giá nếu query semantics đổi. |
| Valuations | HomeNest estimator/API; customer valuation snapshots trong `customer_portal.sqlite3`; ML API/artifacts riêng | Mỗi hệ thống giữ owner hiện tại; PostgreSQL valuations chưa là runtime target | Streamlit/FastAPI và React/`modeling.api` là các luồng khác nhau | Không thay estimator hoặc model; giữ snapshots | Customer previews/snapshots không được coi là training labels | Storage migration phải giữ sample eligibility/price behavior. |
| Moderation / integrity | `listing_integrity.sqlite3`, service snapshots, API decisions | SQLite vẫn là writer; `admin_actions` chưa được backfilled | Admin API/UI and review services | Giữ audit/snapshot stores | Agents recommend; Admin owns decisions | Actor/target IDs, duplicate decisions/history cần crosswalk. |
| Publication history | `publication_submissions.sqlite3`, JSON fields | SQLite/service remains writer | Publication services, API, Streamlit | Legacy history retained | Do not infer publication from price review | Owner/listing identity and status transitions may diverge. |
| Customer Portal | `customer_portal.sqlite3` documents/matches/rate events | `CustomerStore` remains writer | Authenticated API and Streamlit client | Legacy SQLite retained | Customer payloads remain private; fixture owner identities isolated | Data includes personal documents and owner-scoped state. |
| Agent results | Review/integrity/publication/price modules and their domain stores | Per-domain existing service; no common production writer | Admin workbench and related APIs | Keep decisions and audit history in current store | Agent output is not an authoritative mutation | Do not grant direct multi-DB/delete authority. |
| Data quality | `listing_integrity.sqlite3`, metrics/snapshots | Existing integrity service | Review UI/API | Legacy DB and audit snapshot retained | Synthetic fixtures separated from real inventory | Snapshots/conflicts may carry sensitive listing payloads. |
| Scraper / ML pipeline | Kafka topics, Mongo real/stress DBs, trainer, model artifacts | Pipeline components remain operational owners; not copied to PostgreSQL by default | Processors, trainer, prediction services | Kafka/Mongo/artifacts retain existing recovery procedures | Stress/synthetic DB remains separate; no training promotion by migration | Offsets, replay and Mongo writes are not one transaction. |

## 3. Proposed, not production-approved

1. Implement a read-only PostgreSQL listing query repository against the existing `listings`, `properties`, and `locations` schema.
2. Wire only the existing customer listing search endpoint to `legacy` (default), `shadow` (TEST-only; PostgreSQL result is compared but not returned), or `postgresql` (TEST-only validation mode).
3. Keep search filters, pagination, authorization, allowlisted output, and the legacy response shape unchanged.
4. Require the exact existing TEST target guards; do not allow DEV or external DB endpoints for this first read path.
5. Continue using the existing fixture importer. A new source adapter may inspect/import only a cleaned copy or synthetic fixture with explicit namespace and operator approval; it must not read live root/demo data during implementation.

These are implementation proposals. They do not authorize any future production flag or real-data migration.

## 4. Decisions requiring project-owner approval

- Which root/demo/source snapshot, if any, may become canonical for listings.
- Whether a cleaned copy of real records may be used for a migration rehearsal and who is the data owner.
- Official Vietnam administrative dataset, version, effective date, license, mapping reviewer, and split/merge evidence.
- Whether Kafka/Mongo remains the ingestion/training source or a separately approved event bridge is required.
- Any production read/write cutover, cross-namespace identity linking, credential/session migration, or legacy-store retirement.
- Valuation parity thresholds and whether candidate-set differences are ever acceptable.
- Retention and access rules for customer, moderation, feedback, and publication histories.

## 5. Explicitly prohibited without approval

- Running importers on root or `runtime/homenest_demo` data.
- Reading or migrating Mongo document values or Kafka offsets.
- Merging root/demo accounts, listing IDs, properties, or graph nodes.
- Switching the authentication authority.
- Enabling PostgreSQL for non-TEST reads or writes.
- Modifying production prices, model artifacts, locations, coordinates, or publication decisions.
- Deleting legacy data or operating on existing Docker volumes/graphs.

## 6. Implementation evidence

- Root customer search: [`customer_portal/api.py`](../../customer_portal/api.py#L101).
- Legacy catalog/search behavior: [`customer_portal/services/catalog.py`](../../customer_portal/services/catalog.py#L156).
- Shared canonical writes/schema: [`shared_data/repository.py`](../../shared_data/repository.py#L181), [`0001_canonical_core.sql`](../../shared_data/migrations/0001_canonical_core.sql).
- TEST connection guard: [`shared_data/config.py`](../../shared_data/config.py#L34).
- Fixture-only importer: [`shared_data/legacy_migration.py`](../../shared_data/legacy_migration.py#L336).

For implementation status and test evidence, see [`SHARED_DATA_INTEGRATION.md`](./SHARED_DATA_INTEGRATION.md) when available and [`docs/audit/PHASE3_PROGRESS_AUDIT.md`](../audit/PHASE3_PROGRESS_AUDIT.md).
