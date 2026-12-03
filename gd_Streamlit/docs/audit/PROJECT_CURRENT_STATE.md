# Báo cáo trạng thái hiện tại của dự án

**Thời điểm kiểm tra:** 2026-11-19  
**Phạm vi:** Đọc source và tài liệu; kiểm tra metadata SQLite chỉ đọc; xác thực cấu hình Compose bằng `config --quiet`. Không chạy ứng dụng, kiểm thử, migration, Docker build hay thay đổi dữ liệu.  
**Kết luận tổng quát:** `PARTIAL` — dự án có nhiều luồng sản phẩm đang tồn tại song song. Shared-data PostgreSQL/Neo4j đã có schema và repository nền, nhưng chưa là nguồn dữ liệu vận hành của HomeNest, React hay pipeline.
Đây là ảnh chụp ngày 2026-11-19 trước khi loại bỏ React; các mục React bên dưới là trạng thái lịch sử, không mô tả mã hiện tại.

## 1. Kết luận điều hành

HomeNest hiện **chưa có một database dùng chung đang phục vụ tất cả chức năng**. Có ít nhất ba vùng vận hành tách biệt:

1. **HomeNest Streamlit/FastAPI** dùng JSON và nhiều SQLite store cho tài khoản, danh mục tin, hồ sơ/diễn đàn, khách hàng, kiểm duyệt, tham chiếu và các luồng phụ. Một số chức năng gọi API; một số vẫn gọi store/domain trực tiếp.
2. **React + pipeline ML** là stack khác: React dùng `modeling.api`; scraper → Kafka → Processor → MongoDB → trainer/model artifact → predictor/API. Stack này không tự đồng bộ listing sang HomeNest JSON/SQLite.
3. **`shared_data`** là nền tảng mới, có PostgreSQL/PostGIS, transactional outbox và Neo4j projection. Follow-up hiện có một call site TEST-only cho customer listing search; legacy vẫn mặc định và đây chưa phải production cutover.

Do đó, yêu cầu “database dùng chung cho tất cả chức năng” còn là kiến trúc mục tiêu, không phải mô tả runtime hiện tại. Chưa có bằng chứng về migration dữ liệu nghiệp vụ root/demo sang PostgreSQL.

## 2. Bản đồ kiến trúc hiện tại

```mermaid
flowchart LR
  Browser["Người dùng / trình duyệt"] --> Streamlit["HomeNest Streamlit<br/>app.py + web.py"]
  Streamlit --> HAPI["HomeNest FastAPI<br/>api.py"]
  Streamlit --> Legacy["Các store/domain legacy"]
  HAPI --> Legacy
  Legacy --> JSON["JSON<br/>catalog/profile/forum/messages"]
  Legacy --> SQLite["Nhiều SQLite<br/>auth/customer/moderation/reference"]

  Browser --> React["React/Vite"]
  React --> MAPI["modeling.api"]
  Scraper["Scraper"] --> Kafka["Kafka"]
  Kafka --> Processor["Processors"]
  Processor --> Mongo["MongoDB<br/>real + stress"]
  Mongo --> Trainer["Trainer"]
  Trainer --> Model["Model artifact"]
  Model --> MAPI

  HAPI -. "customer listing search; TEST only" .-> Shared["shared_data repository"]
  Shared --> PG["PostgreSQL/PostGIS<br/>canonical target"]
  PG --> Outbox["Transactional outbox"]
  Outbox --> Neo["Neo4j projection"]
  DemoNeo["Neo4j demo 7474/7687"] -. "dịch vụ riêng" .-> Streamlit
```

Tài liệu kiến trúc hiện tại và Phase 3 mô tả hai stack ứng dụng, pipeline riêng, cùng shared-data chưa được dùng trong runtime; tham khảo [`SHARED_DATA_PHASE3.md`](SHARED_DATA_PHASE3.md) và [`README.md`](../../README.md). Cấu hình có các Compose file riêng: [`compose.yaml`](../../compose.yaml), [`docker-compose.yml`](../../docker-compose.yml), [`compose.graph.yaml`](../../compose.graph.yaml), [`compose.shared-data.yaml`](../../compose.shared-data.yaml).

## 3. Thành phần, trạng thái và nguồn dữ liệu

| Thành phần | Trạng thái | Nguồn dữ liệu đang dùng | Ghi chú |
|---|---|---|---|
| HomeNest Streamlit | `COMPLETED` về mặt code; runtime chưa xác minh trong đợt audit | JSON/SQLite qua store/domain modules | `app.py` là giao diện chính; `web.py` bọc Streamlit và thêm endpoint cho phiên trình duyệt. |
| HomeNest FastAPI | `COMPLETED` về mặt code; runtime chưa xác minh trong đợt audit | JSON/SQLite và domain services legacy | `api.py` có auth, quản trị, listing review, định giá, customer portal, integrity, graph và government-land routers. Các endpoint chính bắt đầu tại [`api.py`](../../api.py#L341). |
| React/Vite | `COMPLETED` về mặt code; không có test UI | `modeling.api` | React là ứng dụng riêng, không dùng cùng API path với HomeNest. Frontend lint/build được cấu hình trong CI nhưng không có test runner/test script. |
| Scraper/Kafka/Processor/Mongo | `COMPLETED` về mặt code; runtime hiện tại `UNVERIFIED` | Kafka topics, MongoDB real/stress | Dữ liệu pipeline không tự nhập vào JSON catalog của HomeNest. Các hệ thống có offset và trạng thái riêng. |
| Trainer/predictor | `COMPLETED` về mặt code; runtime/model hiện tại `UNVERIFIED` | MongoDB và model artifacts | Đường dự đoán `modeling.api` tách với thuật toán định giá của HomeNest. |
| Shared-data PostgreSQL | `PARTIAL` | Chưa có dữ liệu app cutover được xác minh | Schema, config guard, transaction helper và write repository có; hiện có thêm một customer search read path chỉ cho TEST, legacy vẫn mặc định. |
| Shared-data Neo4j | `PARTIAL` | Projection phụ thuộc PostgreSQL outbox | Là projection, không phải nguồn sự thật. Rebuild/reconcile giới hạn TEST. |
| Neo4j demo hiện có | `UNVERIFIED` | Graph demo riêng | Không kiểm tra nội dung và không thay đổi graph này. Không đồng nhất với Graph target của shared-data. |

### Entry points và quyền sở hữu dữ liệu

- HomeNest API khởi tạo tại [`api.py`](../../api.py#L52); các route quản trị và định giá nằm trong cùng API. `web.py` tạo route phiên trình duyệt tại [`web.py`](../../web.py#L45).
- Launcher local nằm trong [`run_local.py`](../../run_local.py#L319). Root `Dockerfile` chạy `deployment_check.py` khi build.
- React khởi tạo từ `frontend/src/main.tsx`; trạng thái giao diện nằm trong `frontend/src/App.tsx`. Hợp đồng API nằm trong [`frontend/src/api/client.ts`](../../frontend/src/api/client.ts#L118).
- Pipeline có producer tại [`scraper/kafka_producer.py`](../../scraper/kafka_producer.py#L35), worker tại [`processing/kafka_to_mongo.py`](../../processing/kafka_to_mongo.py#L399), và model tại [`modeling/price_model.py`](../../modeling/price_model.py#L249).
- Shared-data CLI tại [`shared_data/cli.py`](../../shared_data/cli.py#L17); ghi PostgreSQL đi qua repository/transaction helper và phát outbox event.

## 4. Data store hiện có

### HomeNest JSON và SQLite

Các con số dưới đây là số hàng trong bảng, lấy bằng kết nối SQLite `mode=ro` và `COUNT(*)`; không đọc hoặc in giá trị tài khoản, nội dung listing hay dữ liệu khách hàng.

| File | Root workspace | `runtime/homenest_demo` |
|---|---:|---:|
| `accounts.sqlite3` — `accounts` / `account_audit` / `browser_sessions` | 9 / 6 / 3 | 14 / 1 / 3 |
| `customer_portal.sqlite3` — `customer_documents` / `customer_matches` / `customer_rate_events` | 10 / 0 / 10 | 11 / 0 / 11 |
| `listing_integrity.sqlite3` — `integrity_snapshots` / `integrity_duplicate_groups` / `integrity_group_members` / `integrity_listing_conflicts` / `integrity_quality_scores` / `integrity_audit_log` | 9 / 34 / 70 / 113 / 591 / 24 | 7 / 0 / 0 / 0 / 1260 / 14 |
| `publication_submissions.sqlite3` — submission history / owner metadata | 22 / 6 | 38 / 5 |
| `micro_location.sqlite3` — verified features / evidence audit | 0 / 0 | 0 / 0 |
| `publication_references.sqlite3` — publication references | 0 | 0 |
| `feedback.sqlite3` — feedback rows | 0 | 0 |

Root và demo là những dataset riêng biệt, với số lượng khác nhau. Không thể suy ra “demo là bản sao hiện hành” hoặc gộp chúng chỉ dựa trên tên bảng/file.

Tài liệu Phase 3 có snapshot listing/Mongo trước đó: `properties.json` có 195 bản ghi, trong đó 180 được đánh dấu synthetic/demo và 15 thiếu đủ marker để xác nhận là real; chỉ một bản ghi có trường tọa độ và tọa độ null. Snapshot Mongo được ghi nhận là rỗng tại thời điểm đó; đó là metadata của lần kiểm tra trước, không được truy vấn lại trong đợt audit này. Không xem các số liệu đó là kiểm kê mới hoặc dữ liệu production. Chi tiết và giới hạn xem [`SHARED_DATA_PHASE3.md`](SHARED_DATA_PHASE3.md).

### Shared-data schema

Migration [`0001_canonical_core.sql`](../../shared_data/migrations/0001_canonical_core.sql) tạo các nhóm: users/external identities, locations/aliases, properties/listings và versions, price observations, government documents/rows, valuations/samples, agent runs, admin actions, favorites và outbox. Migration [`0003_legacy_import_ledger.sql`](../../shared_data/migrations/0003_legacy_import_ledger.sql) thêm batch, crosswalk và quarantine.

Schema được thiết kế để tách `properties` khỏi `listings`, địa chỉ canonical khỏi legacy address, lưu trạng thái unresolved và provenance. Tuy nhiên:

- `app_users` không thay thế được đăng nhập hiện tại: không có các trường xác thực nội bộ, email/subject cục bộ và session/browser-session cần cho `AccountStore`.
- Customer listing search hiện có một call site TEST-only đến shared-data query qua `HOMENEST_CUSTOMER_LISTINGS_BACKEND`; giá trị mặc định vẫn là JSON legacy.
- Có repository query/read cho listing search, nhưng chưa chuyển listing detail, owner listings, saved searches/notifications, valuation, moderation hoặc các domain khác.
- Bảng location không tự cung cấp tập dữ liệu địa giới Việt Nam đã được xác minh; chưa chứng minh danh sách ward/province trong form được seed từ nguồn chính thức.
- Nhiều miền của app hiện tại chưa có schema/call site mapping tương đương (customer docs/matches, feedback, password reset/session, listing integrity, publication history, forum/messages, micro-location evidence).

## 5. Kiểm tra cấu hình và xác thực

Trong audit, các lệnh sau chạy thành công và **không khởi động hoặc thay đổi service/container**:

```text
docker compose -f compose.yaml config --quiet
docker compose -f docker-compose.yml config --quiet
docker compose -f compose.shared-data.yaml config --quiet
```

Shared-data Compose được kiểm tra với placeholder chỉ tồn tại trong process của lệnh. Không in hoặc đưa giá trị `.env`/credential vào báo cáo. Không chạy Compose `up`, `down`, build hay `exec`.

`.venv` đang dùng Python **3.14.7**. CI cấu hình Python **3.12**, root Dockerfile dùng `python:3.12-slim`. Không đổi interpreter và không cài dependency trong audit này.

**Phát hiện tại thời điểm audit:** [`Dockerfile`](../../Dockerfile) chỉ `COPY *.py`, `assets` và `.streamlit`; package `customer_portal` không được copy theo source khi đó. Đây là lỗi cấu hình có cơ sở tĩnh; Docker build không được chạy trong audit nên runtime failure khi đó chưa được xác minh.

## 6. Trạng thái kiểm thử và điều chưa xác minh

- Không chạy pytest/unittest, frontend tests, `deployment_check.py`, compile, lint, build hay runtime journey trong audit này.
- CI tại [`.github/workflows/validate.yml`](../../.github/workflows/validate.yml#L1) khai báo Python 3.12, `deployment_check.py`, pytest, compileall, kiểm tra Compose/Docker build; frontend chạy `npm ci`, lint và build. Đây là nội dung cấu hình, không phải bằng chứng CI hiện tại đã pass.
- Integration test shared-data được skip nếu `HOMENEST_SHARED_DATA_INTEGRATION` khác `1`; CI không khởi động các PostgreSQL/Neo4j shared-data test services theo workflow đã đọc.
- React không có frontend test script/framework hoặc `*.test.*`/`*.spec.*` được ghi nhận trong audit frontend. Lint/build không tương đương runtime/auth/browser tests.
- Mongo collection counts, Kafka offsets, model artifact đang phục vụ, container health, graph contents và OIDC provider đều `UNVERIFIED` trong lượt này.
- Kết quả test shared-data cũ (9 unit và 15 integration được báo cáo trong Phase 3) là bằng chứng lịch sử được dẫn lại, không phải kết quả chạy lại của audit.

## 7. Thay đổi của audit

Audit ban đầu chỉ tạo năm báo cáo trong `docs/audit/`; sau audit đã có implementation follow-up được ghi dưới đây. Danh mục và tiêu chí chuyển tiếp được trình bày tại [`PHASE3_PROGRESS_AUDIT.md`](./PHASE3_PROGRESS_AUDIT.md), [`RISKS_AND_TECHNICAL_DEBT.md`](./RISKS_AND_TECHNICAL_DEBT.md) và [`PHASE3_COMPLETION_INPUT.md`](./PHASE3_COMPLETION_INPUT.md).

## 8. Follow-up implementation sau audit

- Đã sửa Docker packaging cho `customer_portal/` và `shared_data/`, cài PostgreSQL dependency từ `requirements-shared-data.txt`, và xác nhận image không chứa `.env`, secrets, local SQLite hay `runtime/`.
- Đã thêm shared-data read-only listing query và nối đúng một endpoint tìm kiếm khách hàng sau feature flag; `legacy` vẫn mặc định, `shadow`/`postgresql` giới hạn TEST.
- Validation mới nhất và các giới hạn được ghi tại [`SHARED_DATA_INTEGRATION.md`](../architecture/SHARED_DATA_INTEGRATION.md). Không có root/demo import, production cutover hoặc thay đổi auth/model/valuation.
