# Rủi ro và nợ kỹ thuật

**Thời điểm:** 2026-11-19  
**Phạm vi:** Đánh giá kiến trúc, dữ liệu và khả năng vận hành dựa trên source/tài liệu đã đọc. Đây không phải pentest/security review. Không chạy test hoặc thay đổi ứng dụng.

## 1. Tóm tắt mức độ

| Mức | Số lượng | Ý nghĩa |
|---|---:|---|
| Cao (H) | 5 | Có thể làm sai tuyên bố “shared database”, hỏng build/deploy, làm mất owner/auth semantics hoặc import nhầm dữ liệu. Cần xử lý trước cutover. |
| Trung bình (M) | 6 | Có thể gây sai lệch tìm kiếm/định giá, khó phục hồi hoặc thiếu bằng chứng chất lượng. Cần xử lý trước mở rộng production. |
| Thấp (L) | 3 | Tăng khó khăn bảo trì hoặc dễ gây hiểu nhầm; xử lý theo kế hoạch. |

## 2. Rủi ro cao

### H1 — Shared-data chưa phải nguồn dữ liệu runtime

**Bằng chứng:** Repository PostgreSQL/outbox tồn tại nhưng app, auth, Admin, valuation, customer portal và pipeline tiếp tục dùng JSON/SQLite/Mongo. Chưa thấy call site, read repository hay backend cutover flag.  
**Tác động:** Một số luồng có thể đọc trạng thái khác nhau; “một DB dùng chung cho mọi chức năng” không đúng với runtime. Ghi đồng thời vào hai nguồn không có conflict protocol sẽ tạo drift.  
**Giảm thiểu:** Không gọi migration/cutover là hoàn tất; tích hợp từng use case qua repository contracts, source-of-truth rõ ràng, shadow read/diff và flag rollback.

### H2 — Root và runtime demo là dataset khác nhau, có synthetic/unclassified listings

**Bằng chứng:** SQLite table counts root và demo khác nhau; Phase 3 snapshot ghi 195 demo listings, 180 có đủ synthetic markers, 15 thiếu markers, tọa độ phần lớn không có.  
**Tác động:** Import nhầm demo vào thị trường, hợp nhất tài khoản/listing sai, tạo mẫu so sánh hoặc training sai, thay đổi giá trị định giá.  
**Giảm thiểu:** Chủ dự án phải chọn nguồn; quarantine mọi bản ghi thiếu marker/provenance; synthetic exclude ở repository/query/model boundary; không tự merge root/demo.

### H3 — Shared schema chưa thay thế auth/session

**Bằng chứng:** `AccountStore` lưu auth nội bộ, role, password hash/salt, session và audit trong SQLite; Phase 2 `app_users` không chứa credential/session fields cần cho login hiện tại.  
**Tác động:** Cutover thiếu owner/auth mapping có thể khóa tài khoản, làm sai role Admin/Manager/User hoặc làm mất audit/session revocation.  
**Giảm thiểu:** Tách identity khỏi credential; chọn auth source authority; migration plan có session revocation, role policy tests, ownership crosswalk và rollback.

### H4 — Root Docker image thiếu package `customer_portal`

**Bằng chứng tĩnh:** [`Dockerfile`](../../Dockerfile#L6) copy `*.py` ở root nhưng không copy `customer_portal/`; [`api.py`](../../api.py#L27) import package đó và `deployment_check.py` import API.  
**Tác động:** Có khả năng image build/startup fail với `ModuleNotFoundError`; ảnh hưởng đường deploy HomeNest.  
**Trạng thái:** `UNVERIFIED` ở runtime — audit không chạy Docker build theo scope. Đây là phát hiện static có độ tin cậy cao.  
**Giảm thiểu:** Sửa packaging có kiểm soát ở nhiệm vụ riêng; thêm kiểm tra package inclusion và Docker build test. Không coi CI/build pass lịch sử là xác nhận cho trạng thái hiện tại nếu chưa kiểm tra commit/worktree tương ứng.

### H5 — Importer Phase 3 không xử lý dữ liệu legacy thực

**Bằng chứng:** [`shared_data/legacy_migration.py`](../../shared_data/legacy_migration.py#L46) giới hạn input trong `tests/fixtures/shared_data`; `import_fixture` bắt buộc TEST. Các file `legacy_import.py`, `test_legacy_import.py`, `test_legacy_import_integration.py` là 0 byte.  
**Tác động:** Chưa có backup/restore, idempotency, mapping/quarantine tổng quát cho JSON/SQLite/Mongo. Nếu gọi nhầm importer fixture cho yêu cầu production thì dữ liệu thật vẫn không được xử lý.  
**Giảm thiểu:** Viết importer nguồn cụ thể sau khi phê duyệt; chỉ dry-run trên bản sao; manifest, checksum, batches, crosswalk, quarantine, restore và đối soát.

## 3. Rủi ro trung bình

### M1 — Shared-data hiện chủ yếu có write model, thiếu query/use-case layer

**Bằng chứng:** Phase 3 report mô tả repository có các write cho một số entity, không có production-facing read/query repositories.  
**Tác động:** Search/filter/catalog/valuation không thể chuyển an toàn chỉ bằng đổi DSN; dễ bỏ sót eligibility, pagination, sorting, role scope và sample rules.  
**Giảm thiểu:** Định nghĩa query contracts và parity tests cho từng use case trước read cutover.

### M2 — Địa chỉ có schema nhưng chưa có địa giới authoritative được xác minh

**Bằng chứng:** `locations`/alias/PostGIS hỗ trợ biểu diễn, nhưng audit không xác nhận dataset hành chính/version đã seed hoặc form/geocoder/pipeline/ML cùng dùng nó.  
**Tác động:** Alias không có chứng cứ có thể gán sai ward/point, làm lệch filter, vị trí và valuation.  
**Giảm thiểu:** Chốt nguồn/version, reviewer evidence, boundary-based split/merge mapping; giữ unresolved khi thiếu chứng cứ; giữ nguyên tọa độ/giá.

### M3 — Nhiều store nhỏ không nằm trong schema/cutover

**Bằng chứng:** Customer portal, integrity, publication, feedback, micro-location, forum/messages có riêng SQLite/JSON và audit histories.  
**Tác động:** Migrate listing/account đơn lẻ có thể làm mất document ownership, moderation state, rate limiting, history hoặc reference links.  
**Giảm thiểu:** Lập inventory theo domain/entity/owner/retention và triển khai theo thứ tự phụ thuộc.

### M4 — Kafka/Mongo và PostgreSQL không có transaction chung

**Bằng chứng:** Pipeline commit offset, ghi Mongo, publish topic theo từng bước; shared-data outbox không được pipeline dùng.  
**Tác động:** Retry có thể lặp hoặc bỏ sót event nếu không có checkpoint/idempotency protocol phù hợp; dual-write tạo trạng thái lệch.  
**Giảm thiểu:** Chọn ownership/snapshot strategy; outbox/inbox hoặc checkpoint được kiểm thử; giữ idempotency key/source provenance.

### M5 — Graph là projection TEST, chưa có production operations

**Bằng chứng:** `rebuild_projection`/`reconcile_projection` giới hạn TEST. Unexpected nodes được báo cáo, không tự xóa; outbox failed cần requeue thủ công.  
**Tác động:** Không thể suy rộng test rebuild thành production recovery; lag/permanent failure có thể tồn đọng.  
**Giảm thiểu:** Thiết kế vận hành, monitoring lag/failures, alerting, replay/reconciliation và restore; giữ projection non-authoritative.

### M6 — Kiểm thử UI và tích hợp runtime chưa đủ bằng chứng

**Bằng chứng:** Frontend có lint/build nhưng không có test runner/browser tests; shared-data integration skip nếu không có biến/service TEST; audit không chạy tests. CI workflow là cấu hình, không phải kết quả mới.  
**Tác động:** API contract, auth journey, map interactions và end-to-end data parity không được chứng minh qua test trong lượt này.  
**Giảm thiểu:** Thêm targeted contract/UI smoke tests và chạy integration trên environment cô lập ở workflow có chủ đích.

## 4. Nợ kỹ thuật mức thấp

### L1 — Tài liệu không đồng nhất theo thời điểm/scope

`README.md`, `DOCKER.md`, `DEPLOYMENT.md`, `docs/PROJECT_STATUS.md`, Phase 2/3 report và Compose files mô tả các stack khác nhau. Ví dụ `DEPLOYMENT.md` nói không có PostgreSQL service trong checkout trong khi có `compose.shared-data.yaml` riêng; nội dung này có thể đúng theo runtime deployment nhưng dễ gây hiểu nhầm. Cần ghi rõ ngày, scope và command Compose tương ứng.

### L2 — Stub rỗng dễ bị hiểu nhầm là implementation

Ba file legacy-import 0 byte tồn tại cạnh importer fixture thực. Không xóa tùy tiện; thêm trạng thái placeholder rõ ràng hoặc triển khai/chuyển tên sau khi xác nhận ownership.

### L3 — Python local khác CI/Docker

`.venv` là Python 3.14.7; CI và root Docker dùng 3.12. Hiện không đổi interpreter và không chạy test, do đó chưa có bằng chứng tương thích toàn suite ở 3.14. Cần test ma trận theo runtime được hỗ trợ, không suy luận từ một phiên bản.

## 5. Khuyến nghị thứ tự xử lý

1. Xác nhận nguồn canonical và mục đích từng Compose stack; giữ root/demo/pipeline tách nhau.
2. Xử lý packaging Docker và cập nhật build check.
3. Hoàn thiện domain inventory + data contract, đặc biệt auth/user ownership và listing/property crosswalk.
4. Xác minh authoritative location dataset, xử lý unresolved/synthetic, kiểm tra valuation invariants.
5. Thiết kế generic migration/recovery trên snapshot cô lập; không dùng real data trước approval.
6. Thêm repository read/write contracts, flags per module và parity/rollback tests.
7. Chỉ sau đó mới shadow traffic/canary; giữ legacy store cho tới khi đối soát và sign-off.

Không có rủi ro nào trong báo cáo này được khắc phục bằng audit hiện tại. Audit chỉ tạo tài liệu; không sửa source hay dữ liệu.
