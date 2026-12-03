# HomeNest — Báo cáo sẵn sàng dữ liệu

**Ngày chụp dữ liệu:** 2026-11-19  
**Kết luận:** `PARTIAL` cho demo tổng hợp có kiểm soát; `NOT READY` cho định giá bất động sản thực và trình diễn end-to-end toàn hệ thống.

## 1. Kết luận điều hành

- `runtime/homenest_demo` có **180/180 tin được đánh dấu synthetic**, ID dương duy nhất, địa chỉ mã hóa theo danh mục hiện hành; manifest xác nhận dataset riêng. Đây là nguồn phù hợp để trình diễn dữ liệu giả lập, không phải dữ liệu thị trường.
- Có **123 tin công khai trong catalog demo** (104 bán, 19 thuê). Basic valuation có 104 nhóm địa chỉ/loại tài sản, mỗi nhóm chỉ có một mẫu. Kiểm tra engine vi mô trong bộ nhớ cho 104 đầu vào bán dạng nhập tự do (không truyền `listing_id`) nhận ít nhất 3 mẫu `same_area`, nhưng không có cohort cùng dự án/tòa nhà; nếu định giá chính một listing, self-sample sẽ bị loại. Đây vẫn là mô phỏng bằng giá chào synthetic.
- `properties.json` ở root có 195 tin: **180 synthetic và 15 không đủ provenance để phân loại**. Theo quy tắc audit, 15 tin phải quarantine/unresolved, không được gọi là dữ liệu thật. Mặc dù vậy, các bộ lọc ứng dụng hiện loại synthetic đã gắn nhãn chứ không buộc mọi tin phải có provenance đã xác minh.
- Số mẫu có thể xác nhận là **dữ liệu thật đủ điều kiện định giá: 0**. Giá chào trong tin đăng không phải giá giao dịch đã xác nhận.
- Không có tọa độ hợp lệ trong cả hai catalog bất động sản. Bản đồ có thể hiển thị tổng quan hoặc gợi ý Photon do người dùng chọn, nhưng chưa có bằng chứng vị trí căn nhà/thửa đất.
- Cả hai catalog không có source URL/record ID hoặc verified marker cho listing; cũng không có image reference/file. Trang chi tiết không thể chứng minh nguồn đăng hoặc trình diễn ảnh listing thật.
- PostgreSQL/PostGIS hiện chỉ có migration/schema trong source; môi trường kiểm tra không có `HOMENEST_DATABASE_URL`, container PostgreSQL hoặc listener PostgreSQL. MongoDB kết nối đọc được nhưng hai database `real_estate_db` và `real_estate_stress_db` đều có 0 documents trong các collection hiện có. API ML trả trạng thái `initializing`; `/ready` trả HTTP 503.
- Demo dataset hợp lệ nhưng **chưa được kích hoạt trong tiến trình kiểm tra**: `HOMENEST_DATA_DIR` chưa đặt, `HOMENEST_DEMO_MODE` tắt. Không có listener HomeNest Streamlit 8501 hoặc HomeNest API 8000. Không có kiểm thử đăng nhập hay hành trình UI end-to-end trong audit này.

## 2. Phạm vi và phương pháp

Đã đọc năm báo cáo hiện có: [`PROJECT_CURRENT_STATE.md`](./PROJECT_CURRENT_STATE.md), [`DATABASE_AND_DATA_FLOW.md`](./DATABASE_AND_DATA_FLOW.md), [`PHASE3_PROGRESS_AUDIT.md`](./PHASE3_PROGRESS_AUDIT.md), [`RISKS_AND_TECHNICAL_DEBT.md`](./RISKS_AND_TECHNICAL_DEBT.md), và [`PHASE3_COMPLETION_INPUT.md`](./PHASE3_COMPLETION_INPUT.md); đối chiếu thêm các luồng storage, API, catalog, valuation, map, pipeline, schema và seed liên quan.

SQLite chỉ mở bằng `mode=ro`, dùng schema/foreign-key metadata và `COUNT(*)`. JSON chỉ được đọc để tính tổng hợp; không xuất nội dung bản ghi. MongoDB chỉ được ping và đếm documents theo collection. API ML chỉ nhận GET `/health` và `/ready`. Không đọc credential file, password/hash, dữ liệu cá nhân hoặc nội dung listing; không ghi/xóa database, seed, migrate, crawl, train, tạo/xóa container. Neo4j và Kafka không được truy vấn nội dung.

Các số đếm dưới đây là snapshot của workspace và các service local đang chạy, không đại diện production. Một số con số trong báo cáo cũ là snapshot lịch sử; ví dụ inventory cũ ghi 195 tin trong demo runtime, còn kiểm tra hiện tại thấy 180. Không gộp root và demo.

## 3. Kiểm kê nguồn dữ liệu

### 3.1 JSON và catalog

| Nguồn | Root | `runtime/homenest_demo` | Phân loại / nhận xét |
|---|---:|---:|---|
| `properties.json` | 195; 180 synthetic, 15 thiếu marker/provenance; 0 cặp tọa độ hợp lệ (1 cặp có mặt nhưng không hợp lệ); 0 canonical address; 1 cặp tỉnh/phường có mã | 180; toàn bộ synthetic; 180 có canonical address và mã tỉnh/phường; không có cặp tọa độ | Root không được coi là nguồn thật; demo được đánh dấu rõ |
| Trường cốt lõi | 195/195 có giá dương, diện tích dương, loại và trạng thái | 180/180 có giá dương, diện tích dương, loại và trạng thái | Đầy đủ giá trị không chứng minh tính thật |
| Provenance/media | 0 source URL, 0 source record ID, 0 verified marker; 0 listing có image reference/file | 0 source URL, 0 source record ID, 0 verified marker; 0 listing có image reference/file | Synthetic marker chỉ chứng minh dữ liệu giả lập; không có nguồn listing/ảnh để kiểm chứng |
| `publication_status=published` | 123 | 123 | Root còn 14 bản ghi không đánh dấu synthetic trong tập công khai theo visibility trước các chặn fixture bổ sung |
| `users.json` | 22 khóa người dùng | 12 khóa người dùng | Chỉ đếm; không đọc/in hồ sơ |
| `forum.json` / `messages.json` | 3 / 7 phần tử | 0 / 0 phần tử | Chỉ đếm; không đọc/in nội dung |
| `demo_manifest.json` | — | Khớp dataset ID, isolated/synthetic, đường dẫn và listing count 180; 180 ID dương duy nhất; manifest khai báo 12 tài khoản demo và 12 email demo-domain được đếm read-only trong SQLite (14 tài khoản tổng) | Manifest dữ liệu hợp lệ; chưa có nghĩa chế độ demo đang bật |

`storage.py` mặc định đọc thư mục repository nếu không có `HOMENEST_DATA_DIR`; các file `properties.json`, `users.json`, `messages.json`, `forum.json` cùng được chọn theo thư mục đó ([`storage.py`](../../homenest/data/storage.py#L12-L18)). Demo chỉ được nhận diện khi biến môi trường, thư mục, manifest và marker từng bản ghi cùng khớp ([`active_demo_dataset_id()`](../../customer_portal/services/catalog.py#L48-L83)).

`runtime/homenest_demo/demo_credentials.json` và file metadata di trú địa chỉ chỉ được ghi nhận tồn tại theo tên; nội dung không được mở. Root và demo là hai bộ dữ liệu khác nhau, không phải bản sao đồng bộ.

### 3.2 SQLite: schema, quan hệ và số hàng

Đã kiểm tra 7 database trực tiếp ở root và 7 database cùng tên trong demo runtime. Không đọc giá trị hàng.

| Database | Root: bảng/số hàng đáng chú ý | Demo: bảng/số hàng đáng chú ý |
|---|---|---|
| `accounts.sqlite3` | `accounts` 9; `account_audit` 6; `browser_sessions` 3 | `accounts` 14; `account_audit` 1; `browser_sessions` 3 |
| `customer_portal.sqlite3` | `customer_documents` 10; `customer_matches` 0; `customer_rate_events` 10 | `customer_documents` 11; `customer_matches` 0; `customer_rate_events` 11 |
| `feedback.sqlite3` | `feedback` 0; `feedback_audit` 0; `feedback_schedule` 1 | `feedback` 0; `feedback_audit` 0; `feedback_schedule` 2 |
| `listing_integrity.sqlite3` | snapshots 9; duplicate groups 34; group members 70; conflicts 113; quality scores 591; audit log 24; admin actions 0; scan jobs 12 | snapshots 7; duplicate groups/group members/conflicts 0; quality scores 1,260; audit log 14; admin actions 0; scan jobs 7 |
| `micro_location.sqlite3` | verified features 0; evidence audit 0 | verified features 0; evidence audit 0 |
| `publication_references.sqlite3` | references 0; audit 0; metadata 1 | references 0; government documents 0; government rows 0; schema/meta 1; audit 0 |
| `publication_submissions.sqlite3` | submission history 22; owner metadata 6 | submission history 38; owner metadata 5 |

Các foreign key quan sát được chủ yếu nằm trong từng SQLite: `customer_matches.search_id → customer_documents.id`; feedback audit → feedback và feedback actor → schedule; integrity groups/snapshot inputs → integrity snapshots. Account audit/session không có FK hiển thị tới account; micro-location và publication reference lưu listing/location identity riêng; submission history không có FK tới catalog JSON. Các store này không có transaction chung, nên số hàng không chứng minh tính nhất quán end-to-end.

Schema root/demo có sai khác: demo `micro_location.sqlite3` có thêm `active`; demo `publication_references.sqlite3` có các bảng government document/row/schema mà root không có. Cần migration/schema version thống nhất trước khi tuyên bố hai môi trường tương đương.

### 3.3 PostgreSQL/PostGIS, MongoDB, Kafka và Neo4j

| Store | Bằng chứng runtime | Schema / nội dung / kết luận |
|---|---|---|
| PostgreSQL/PostGIS | Không có container/listener PostgreSQL; `HOMENEST_DATABASE_URL` không được đặt trong môi trường kiểm tra | Source có migrations cho `app_users/auth_identities`, cây `locations` + alias, `properties/listings` + versions, observations, government rows, valuations/samples, agent runs, admin actions, favorites, outbox và ledger/quarantine. Không có count dữ liệu runtime. Cấu hình chỉ chấp nhận loopback Development/Test; customer listing backend mặc định là `legacy`, nhánh PostgreSQL/shadow bị giới hạn TEST ([`shared_data/config.py`](../../shared_data/config.py#L26-L88), [`customer_portal/api.py`](../../customer_portal/api.py#L27-L83)). |
| MongoDB | `ping` thành công; service local đang healthy | `real_estate_db`: `listings_raw`, `training_features`, `invalid_records`, `offset_checkpoint`, `price_anomaly_thresholds` đều 0. `real_estate_stress_db`: cùng 5 collection đều 0. Không có document/relationship để dùng làm ML hoặc nguồn tin. |
| Kafka | Ba broker local đang chạy; không đọc topic hay offset | Code/tài liệu khai báo raw/features, stress raw/features và AI input/results/DLQ. Không có bằng chứng số message, consumer lag hay một listing đã đi hết pipeline. |
| Neo4j | Container `homenest-review-graph-neo4j-1` đang healthy; không dùng credential để truy vấn | Source shared-data có projection có target/schema/owner guard; tài liệu xác định graph review demo là sandbox riêng. Không xác nhận node/relationship hiện tại; không xem graph này là catalog chính ([`shared_data/graph.py`](../../shared_data/graph.py#L14-L128), [`HOMENEST_UNIFIED_DATA_ARCHITECTURE.md`](../../docs/HOMENEST_UNIFIED_DATA_ARCHITECTURE.md#L20-L28)). |

Schema PostgreSQL là thiết kế có quan hệ rõ hơn các store legacy, nhưng hiện chưa chứng minh có data seed/import hoặc được dùng cho tất cả chức năng. Các migration/import tests không phải bằng chứng về production cutover.

## 4. Đánh giá chất lượng và điều kiện dùng dữ liệu

| Phân loại | Số lượng hiện kiểm chứng | Quyết định |
|---|---:|---|
| Demo synthetic ở `runtime/homenest_demo` đạt manifest/marker/ID và địa chỉ mã hóa | 180/180 | Cho phép dùng trong demo mode cô lập; phải hiển thị disclaimer |
| Tin demo công khai | 123 (104 bán, 19 thuê) | Dùng được cho danh sách/search demo |
| Demo basic valuation | 104 nhóm bán theo địa chỉ/loại, mỗi nhóm 1 mẫu; 0 nhóm có ít nhất 2 mẫu | Có thể trình diễn một giá tham khảo từ một mẫu; không chứng minh median nhiều mẫu/biên giá tin cậy. Nếu định giá chính tin đó và loại self-sample thì nhóm một mẫu không còn mẫu |
| Demo micro valuation | Kiểm tra in-memory trên 104 input bán nhập tự do (không có `listing_id`): cả 104 có ≥3 mẫu `same_area`, tối đa 27; không có kết quả cùng building/project trong cấu hình input kiểm tra | Có thể trình diễn fallback mô phỏng `same_area`; định giá listing sẽ loại self-sample và có thể còn ít mẫu hơn. Không có dữ kiện vi trí đã xác minh và không phải định giá thật |
| Root synthetic | 180 | Cấm dùng làm dữ liệu real/ML; chỉ dùng demo nếu có cách ly và disclaimer |
| Root không đủ provenance | 15 tổng; 14 nằm trong tập công khai theo visibility và không có marker synthetic được nhận diện trong lượt đếm | Quarantine/unresolved; không gán là real. `real_listing()` lọc marker/fixture đã biết nhưng không yêu cầu nguồn ngoài được xác minh ([`catalog.py`](../../customer_portal/services/catalog.py#L24-L45), [`catalog.py`](../../customer_portal/services/catalog.py#L85-L91)) |
| Tin đủ điều kiện định giá real với nguồn thật đã xác minh | 0 | Chưa có cơ sở cho định giá real; các record thiếu marker không được tính vào đây |
| Tọa độ bất động sản hợp lệ | 0 root, 0 demo | Không demo được vị trí chính xác từ catalog; không suy tọa độ từ mã phường |
| Bằng chứng micro-location đã xác minh | 0 root, 0 demo | Chưa có bộ dữ kiện đường/hẻm/ngập/dự án đã được người có thẩm quyền xác minh |
| Dòng giá Nhà nước trong SQLite | 0 | Không có benchmark giá đất đã nạp |

Danh mục địa chỉ offline có 34 tỉnh/thành và 3.321 phường/xã; README ghi nguồn NSO và bản số hóa có phiên bản, đồng thời nêu danh mục không chứa tọa độ ([`listing_address.py`](../../homenest/listings/listing_address.py#L15-L54), [`assets/data/README.md`](../../assets/data/README.md)). `national_price_sources.json` tự khai báo chỉ có metadata, 10 tỉnh metadata được kiểm tra, 1 xung đột, 23 thiếu và **0 price rows imported**; đây không phải dữ liệu giá để định giá ([`national_price_sources.json`](../../assets/data/national_price_sources.json#L1-L21)).

## 5. Runtime và giới hạn

- Biến môi trường được kiểm tra theo trạng thái có/không, không in giá trị: data directory chưa đặt, demo mode tắt, PostgreSQL DSN chưa đặt. Vì vậy tiến trình HomeNest mặc định (nếu khởi động với môi trường này) sẽ chọn root, không phải demo.
- Không có listener local 8501 (Streamlit HomeNest) hoặc 8000 (HomeNest API); 8010 là API thuộc stack ML. GET `/health` của API ML trả `initializing`, `model_exists=false`; GET `/ready` trả HTTP 503. Không có model artifact khả dụng được xác nhận.
- MongoDB có data server nhưng collection rỗng; health của container không chứng minh pipeline đã nạp dữ liệu. Không kiểm tra credentials, Kafka messages, Neo4j graph contents hay dịch vụ bên ngoài.
- HomeNest basic valuation là median **giá chào bán** so sánh theo vị trí/loại, không phải giao dịch; API nêu rõ hạn chế này ([`estimator.py`](../../homenest/valuation/estimator.py#L13-L37), [`customer_portal/services/valuation.py`](../../customer_portal/services/valuation.py#L172-L223)).
- Không chạy test suite/app trong audit. Code/tests tồn tại không thay thế phiên demo đăng nhập, duyệt tin, lưu tin, định giá, map và quản trị chạy end-to-end.

## 6. Việc cần ưu tiên

1. Dùng riêng `runtime/homenest_demo`, bật đúng demo guard và xác nhận login/role/owner flow; không dùng root làm nguồn demo thật.
2. Quarantine 15 root record thiếu provenance; không dựa vào việc “không có marker synthetic” để gọi là real. Giữ 180 synthetic ngoài real valuation/ML.
3. Hoàn thiện quan hệ identity/listing owner và `my-listings` trước khi trình diễn CRUD User/Admin.
4. Bổ sung tọa độ có nguồn/độ chính xác rõ hoặc giữ trạng thái không có vị trí; không gán tọa độ từ tên phường.
5. Chỉ tuyên bố định giá thực sau khi có listing/price observation có nguồn, thời điểm và xác minh; hiện tại số lượng đủ điều kiện là 0.
6. Trước Phase 3 cutover, thống nhất migration/versioning và crosswalk cho root/demo/SQLite/PostgreSQL/Mongo/Neo4j; thực hiện dry-run, backup, rollback và parity riêng sau khi được duyệt.

