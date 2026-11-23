# HomeNest Data Gateway và model export 20/11/2026

Ngày đối chiếu: **21/11/2026, UTC+7**. Tài liệu mô tả code đã triển khai và phân biệt kết quả thực chạy với phần chưa xác minh được.

## 1. Trạng thái và bằng chứng

Đã kết nối Streamlit, API nghiệp vụ, gateway và model export `20261120_092027`. Model chạy bằng mã inference trong export, không huấn luyện lại, không thay trọng số. API ML hiện có được tái sử dụng, với một entrypoint cô lập đường dẫn import.

Đã kiểm thử model thật, HTTP thật và Chrome thật trên tài khoản/dữ liệu tạm. **Chưa xác minh end-to-end với MongoDB chứa dữ liệu thị trường thật**. Không có cơ sở để tuyên bố toàn bộ dữ liệu training được phép công khai hoặc chất lượng model đã được kiểm định lại.

Bằng chứng đọc được bằng máy:

- [Kiểm kê nguồn và checksum](audit/data_model_inventory.json).
- [Runtime, dependency, categories và dự đoán mẫu](audit/export_model_runtime.json).
- `artifacts/data-model-ui/browser-report.json`, `ml-export-1440.png`, `ml-export-390.png`: kiểm thử trình duyệt thật.
- `artifacts/data-model-regression.log`: hồi quy toàn bộ; xem phần kiểm thử bên dưới.

## 2. Dữ liệu thật nằm ở đâu và phần nào chưa biết

| Nguồn | Quan sát thực tế trong workspace | Cách sử dụng |
|---|---|---|
| Export `real-estate-price-model-20261120_092027` | Artifact khoảng 2,1 MB, metadata, metrics, sample input và source tối thiểu; **không có dataset** | Chỉ suy luận giá |
| `gd_Streamlit/properties.json` | 195 bản ghi: 180 có nhãn synthetic, 14 trùng chính xác chữ ký tin mẫu cũ trong `storage.default_properties`, 1 bản ghi còn lại đang chờ duyệt | Nguồn nghiệp vụ hiện hữu, không sửa/xóa; danh mục thực sau chính sách lọc hiện có **0 tin** |
| Tọa độ trong 195 bản ghi | Không có cặp latitude/longitude hợp lệ | Không tạo marker hoặc tọa độ giả |
| Quyền nguồn của 195 bản ghi | Không bản ghi nào có `source_permission_status` tường minh | Không suy ra giấy phép của dữ liệu ngoài HomeNest |
| Mongo `real_estate_db.training_features` | Không cấu hình `MONGO_URI` trong phiên kiểm kê; thử chỉ đọc `127.0.0.1:27017` không kết nối được | Collection tồn tại hay có bao nhiêu dữ liệu: **chưa biết**, không phải đã xác nhận rỗng |
| PostgreSQL `homenest_dev`/`homenest_test` | Các cổng local 55432/55433 không phản hồi | Giữ adapter TEST/shadow đã có, không migrate và không chuyển nguồn mặc định |
| Graph/Neo4j local | Cổng 7474 không phản hồi | Giữ snapshot JSON/SQLite chỉ đọc; demo graph vẫn được gắn nhãn riêng |
| SQLite cá nhân/tham chiếu | Schema và code hiện có được tái sử dụng; test dùng SQLite tạm | Không đọc nội dung cá nhân sản xuất để tạo dữ liệu ML |

Checksum file tin đăng trước/sau triển khai là `01c6a2329d73941a4b7e624e9198f67a29f6810ed8a6ba9d9752f0ca47bc05a4`. Chỉ có quy tắc đọc được thay đổi; không đánh nhãn hoặc ghi lại 195 bản ghi gốc.

### Nguồn huấn luyện và pipeline

Code `modeling/train_model.py` đọc `MONGO_URI` → `MONGO_DB` → `MONGO_FEATURE_COLLECTION`, mặc định `real_estate_db.training_features`; cũng hỗ trợ `--input-json`. `processing/export_training_dataset.py` xuất candidate từ collection này sau lọc synthetic, anomaly và integrity. Pipeline chính là scraper → Kafka → `processing/kafka_to_mongo.py` → `listings_raw`/`training_features`/invalid/DLQ theo cấu hình.

Adapter nguồn hiện có: Alonhadat, Homedy, Guland. Đây là **nguồn mà code có khả năng đọc**, không phải bằng chứng 5.247 mẫu của artifact đều đến từ các nguồn ấy. Export không có dataset hash, manifest nguồn, danh sách ID hay batch huấn luyện nên chưa thể truy ngược chính xác nguồn của từng mẫu. Không tìm thấy file dataset CSV/JSONL/Parquet trong các thư mục dự án đã quét, ngoài dữ liệu nằm trong môi trường thư viện bị loại khỏi phạm vi.

Các tài liệu R1/R2 đã có trong `docs/real_data/` mô tả ứng viên dữ liệu ngoài và việc import bị chặn vì quyền/transaction/schema. Chúng không chứng minh dataset đó đã được tải vào MongoDB, cũng không chứng minh được dùng để tạo export này. Đợt triển khai này không tải hoặc nhập các nguồn đó.

### ID và địa chỉ giữa hai hệ thống

HomeNest dùng `id` số và có thể có `property_uid`. Pipeline có `source_listing_id`, `source_record_id`, URL và các dấu vân tay. Export không chứa bảng ánh xạ giữa các ID. Gateway bảo toàn crosswalk **nếu bản ghi đã có**, không tự liên kết hai tài sản chỉ vì tên đường/diện tích giống nhau. Chưa xác minh crosswalk thực tế với MongoDB.

Danh mục địa chỉ hiện tại của HomeNest có 34 tỉnh/thành và 3.321 đơn vị cấp xã theo asset đang có. Gateway dùng resolver hiện hữu để chuẩn hóa tỉnh/phường; không tự suy ra quận/huyện trước sáp nhập. `district_slug` chỉ đi qua khi **bản ghi server** có `district_mapping_status=verified`. Người dùng không được tự gửi trạng thái xác minh này qua API định giá.

## 3. Kiến trúc đã triển khai

```mermaid
flowchart TD
    UI[Streamlit web.py / app.py / customer_portal] --> API[HomeNest API: xác thực User / Manager / Admin]
    UI --> G[HomeNest Data Gateway: đọc nghiệp vụ trên server]
    API --> G
    G --> L[ListingRepository]
    L --> JSON[JSON hiện hữu trong HOMENEST_DATA_DIR]
    L -. tìm kiếm TEST hoặc shadow đã cấu hình .-> PG[SharedDataRepository PostgreSQL]
    G --> V[ValuationRepository / CustomerStore]
    V --> SQL[SQLite cá nhân: owner = issuer + subject]
    G --> A[Adapter schema + ML client]
    A -->|khóa dịch vụ ML riêng| ML[modeling/api.py trong tiến trình export]
    ML --> HASH[Kiểm SHA256 + metadata + feature schema]
    HASH --> JOB[Artifact nguyên bản + src của export]
    G --> T[TrainingFeatureRepository: chỉ đọc, không công khai]
    T -. khi cấu hình và kết nối được .-> M[MongoDB training_features]
    AG[Agent trùng lặp / Graph / price review] --> G
```

Không có luồng tự đẩy tin HomeNest sang MongoDB, luồng lấy tin từ joblib, hoặc luồng dùng kết quả ML làm giá giao dịch. Không thực hiện migration hoặc tạo bản sao dữ liệu nghiệp vụ sang database mới.

### Gateway và repository

`homenest/data/gateway.py` cung cấp:

- `ListingRepository.all()`: đọc nội bộ để giữ cả draft và dữ liệu kiểm duyệt; caller hiện hữu tiếp tục kiểm quyền server-side.
- `public()`, `get_public()`, `search()`: tái sử dụng catalog/allowlist và publication policy hiện có; tìm kiếm có phân trang và bộ lọc. Backend mặc định vẫn là JSON. PostgreSQL/shadow vẫn bị giới hạn TEST như trước.
- `owned()` và `visible()`: kiểm định danh/vai trò; không biến tin synthetic công khai thành dữ liệu cho tài khoản khác.
- `snapshot()`: snapshot Graph có giới hạn kích thước, không khởi tạo kho thiếu.
- `map_points()`: chỉ trả tọa độ có thật và hợp lệ; giao diện bản đồ hiện hữu tiếp tục dùng validator chung.
- `TrainingFeatureRepository.inspect()`: ping/list/count chỉ đọc, không tạo collection; cấu hình thiếu trả lỗi chưa xác minh.
- `read(purpose=...)`: giới hạn 500 bản ghi, yêu cầu provenance/quyền/chất lượng; không chấp nhận purpose danh mục công khai.
- `review_snapshot()`: đường đọc chứng cứ nội bộ cho Agent; có thể giữ anomaly để rà soát nhưng không đưa vào public inventory hay mặc định đủ điều kiện training.
- `ValuationRepository.history()`: tái sử dụng CustomerStore với owner `iss|sub`.
- `gateway.predict()`: một adapter/client ML chung cho định giá, so sánh và price-check Agent.

`provenance()` giữ nguồn, source ID, thời điểm, loại thật/chưa xác minh/demo, publication/verification/permission, schema và crosswalk đã có. Trường thiếu mang `unknown`/`unverified`, không tự được nâng thành verified. Public payload chỉ có phần provenance an toàn; không lộ `property_uid`, owner, evidence hay audit riêng.

## 4. Model export, tính toàn vẹn và môi trường

Artifact chính thực tế được tải từ:

```text
C:\Users\ADMIN\Downloads\final\real-estate-price-model-20261120_092027\model\price_model.joblib
```

SHA-256:

```text
9c21a695703e21bc1411b2f50dfd870a4d21c51bf8dae716350d486d64f6c766
```

Toàn bộ **14 file** liệt kê trong `SHA256SUMS.txt` đều khớp. `homenest/ml/export_runtime.py` pin các digest trong code ứng dụng, thay vì tin một manifest có thể bị thay cùng artifact. Kiểm tra được thực hiện trước import source export và trước `joblib.load`; embedded metadata phải trùng metadata đã pin. Feature schema thực tế: **43 numeric, 13 categorical, 1 text**, với 32 chiều text embedding và đặc trưng địa lý được tính bởi source export.

Khác biệt source giữa hai project: `modeling/price_model.py` và `processing/price_anomaly.py` khác nội dung; ba file feature engineering/text enrichment/safety chỉ khác xuống dòng khi so sánh. Vì vậy không ghi đè module pipeline. `scripts/run_export_ml.py` ưu tiên thư mục `export/src` trong **tiến trình API ML riêng**, giữ các import `modeling.price_model`, `processing.*`, `agents.safety` mà joblib sử dụng. API nghiệp vụ và Streamlit giữ import path của chúng.

`/ready` chỉ thành công sau khi load, kiểm metadata/schema và forward-pass input mẫu thành công. Không có fallback sang model khác nếu export lỗi. Đổi artifact cần phiên bản và digest đã được review, không sửa manifest để bỏ qua kiểm tra.

| Thành phần | Export yêu cầu/ghi nhận | Runtime đã thử trên máy |
|---|---|---|
| Python | README ghi 3.12.10 | 3.14.7 |
| scikit-learn | 1.9.1 | 1.9.1 |
| pandas | 3.0.5 | 3.0.5 |
| numpy | 2.5.2 | 2.5.4 |
| joblib | 1.5.3 | 1.6.0 |

Runtime trong `.venv` hiện hữu đã chạy dự đoán thật và HTTP/browser test. Đây là bằng chứng tương thích cho môi trường đã thử; không phải xác nhận mọi phiên bản Python/dependency đều tương thích. `requirements-ml.txt` pin đúng bốn thư viện numerical của export; `modeling/Dockerfile.export` dùng Python 3.12 và một môi trường container riêng. Docker daemon hiện không hoạt động nên **chưa build/chạy container này**. Không thay dependency của môi trường đang dùng để giả vờ khớp bản export.

### Chất lượng model

Metadata: 5.247 mẫu, train 4.197/test 1.050; MAE khoảng **4,443 tỷ VND**, RMSE **12,896 tỷ**, R² **0,435**, median absolute percentage error **27,30%**. Đây là chỉ số do export cung cấp, không phải đánh giá mới trên dữ liệu thị trường.

Forward-pass `sample_input.json`: giá **1.496.114.158,71 VND**, đơn giá **14.961.141,59 VND/m²** cho 100 m². Dải được model trả về khoảng 0–6.074.239.460,81 VND. Source tính độ rộng bằng `max(test residual p80, 12% giá dự đoán, 50 triệu)`; đây **không phải khoảng tin cậy đã hiệu chỉnh**. Điểm `confidence_score` cũng không được trình bày như xác suất dự đoán đúng.

Encoder đã fit có các nhãn `listing_type` gồm `sell` lẫn các hạng tin VIP, và một số `province_slug` bất thường như `central-metropolitan`, `noi-oriental`, `residence`. Đây là dấu hiệu vấn đề chuẩn hóa của dữ liệu đã dùng để fit. Giữ nguyên trọng số theo yêu cầu; không sửa model hoặc tự train. Gateway chỉ gửi giao dịch `sell`, kiểm loại tài sản theo vocabulary đã quan sát, và công bố giới hạn chất lượng. `Biệt thự` được map sang nhóm đã fit `villa_townhouse`; không gửi nhãn `villa` chưa được model học.

## 5. Adapter, API và bảo mật

Adapter ánh xạ `area`, `bedrooms`, `bathrooms`, `floors`, `frontage`, `road_width` sang tên feature của model; dùng tỉnh/phường từ resolver; giữ tọa độ chỉ khi đủ cặp hợp lệ; giữ title/description, legal, direction, project khi có. Giá, source token, user ID và các trường quản trị không đi vào feature payload. Giá chào lặp trong mô tả được che trước khi gửi, và source export tiếp tục loại chuỗi giá theo cùng pipeline inference.

Trường optional chưa biết để thiếu, model tự áp imputer đã fit. Không tự điền phòng ngủ, tọa độ hay quận cũ. Luồng ML đòi diện tích dương, loại được hỗ trợ, tỉnh xác định và giao dịch bán; không đưa giá thuê vào model khi chưa xác minh đơn vị/khả năng hỗ trợ. Demo/synthetic bị từ chối trước HTTP.

API ML tái sử dụng:

| Endpoint | Quyền/ý nghĩa |
|---|---|
| `GET /health` | Liveness và tình trạng model |
| `GET /ready` | 200 khi model đã kiểm và chạy probe; ngược lại 503 |
| `GET /model/info` | Manager/Admin ML hoặc khóa inference service; version, checksum, feature schema |
| `POST /predict` | Người dùng ML đang hoạt động hoặc khóa inference service |
| `POST /predict/batch` | Manager/Admin ML hoặc khóa service; tối đa 100, giữ input_index/failure |
| `/auth/*` hiện hữu | Giữ auth ML riêng; khóa inference service **không có quyền quản trị tài khoản** |

API HomeNest mới/bổ sung:

- `GET /api/v1/ml/status`: người dùng HomeNest hợp lệ; trả trạng thái/version/checksum an toàn.
- `POST /api/v1/customer/valuation-previews`: thêm `mode=ml`; phương pháp mặc định mới là ML. `basic` và `micro` vẫn được lựa chọn tường minh.
- `/api/v1/customer/valuations*`: tiếp tục preview/save/list/detail/delete/PDF theo owner hiện hữu.
- `POST /api/v1/customer/comparison`: `include_ml=true` tính bổ sung theo yêu cầu, tối đa 4 tin; giữ riêng snapshot đã lưu, giá chào và giá ML, không so chênh lệch bán/thuê chung.
- `POST /api/v1/admin/listings/{id}/ml-review`: Admin-only, read-only; trả giá chào, ML, comparable và bảng giá Nhà nước ở các trường riêng.

`HOMENEST_ML_SERVICE_TOKEN` tối thiểu 32 byte, so sánh constant-time. Không dùng token HomeNest để đăng nhập ML, không chuyển khóa service cho browser. ML client từ chối redirect để credential không bị gửi theo redirect sang đích khác. `/auth/users` vẫn đòi token tài khoản ML/Admin riêng. Endpoint training/Mongo không được expose.

Nguồn external muốn xuất hiện như tin công khai cần đồng thời `source_verification_status=verified`, `source_permission_status=approved` và `public_display_allowed=true`. `research_approved` chỉ có thể dùng ở mục đích nội bộ phù hợp, không cấp quyền hiển thị website. Native listing giữ hợp đồng publication/owner hiện có; nguồn cũ chưa đủ provenance vẫn được biểu diễn là chưa xác minh. Không tự cấp quyền sử dụng cho bản ghi thiếu chứng cứ.

## 6. Các chức năng đang đọc từ đâu

| Chức năng | Nguồn/đường đọc sau tích hợp | Kết quả/giới hạn |
|---|---|---|
| Định giá khách hàng | Preview API → gateway → adapter → ML HTTP → export; snapshot → CustomerStore | Đã thử model/HTTP/browser thật; dữ liệu thử là input tạm |
| Khám phá/tìm kiếm/phân trang | ListingRepository/search → catalog; JSON hoặc backend TEST đã cấu hình | Giữ tìm kiếm, bộ lọc, allowlist, trạng thái; kho thực hiện có 0 tin đủ điều kiện |
| Chi tiết/favorites | Dữ liệu listing qua gateway/public catalog, favorites qua hồ sơ owner hiện hữu | Không lấy tài khoản từ model |
| So sánh | Tin công khai qua gateway, snapshot riêng của owner; ML tùy chọn qua cùng client | Giá chào và ML riêng; khác giao dịch/kỳ thuê được cảnh báo |
| Gợi ý | Dữ liệu đã nạp qua gateway → recommendation engine/public catalog hiện có | Giữ logic gợi ý; không tự thêm tín hiệu ML chưa kiểm chứng vào ranking |
| Bản đồ | Tọa độ của tin công khai; validator hiện có | Không suy tọa độ; bản ghi thật hiện thiếu cặp tọa độ |
| Dashboard/lịch sử/thông báo | Listing gateway + hồ sơ owner + CustomerStore | Issuer/subject scope như trước; không dùng ML làm kho tài khoản |
| Admin quản lý tin | Gateway đọc nội bộ, store hiện hữu cho mutation có khóa/phân quyền | Giữ created/submitted/published/status/owner; ML không đổi quyết định duyệt |
| Agent trùng lặp | Gateway listing snapshot; feature review qua TrainingFeatureRepository | Không tự xóa/sửa tin gốc; Mongo live chưa thử |
| Agent kiểm tra giá | `price_check_agent.inspect_price` → gateway và nguồn tham chiếu hiện hữu | ML chỉ là thông tin bổ sung, Admin quyết định |
| Graph | Gateway snapshot có giới hạn + reference SQLite chỉ đọc; pipeline qua feature repo | Demo vẫn tách nhãn; Neo4j live chưa thử |
| Báo cáo/mặt bằng giá | Tin công khai hiện hữu cho thống kê giá chào; snapshot cá nhân cho báo cáo PDF | Không trộn thống kê giá chào với ML hoặc training data |
| Công cụ định giá cơ bản/vi mô cũ | Engine và API cũ được giữ | Đây là phương pháp riêng; không âm thầm fallback giá ML sang giá median |

Tài khoản, forum, tin nhắn, reference giá Nhà nước và các mutation tiếp tục ở repository/service nghiệp vụ vốn có. Không thêm tầng chung cho dữ liệu không liên quan chỉ để thay tên mọi import. Code pipeline train/ingest và dữ liệu sản xuất không bị ghi đè.

## 7. Khởi động Windows và Docker

### Windows: môi trường đã chạy thực tế

Từ `C:\Users\ADMIN\Downloads\final\gd_Streamlit`:

```powershell
# Khởi tạo các khóa còn thiếu; giữ khóa hợp lệ đã có, không in secret.
.\.venv\Scripts\python.exe run_local.py --init-env

# Kiểm checksum, load và forward-pass; không train và không cần chạy MongoDB.
.\.venv\Scripts\python.exe scripts\run_export_ml.py --check

# Terminal 1: ML API loopback 8010; tự đọc các cấu hình được phép từ .env.
.\.venv\Scripts\python.exe scripts\run_export_ml.py --port 8010

# Terminal 2: API nghiệp vụ + Streamlit theo launcher hiện hữu.
.\.venv\Scripts\python.exe run_local.py
```

Nếu `.env` cũ có `MODEL_PATH=artifacts/models/price_model.joblib`, bỏ setting này khỏi cấu hình inference hoặc đặt đúng đường dẫn export; entrypoint export sẽ từ chối đường dẫn sai thay vì load nhầm. Không đặt đường dẫn artifact export vào môi trường trainer. Mặc định trainer/pipeline vẫn sử dụng thư mục artifacts riêng.

Để tạo môi trường ML độc lập với phiên bản được export ghi nhận, sau khi có Python 3.12:

```powershell
py -3.12 -m venv .venv-ml
.\.venv-ml\Scripts\python.exe -m pip install -r requirements-ml.txt
.\.venv-ml\Scripts\python.exe scripts\run_export_ml.py --check
.\.venv-ml\Scripts\python.exe scripts\run_export_ml.py --port 8010
```

Python 3.12/launcher này chưa có trong môi trường đã kiểm tra; lệnh trên là hướng dẫn thiết lập, không phải kết quả đã chạy. Môi trường `.venv` Python 3.14 trong bảng đã được thử thật.

### Docker: cấu hình đã thêm, chưa chạy daemon

```powershell
.\.venv\Scripts\python.exe run_local.py --init-env
docker compose -f compose.yaml -f compose.ml.yaml config --quiet
docker compose -f compose.yaml -f compose.ml.yaml up --build -d
```

ML container mount export **read-only**, dùng Python 3.12 + requirements numerical pin; API HomeNest gọi `http://ml:8010`. Chỉ publish cổng ML trên loopback host. Volume dữ liệu HomeNest hiện hữu được giữ; volume auth ML riêng. Không khởi chạy scraper/trainer với cấu hình này. Chưa chạy `docker compose up` do Docker daemon không hoạt động; không tuyên bố deploy Docker thành công.

Biến cấu hình chính:

| Biến | Ý nghĩa |
|---|---|
| `ML_PREDICTION_API_URL` | Origin ML, mặc định host `http://127.0.0.1:8010`; Compose override `http://ml:8010` |
| `HOMENEST_ML_SERVICE_TOKEN` | Khóa inference giữa các máy chủ; không dùng chung khóa ký JWT |
| `HOMENEST_MODEL_EXPORT_DIR` | Thư mục export đã tin cậy; mặc định sibling export được yêu cầu |
| `MODEL_PATH` | Artifact inference; entrypoint export chỉ chấp nhận file pinned trong export |
| `VALUATION_API_URL` | API nghiệp vụ HomeNest; không trỏ sang API ML |
| `MONGO_URI` / `MONGO_DB` / `MONGO_FEATURE_COLLECTION` | Kết nối feature repository chỉ khi có cấu hình; mặc định tên DB/collection như pipeline |
| `HOMENEST_DATA_DIR` | Giữ kho JSON/SQLite/ảnh nghiệp vụ hiện có |

## 8. Kiểm thử và phạm vi chứng minh

Các lệnh đã chạy:

```powershell
.\.venv\Scripts\python.exe scripts\audit_data_model.py --output docs\audit\data_model_inventory.json
.\.venv\Scripts\python.exe scripts\run_export_ml.py --check --report docs\audit\export_model_runtime.json
.\.venv\Scripts\python.exe -m pytest tests\test_export_ml_integration.py tests\test_data_model_gateway.py tests\test_review_sources.py tests\test_relationship_graph_api.py -q --disable-warnings
.\.venv\Scripts\python.exe tests\browser_data_model_integration.py
.\.venv\Scripts\python.exe -m pytest tests utils\tests -q --disable-warnings --maxfail=8
```

| Loại kiểm thử | Kết quả đã xác minh |
|---|---|
| Unit/giả lập | Adapter, input thiếu/sai, demo, không đưa giá vào feature, checksum/version response, quyền endpoint; client ML được mock trong nhóm này |
| Tích hợp nghiệp vụ | SQLite tạm + HomeNest TestClient, lưu/lấy lịch sử, chống đọc chéo tài khoản, public/private listing, so sánh và Admin-only |
| Model và HTTP thật | 4 test trong `test_export_ml_integration.py` đã đạt: artifact thật, ML server loopback, model info, batch thất bại đúng index, credential riêng, HomeNest → ML → lưu lịch sử/so sánh/Admin |
| Nhóm tập trung | 60 test + 47 subtest đạt ở nhóm model/gateway/review/graph; nhóm nghiệp vụ trước đó 118 test + 36 subtest đạt. Các nhóm có phần trùng nhau, **không cộng thành tổng test duy nhất** |
| Chrome E2E thật | Đạt trên harness dùng chính `customer_portal.valuation_view`, API HomeNest thật và API ML thật; không mock HTTP/model. Hiển thị phiên bản và 2 metric, lưu 1 snapshot; ảnh desktop 1440 và mobile 390; 0 lỗi Streamlit |
| MongoDB thật | Không đạt điều kiện chạy: không kết nối được; chưa xác minh collection/count/nội dung |
| PostgreSQL/Neo4j thật | Không có dịch vụ local phản hồi; không migrate, không ghi dữ liệu |
| Docker | Có config/Dockerfile; chưa build/chạy do daemon không hoạt động |
| Hồi quy toàn bộ | Đang tổng hợp kết quả từ `artifacts/data-model-regression.log`; không dùng kết quả nhóm nhỏ để tuyên bố toàn bộ suite đạt |

Browser harness bypass riêng màn hình đăng nhập bằng token cấp cho **tài khoản tạm**, nhưng mọi API request vẫn được HomeNest xác thực thực. Test này chứng minh màn hình định giá nhận/hiển thị/lưu kết quả ML; không phải chứng minh mọi route website, mọi loại browser hoặc dữ liệu thị trường live đều đã kiểm thử.

## 9. File đã tạo hoặc sửa trong đợt tích hợp

File mới:

- `homenest/ml/__init__.py`, `homenest/ml/export_runtime.py`.
- `homenest/data/gateway.py`, `homenest/valuation/ml_gateway.py`, `homenest/valuation/price_check_agent.py`.
- `scripts/run_export_ml.py`, `scripts/audit_data_model.py`.
- `requirements-ml.txt`, `modeling/Dockerfile.export`, `compose.ml.yaml`.
- `tests/test_data_model_gateway.py`, `tests/test_export_ml_integration.py`, `tests/browser_data_model_integration.py`.
- Tài liệu này và hai JSON evidence trong `docs/audit/`.

File điều chỉnh:

- `modeling/api.py`: export verification, readiness forward-pass, lineage, khóa service giới hạn inference, validation và batch bounds.
- `api.py`, `app.py`: đọc tin qua gateway; endpoint ML status/Admin review.
- `customer_portal/api.py`, `schemas/__init__.py`: thêm mode ML và so sánh ML theo yêu cầu; đọc lịch sử từ repository.
- `customer_portal/services/catalog.py`, `valuation.py`, `reports.py`, `contacts.py`: provenance, loại seed/demo, quyền external, adapter snapshot/PDF, gateway reads.
- `customer_portal/valuation_view.py`, `valuation_history_view.py`, `comparison_view.py`: phương pháp ML, hiển thị/so sánh/lưu lịch sử rõ nguồn.
- `homenest/valuation/ml_prediction_client.py`, `ml_prediction_view.py`: client nhất quán, chặn redirect và nhãn chất lượng chính xác.
- `homenest/review/review_service.py`, `review_sources.py`, `homenest/listings/listing_integrity_service.py`, `publication_service.py`, `publication_price_view.py`, `homenest/graph/relationship_graph_service.py`: dùng gateway cho phần đọc; giữ mutation/policy hiện hữu.
- `run_local.py`, `.env.example`, `README.md`: cấu hình và hướng dẫn.
- Hai assertion cũ trong test client/launcher được cập nhật theo hành vi mới: tắt redirect và nạp URL ML từ `.env`.

Working tree đã có nhiều thay đổi trước khi bắt đầu. Danh sách trên nói về phần công việc này; không lấy `git diff` so HEAD để quy mọi thay đổi sẵn có thành thay đổi mới. Không commit/push.

## 10. Phần còn cần nguồn bên ngoài

1. Cần MongoDB đang hoạt động và quyền đọc thích hợp để xác nhận collection và dữ liệu `training_features`, rồi chạy lại audit/model-data integration. Không suy ra kết quả từ file Compose.
2. Cần dataset/batch manifest và chứng cứ quyền dùng/hiển thị để truy ngược 5.247 mẫu và công khai dữ liệu ngoài. Không nhập research dataset vào tin người dùng.
3. Cần kiểm định chất lượng dữ liệu train: hạng tin VIP trong `listing_type`, nhãn địa lý bất thường, độ mới và địa giới cũ/mới. Không tự sửa trọng số hoặc train lại trong task này.
4. Cần tọa độ và tin thật được xác minh để vận hành bản đồ/thống kê thị trường thực. Tạm thời danh mục thực rỗng là trạng thái trung thực.
5. Cần Docker daemon để thử image Python 3.12 với các bản pin. Việc model chạy trên `.venv` hiện tại không thay thế kiểm thử image.

Không sửa/xóa database sản xuất, không tạo dữ liệu thật giả, không tự đồng bộ HomeNest sang training DB và không dùng ML để tự quyết định duyệt/từ chối tin.
