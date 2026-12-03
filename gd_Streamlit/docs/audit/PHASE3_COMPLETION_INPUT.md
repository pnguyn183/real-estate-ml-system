# Đầu vào bàn giao cho AI Architect — hoàn tất Phase 3

Ảnh chụp kiến trúc trước migration Streamlit; các tham chiếu React bên dưới là lịch sử. API ML và pipeline vẫn độc lập.

Tài liệu này cô đọng bối cảnh, trạng thái và câu hỏi cần chốt trước khi lập kế hoạch hoặc triển khai tiếp. Đây **không** phải ủy quyền nhập dữ liệu hay cutover.

## 1. Mục tiêu

Hoàn thiện shared-data để các chức năng được chọn có thể dùng PostgreSQL/PostGIS làm nguồn canonical, giữ Neo4j là projection, giữ lịch sử/provenance và chuyển đổi có thể đối soát/rollback. Không được mặc định rằng mọi store cần bị thay ngay hoặc Mongo/Kafka phải bị loại bỏ.

## 2. Sự thật hiện trạng phải giữ

1. HomeNest Streamlit/FastAPI hiện dùng JSON và nhiều SQLite; một số luồng vừa gọi API vừa chạm store/domain.
2. React/`modeling.api` và Kafka/Mongo/ML là stack độc lập; không tự đồng bộ catalog với HomeNest.
3. `shared_data` có PostgreSQL/PostGIS schema, write repository, outbox worker, fixture-only importer và TEST-only Graph rebuild/reconcile; **không có app call site**.
4. Phase 3.2 importer chỉ nhận synthetic fixtures trong `tests/fixtures/shared_data`; không nhập root/demo/real/Mongo.
5. Root và `runtime/homenest_demo` là hai bộ dữ liệu khác nhau. Snapshot trước ghi demo catalog 195 records, trong đó 15 thiếu đủ synthetic markers. Không xem record thiếu marker là real.
6. Auth/session/account data không tương thích trực tiếp với shared `app_users`; không di chuyển password/session vào graph.
7. Graph demo `7474/7687` khác shared-data graph `7480/7481`. Không xóa/adopt graph có sẵn.
8. Không có migration/cutover production đã xác minh.

Chi tiết evidence: [`PROJECT_CURRENT_STATE.md`](./PROJECT_CURRENT_STATE.md), [`DATABASE_AND_DATA_FLOW.md`](./DATABASE_AND_DATA_FLOW.md), [`PHASE3_PROGRESS_AUDIT.md`](./PHASE3_PROGRESS_AUDIT.md), [`RISKS_AND_TECHNICAL_DEBT.md`](./RISKS_AND_TECHNICAL_DEBT.md).

## 3. Phạm vi nguồn và quyền sở hữu cần quyết định trước

### Nguồn dữ liệu

- Chọn rõ root workspace, `runtime/homenest_demo`, MongoDB real, hay chỉ fixture; không gộp mặc định.
- Xác định ai là owner của mỗi file/DB và ai phê duyệt snapshot.
- Xác định dữ liệu nào chỉ là demo/synthetic, dữ liệu nào được phép vận hành/định giá.
- Với record thiếu provenance/marker/owner/địa chỉ/tọa độ, giữ nguyên và quarantine/unresolved; không tự đoán.

### Auth và identity

- Giữ `AccountStore` làm credential authority hay chuyển account lifecycle sang hệ mới?
- OIDC subject và local account có cùng user identity không? Quy tắc link/unlink?
- Role Admin/Manager/User, disable account, password reset, session version, audit và browser session cần giữ thế nào?
- Khi cutover, có chủ ý thu hồi toàn bộ sessions không? Ai duyệt và thông báo?

### Listing/property/địa chỉ

- `property_uid` là identity của property hay chỉ nguồn tham khảo? Quy tắc khi ID thiếu/trùng/thay đổi?
- Listing ID integer và user ID string map sang UUID bằng namespace/crosswalk nào?
- Khi cùng listing xuất hiện ở root/demo/Mongo, đây là cùng record, bản sao hay hai listing độc lập?
- Chọn địa giới Việt Nam authoritative (nguồn, version, ngày hiệu lực, license). Ai duyệt mapping? Cách xử lý ward split/merge khi không có tọa độ?
- Canonical/legacy address, original payload, geocoder output, admin code và `address_status` cần lưu/hiển thị ra sao?

### Pipeline/ML

- MongoDB/Kafka tiếp tục là ingestion/training source hay listing mới sẽ đi vào PostgreSQL?
- Cách chụp consistent snapshot gồm Kafka offsets, Mongo collections và source URLs?
- Có cần dual-write, event bridge hay batch import? Chọn một giao thức idempotent có owner rõ ràng.
- Điều kiện loại synthetic, invalid, duplicate, unresolved và review-pending khỏi valuation/training là gì?
- Model feature schema có đổi không? Nếu có, cần regression/backtest và phê duyệt model riêng; migration storage không tự triển khai model mới.

## 4. Các domain và phụ thuộc

| Domain | Hiện tại | Phụ thuộc trước khi cutover |
|---|---|---|
| Auth/accounts | SQLite, API role policy, OIDC | Identity crosswalk, credential/session decision, role/authorization regression |
| Listing/property | JSON catalog, moderation/reference SQLite | Owner/property/listing mapping, duplicate policy, raw payload retention |
| Location | Form/geocoder/JSON evidence | Official dataset/version, verified alias, split/merge evidence, unresolved handling |
| Valuation | HomeNest estimator + pipeline model API | Sample selection parity, exact input/output snapshot, price invariance tests |
| Admin/integrity/publication | Nhiều SQLite + API routers | Audit actor/target mapping, status transitions, snapshot preservation |
| Customer portal | SQLite documents/matches/rate events | Owner/privacy/retention policy, transaction and access-control mapping |
| Scraper/processor/trainer | Kafka/Mongo/artifacts | Snapshot/offset protocol, idempotency, synthetic isolation, model reproducibility |
| Graph | Neo4j projection | Target ownership, marker/version, lag/repair runbook; không chứa credentials |

## 5. Lộ trình đề xuất có gate

### Gate A — Chốt kiến trúc

- Vẽ source-of-truth per entity/use case; xác định data owner và authorization boundary.
- Định nghĩa canonical ID, source key, crosswalk conflict policy, retention/audit requirements.
- Chốt API contracts và repository interfaces; không đổi hành vi business khi thay persistence.
- Quyết định có giữ Mongo/Kafka làm ingestion boundary hay chuyển dần.

**Không qua Gate A:** không chạy migration trên dữ liệu ngoài fixture.

### Gate B — Migration rehearsal cô lập

- Tạo snapshot/backup đã được chủ dữ liệu duyệt; verify checksum/restore.
- Làm dry-run cho từng source; report totals, importable, duplicates, unresolved, conflicts và quarantine.
- Dùng batch/resume/idempotency; ghi source fingerprint và crosswalk; không sửa/xóa source.
- Rehearse rollback/restore trên bản sao; so sánh counts và sampled business invariants mà không lộ PII.

**Không qua Gate B:** không kết nối migration tool tới root/demo/production stores.

### Gate C — Tích hợp một domain nhỏ

- Bắt đầu với domain ít rủi ro, có owner và rollback (chọn cùng operator).
- Dùng module-scoped flag; shadow read/compare trước, write cutover sau; không có hai nguồn cùng nhận writes độc lập.
- Kiểm tra auth/role, CRUD, optimistic concurrency, audit, duplicate handling và old-client compatibility.

### Gate D — Valuation/location parity

- Chạy fixed fixtures trước/sau storage change; kiểm tra sample set, tọa độ, input normalization, currency/units, output và sai số theo tiêu chí đã duyệt.
- Không thay thuật toán hoặc model artifact do migration.
- Giữ unresolved location không được dùng làm canonical ward match.

### Gate E — Staged release và vận hành

- Canary, monitor error/latency/read mismatch/outbox lag/quarantine; có rollback switch đã diễn tập.
- Backup/restore, requeue/replay, data retention, access review và incident owner được ghi thành runbook.
- Chỉ ngừng legacy writes/đọc legacy sau reconciliation và sign-off; không drop legacy database trong cùng đợt cutover.

## 6. Bộ kiểm thử bắt buộc khi triển khai tiếp

Không chạy trong audit này. Đây là yêu cầu đầu vào cho implementation:

- Config guard: từ chối host/port/database/graph target không đúng; không bao giờ kết nối nhầm demo/production.
- Migration: dry-run không ghi; apply idempotent; resume; checksum mismatch; crosswalk collision; duplicate source key; invalid/quarantined rows.
- Auth: local/OIDC login, role escalation prevention, user disabled, password reset, session revoke/version, audit continuity.
- Listing: CRUD, owner mapping, publication/moderation transitions, optimistic concurrency, favorites, duplicate sources.
- Address: verified/unresolved/conflict; same-name wards; merge/split; thiếu tọa độ; code/version mismatch; preserve raw coordinates/address.
- Search/filter: canonical IDs, old aliases, pagination/sort, visibility/authorization parity.
- Valuation: cùng subject + cùng candidate set + cùng sample count; giá không đổi do storage-only migration; geographic features remain unchanged.
- Pipeline: replay/idempotency, Mongo/Kafka snapshot, failed publish, offset commit behavior, synthetic exclusion.
- Graph: transaction/outbox retry, duplicate delivery, stale version, target marker mismatch, node/relationship reconciliation; extras không xóa tự động.
- Frontend/API: contract tests và browser smoke cho login, Admin, listing, valuation/map; hiện không có frontend test runner.
- Deployment: package inclusion, Docker build/startup, CI Python version; cần xử lý finding `customer_portal` không được copy trong root Dockerfile.

## 7. Quy tắc bảo vệ dữ liệu

- Không mở/in secret values, `.env`, credential file, password/hash/session fields.
- Không đưa personal data hoặc raw listing/user/customer payload vào log, report hoặc test output.
- Chỉ dùng synthetic fixtures cho test import, trừ khi chủ sở hữu phê duyệt rõ nguồn/bản sao và mục đích.
- Không tự tạo mapping/tọa độ/identity; không sửa giá, không xóa lịch sử, không ép `unresolved` thành resolved.
- Không chạy `compose up/down`, migrations, test integration, replay, seed, crawler, trainer hoặc Graph rebuild trừ khi task riêng được phê duyệt.

## 8. Deliverables cần có trước khi gọi Phase 3 hoàn tất

1. Architecture decision records: source-of-truth, identity, location dataset, pipeline ownership.
2. Domain mapping spec, migration manifest, source crosswalk/quarantine policy và privacy/retention rules.
3. Importer per source với dry-run, backup, resumability, idempotency, rollback và summary không chứa PII.
4. Repository/API integrations theo module và flags có default an toàn; read parity trước write cutover.
5. Test evidence mới cho DB integration, auth/admin, valuation/location, UI/API, data reconciliation.
6. Deployment/operations runbook: backup/restore, outbox alert/retry, migration resume, feature flags, rollback.
7. Sign-off có người chịu trách nhiệm về dữ liệu, auth, valuation, vận hành và release.

## 9. Trạng thái audit hiện tại

Audit đã xác thực cấu hình Compose ở chế độ chỉ parse (`config --quiet`), ghi metadata SQLite chỉ đọc và tạo các báo cáo trong `docs/audit/`. Không chạy tests/builds/migrations/services, không thay source, không đổi interpreter, không đọc secrets hay record values. Kết quả test 9+15 trong Phase 3 report được giữ là historical evidence; cần chạy lại có chủ đích khi được phép.
