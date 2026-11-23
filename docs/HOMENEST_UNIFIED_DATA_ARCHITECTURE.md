# HomeNest unified data architecture — khảo sát và thiết kế

**Trạng thái:** tài liệu thiết kế, chưa được phê duyệt triển khai.  
**Phạm vi:** khảo sát working tree hiện tại, đề xuất mô hình dữ liệu và migration plan.  
**Không thực hiện:** sửa nghiệp vụ, migration, seed/reset, crawler, training hoặc thay đổi database.

> Đây là đánh giá source code, không phải xác nhận các service bên ngoài đang chạy. Branch hiện tại là `streamlit` và working tree đã có nhiều thay đổi chưa commit; tài liệu này không thay thế hoặc hợp nhất các thay đổi đó.

## A. Tóm tắt kiến trúc thực tế

HomeNest hiện có nhiều nguồn lưu trữ; các service ở tầng API/app đọc phối hợp các nguồn này. Chưa có một canonical graph database dùng cho toàn bộ User, Admin, valuation, agents và pipeline.

| Chức năng | Module/API | Đọc | Ghi | ID chính hiện tại | Mức dùng chung và bằng chứng |
|---|---|---|---|---|---|
| Tin bất động sản | `storage.py`, `api.py`, app/Customer Portal | `properties.json` | `properties.json` | `id` số nguyên; có trường `property_uid` ở một số luồng | Là catalog HomeNest. `storage.DATA_FILE`; `load_properties`/`save_properties`; khóa file theo một file, không có FK sang DB khác. |
| Profile, favorites | `storage.py`, `customer_portal/*` | `users.json` | `users.json` | khóa object profile/username; favorites thường là listing ID | Cùng thư mục data, nhưng kho khác listing và account. Chưa phải relationship table có FK. |
| Đăng nhập và role | `auth_store.py`, `api.py` | `accounts.sqlite3` | `accounts.sqlite3` | email (PK, NOCASE); session hash | Kho credentials riêng. Password được salted PBKDF2; không đưa secrets vào Graph. |
| Saved search, valuation history, notification, report | `customer_portal/repositories/store.py`, `customer_portal/api.py` | `customer_portal.sqlite3` và catalog | `customer_portal.sqlite3` | UUID cho customer document; owner là `issuer|subject`; listing key hash | CustomerStore có owner-scoped query, nhưng payload là JSON; listing tham chiếu không có FK đến catalog. |
| Publication price references | `publication_reference_store.py` | cùng DB SQLite | cùng DB SQLite | `reference_id`, `revision`, locality key | Có version, source verification, actor/audit và snapshot khóa revision. |
| Bảng giá đất | `government_land_store.py` | cùng DB publication references | cùng DB | UUID document; row theo `(document_id, ordinal)` | Document, raw file, extraction, rows, status/verification; kiểm tra hiệu lực và thay thế phiên bản. |
| Bằng chứng vị trí vi mô | `micro_location_store.py` | SQLite `micro_location.sqlite3` | cùng | `listing_id`, feature key; fingerprint | Dữ kiện verified được gắn với fingerprint tin và có audit. |
| Listing integrity/duplicate review | `listing_integrity_store.py` | JSON/catalog, snapshot/reference sets | SQLite `listing_integrity.sqlite3` | job/snapshot/group/action IDs; listing keys/fingerprints | Lưu snapshot, evidence, candidate groups, admin actions/audit; không phải catalog chính. |
| Lịch sử submission trùng | `publication_duplicate_history.py` | tin đăng | SQLite phụ trợ | owner/address fingerprint | Hỗ trợ rà lịch sử chủ tin; không thay listing source. |
| Graph phân tích | `relationship_graph.py`, `relationship_graph_service.py` | snapshot catalog + price refs, demo fixture hoặc tùy chọn Mongo | Không ghi về canonical store | Graph node IDs hash từ source key; listing IDs được giữ làm thuộc tính | NetworkX tạm trong bộ nhớ; bounded snapshot, không phải authoritative store. |
| Neo4j | `graph_store.py`, `scripts/seed_review_graph.py` | bộ graph demo | Neo4j theo namespace demo | `homenest-review-demo-v1`, graph ID | Adapter giới hạn cho graph giả lập rà soát; không dùng làm shared production graph. |
| Pipeline và model ML | `processing/`, `modeling/`, Compose | Kafka/MongoDB/artifacts | Kafka/MongoDB/artifacts | URL/source IDs và các ID pipeline | Hệ thống tách biệt theo README; HomeNest không tự đồng bộ tin JSON sang Mongo. Pipeline có chặn synthetic ở training path. |
| Feedback, reset/verification và media | `feedback_store.py`, các `*_store.py`, file system | SQLite/JSON/files | SQLite/JSON/files | IDs riêng từng service | Dùng chung thư mục cấu hình có thể được, nhưng không đồng nghĩa cùng database hay cùng transaction. |

`HOMENEST_DATA_DIR` định tuyến nhiều file vào một thư mục; nó không hợp nhất các kho thành một database. `relationship_graph_service.analysis_snapshot()` nêu rõ nguồn `demo`, `catalog`, `pipeline`; catalog đọc JSON theo chế độ read-only, references được đọc riêng. Graph giới hạn đầu vào, và dữ liệu Mongo cần cấu hình tùy chọn.

### Sơ đồ hiện trạng

```mermaid
flowchart LR
  UI[Streamlit / Customer Portal] --> API[FastAPI services]
  API --> JSON[(properties.json / users.json / messages.json)]
  API --> Auth[(accounts.sqlite3)]
  API --> CP[(customer_portal.sqlite3)]
  API --> Refs[(publication_references.sqlite3<br/>market + government docs)]
  API --> Micro[(micro_location.sqlite3)]
  API --> Integrity[(listing_integrity.sqlite3)]
  API --> Other[(feedback / verification / history SQLite)]
  API -. snapshot .-> NX[NetworkX in-memory]
  API -. optional read .-> Mongo[(Pipeline MongoDB)]
  Seed[Review graph demo] --> Neo[(Isolated Neo4j dataset)]
  Pipeline[Kafka / processor / trainer] --> Mongo
```

### Kết luận mức độ dùng chung

- Services chia sẻ một catalog JSON qua `storage`, nhưng SQLite stores vẫn độc lập. Không có transaction xuyên các store.
- Customer Portal gọi API trên cùng catalog và dùng cùng integer listing IDs để tìm/so sánh; personal documents thuộc owner-scoped customer DB.
- `listing_integrity_store` giữ snapshots/evidence và admin actions, không phải danh mục listing. `publication_service` ghi quyết định trong listing JSON, còn references/audit nằm trong SQLite khác.
- Graph production-wide chưa tồn tại như source of truth. NetworkX chỉ dựng snapshot; Neo4j được giới hạn cho fixture demo riêng.
- Mongo pipeline không tự đồng bộ với danh mục HomeNest. Không được coi các ID Mongo và listing ID HomeNest là đồng nhất nếu chưa có crosswalk.

## B. Vì sao valuation có thể có 0 mẫu

Luồng có ít nhất hai biến thể: API căn bản `/api/v1/valuations` và Customer Portal snapshot `customer_portal/services/valuation.py`.

Trong API căn bản, `public_catalog(load_properties(), require_id=False)` trước hết loại dữ liệu synthetic/không thật (`customer_portal/services/catalog.py::real_listing`), rồi estimator (`estimator.py::estimate`) chỉ nhận listing:

1. công khai theo `publication_visibility.is_public_listing`;
2. có `location` khớp nguyên chuỗi sau NFC/casefold/whitespace với location yêu cầu;
3. `type` khớp chính xác;
4. `status == 'Bán'`;
5. có `price`, `area` là số hữu hạn dương;
6. chưa bị loại do signature tin trùng.

Phương pháp hiện tại là median **giá chào trên diện tích** trong cohort khớp; không phải model ML đã huấn luyện, không lọc khoảng diện tích, và không phải giá giao dịch xác nhận. “0 mẫu” chứng minh rằng không có record đi hết bộ lọc tại thời điểm gọi; source một mình không xác nhận record cụ thể nào bị loại nếu chưa đối chiếu catalog và input request tại thời điểm đó.

Do đó, trường hợp căn hộ 100 m² tại `Phường Sài Gòn, TP.HCM` có thể trả 0 nếu không có tin **thật**, public, bán, loại căn hộ, cùng location text đã chuẩn hóa, giá/diện tích hợp lệ. Không thể dùng fixture synthetic trong REAL MODE để làm số mẫu này tăng. Cũng cần xác minh form có gửi đúng full `location`, không chỉ tên phường.

Customer Portal `normalize_subject` có thể chuẩn hóa mã/tên tỉnh/phường theo catalog địa chỉ; tuy nhiên basic estimator vẫn dùng `location`, `type`, `status` trong catalog. Agent price review có policy tối thiểu 3 mẫu thị trường độc lập trong một số quyết định; ngưỡng này không đồng nhất với API trung vị đơn giản. Chỉ được báo kết quả và ngưỡng đúng theo endpoint đang sử dụng.

## C. Data dictionary đề xuất

Target dưới đây là canonical domain schema được đề xuất; không hàm ý các field hiện đã có trong một bảng chuẩn. Giữ các ID hiện có trong migration bằng crosswalk, không đổi integer listing IDs đột ngột.

### C.1 User, auth, role

| Field | Kiểu target | Bắt buộc | Validation / unique / index | Nguồn và quyền |
|---|---|---:|---|---|
| `user_id` | UUID | Có | PK bất biến | Tạo bởi auth/profile service; internal only |
| `auth_issuer`, `auth_subject` | text | Với OIDC | Unique cặp; subject không được dùng riêng giữa nhiều issuer | Identity provider; private |
| `email` | normalized text | Theo tài khoản | Unique case-insensitive; không dùng làm graph FK dài hạn | Auth store; private |
| `full_name` | text | Có | 1–120 ký tự | Profile; owner/Admin |
| `role` | enum `User/Manager/Admin` hoặc RBAC relation | Có | server-managed; audit khi đổi | Chỉ Admin quản lý |
| `is_active`, `email_verified_at` | boolean, timestamptz nullable | Có | Không cho client tự cấp role/verified state | Auth service |
| `password_salt`, `password_hash` | bytes | Tài khoản nội bộ | Chỉ auth DB; không graph export | Auth service; cực kỳ hạn chế |
| `session_version`, `browser_session_hash`, expiry | integer/bytes + timestamptz | Theo session | token thô không lưu; expire/revoke | Auth DB |
| `favorites` | relationship/entity, không array lâu dài | Không | unique `(user_id, listing_id)`; `created_at` | Owner private; listing public |

Hiện tại `accounts.email` là primary key, role bị giới hạn bởi CHECK constraint. Customer Portal owner là `issuer|sub`; điều này không giống profile key hay demo seed username tự động. Target nên map credential identity sang immutable `user_id`, giữ `auth_identity` crosswalk.

### C.2 Listing, Property và phiên bản

| Field | Kiểu target | Bắt buộc | Validation / index | Nguồn và quyền |
|---|---|---:|---|---|
| `listing_id` | UUID target + legacy integer crosswalk | Có | PK; unique legacy `(source, legacy_id)` | Listing service |
| `owner_user_id` | UUID | Có | FK User; index | Lấy từ principal server-side; không nhận quyền sở hữu từ request |
| `property_id` | UUID nullable | Chưa xác minh | FK Property; chỉ liên kết khi có bằng chứng | Không tự gộp theo địa chỉ |
| `version`, `supersedes_listing_version_id` | integer/UUID | Có | Unique `(listing_id, version)` | Mỗi sửa đổi quan trọng tạo snapshot/version |
| `type` | enum controlled vocabulary | Có | Catalog hỗ trợ | Bán/thuê, định giá, agent |
| `transaction` | enum `sale/rent` | Có | Không lẫn với publication state | Listing |
| `asking_price_vnd` | BIGINT/NUMERIC exact | Có theo tin | >0 và max hợp lý; không float | Giá rao, không phải giao dịch |
| `rental_period` | enum `day/month/year` nullable | Khi rent | Rent cần period; sale không có | Listing |
| `area_m2`, `area_basis`, `land_area_m2`, `floor_area_m2` | NUMERIC exact | Có area | >0; khai rõ land/floor/total | Listing |
| `bedrooms`, `bathrooms`, `floors` | integer nullable | Không | >=0, null khác 0 | Listing |
| `frontage_m`, `road_width_m`, `alley_width_m`, `alley_depth_m` | NUMERIC nullable | Không | >0 nếu cung cấp; nguồn/verified riêng | khai báo không đồng nghĩa verified |
| `address_text`, `house_number`, `unit_number`, `project_id`, `building_id` | text/FK nullable | Theo nguồn | Không dùng địa chỉ text làm khóa | public projection phải lọc PII |
| `publication_status` | enum hiện hành | Có | server-owned transition | owner/admin tùy hành động |
| `visibility`, `published_at` | enum/timestamptz nullable | Có | public chỉ khi publication rules cho phép | public/private server-side |
| `created_at`, `updated_at`, `deleted_at` | timestamptz | Có | UTC | Audit/version policy |
| `source_type`, `is_synthetic`, `dataset_id` | enum/boolean/UUID nullable | Có cho import | set server-side; invariant xuyên pipeline | synthetic không được thành real evidence |
| `images` | Media relation | Không | hash, MIME, size, owner/access | Không nhúng raw file trong Graph |

Hiện listing nằm trong JSON và được normalize bởi `storage`; `publication_status`, review payloads/history có trên record. `publication_visibility` giữ non-public riêng tư và lọc trường nội bộ public projection. Không thấy canonical SQL FK từ listing đến owner/property/location.

### C.3 Property và Location

| Entity / field | Kiểu target | Validation / quan hệ |
|---|---|---|
| `Property.property_id` | UUID | PK; physical identity có thể null/unresolved trên listing |
| `identity_status` | enum `unresolved/candidate/verified/rejected` | Candidate chỉ được Admin/authorized workflow xác nhận |
| `property_type`, `unit_number`, `building_id`, `project_id` | enum/text/FK | unit number có ý nghĩa trong building; không khẳng định cùng tài sản chỉ vì cùng building |
| `Location.location_id` | UUID | PK |
| `admin_code`, `admin_level`, `name`, `valid_from/to`, `source_version` | text/enum/date | unique theo code + version/effective range |
| `parent_location_id` | FK/edge | ward → province theo bộ địa giới có hiệu lực |
| `address_alias` | text + normalized key | Index tìm kiếm, không phải khóa chính |
| `street_id`, `street_segment_id`, `project_id`, `building_id` | UUID nullable | Có provenance và status xác minh |
| `latitude`, `longitude` | NUMERIC/geospatial nullable | range hợp lệ; kèm accuracy, source, observed_at, verified flag |
| `address_assertion` | record/version | Lưu nguyên văn khai báo và normalized resolution riêng |

`listing_address.py` cung cấp resolver/catalog theo code; các trường `province_code`, `ward_code` được kiểm tra khi có. Không thấy hệ thống version địa giới hoàn chỉnh cho lịch sử trước/sau thay đổi trong mọi store. Đề xuất hỗ trợ version/alias trước khi nhập dữ liệu nationwide.

### C.4 Price observation và nguồn giá

| Field | Kiểu target | Validation / provenance |
|---|---|---|
| `observation_id` | UUID | PK ổn định |
| `listing_id` / `property_id` | UUID nullable | FK/candidate; lấy từ catalog/import |
| `price_amount`, `currency` | BIGINT/NUMERIC + `VND` | Không float; dương; không tự đổi đơn vị |
| `price_kind` | enum `asking/verified_transaction/government_land/other` | Government land riêng biệt |
| `transaction`, `price_period`, `area_basis`, `area_m2` | enum + NUMERIC | Sale total; rent day/month/year; đúng basis |
| `unit_price_vnd_m2` | NUMERIC derived | Lưu hoặc tính có version; không lẫn với tổng giá |
| `source_id`, `source_url`, `source_record_id` | UUID/text | URL an toàn, external key; unique theo source |
| `observed_at`, `retrieved_at`, `effective_from/to` | timestamptz/date | Không ở tương lai; hiệu lực source |
| `verification_status`, `verified_by/at` | enum/user/time | Chỉ service/Admin server-side set |
| `independence_key`, `owner_user_id` | text/UUID nullable | Phát hiện nhiều tin cùng nguồn/chủ khi tính cỡ mẫu |
| `collection_method`, `source_terms` | enum/text | Provenance, quyền sử dụng dữ liệu |
| `synthetic`, `dataset_id`, `training_eligible` | boolean/UUID/boolean | Synthetic luôn excluded khỏi real valuation/training |

`PublicationReferenceStore.normalize_reference_row` hiện phân biệt `market` và `government_land`, price period/basis, source verification và version. Market record yêu cầu listing/owner identity; Government row không được dùng thay mẫu thị trường.

### C.5 Government land-price document/row

| Entity / field | Kiểu target | Bắt buộc / rule |
|---|---|---|
| `document_id`, `document_version_id` | UUID | Immutable versions; hash file |
| `document_number`, `title`, `issuer`, `source_url`, `sha256` | text/bytes | Nguồn chính thức và checksum |
| `effective_from/to`, `legal_status`, `validity_checked_at` | date/enum/timestamptz | Hiệu lực được re-check; superseded không active |
| `verification_status`, `verified_by`, confirmations | enum/UUID/JSON schema | tài liệu, rows, rules, địa giới, hiệu lực phải xác nhận |
| `row_id`, `document_id`, ordinal | UUID + FK + integer | Unique document/row |
| `province_code`, `ward_code`, `street`, segment bounds | code/text | Đúng địa giới và đoạn đường |
| `land_use`, `position_code`, access type | enum/code | Loại đất và vị trí |
| `price_vnd_per_m2` | BIGINT/NUMERIC | dương, đơn vị rõ ràng |
| `source_page/clause`, `terrain`, `road_surface` | text/enum | Truy vết tới dòng/bằng chứng gốc |

Hiện document/rows nằm cùng SQLite publication-reference store nhưng có lifecycle staged/active/superseded và Admin confirmations riêng. Không coi mọi tài liệu upload là verified.

### C.6 Valuation

| Field | Kiểu target | Bắt buộc / rule |
|---|---|---|
| `valuation_id`, `request_id` | UUID | PK; request idempotency unique per owner |
| `owner_user_id`, `listing_id` | UUID nullable | Valuation độc lập vẫn có owner; listing lấy snapshot canonical |
| `subject_snapshot` | JSON theo schema có version | Không tin request override listing facts |
| `mode` | enum `real/demo` | do server quyết định, không client |
| `status` | enum `ok/insufficient_data/error/...` | Khi insufficient không trả giá giả |
| `method`, `model_version`, `feature_schema_version` | text | Trung vị hiện có khác model ML đã kiểm định |
| `price_vnd`, `unit_price_vnd_m2`, `low/high` | exact numeric nullable | range không gọi confidence interval nếu chưa calibrate |
| `sample_count`, `skipped_count`, `generated_at` | integer/timestamptz | đủ để audit |
| `sources[]` / relation `USED_SAMPLE` | listing/observation IDs | lưu ID + observed_at; không chỉ tên nguồn |
| `limitations`, `disclaimer`, `explanations` | versioned JSON/text | public projection, nhãn DEMO bắt buộc |
| `government_quote` | separate result/reference IDs | không nhập vào market median |
| `training_allowed` | boolean server policy | User history hiện được set false |

CustomerStore hiện lưu preview/history trong `customer_documents` payload JSON, owner-scoped, giới hạn; `create_snapshot` dùng `safe_result` để giới hạn thông tin public. Đề xuất chuẩn hóa `valuation` và sample provenance thành record/edges có schema/version.

### C.7 Agent, review và Admin audit

| Entity / field | Kiểu target | Mục đích / validation |
|---|---|---|
| `agent_id`, `agent_version`, `schema_version` | text/semver | Agent thực tế, pin version |
| `run_id`, `triggered_by`, `started_at`, `finished_at`, `status` | UUID/user/time/enum | retry/idempotency; lỗi được ghi rõ |
| `input_listing_id`, `input_version`, `input_fingerprint` | UUID/int/hash | Agent report chỉ áp dụng đúng version |
| `source_revision`, `reference_ids`, `micro_evidence_fingerprint` | IDs/hash | provenance đủ tái lập |
| `report_id`, `decision/recommendation`, `evidence[]`, warnings | UUID/enum/JSON schema | advisory/report riêng với Admin decision |
| `admin_action_id`, `actor_user_id`, `action`, `reason`, `reviewed_at` | UUID/FK/enum/text/time | Immutable audit; expected fingerprint/version |
| `publication_status` | enum existing lifecycle | chỉ server/Admin transition |
| `duplicate_case_id`, pair IDs, conflict codes | UUID/list | Candidate, chưa xác minh physical identity |

Trong source, Publication Review report được gắn vào listing; Admin decision/history cũng nằm trong record JSON. Integrity review snapshots, candidate groups, action/audit được lưu ở `listing_integrity.sqlite3`. Micro features có store/audit riêng. Chưa có một AgentRun/AgentEvidence schema canonical dùng chung các Agent.

### C.8 Customer interactions và media

| Dữ liệu | Target | Current implementation / access |
|---|---|---|
| Favorite | `(user_id, listing_id, created_at)` | `users.json` favorite list; private per owner |
| SavedSearch | UUID, owner, filters schema, created/updated | CustomerStore `customer_documents` payload; max 50 per owner |
| Notification | owner, search ID, listing identity/version, read state/time | `customer_matches`; recheck public listing before display |
| Comparison | request/session IDs + listing IDs | compare endpoint max 4; không thấy durable shared comparison store |
| Contact/message | message ID, sender/recipient, listing ID, content/status/time | Customer contact & legacy messages store; private |
| Report/feedback | report ID, owner, listing ID, category, status, audit | CustomerStore/Feedback SQLite; Admin view |
| Media | media ID, listing ID, owner, hash, mime, storage key, status | filesystem/media services; không đưa binary vào Graph |

## D. ERD và Graph schema đề xuất

### ERD canonical

```mermaid
erDiagram
  USER ||--o{ LISTING : posts
  LISTING ||--o{ LISTING_VERSION : versions
  PROPERTY o|--o{ LISTING : describes
  LOCATION ||--o{ LOCATION : parent
  LOCATION ||--o{ PROPERTY : located_at
  LISTING ||--o{ PRICE_OBSERVATION : has_asking_observation
  PROPERTY ||--o{ PRICE_OBSERVATION : observed_for
  USER ||--o{ VALUATION : requests
  VALUATION ||--o{ VALUATION_SAMPLE : uses
  PRICE_OBSERVATION ||--o{ VALUATION_SAMPLE : cited_as
  LISTING_VERSION ||--o{ AGENT_RUN : analyzed
  AGENT_RUN ||--o{ AGENT_EVIDENCE : produces
  LISTING_VERSION ||--o{ PUBLICATION_REVIEW : reviewed
  PUBLICATION_REVIEW ||--o{ ADMIN_ACTION : decided_by
  GOVERNMENT_DOCUMENT ||--o{ GOVERNMENT_PRICE_ROW : contains
  USER ||--o{ FAVORITE : saves
  LISTING ||--o{ FAVORITE : saved
  USER ||--o{ SAVED_SEARCH : owns
  SAVED_SEARCH ||--o{ NOTIFICATION : emits
  LISTING ||--o{ NOTIFICATION : matches
```

### Graph projection

| Node | ID/unique key | Core properties | Created when |
|---|---|---|---|
| `User` | canonical `user_id` | role projection, active state; no credentials | Account/profile event |
| `Listing` | canonical `listing_id` | version, transaction, status, price, area, visibility, synthetic | Listing event |
| `ListingVersion` | `(listing_id, version)` | immutable snapshot/hash/timestamps | create/edit |
| `Property` | canonical `property_id` | identity status, type, building/unit | only when linked or candidate clearly labelled |
| `Location` | `(code, geography_version)` or stable ID | type, code, name, valid dates | location catalog |
| `Project`, `Building` | canonical IDs / external code | name, aliases, evidence | verified/canonical source |
| `PriceObservation` | observation UUID | amount/basis/kind/source/date/verification | structured source record |
| `Valuation` | valuation UUID | method/mode/status/sample count/time | valuation saved/result event |
| `AgentRun`, `AgentReport` | run/report UUID | agent/schema version, status/fingerprint | agent completion |
| `AdminDecision` | action UUID | actor, action, reason, time, fingerprint | Admin decision |
| `GovernmentDocument`, `GovernmentPriceRow` | document/row UUID | version, legal state, address codes, amount | imported and validated |
| `DuplicateCase` | case UUID | candidate/confirmed/rejected, evidence fingerprint | integrity analysis/admin decision |

### Graph relationships

| Relationship | Direction | Creation and evidence | Admin verify? / lifecycle |
|---|---|---|---|
| `POSTED_BY` | Listing → User | authenticated server principal | No; owner set on server, update only through authorized owner transfer |
| `HAS_VERSION` | Listing → ListingVersion | every material edit | immutable versions; do not overwrite |
| `DESCRIBES` | ListingVersion → Property | explicit verified link or candidate with status | Candidate requires confirmation; never infer from address alone |
| `LOCATED_IN` | Property/ListingVersion → Location | resolved code + geography version | declared vs verified evidence kept distinct |
| `PART_OF_PROJECT/BUILDING` | Property → Project/Building | source/building/unit evidence | distinguish building similarity from same unit |
| `HAS_PRICE_OBSERVATION` | Listing/Property → PriceObservation | explicit price record and type | verify source independently |
| `ANALYZED_BY` | ListingVersion → AgentRun | run input fingerprint matches version | stale report remains historical, not current |
| `PRODUCED_REPORT` | AgentRun → AgentReport | run output | report advisory, not publication transition |
| `REVIEWED_BY` | PublicationReview → AdminDecision → User | authenticated Admin action | immutable actor/time/reason |
| `USED_SAMPLE` | Valuation → PriceObservation/ListingVersion | only samples actually selected | store eligibility reason and snapshot/version |
| `POSSIBLE_DUPLICATE` | ListingVersion ↔ ListingVersion | integrity evidence/rule score | candidate only, no automatic merge/reject |
| `CONFIRMED_SAME_PROPERTY` | ListingVersion → Property | explicit Admin evidence-backed decision | only confirmed transition may link |
| `FAVORITES` | User → Listing | owner action | remove on unfavorite; listing visibility checked on read |
| `SAVED_SEARCH_MATCH` | SavedSearch → Listing | actual query result version | notification privacy scoped by owner |
| `CITES` | AgentEvidence/PriceObservation → Source | stored provenance | source revision preserved |

Suggested Neo4j constraints: unique `user_id`, `listing_id`, `(listing_id, version)`, `property_id`, `location_id`, `observation_id`, `valuation_id`, `run_id`, `document_id`, `row_id`, `action_id`, `case_id`. Index listing `publication_status`, `visibility`, `type`, `transaction`, `synthetic`; location `admin_code + geography_version`; observation `kind + observed_at`; report `listing_id + input_version + status`. Add relationship uniqueness only where supported and appropriate; always make sync upserts idempotent.

Do not model secrets or private session tokens as traversable nodes. Do not expose private edges/data via public graph API. Relationship type names are suggestions, not existing Neo4j schema.

## E. Kiến trúc khuyến nghị

### So sánh

| Tiêu chí | A. Neo4j authoritative cho toàn bộ | B. Transaction DB authoritative + Neo4j projection |
|---|---|---|
| Graph traversal / similarity candidates | Rất thuận tiện | Thuận tiện trên projection |
| CRUD, FK, multi-entity workflows, audit | Có thể làm nhưng cần tự thiết kế transactional rules; một số operations khó bảo đảm | Transaction DB phù hợp nguồn chuẩn và constraints |
| Password/session, PII | Không nên đặt credentials trong graph | Auth store tách biệt, chỉ chia canonical `user_id` |
| HomeNest hiện tại | Cần viết lại phần lớn services và mô hình truy cập | Cần migration/canonical repository, nhưng giữ được logic nghiệp vụ |
| Graph unavailable | Nếu authoritative sẽ làm app nghiệp vụ phụ thuộc graph | Core vẫn chạy; projection có thể rebuild |
| Consistency | Một DB tránh cross-store business writes, nhưng integration Auth/Mongo vẫn còn | Event/outbox và reconciliation cần triển khai rõ |
| Vận hành đồ án | Tăng rủi ro migration toàn bộ app | Có thể triển khai theo giai đoạn và rollback |

### Khuyến nghị

**B chọn: transactional database làm canonical source; Neo4j là projection cho truy vấn quan hệ.** Với source hiện tại, không khuyến nghị đổi Neo4j thành nơi duy nhất ghi mọi dữ liệu. Có thể dùng PostgreSQL làm target canonical cho domain records khi phê duyệt migration; giữ auth credential handling trong auth service/store hoặc chuyển có migration an toàn. SQLite có thể tiếp tục cho local/demo ngắn hạn, nhưng cần centralize repositories và ownership trước khi nâng thành multi-service/shared deployment.

Quy tắc consistency khi được phê duyệt:

1. Mọi mutation nghiệp vụ ghi canonical store qua service/repository duy nhất.
2. Transaction ghi domain record + outbox event cùng transaction.
3. Worker project event sang Neo4j bằng deterministic IDs/upsert; unique event ID và source version chống xử lý lặp.
4. Retry có backoff, dead-letter/error state rõ; không báo người dùng rằng Graph đã cập nhật nếu projection còn pending.
5. Admin/AI decisions chỉ ghi canonical store; Graph không tự quyết định công khai/từ chối.
6. Reconciliation định kỳ so sánh canonical revision/fingerprint với Graph; rebuild projection từ canonical records.
7. Graph lỗi không chặn create/edit/search/valuation core; query nào bắt buộc Graph thì fallback an toàn hoặc trả trạng thái unavailable.
8. Snapshot valuation/report ghi source IDs + versions, để kết quả lịch sử không đổi khi source update.

## F. Những điểm thiếu liên kết hoặc có rủi ro

1. **Owner ID không thống nhất:** account email là khóa hiện tại; customer owner là `issuer|subject`; listing/profile có thể dùng username/email. Mọi seed/service phải có crosswalk chuẩn, không tự so chuỗi khác namespace.
2. **Listing và Property:** `property_uid` xuất hiện nhưng chưa chứng minh mọi listing có record Property canonical. NetworkX tự dựng `PROPERTY` là “unresolved observation”; đây là cách thận trọng đúng, không phải identity resolution.
3. **Customer documents:** payload JSON có owner-scoping nhưng listing ID không được bảo vệ bằng FK tới catalog; stale references được kiểm tra ở một số endpoint.
4. **Agent versions:** report được gắn record/fingerprint/revision nhưng không có một bảng AgentRun/Evidence dùng chung mọi agent.
5. **Status:** publication lifecycle hiện có `pending_price_review`, `published`, `changes_requested`, `price_rejected`; không đồng nhất `approved` với `published`. `publication_service.decide_pending_publication` yêu cầu Admin, fingerprint và không cho client tự publish.
6. **Location:** resolver có code tỉnh/phường trong một số luồng; các store/legacy listing có thể còn free text. Cần location versioning và alias mapping toàn quốc.
7. **Valuation:** estimator basic dùng exact location/type/sale cohort và asking price; diện tích không lọc cohort. Không được mô tả là model ML. Không có bằng chứng dữ liệu thật đã đủ phủ từng tỉnh/phường.
8. **Favorites:** profile JSON là danh sách IDs thay vì relation có FK/time; account/profile identity alignment phải xác minh.
9. **Graph:** Graph snapshot tối đa 200 records trong `relationship_graph.py`, không có mutation sync. Neo4j sandbox có dataset ID riêng và không tự chứa canonical catalog records.
10. **Demo seed hiện có trong working tree:** `scripts/seed_homenest_demo.py` và test liên quan là uncommitted. Script đang tạo `user_id` như `demo_user01`, trong khi auth nội bộ dùng email identity. Cần sửa mapping trước khi tin demo có thể hoạt động đầy đủ trong “tin của tôi”; `real_listing` cũng loại synthetic ở một số luồng kể cả khi `public_catalog` có chế độ demo. Các record seed không tương đương việc tạo qua toàn bộ publication workflow/Agent report/version history. Bản thiết kế này không chạy seed/reset.
11. **Demo geography:** fixture có các chuỗi địa chỉ phục vụ test, không phải nguồn địa giới authoritative. Không dùng nó cho định giá/agent vị trí real.
12. **Cross-database atomicity:** properties JSON, customer SQLite, publication SQLite và auth SQLite không có transaction chung. Cập nhật một nơi không đảm bảo nơi khác đồng bộ.
13. **Pipeline Mongo:** có boundary synthetic/training riêng; không có bằng chứng Mongo catalog đã đồng bộ với HomeNest listing IDs.

## G. Luồng dữ liệu mục tiêu và hiện trạng

### Luồng A — User đăng tin, Admin duyệt, User B favorite

| Bước | Canonical record/relationship | Quyền và điều kiện | Hiện trạng |
|---|---|---|---|
| A đăng | User, Listing draft + version; `POSTED_BY` | Authenticated owner; owner ID server-side | Listing JSON/service path tồn tại; chưa có FK thống nhất |
| Agent rà | AgentRun + report/evidence fingerprint | Service worker; report advisory | Publication worker/report có; shared AgentRun schema chưa |
| Admin quyết định | AdminAction/history; publication state | Admin + expected fingerprint/revision | `decide_pending_publication`; checks stale/duplicate/source changes |
| Public | `published_at`, public projection | Chỉ server Admin transition | Visibility predicate và public payload tồn tại |
| B tìm/favorite | listing result + Favorite(user,listing) | public listing; own favorite | search/favorite có; favorites JSON |
| Graph projection | update nodes/edges | outbox retry after canonical commit | Chưa có production-wide sync |

### Luồng B — valuation

User → validate subject/location → server selects public, real eligible samples → existing median or micro engine → `Valuation` snapshot with source IDs → owner-only history. Basic median endpoint uses exact location/type/sale asking prices; synthetic excluded in real catalog. Insufficient data returns no price. Existing Customer Portal preview/history APIs and ownership checks exist. Shared graph is not used to compute basic median.

### Luồng C — duplicate/Graph

Integrity scan snapshot → duplicate candidate group + pair evidence/fingerprint → Admin review action → only explicit confirmation creates `CONFIRMED_SAME_PROPERTY`; rejection records separate resolution. Existing engine/store supports candidate-only groups and Admin action history. NetworkX snapshot may visualize/analyze but does not mutate canonical Property. Persistent Neo4j sync not implemented for production.

### Luồng D — edit/version

Owner edit → new immutable `ListingVersion` target → queue review of new fingerprint → stale report invalid → Admin decision. Existing service checks fingerprints and requeues changed pending records; full canonical version entity/immutable listing history is not evidenced for every edit.

### Luồng E — government price

Admin stages legal document → maps/extracts rows → confirms document, rows, rules, administrative mapping and validity → activate version → Agent looks up separately from market benchmark. Current `GovernmentLandStore` implements staged/active/superseded, checksum, revision and verification. Synthetic fixture must never be activated/marked verified as an official source.

### Luồng F — Graph unavailable

Canonical write completes and outbox remains pending → Graph worker retries/reconciles. Graph may report unavailable; core catalog/authorization/valuation continue without graph-only enhancement. Current snapshot graph is read-only and optional, so it avoids core writes but no outbox/rebuild service currently proves production synchronization.

## H. Seed/test review and test matrix

### Existing tests found (not run in this design phase)

Relevant suites include `tests/test_auth.py`, `test_customer_portal_api.py`, `test_customer_portal_store.py`, `test_publication_service.py`, `test_publication_visibility.py`, `test_publication_reference_store.py`, `test_government_land_price.py`, `test_micro_location.py`, `test_listing_integrity_store.py`, `test_relationship_graph.py`, `test_relationship_graph_api.py`, `test_graph_store.py`, `test_graph_demo_data.py`, and `test_homenest_demo_seed.py`.

Their existence is not evidence that the full end-to-end shared-database scenario passes. This task did not run tests, create seed records, or inspect live DB contents.

| Requirement | Existing evidence/test | Fixture needed | Expected | Gap |
|---|---|---|---|---|
| Shared owner identity | `test_auth`, customer API | User UUID + auth identity mapping + listing | owner can access own listing | username/email/issuer mapping not canonical |
| User listing ownership | publication/customer tests | listing created via service by User A | A sees/edit; B denied | demo owner mapping needs correction |
| Search/detail public | customer API/UI tests | published + non-public same cohort | only public record returned | real/synthetic mode integration |
| Favorite | Customer UI/profile tests | User B favorite Listing A | persisted per B, not visible to A | JSON array; cross-service relation absent |
| Comparison | customer API tests | 2–4 public listings with sale/rent units | correct price-unit separation | comparison persistence not found |
| Valuation enough samples | valuation/service tests | ≥3+ independent same cohort listings with source IDs | price and exact source IDs reproducible | basic estimator currently no strong independence rule |
| Valuation insufficient | `test_user_valuation*` | cohort 0/1/low count | explicit insufficient_data, no fake price | keep method-specific threshold explicit |
| REAL/DEMO boundary | catalog/review/pipeline safety tests | tagged synthetic in canonical test DB | excluded in real estimation/training | every route/agent needs integration proof |
| Agent report freshness | publication tests | edit after report | stale report cannot approve new version | shared AgentRun storage missing |
| Admin decisions | publication tests | pending, passed/blocked, changed fingerprint | server-only audited transition | all requested states must match actual enum |
| Duplicate review | integrity tests | exact/near/conflicting cases | candidate only until decision | property identity confirmation path separate |
| Government land | gov price tests | staged source + effective rows | no result before verified activation | no official nationwide data supplied |
| Graph IDs/relationships | graph API/store tests | same canonical IDs with revision | projection reflects same source records | app listing writes not synchronized to Neo4j |
| Graph unavailable | graph API tests | force unavailable | core path works; graph action explicit unavailable | outbox/retry/reconcile absent |
| Seed idempotency | demo seed test exists | repeat same dataset twice | no duplicate account/listing/profile changes | current mapping and reset scope require review |
| Reset boundary | seed test | unrelated records/users in demo directory | only managed demo dataset removed | manifest/path safety needs stronger identity validation |
| Cross-store consistency | none identified as full E2E | forced failure between DB and graph | retry and reconciliation recover | no cross-DB transaction/outbox |

## I. Nguồn dữ liệu thực còn cần

- Quyền sử dụng và provenance cho real listing observations.
- Structured price observations có `observed_at`, transaction kind/period, area basis, independent source/owner keys.
- Địa giới chính thức có code, effective dates, aliases và lịch sử mapping.
- Nguồn chính thức bảng giá đất theo tỉnh/thành, văn bản/hiệu lực/sửa đổi đầy đủ; không có bằng chứng source đang chứa nationwide verified dataset.
- Verified micro-location evidence (alley/access/terrain etc.) với audit và fingerprint.
- Real valuation cohorts theo từng location/property type/transaction, đủ số nguồn độc lập và độ mới; 200–300 record toàn quốc không tự đảm bảo đủ mẫu.
- Model metadata, evaluation/backtest và certification nếu muốn tuyên bố validated ML. Basic HomeNest median không phải model ML.
- Terms/permission, retention, privacy basis cho contact/media/third-party listing imports.

## J. Kế hoạch P0/P1/P2

### P0 — Nguồn chuẩn, identity và boundary

| Công việc | Modules/data | Điều kiện hoàn thành | Rủi ro |
|---|---|---|---|
| Chốt authoritative store và ownership | `storage.py`, stores, API repositories | Một canonical repository cho listing, user reference, version/status; mọi API đọc cùng interface | Migration nhiều JSON/SQLite; rollback/backup |
| Chuẩn hóa principal → `user_id` | `auth_store.py`, customer APIs, profiles, listing ownership | Internal/OIDC crosswalk; owner tests qua login identity | Khóa email đang là identity; tránh mất quyền owner |
| Catalog/Listing schema + IDs | storage/services, migrations | unique canonical ID; legacy crosswalk; status and synthetic constraints | JSON legacy records thiếu fields |
| Cô lập DEMO/REAL | catalog/valuation/review/training | server-side mode; suite chứng minh synthetic bị loại toàn bộ real endpoints | accidental inclusion in market evidence |
| Manifest/reset safe | `scripts/seed_homenest_demo.py` hiện có | exact resolved demo root + signed/validated dataset manifest; dry-run/reset tests | seed đang uncommitted; phải review trước khi dùng |

### P1 — Evidence, agent lifecycle và projection

| Công việc | Modules/data | Điều kiện hoàn thành | Rủi ro |
|---|---|---|---|
| Versioned listing + review | `publication_service.py`, `listing_integrity_store.py` | reports bind version/fingerprint; every edit invalidates old decisions | chuyển embedded JSON history |
| Valuation source/sample provenance | estimator/customer valuation | result carries exact source IDs, sample-count policy, mode/method | thay output/API contract |
| Unified agent records | publication, national price, micro location, integrity | run, inputs, outputs, errors, versions queryable by Admin | PII and report retention |
| Outbox + Graph projection | relationship graph APIs, new worker/store | retry/idempotency/rebuild; graph failure doesn't lose canonical writes | operational complexity |
| E2E integrations | API/tests | all A–F flows pass with shared IDs and role boundaries | async worker timing |

### P2 — Coverage and operations

Official geography versioning, licensed real observations across target regions, verified government rows, graph monitoring/reconciliation, data quality dashboards, retention/privacy operations, performance sizing and independently evaluated ML candidate.

## K. Quyết định cần phê duyệt

1. Chọn canonical transactional store (giữ SQLite tạm thời hay chuyển PostgreSQL) và phạm vi migration.
2. Chấp thuận Neo4j là projection hay yêu cầu Neo4j authoritative; nếu authoritative cần chấp nhận viết lại transaction/persistence workflows.
3. Định danh User canonical và migration từ email/issuer-sub/username.
4. Quy tắc `Property` identity: điều kiện tạo/candidate/verification, ai được xác nhận.
5. Ngưỡng mẫu valuation riêng cho từng method/use case; không áp dụng chung ngưỡng agent publication.
6. Danh mục địa lý và nguồn được cấp phép; phạm vi địa phương cần demo.
7. Dữ liệu contact/media và retention; mức field được User/Admin nhìn thấy.
8. Graph sync latency, outage behavior, retry SLA và reconciliation cadence.
9. Chấp nhận seed/fixture chỉ sau khi sửa identity mismatch, status/report completeness và reset boundary.

## L. Phạm vi thực hiện phiên này

Đã khảo sát source và tạo tài liệu kiến trúc cùng test plan. Không chạy seed/reset, crawler/training hoặc migration trong phiên thiết kế này; không khẳng định các test pass hoặc external services đang chạy.
