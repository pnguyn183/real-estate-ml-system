# Audit tiến độ Phase 3

**Thời điểm:** 2026-11-19  
**Đánh giá tổng thể:** `PARTIAL` — Phase 3 có audit kiến trúc, rehearsal import fixture-only và một read-only listing integration giới hạn ở TEST; chưa nhập dữ liệu legacy và chưa có cutover.

## 1. Tóm tắt trạng thái

| Giai đoạn | Trạng thái | Bằng chứng hiện có | Kết luận |
|---|---|---|---|
| 3.1 — Audit kiến trúc/nguồn dữ liệu | `COMPLETED` (theo báo cáo trước) | [`SHARED_DATA_PHASE3.md`](SHARED_DATA_PHASE3.md) có current/target flow, schema inventory, rủi ro và module ownership. | Tài liệu nền có; source audit này cập nhật trạng thái và tạo báo cáo độc lập. |
| 3.2 — Migration dữ liệu | `PARTIAL` | [`shared_data/legacy_migration.py`](../../shared_data/legacy_migration.py#L30) chỉ cho phép fixture trong `tests/fixtures/shared_data`, bắt buộc synthetic/demo/fixture marker và chỉ ghi target TEST. Có ledger/crosswalk/quarantine. | Chưa phải importer cho `properties.json`, SQLite, Mongo hay dữ liệu người dùng. Không có dữ liệu root/demo được nhập. |
| 3.3 — Tích hợp shared-data | `PARTIAL` | Có truy vấn listing read-only, TEST-only cho customer search; flag mặc định `legacy`, có `shadow` và `postgresql`. Xem [`SHARED_DATA_INTEGRATION.md`](../architecture/SHARED_DATA_INTEGRATION.md). | Chỉ một route tìm kiếm được nối. Không có import real-data, production read/write, auth cutover hay legacy-store retirement. |
| 3.4 — Đồng bộ Graph | `PARTIAL` | Outbox worker tại [`shared_data/outbox.py`](../../shared_data/outbox.py), projection ownership/schema marker tại [`shared_data/graph.py`](../../shared_data/graph.py), TEST rebuild/reconcile tại [`shared_data/rebuild.py`](../../shared_data/rebuild.py). | Chỉ projection; rebuild/reconcile guard target TEST. Không chạy ở production/demo graph. |
| 3.5 — Kiểm thử tích hợp/regression | `PARTIAL` | Có focused API/repository, package, Docker image và isolated PostgreSQL TEST evidence chạy sau audit. | Chưa chạy toàn bộ suite/Neo4j integration; chưa có real-data parity hoặc rollback rehearsal. |

Không có giai đoạn nào chứng minh migration/cutover production hoàn tất. Phase 3 **không được đánh dấu `COMPLETED`**.

## 2. Nền Phase 2 được kế thừa

Phase 2 đã tạo:

- PostgreSQL/PostGIS schema với constraint/indexes và environment marker.
- `SharedDataRepository` cho một phần write flows và transaction-scoped outbox.
- Neo4j projection idempotent, event versioning, retry và soft-delete tombstone.
- Target guard chặn write ngoài `development`/`test`, tên DB/port/loopback phải khớp; graph cũng kiểm tra marker.

Config thực thi guard tại [`shared_data/config.py`](../../shared_data/config.py#L34), write transaction tại [`shared_data/db.py`](../../shared_data/db.py#L49). Migration được checksum/version hóa. Phase 2 không nhập dữ liệu và không thay app reads/writes; xem [`docs/SHARED_DATA_PHASE2.md`](../SHARED_DATA_PHASE2.md).

Điểm quan trọng: schema nền là có thật, nhưng “database dùng chung” chưa thành runtime fact. Write repository không đồng nghĩa mọi chức năng đã được tích hợp.

## 3. Phase 3.2 — fixture importer

### Phần đã có

- Chỉ chấp nhận JSON trong thư mục `tests/fixtures/shared_data`, không cho path tùy ý.
- Bắt buộc record có `fixture_only`, `is_synthetic`, `synthetic`, `is_demo`; kiểm tra key/owner/type/transaction/area/price/status.
- Tạo source fingerprint và UUID ổn định qua namespace/source key.
- Có batch ledger, crosswalk và quarantine.
- Hỗ trợ preview mặc định; `--apply` mới ghi và writer yêu cầu `HOMENEST_DATA_TARGET=test`.
- Test nguồn hiện diện tại [`tests/test_shared_data_legacy_migration.py`](../../tests/test_shared_data_legacy_migration.py); integration suite có thêm migration/import assertions.

### Phần chưa có / chưa được phê duyệt

- Không đọc/import root hoặc `runtime/homenest_demo` properties/users/accounts.
- Không import customer, moderation, publication, feedback, forum/messages hay session.
- Không import Mongo/Kafka hoặc giải quyết offset consistency.
- Không xử lý real address mapping, quyền sở hữu root↔demo, duplicate merge hoặc source-of-truth choice.
- Không có backup/rollback rehearsal cho dữ liệu thật.
- Không có migration report hiện hành về số record thực đã nhập; theo scope trước đó **0 legacy records được import**.

### Stub cần phân biệt

`shared_data/legacy_import.py`, `tests/test_legacy_import.py`, `tests/test_legacy_import_integration.py` hiện tồn tại nhưng đều **0 byte**. Chúng không phải importer hay test đã chạy; không được nhầm với `legacy_migration.py` và `test_shared_data_legacy_migration.py`. Giữ nguyên các file stub này cho tới khi chủ dự án xác nhận có thể xóa/triển khai.

## 4. Phase 3.3 — điểm chặn tích hợp

Sau audit, đã thêm một repository read/query và một flag chỉ cho customer listing search:

- `HOMENEST_CUSTOMER_LISTINGS_BACKEND` mặc định `legacy`; `shadow` và `postgresql` yêu cầu database target `test` với URL loopback đã được validate.
- Shared listing query dùng PostgreSQL read-only transaction, target marker, visibility/provenance, filters bằng parameters, stable ordering và page/count.
- Shadow chỉ log parity/counts; PostgreSQL errors/config errors không tạo success-shaped legacy fallback.
- Docker packaging hiện copy `customer_portal/` và `shared_data/`, cài `requirements-shared-data.txt`, và tiếp tục loại runtime/secrets/local SQLite khỏi image.

Phần còn lại chưa thay đổi:

- `AccountStore`/SQLite cho auth, role, browser session và audit.
- JSON/SQLite cho listing, customer portal, publication/integrity moderation, hồ sơ và các domain khác.
- Kafka/Mongo/model artifacts cho pipeline.

Shared `app_users` không có cấu trúc đủ để thay account/login/session hiện tại. Chuyển listing mà chưa chuyển owner crosswalk, authorization và moderation history có thể làm sai quyền truy cập hoặc mất ngữ cảnh. Hiện chỉ có cờ read-only TEST riêng cho customer search và shadow comparison; chưa có production read-old/write-new, dual-write, hoặc parity trên approved real data.

**Kết luận:** `PARTIAL` cho một read-only search route trên TEST; toàn bộ app vẫn chưa “gần cutover”.

## 5. Phase 3.4 — Graph projection

- Projection có schema version/owner marker; chỉ thao tác với nodes mang owner tag.
- Worker nhận outbox event và ghi Graph idempotently; lỗi transient được schedule retry, event malformed có thể thành permanently failed và cần requeue.
- [`shared_data/rebuild.py`](../../shared_data/rebuild.py#L216) chặn reconcile nếu target không phải TEST; `rebuild_projection` cũng guard TEST và không xóa graph.
- Reconciliation so sánh trạng thái node, version và relationships; extras được báo cáo, không tự xóa.
- Chưa có production rebuild/reconciliation, dashboards/SLO/lag monitoring hoặc quy trình vận hành graph production.

**Kết luận:** Logic cơ bản đã có nhưng chỉ là TEST capability; không chứng minh graph production-ready hoặc đã sync dữ liệu app.

## 6. Phase 3.5 — bằng chứng kiểm thử

### Bằng chứng lịch sử (không chạy lại)

`SHARED_DATA_PHASE3.md` ghi 9 test unit và 15 test tích hợp chạy trên PostgreSQL/PostGIS/Neo4j TEST tách biệt, dùng `tmpfs` và được gỡ sau đó. Phase 2 doc ghi 10 integration test trước Phase 3. Đây là kết quả lịch sử trong repo/session; audit hiện tại không lặp lại chúng.

### Kiểm tra hiện tại

- Không chạy tests, builds, type checks, UI, app startup hoặc DB service trong lượt này.
- [`tests/test_shared_data_integration.py`](../../tests/test_shared_data_integration.py#L12) skip nếu `HOMENEST_SHARED_DATA_INTEGRATION != "1"` và yêu cầu target TEST.
- `.github/workflows/validate.yml` không khởi động shared-data DB services; do đó CI job không tự chứng minh integration suite đã chạy với PostgreSQL/Neo4j.
- Frontend CI có lint/build nhưng không có browser/unit test.
- Workflow khai báo Python 3.12; local project `.venv` là Python 3.14.7. Không thay interpreter trong audit.

### Cấu hình đã xác minh

`docker compose ... config --quiet` pass với HomeNest, pipeline, và shared-data Compose; shared-data validation dùng placeholder process-only. Không có service nào được start/stop, không chạy migrations.

### Kiểm tra sau audit

- `tests/test_customer_portal_api.py` và `tests/test_shared_data_repository.py`: **22 passed**.
- `tests/test_deployment.py`: **8 passed, 6 subtests passed**.
- Isolated PostgreSQL TEST, synthetic fixture search variants: **1 passed, 6 deselected**. Dữ liệu DB dùng tmpfs; chỉ fixture explicit synthetic được nhập bằng importer TEST guard.
- Docker build pass; deployment check báo API imports và Streamlit first-page startup passed. Runtime image import của `api`/`customer_portal.api` pass; `.env`, secret file, SQLite files và `runtime/` không có trong image.
- Một lần pytest ban đầu bị Windows `PermissionError` do thư mục temp dùng chung; chuyển sang unique `--basetemp` và chạy lại thành công. Một lỗi placeholder `%` trong SQL được phát hiện bởi PostgreSQL integration test, đã sửa bằng wildcard escaping rồi chạy lại pass.
- Không chạy Neo4j, full shared-data integration suite, full project suite, valuation parity trên listings thật, migration real-data, hoặc production journey.

## 7. Gate còn thiếu để hoàn tất Phase 3

1. **Nguồn dữ liệu:** Chủ sở hữu quyết định root hay demo là nguồn; không nhập cả hai mặc định. Chọn chính sách cho 15 record không đủ synthetic marker và các record không xác minh được.
2. **Định danh:** Crosswalk người dùng, owner, listing, property, moderation/audit và source identity; uniqueness/duplicate policy có chứng cứ.
3. **Auth:** Quyết định auth authority, OIDC/local accounts, hash/session handling, role migration, session revocation, rollback.
4. **Repository contracts:** Hoàn thiện repository/use-case layer và flags cho các modules còn lại; giữ pagination/filter/search/valuation. Customer listing search hiện là TEST-only và chưa có approved real-data parity.
5. **Địa chỉ:** Xác nhận source/version chính thức, mapping evidence, geospatial split/merge procedure và unresolved behavior.
6. **Migration:** Snapshot nhất quán, dry-run, counts/checksum, quarantine, resumability, backup/restore và rollback rehearsal.
7. **Pipeline:** Kafka offset/Mongo snapshot, replay/idempotency, synthetic isolation; không dual-write tùy tiện.
8. **Regression:** Auth/role/Admin, listing review, CRUD, search/filter, valuation sample selection/price invariance, map/geocoder, customer portal, UI/API contract.
9. **Operations:** Monitoring outbox lag/retry/quarantine, backup, retention, recovery runbook, staged cutover/canary.
10. **Approval:** Rà soát độc lập trước khi chạy với real data; không xóa legacy store trước khi đối soát và sign-off.

## 8. Hành động audit

Audit ban đầu chỉ thêm báo cáo trong `docs/audit/`; sau đó implementation bổ sung Docker packaging, PostgreSQL read-only listing search, TEST-only mode guard, focused tests và hai tài liệu kiến trúc. Không có root/demo import, Graph operation, production mutation, hoặc Git history change. Danh sách đầu vào và câu hỏi cần chủ dự án quyết định ở [`PHASE3_COMPLETION_INPUT.md`](./PHASE3_COMPLETION_INPUT.md).
