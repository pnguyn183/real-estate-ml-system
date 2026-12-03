# Database và luồng dữ liệu

**Thời điểm kiểm tra:** 2026-11-19  
**Phương pháp:** Đọc source/schema; SQLite chỉ đọc, chỉ lấy tên bảng và `COUNT(*)`; không truy vấn hàng/dữ liệu nghiệp vụ. Mongo/Kafka/Neo4j không truy cập trong lượt này.
Giao diện ML trong bản kiểm tra này đã được chuyển vào ứng dụng Streamlit; ranh giới kho dữ liệu và API độc lập vẫn được giữ nguyên.

## 1. Sơ đồ luồng hiện tại

```mermaid
flowchart TB
  subgraph HomeNest["HomeNest Streamlit + FastAPI"]
    UI["app.py / web.py"] --> API["api.py"]
    UI --> Domain["domain/store modules"]
    API --> Domain
    Domain --> Catalog["properties.json, users.json,<br/>forum.json, messages.json"]
    Domain --> LocalDB["SQLite stores"]
  end

  subgraph ML["Pipeline ML riêng · API dùng bởi Streamlit"]
    Site["Source sites"] --> Scraper["Scraper"]
    Scraper --> Raw["Kafka raw topics"]
    Raw --> Processor["Processor workers"]
    Processor --> Mongo["MongoDB real/stress"]
    Mongo --> Trainer["Trainer / dataset export"]
    Trainer --> Artifact["Model artifacts"]
    Artifact --> MLAPI["modeling.api"]
    UI["ML mode trong Streamlit"] --> MLAPI
  end

  subgraph Canonical["Shared-data — hiện chưa được gọi từ app"]
    Repository["shared_data repository"] --> PG["PostgreSQL/PostGIS"]
    PG --> Outbox["Transactional outbox"]
    Outbox --> GraphWorker["Outbox worker"]
    GraphWorker --> Neo4j["Neo4j projection"]
  end

  API -. "chưa có call site" .-> Repository
  Processor -. "chưa có import/dual-write" .-> Repository
```

Phân tách HomeNest với pipeline được mô tả trong [`README.md`](../../README.md), [`SHARED_DATA_PHASE3.md`](SHARED_DATA_PHASE3.md) và các Compose files. `compose.yaml` là app HomeNest; `docker-compose.yml` là pipeline; `compose.shared-data.yaml` là PostgreSQL/Neo4j riêng; `compose.graph.yaml` là Neo4j demo riêng.

## 2. Kho dữ liệu và trách nhiệm

| Kho | Dữ liệu/miền | Đọc/ghi hiện tại | Ranh giới và lưu ý |
|---|---|---|---|
| `properties.json` | Listing catalog, owner, địa chỉ, giá, loại, trạng thái, flags | HomeNest store/API/UI; data source cho một số định giá/demo | Đây là danh mục legacy, ID và trường address denormalized. Root/demo file khác nhau. Không nhập nhầm synthetic/demo vào dữ liệu thị trường. |
| `users.json`, `forum.json`, `messages.json` | Profile/hoạt động/cộng đồng | Store/domain HomeNest | Chưa có ánh xạ đầy đủ sang shared-data schema; cần đánh giá quyền sở hữu, retention và privacy trước khi import. |
| `accounts.sqlite3` | Tài khoản, role, PBKDF2 hash/salt, phiên và audit | `AccountStore` và API | Root và demo là các store riêng; không đưa hash/session vào graph. Không hợp nhất tài khoản chỉ theo email/tên. |
| `customer_portal.sqlite3` | Customer docs, matches, rate events | `CustomerStore` và API | Có nội dung cá nhân; cần xác định consent/retention và owner mapping. Chỉ đọc số lượng bảng trong audit. |
| `listing_integrity.sqlite3` | Quality, duplicate groups, conflicts, snapshots, decisions/audit | Integrity/moderation service | Dữ liệu có thể chứa snapshot payload; giữ lịch sử và quyết định, không tự merge/xóa. |
| `publication_submissions.sqlite3` | Lịch sử duyệt/đăng và owner metadata | Publication service | Cần stable crosswalk tới listing/user và giữ lịch sử. |
| SQLite micro-location/publication/feedback | Evidence, references, feedback, schedules | Domain services riêng | Bảng/schema có thể tồn tại dù rỗng; schema không chứng minh tính năng có dữ liệu/đang hoạt động. |
| Kafka | Raw, normalized, AI/stress topics và offsets | Scraper, processors, agents | Offset commit, Mongo write và topic publish không phải một distributed transaction. Không replay hoặc migrate khi chưa có snapshot/offset plan. |
| MongoDB | `real_estate_db`, `real_estate_stress_db` | Processor, trainer | Tách stress/synthetic khỏi real; không gộp hai DB. Snapshot rỗng được báo cáo trước đó, không được xác nhận lại ở audit này. |
| PostgreSQL/PostGIS (`shared_data`) | Canonical entities, history, outbox, migration ledger | Chỉ CLI/repository nền; chưa có app call site | Development/Test là các DB loopback riêng; không có production target trong config hiện tại. |
| Neo4j shared-data | Projection owned bởi shared-data | Worker/rebuild | Không authoritative, node projection loại trừ một số nội dung nhạy cảm; không đồng nhất graph demo. |
| Neo4j demo | Tính năng graph thử nghiệm | Service/feature riêng | Không đọc nội dung hay thay đổi trong audit. |

## 3. Metadata SQLite đọc được

Kết nối SQLite chỉ dùng `mode=ro`. Bảng dưới đây chỉ ghi số hàng, không ghi giá trị cột hoặc nội dung bản ghi.

| CSDL | Root: bảng và số hàng | Runtime demo: bảng và số hàng |
|---|---|---|
| `accounts.sqlite3` | `accounts` 9; `account_audit` 6; `browser_sessions` 3 | `accounts` 14; `account_audit` 1; `browser_sessions` 3 |
| `customer_portal.sqlite3` | `customer_documents` 10; `customer_matches` 0; `customer_rate_events` 10 | `customer_documents` 11; `customer_matches` 0; `customer_rate_events` 11 |
| `listing_integrity.sqlite3` | `integrity_snapshots` 9; `integrity_duplicate_groups` 34; `integrity_group_members` 70; `integrity_listing_conflicts` 113; `integrity_quality_scores` 591; `integrity_audit_log` 24; `integrity_admin_actions` 0 | `integrity_snapshots` 7; `integrity_duplicate_groups` 0; `integrity_group_members` 0; `integrity_listing_conflicts` 0; `integrity_quality_scores` 1260; `integrity_audit_log` 14; `integrity_admin_actions` 0 |
| `publication_submissions.sqlite3` | `publication_submission_history` 22; `publication_submission_owner_meta` 6 | `publication_submission_history` 38; `publication_submission_owner_meta` 5 |
| `micro_location.sqlite3` | `verified_micro_location_features` 0; `micro_location_evidence_audit` 0 | Hai bảng tương ứng: 0 / 0 |
| `publication_references.sqlite3` | `publication_references` 0; audit 0; metadata 1 | `publication_references` 0; government document/row 0; schema/meta 1; audit 0 |
| `feedback.sqlite3` | `feedback` 0; audit 0; schedule 1 | `feedback` 0; audit 0; schedule 2 |

Sự khác biệt root/demo xác nhận chúng không thể bị coi là hai bản sao giống nhau. Counts chỉ là snapshot local, không phản ánh production hoặc tính hợp lệ của dữ liệu.

Phase 3 report trước đó thống kê `properties.json` runtime demo có 195 bản ghi: 180 có đủ synthetic/demo marker; 15 không có đủ marker; tọa độ hầu như không có. Cũng ghi nhận MongoDB collections rỗng ở snapshot trước đó. Hai kết quả này được dẫn lại từ [`SHARED_DATA_PHASE3.md`](SHARED_DATA_PHASE3.md), không tái truy vấn trong lượt này.

## 4. Shared-data schema và mối quan hệ

```mermaid
erDiagram
  APP_USERS ||--o{ AUTH_IDENTITIES : identifies
  LOCATIONS ||--o{ LOCATIONS : parent_of
  LOCATIONS ||--o{ ADMINISTRATIVE_LOCATION_ALIASES : has_alias
  LOCATIONS ||--o{ PROPERTIES : locates
  PROPERTIES ||--o{ LISTINGS : represented_by
  APP_USERS ||--o{ LISTINGS : owns
  LISTINGS ||--o{ PRICE_OBSERVATIONS : observed
  APP_USERS ||--o{ VALUATIONS : requests
  VALUATIONS ||--o{ VALUATION_SAMPLES : uses
  LISTINGS ||--o{ VALUATION_SAMPLES : sample
  APP_USERS ||--o{ FAVORITES : saves
  LISTINGS ||--o{ FAVORITES : favorited
```

Migration [`0001_canonical_core.sql`](../../shared_data/migrations/0001_canonical_core.sql) định nghĩa các thực thể chính; [`0003_legacy_import_ledger.sql`](../../shared_data/migrations/0003_legacy_import_ledger.sql) định nghĩa:

- `legacy_import_batches`: fingerprint, nguồn, trạng thái và số đếm.
- `legacy_record_crosswalk`: `(source_system, source_key, entity_type) → canonical_id`.
- `legacy_record_quarantine`: payload và lý do cách ly.

Ý đồ dữ liệu: UUID canonical; tách property khỏi listing; giữ canonical/legacy address và `address_status`; version hóa; giữ marker synthetic; ghi transaction outbox cùng transaction canonical. Không có seed địa giới hay bằng chứng source administrative dataset được xác minh trong migration.

## 5. ID, consistency và vận hành

- Root listing dùng integer ID, user ID dạng chuỗi, có thể có `property_uid`; shared-data dùng UUID. Các ID này cần crosswalk riêng theo entity và nguồn, không thể dùng thay thế lẫn nhau.
- HomeNest account identity/role/session hiện có không thể chuyển trực tiếp vào `app_users`/`auth_identities` mà không quyết định auth authority, session invalidation và role policy.
- Repository shared-data ghi PostgreSQL và outbox trong cùng transaction; worker áp dụng at-least-once projection. Graph outage không chặn canonical DB, nhưng projection lag/retry cần giám sát và quy trình requeue.
- Kafka→Mongo có idempotency/replay logic nhưng không có một transaction chung với Kafka offsets và PostgreSQL. Không dual-write Mongo + PostgreSQL tùy tiện.
- Graph rebuild/reconciliation chỉ hỗ trợ TEST, so sánh projection-owned nodes/relationships và không xóa nodes thừa.
- Không có snapshot/freeze procedure được phê duyệt cho root, demo, Mongo/Kafka hay trạng thái account/session. Trước migration cần xác định nguồn, chặn/điều phối ghi, backup và đối soát theo từng hệ thống.

## 6. Quy tắc xử lý địa chỉ/địa lý

Shared schema có `locations`, mã hành chính, quan hệ cha-con, point/PostGIS và `administrative_location_aliases`; `properties` giữ `canonical_address`, `legacy_address`, `location_id` và trạng thái. Đây mới là **khả năng biểu diễn**, chưa phải chuẩn hóa đã vận hành.

Không có cơ sở trong lượt audit để khẳng định:

- danh sách hành chính mới đã được nạp/đối chiếu với nguồn chính thức;
- mọi form, geocoder, scraper và ML dùng một version địa giới;
- mọi listing có tọa độ đủ tin cậy;
- mapping ward cũ → ward mới đã được kiểm chứng bằng ranh giới/tọa độ.

Mọi địa chỉ thiếu chứng cứ phải giữ nguyên legacy payload và để unresolved/quarantine. Không đổi tên bằng replace string, không tự gán tọa độ/mã hành chính và không đổi giá vì địa chỉ migration.

## 7. Khả năng truy cập dữ liệu theo nghiệp vụ

| Nghiệp vụ | Store hiện tại | Shared-data đã bao phủ? | Điều còn thiếu |
|---|---|---|---|
| Đăng nhập/role/session/Admin | `accounts.sqlite3`, API policy, OIDC | Một phần (identity/role skeleton) | Password/authentication, account lifecycle, sessions, role mapping, audit continuity. |
| Tin bất động sản và moderation | `properties.json`, SQLite moderation/publication | Một phần (property/listing, admin actions) | Query/read contracts, crosswalk, decisions/snapshots/owner IDs, app integration. |
| Định giá | HomeNest estimator + catalog; model API riêng | Một phần (valuation + samples) | Chuyển eligibility/query logic, exact input/output snapshot và regression evidence. |
| Customer portal | `customer_portal.sqlite3` | Chưa đầy đủ | Docs/matches/rate-limit ownership, privacy/retention, migration contract. |
| Micro-location/địa giới | SQLite evidence + JSON fields + geocoder | Một phần (locations/PostGIS) | Dataset/version, verified evidence, APIs, backfill, model feature compatibility. |
| Scraping/ML | Kafka/Mongo/model artifacts | Chưa tích hợp | Source provenance/crosswalk, offset/snapshot semantics, consumer migration. |
| Feedback/password reset/forum/messages | Nhiều store/service | Chưa thấy schema/call sites tương đương | Data mapping và quyền truy cập/retention. |

## 8. Kiểm tra thực hiện trong lượt này

- Đọc schema/source liên quan và chỉ đếm SQLite bằng chế độ read-only.
- Đã xác thực ba Compose configurations bằng `config --quiet`, không bật/tắt container.
- Không chạy tests, app/API, `deployment_check.py`, Docker build, migrations hoặc data pipeline.
- Không mở/hiển thị `.env` hoặc file credential; Compose `config --quiet` chỉ phân tích cấu hình và không in giá trị đã resolve. Không đọc row JSON/SQLite hay Mongo document values.
- Không kiểm tra live service/container state; các kết luận về Mongo/Kafka/Neo4j runtime trong tài liệu cũ được đánh dấu snapshot trước đó hoặc chưa xác minh.
