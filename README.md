# HomeNest — Cổng thông tin bất động sản và phân tích giá

HomeNest là ứng dụng **Streamlit + FastAPI** phục vụ tìm kiếm, đăng bán/cho thuê, quản lý tin và tham khảo giá bất động sản. Khách hàng sử dụng Customer Portal; quản trị viên sử dụng khu vực quản lý tài khoản, kiểm duyệt tin, nguồn giá và hỗ trợ.

Repository còn chứa một **pipeline dữ liệu và Machine Learning riêng**, gồm Kafka, MongoDB, xử lý dữ liệu, huấn luyện và API dự báo. Các chức năng dự báo ML được tích hợp vào trang Định giá của Streamlit; API, dữ liệu và xác thực ML vẫn tách biệt. Chạy HomeNest không bắt buộc khởi động pipeline ML.

**Tích hợp model export 20/11/2026:** trang định giá khách hàng dùng phương pháp ML qua Data Gateway và khóa dịch vụ riêng. Chạy `python scripts/run_export_ml.py` để dùng đúng artifact đã kiểm checksum và mã inference đi kèm export; không cần chạy trainer. Hướng dẫn Windows/Docker, bản đồ nguồn dữ liệu, kết quả kiểm thử và giới hạn dữ liệu thực tế nằm trong [HOMENEST_DATA_MODEL_INTEGRATION.md](docs/HOMENEST_DATA_MODEL_INTEGRATION.md).

Tài liệu được đối chiếu với source và cấu hình trong working tree nhánh `streamlit`. Các chức năng có code, phụ thuộc cần cấu hình và phần chưa hoàn tất được phân biệt bên dưới.

## 1. Hai hệ thống trong repository

| Thành phần | HomeNest | Pipeline dữ liệu và ML |
|---|---|---|
| Giao diện | Streamlit: `web.py` → `app.py`, package `customer_portal/` | Dùng chung Streamlit, lựa chọn phương pháp trên trang Định giá |
| API | `api.py`, chủ yếu dưới `/api/v1/...` | `modeling/api.py`: `/auth/...`, `/predict`, `/predict/batch` |
| Dữ liệu | JSON, ảnh và các kho SQLite trong `HOMENEST_DATA_DIR` | MongoDB, Kafka và artifacts trên filesystem |
| Xác thực | Tài khoản HomeNest trong SQLite, browser session; OIDC tùy chọn | Tài khoản/token riêng; mặc định lưu ở `artifacts/auth/users.json` |
| Phân tích giá | Trung vị tin chào bán tương đồng; định giá vi mô theo bằng chứng | Mô hình scikit-learn được huấn luyện từ dữ liệu đủ điều kiện |
| Cách chạy | `run_local.py`; cấu hình container tại `compose.yaml` | API/pipeline trong `docker-compose.yml`; URL ML cấu hình riêng |

Tin HomeNest không tự đồng bộ sang MongoDB. Tài khoản, token và vai trò ML không cấp quyền HomeNest, dù cả hai giao diện cùng ở trong một ứng dụng Streamlit. Mỗi API xác thực riêng; HomeNest không gửi token tài khoản HomeNest tới API ML.

```mermaid
flowchart LR
    Customer[Khách hàng / Admin] --> Web[HomeNest Streamlit]
    Web --> HomeAPI[FastAPI HomeNest]
    Web --> HomeData[JSON / ảnh / SQLite HomeNest]
    HomeAPI --> HomeData
    HomeAPI --> Valuation[Trung vị / đối chiếu vi mô]

    Sources[Nguồn được cấu hình] --> Scraper[Scraper khi được bật]
    Scraper --> Kafka[Kafka]
    Kafka --> Processor[Processor]
    Processor --> Mongo[MongoDB]
    Mongo --> Trainer[Huấn luyện]
    Trainer --> Artifacts[Model artifacts]
    Artifacts --> MLAPI[API ML]
    Web -->|ML_PREDICTION_API_URL + ML bearer token| MLAPI
```

Không phải mọi thao tác Streamlit đều gọi HTTP API: editor và một số chức năng nội dung sử dụng trực tiếp storage/service HomeNest trên server.

## 2. Chức năng HomeNest hiện có

### Customer Portal

| Nhóm chức năng | Hành vi đã triển khai |
|---|---|
| Tổng quan | Lời chào, tìm nhanh, đăng tin/định giá, thống kê tin thuộc tài khoản, yêu thích, gợi ý và định giá đã lưu |
| Khám phá | Từ khóa, mua/thuê, loại tài sản, catalog tỉnh/thành và phường/xã, khoảng giá/diện tích, số phòng, sắp xếp, phân trang |
| Chi tiết và bản đồ | Ảnh, giá chào, đơn giá, mô tả, địa chỉ, tọa độ có sẵn và ghi chú độ chính xác; ảnh minh họa được gắn nhãn |
| Yêu thích và so sánh | Lưu tin; so sánh tối đa 4 tin công khai, ghi riêng đơn vị bán/thuê và kỳ thuê |
| Định giá | Phân tích giá chào bán hiện có; công cụ **Định giá và lưu**; đối chiếu vị trí vi mô |
| Lịch sử và PDF | Chủ động lưu snapshot, tìm/lọc, chi tiết, xóa có xác nhận, định giá lại và tải PDF tiếng Việt |
| Tin của tôi | Tạo/sửa/xóa tin thuộc quyền, lọc trạng thái, xem nhận xét dành cho chủ tin và lịch sử quyết định |
| Tìm kiếm đã lưu | Tạo, đặt tên, sửa, xóa và chạy lại bộ lọc |
| Thông báo | Tin mới phù hợp sau khi công khai, đánh dấu đã đọc, chống lặp theo tài khoản/bộ lọc/tin |
| Liên hệ và phản ánh | Gửi yêu cầu cho người đăng hoặc HomeNest, xem hộp thư/lịch sử; phản ánh tin vào hàng chờ Admin |
| Tài khoản và cộng đồng | Hồ sơ, ảnh đại diện, sở thích, đổi mật khẩu nội bộ, thu hồi phiên, đăng xuất; giữ Diễn đàn, Dịch vụ, Thiết kế và Mặt bằng giá |

Thông báo tìm kiếm được cập nhật khi mở Tổng quan/Thông báo; chưa có gửi email cho saved search. Hộp thư là yêu cầu được lưu, chưa phải chat thời gian thực hoặc quy trình SLA hỗ trợ.

Kiến trúc, API, schema, kiểm thử và giới hạn của phần mới: [Customer Portal implementation](docs/architecture/CUSTOMER_PORTAL_IMPLEMENTATION.md).

### Khu vực quản trị

- Quản lý tài khoản User, trạng thái hoạt động, hồ sơ và cấp lại mật khẩu theo quyền.
- Quản lý danh mục; duyệt tin mới/tin chỉnh sửa qua Publication Review.
- Rà soát tin tương tự, mâu thuẫn, bằng chứng giá và lịch sử quyết định.
- Quản lý nguồn giá tham khảo, dữ kiện vi mô đã xác minh và yêu cầu rà soát lại.
- Tiếp nhận hỗ trợ, feedback và đọc hàng chờ phản ánh từ Customer Portal.

API HomeNest khởi tạo worker Publication Review và bộ theo dõi integrity trong lifecycle. Công việc rà soát hỗ trợ quyết định của Admin; không phải chứng nhận pháp lý hay sự phê duyệt tự động.

## 3. Chạy HomeNest trên máy local

### Chuẩn bị

- Python và pip. Cấu hình Docker/CI dùng Python **3.12**; nên dùng phiên bản này khi tạo môi trường mới.
- Thực hiện lệnh tại thư mục gốc repository.
- HomeNest local không cần Docker, Node.js, Kafka hoặc MongoDB cho các luồng khách hàng cơ bản.

Các lệnh dưới đây dùng PowerShell. Nếu đã có môi trường `.venv` hoặc `venv`, dùng lại môi trường đó và điều chỉnh đường dẫn, không cần tạo lại.

### Bước 1 — Cài dependencies và tạo cấu hình local

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run_local.py --init-env
```

`--init-env` tạo `.env` từ `.env.example` khi cần và sinh các khóa còn thiếu hoặc còn `CHANGE_ME`: `AUTH_JWT_SECRET`, `AUTH_SECRET_KEY`, `GRAFANA_ADMIN_PASSWORD`. Khóa hợp lệ đã có được giữ nguyên. Không commit `.env` hoặc `.streamlit/secrets.toml`.

`requirements.txt` phục vụ HomeNest. `requirements-pipeline.txt` bổ sung các thư viện Kafka/xử lý/ML; `requirements-dev.txt` hiện bao gồm cả dependencies pipeline và công cụ kiểm thử.

### Bước 2 — Khởi động API và giao diện

```powershell
.\.venv\Scripts\python.exe run_local.py
```

| Thành phần | Địa chỉ mặc định |
|---|---|
| HomeNest Streamlit | <http://127.0.0.1:8501> |
| Swagger HomeNest API | <http://127.0.0.1:8000/docs> |
| Health HomeNest API | <http://127.0.0.1:8000/health> |

Ưu tiên URL thực tế in trong terminal. Launcher tự chọn cổng trống khi các cổng mặc định bận; cổng giao diện chỉ định rõ bằng `--server.port` được giữ nguyên. Dừng các tiến trình do launcher quản lý bằng `Ctrl+C`.

Điểm vào giao diện là **`web.py`**, có route hỗ trợ cookie phiên trình duyệt; `app.py` chứa giao diện và điều hướng. Khi chạy riêng từng tiến trình, cần tự cấp cùng cấu hình môi trường cho API/web; nên dùng  launcher cho local.

Launcher theo dõi các module Python ở thư mục gốc để tải lại API. Khi sửa package con như `customer_portal/`, hãy dừng và chạy lại launcher để bảo đảm API nạp mã mới.

### Chọn phương pháp định giá trong Streamlit

Trang Định giá có hai lựa chọn riêng: giá so sánh HomeNest và dự đoán bằng mô hình ML. Để dùng phương pháp ML, khởi động pipeline và API ML theo hướng dẫn tại mục 6. Streamlit chạy trực tiếp trên máy dùng mặc định `http://127.0.0.1:8010`; đặt `ML_PREDICTION_API_URL` trong môi trường của tiến trình nếu cần URL khác. Streamlit chạy bằng `compose.yaml` mặc định gọi `http://host.docker.internal:8010` trên host. Chức năng ML dùng tài khoản, token và role ML riêng; đăng xuất HomeNest không trao quyền API ML.

### Bước 3 — Tạo tài khoản khi chưa cấu hình gửi email

Mở terminal khác tại cùng thư mục, tạo tài khoản nội bộ bằng CLI:

```powershell
.\.venv\Scripts\python.exe create_account.py --role Admin --email admin@example.com --name "HomeNest Admin"
.\.venv\Scripts\python.exe create_account.py --role User --email user@example.com --name "HomeNest User"
```

Thay email ví dụ bằng email của bạn. CLI yêu cầu nhập và xác nhận mật khẩu, tối thiểu 12 ký tự. Vai trò `Manager` cũng có thể cấp bằng CLI. Không có tài khoản/mật khẩu Admin mặc định; `users.json` là hồ sơ ứng dụng, không thay thế kho credentials `accounts.sqlite3`.

Đăng ký trên giao diện tạo vai trò `User` sau khi xác minh email OTP thành công. Không cần SMTP để đăng nhập bằng tài khoản đã được cấp qua CLI.

### Email và OIDC tùy chọn

Để dùng đăng ký/xác minh email và khôi phục mật khẩu, cấu hình trong `.env`, rồi khởi động lại API:

```dotenv
HOMENEST_GMAIL_ENABLED=true
HOMENEST_GMAIL_SENDER=your-system-email@gmail.com
HOMENEST_GMAIL_APP_PASSWORD=<app-password>
```

`HOMENEST_FEEDBACK_ADMIN_EMAIL` là nơi nhận email feedback nếu sử dụng chức năng đó. Thiếu cấu hình gửi thư thì đăng ký/khôi phục qua email chưa dùng được; ứng dụng không coi email chưa gửi là thành công. Xem [xác minh email](docs/EMAIL_VERIFICATION.md), [khôi phục mật khẩu](docs/PASSWORD_RECOVERY.md) và [feedback/Gmail](docs/FEEDBACK_AND_GMAIL.md).

OIDC là phương thức đăng nhập bổ sung. Cấu hình provider trong `.streamlit/secrets.toml` theo [file mẫu](.streamlit/secrets.toml.example), đồng thời cấu hình issuer/client ID tương ứng cho API. Credentials của tài khoản OIDC tiếp tục do provider quản lý. Xem [cài đặt tài khoản](docs/ACCOUNT_SETTINGS.md).

### Dùng API HomeNest đã chạy riêng

```powershell
$env:VALUATION_API_URL = "http://127.0.0.1:8000"
.\.venv\Scripts\python.exe run_local.py --external-api
```

API phải chạy đúng source HomeNest và cùng phiên bản với UI. Không trỏ `VALUATION_API_URL` sang Streamlit hoặc API `modeling/api.py`. Sau khi bổ sung route Customer Portal, cần khởi động lại API cũ để tránh lỗi 404.

## 4. Dữ liệu và cấu hình

### Kho dữ liệu HomeNest

Mặc định dữ liệu nằm ở thư mục gốc project. Có thể chọn thư mục riêng bằng biến môi trường **trước khi chạy cả API/web hoặc CLI cấp tài khoản**:

```powershell
$env:HOMENEST_DATA_DIR = "C:\HomeNestData"
.\.venv\Scripts\python.exe run_local.py
```

Nếu mở terminal khác để tạo tài khoản, đặt cùng `HOMENEST_DATA_DIR` ở terminal đó. Launcher không đọc mọi biến trong `.env`; các biến như `HOMENEST_DATA_DIR` và `HOMENEST_PDF_FONT` nên được cấp trực tiếp qua môi trường tiến trình.

| File/thư mục | Nội dung |
|---|---|
| `properties.json` | Tin đăng, chủ tin và trạng thái công khai/kiểm duyệt |
| `users.json` | Hồ sơ ứng dụng, yêu thích và sở thích |
| `messages.json`, `forum.json` | Hộp thư/yêu cầu hỗ trợ và nội dung diễn đàn |
| `images/` | Ảnh đã được kiểm tra/chuẩn hóa |
| `accounts.sqlite3` | Tài khoản nội bộ, dữ liệu xác thực, phiên và các nghiệp vụ OTP liên quan |
| `customer_portal.sqlite3` | Preview/snapshot định giá, saved search, matching/thông báo, phản ánh và rate limit |
| Các SQLite phụ trợ | Nguồn giá, lịch sử đăng tin, dữ kiện vi mô, integrity và feedback |

Kho chưa tồn tại được khởi tạo khi module cần dùng; JSON mới bắt đầu rỗng, không tự nạp mẫu thị trường. Dữ liệu sẵn có được giữ lại. Database Customer Portal có migration additive và kiểm tra version; không cần tự tạo bảng thủ công.

PDF dùng `reportlab` và font DejaVu có giấy phép trong `customer_portal/assets/fonts/`. Có thể thay font bằng `HOMENEST_PDF_FONT`. PDF được tạo từ snapshot đã lưu; tải báo cáo không tính lại hoặc thay thế kết quả lịch sử.

### Quyền và dữ liệu công khai

- HomeNest kiểm tra identity/session và quyền trên server; User chỉ sửa/xóa tin thuộc mình và truy cập dữ liệu cá nhân của mình.
- Tin mới hoặc chỉnh sửa đi qua Publication Review. Khách hàng không tự đặt trạng thái `published`.
- Customer Portal loại tin không được công khai và dữ liệu demo/synthetic; response khách hàng được lọc trường để không lộ audit/bằng chứng nội bộ.
- Các tin legacy không có trường `publication_status` được xử lý theo quy tắc tương thích trong `publication_visibility.py`; không nên suy rằng mọi bản ghi cũ đều đã có quyết định duyệt mới.
- Lịch sử định giá cá nhân không được tự đưa vào huấn luyện ML. Phản ánh của User không tự xóa tin, khóa tài khoản hoặc kết luận gian lận.

## 5. Luồng đăng tin và cách đọc kết quả giá

```text
Người dùng tạo/sửa tin
  → kiểm tra dữ liệu và chủ sở hữu
  → lưu riêng tư: pending_price_review
  → Agent rà soát thông tin, lịch sử và nguồn giá
  → Admin xem hồ sơ và quyết định
      → published: được phép công khai
      → changes_requested: cần bổ sung rồi gửi lại
      → price_rejected: bị từ chối, vẫn chưa công khai
```

Gửi tin thành công chỉ xác nhận đã lưu và đưa vào hàng chờ. Thiếu nguồn giá hoặc lỗi rà soát không tạo ra một mức giá giả và không tự cho tin xuất hiện công khai. Các quyết định còn phải đáp ứng điều kiện kiểm duyệt hiện có; thay đổi nội dung/nguồn trong lúc duyệt có thể yêu cầu rà soát lại.

Biểu mẫu có thông tin bổ sung về cơ sở diện tích, phạm vi giá, đường/hẻm, sử dụng đất và bất lợi đã biết. Đây là **dữ liệu tự khai**, không tự trở thành dữ kiện verified.

| Kết quả định giá | Ý nghĩa |
|---|---|
| `ok`, phương pháp `comparable-median-v1` | Trung vị đơn giá của tin chào bán cùng khu vực/loại; không phải mô hình ML |
| `micro_comparables` | Có nhóm mẫu vi mô đáp ứng điều kiện bằng chứng và đối chiếu |
| `baseline_fallback` | Chưa đủ điều kiện vi mô; đang dùng phương pháp cơ sở |
| `insufficient_data` | Chưa đủ dữ liệu đáng tin cậy để đưa ra mức giá |
| `validated_model` | Chỉ xuất hiện khi candidate vi mô cục bộ được cấu hình và vượt qua các điều kiện kiểm định trong code |

Giá chào và giá ước tính là hai thông tin riêng. Giá thuê theo tháng/ngày/năm không được xếp cùng thang đo với giá bán. Tọa độ không xác minh pháp lý, chiều sâu hẻm hay nguy cơ ngập. Báo cáo giá tham khảo không phải chứng thư thẩm định.

Xem [Publication Review](docs/PUBLICATION_PRICE_AGENT.md), [kiểm duyệt hợp nhất](docs/UNIFIED_LISTING_REVIEW.md), [nguồn giá](docs/PUBLICATION_PRICE_REFERENCES.md), [định giá vi mô](docs/MICRO_LOCATION_VALUATION.md) và [candidate ML vi mô](docs/MICRO_LOCATION_ML.md).

## 6. Pipeline ML tùy chọn

Pipeline dùng Kafka/ZooKeeper, ba Processor, MongoDB, trainer, FastAPI ML và Prometheus/Grafana. Model giá trong `modeling/price_model.py` dùng pipeline scikit-learn; dự báo cần artifact hợp lệ và dữ liệu huấn luyện đủ điều kiện. Giao diện Streamlit gọi API ML qua `ML_PREDICTION_API_URL`; không có frontend web riêng cho pipeline.

```text
Nguồn thu thập được cấu hình
  → scraper → Kafka → Processor
  → MongoDB: real_estate_db.training_features
  → trainer → artifacts/models/price_model.joblib
  → modeling/api.py → Streamlit · Định giá → Dự đoán bằng mô hình ML
```

Crawler, AI extraction và Stress Agent tắt mặc định. Không cần bật chúng để chạy Customer Portal. Có code AI/stress không đồng nghĩa đã gọi provider thành công hoặc đã có dữ liệu thị trường; dữ liệu stress được cách ly và loại khỏi các luồng huấn luyện chính.

### Khởi động stack riêng bằng Docker

Cần Docker Engine/Desktop với Compose hỗ trợ `!override` (2.24.4 trở lên). Nếu chưa có `.env` với các khóa dịch vụ, thực hiện bước `run_local.py --init-env` ở trên trước.

`compose.pipeline.local.yaml` đã có trong repository, đổi API ML sang cổng host `8010` để có thể chạy cạnh HomeNest:

```powershell
docker compose -p real-estate-pipeline -f docker-compose.yml -f compose.pipeline.local.yaml config --quiet
docker compose -p real-estate-pipeline -f docker-compose.yml -f compose.pipeline.local.yaml up -d --build
docker compose -p real-estate-pipeline -f docker-compose.yml -f compose.pipeline.local.yaml ps -a
```

`kafka-init` là tác vụ một lần; `Exited (0)` là trạng thái kết thúc thành công. Airflow thuộc profile `orchestration`, không bật theo các lệnh trên. Không ghép `compose.yaml` của HomeNest với `docker-compose.yml`: hai stack có service cùng tên, gồm `api`.

| Thành phần pipeline | Địa chỉ theo cấu hình trên |
|---|---|
| Swagger ML | <http://127.0.0.1:8010/docs> |
| HomeNest Streamlit | <http://127.0.0.1:8501> |
| ML liveness / model readiness | <http://127.0.0.1:8010/health> / <http://127.0.0.1:8010/ready> |
| Mongo Express | <http://127.0.0.1:8081> |
| Prometheus | <http://127.0.0.1:9090> |
| Grafana | <http://127.0.0.1:3001> |

`/health` phản hồi không chứng minh model đã sẵn sàng; `/ready` trả 503 khi model chưa dùng được. Chạy các container không bảo đảm đã crawl, train hoặc dự báo thành công.

Để cấp admin đầu tiên cho **pipeline**, dùng CLI riêng sau khi service API đã chạy:

```powershell
docker compose -p real-estate-pipeline -f docker-compose.yml -f compose.pipeline.local.yaml exec api python -m modeling.create_admin --email admin@example.com --name "Pipeline Admin"
```

Đăng ký từ chế độ dự đoán ML trên trang Định giá tạo vai trò `user`; các vai trò pipeline là `user`/`manager`/`admin`. Tài khoản ML không phải tài khoản HomeNest.

Khi chạy Streamlit trong Docker, `compose.yaml` mặc định dùng `http://host.docker.internal:8010` để gọi API ML trên host; có thể ghi đè bằng biến `ML_PREDICTION_API_URL`. Không dùng URL HomeNest hoặc service predictor cũ `8002` cho API ML.

Để cấu hình nguồn thu thập, lịch huấn luyện, AI provider, Airflow hoặc monitoring, đọc [deployment pipeline](docs/DEPLOYMENT.md), [runbook](docs/RUNBOOK.md), [Airflow](airflow/README.md), [monitoring](monitoring/README.md) và [luồng kỹ thuật](docs/architecture/flow_diagram.md). Không chạy đồng thời hai lịch scraper/trainer mặc định và Airflow cho cùng luồng.

## 7. Trạng thái Docker của HomeNest

`compose.yaml` mô tả hai service `api`/`web` cùng dùng volume `homenest-data` tại `/app/data`. Đây là stack khác với pipeline ML.

Dockerfile hiện sao chép các entrypoint Python ở root cùng các package `homenest/`, `customer_portal/`, `shared_data/`, `assets/` và `.streamlit/`. Kiểm tra đóng gói bằng thư mục tạm và deployment smoke test đã xác nhận thiếu package sẽ bị phát hiện; Docker image chưa được build trong lượt tái cấu trúc này.

Các lệnh quản lý stack HomeNest:

```powershell
docker compose -p homenest -f compose.yaml config --quiet
docker compose -p homenest -f compose.yaml up -d --build
docker compose -p homenest -f compose.yaml ps
docker compose -p homenest -f compose.yaml down
```

Volume chứa dữ liệu ứng dụng, không phải bản sao lưu. Tài liệu Docker chi tiết nằm ở [DOCKER.md](docs/DOCKER.md). Không dùng `down -v` nếu cần giữ dữ liệu.

## 8. Cấu trúc source chính

```text
.
├── app.py, web.py                # Giao diện Streamlit (local / Docker)
├── api.py                        # Điểm vào `uvicorn api:app`; API nằm trong homenest/api/
├── run_local.py                  # Chạy web + API cùng lúc trên máy
├── create_account.py             # Tạo tài khoản từ dòng lệnh
├── deployment_check.py           # Kiểm tra nhanh image/đóng gói
├── homenest/                     # TOÀN BỘ ỨNG DỤNG WEB, mỗi thư mục một nghiệp vụ
│   ├── api/                      # HTTP API: app, accounts, admin, valuation, deps, models
│   ├── portal/                   # Trang thành viên: khám phá, chi tiết, so sánh, định giá…
│   ├── listings/                 # Đăng/sửa tin, địa chỉ, bản đồ
│   ├── publication/              # Duyệt tin trước khi công khai, kiểm tra giá
│   ├── integrity/                # Rà soát tin trùng / mâu thuẫn
│   ├── valuation/                # Định giá: so sánh tin, vị trí vi mô
│   │   └── ml/                   # Kết nối model ML, báo cáo độ chính xác
│   ├── admin/, auth/, pages/, ui/ # Quản trị, đăng nhập, trang chung, khung giao diện
│   ├── review/, graph/           # Đối chiếu tin, đồ thị quan hệ
│   ├── community/, media/        # Diễn đàn, hỗ trợ, đánh giá, ảnh người dùng
│   ├── government_land/, national_price/, recommendations/
│   └── data/, integrations/, common/ # Lưu trữ, client API, tiện ích chung
├── shared_data/                  # Kho dữ liệu dùng chung (Postgres tùy chọn)
├── assets/                       # CSS, ảnh minh họa, danh mục địa chỉ
├── scripts/                      # Công cụ: import_market_listings.py, run_export_ml.py…
├── PIPELINE DỮ LIỆU/ML (chạy bằng Docker, tách khỏi web):
│   scraper/ processing/ agents/ modeling/ utils/ airflow/ monitoring/
├── tests/                        # Kiểm thử web; tests/pipeline/ cho pipeline
├── compose.yaml                  # Stack HomeNest
├── docker-compose.yml            # Stack pipeline ML
└── docs/                         # Tài liệu nghiệp vụ/kỹ thuật/vận hành
```

Các API khách hàng mới ở `/api/v1/customer/...`, dùng cùng xác thực HomeNest. Các nhóm API cũ về tài khoản, định giá, feedback và Admin được giữ. Hàng chờ `/api/v1/customer/admin/reports` chỉ dành cho Admin. Swagger của từng API là nơi xem contract đúng hệ thống.

## 9. Kiểm thử và giới hạn đã biết

Cài dependencies kiểm thử trong môi trường phát triển:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe deployment_check.py
.\.venv\Scripts\python.exe -m pytest -q tests/test_customer_portal_api.py tests/test_customer_portal_store.py tests/test_customer_portal_ui.py
```

Kiểm thử Customer Portal dùng thư mục/tài khoản tạm và API trong tiến trình, bao gồm ownership/RBAC, snapshot, PDF tiếng Việt, notification deduplication, rate limit và thao tác Streamlit. `deployment_check.py` kiểm tra import/startup với dữ liệu tạm, không thay thế Docker build hoặc browser E2E.

Kết quả các lượt phát triển Customer Portal được ghi trong [tài liệu triển khai](docs/architecture/CUSTOMER_PORTAL_IMPLEMENTATION.md). Đó là kết quả của các bộ test được liệt kê, không phải cam kết toàn bộ repository, dịch vụ ngoài hoặc môi trường production đã được xác nhận.

Các giới hạn cần biết:

- Saved search chỉ thông báo trong ứng dụng; chưa gửi email, chưa có chat thời gian thực, SLA hỗ trợ hoặc lưu bản nháp tin bền vững.
- Lịch sử định giá trên UI tra cứu tối đa 500 bản gần nhất; bộ lọc đã lưu tối đa 50/tài khoản. Bản đồ Explore hiện xem một tin có tọa độ tại một thời điểm.
- Chưa đủ mẫu/nguồn xác minh thì định giá trả thiếu dữ liệu hoặc fallback. Không có cơ sở để mặc định mô hình đã đạt độ chính xác production.
- AppTest không thực thi JavaScript bản đồ và không xác nhận trải nghiệm trình duyệt/mobile thật, SMTP thật, OIDC provider thật hoặc triển khai Docker/Linux.
- Neo4j là sandbox thử nghiệm tùy chọn, không phải phụ thuộc của luồng Customer Portal cơ bản; xem [Graph test database](docs/GRAPH_TEST_DATABASE.md).

## 10. Tra cứu và xử lý lỗi thường gặp

| Hiện tượng | Kiểm tra |
|---|---|
| `AUTH_JWT_SECRET` thiếu hoặc còn `CHANGE_ME` | Chạy `run_local.py --init-env`, rồi khởi động lại launcher |
| Đăng ký/khôi phục không gửi OTP | Kiểm tra Gmail được bật, sender/App Password và log API; tài khoản CLI vẫn dùng được |
| API báo 404 ở Customer Portal | API có thể chạy code cũ; dừng/chạy lại API và UI, kiểm tra `VALUATION_API_URL` |
| Giao diện trỏ nhầm API ML | API HomeNest phải trả `service: homenest-valuation` tại `/health` |
| Không thấy tài khoản/tin đã tạo | Kiểm tra API, web và CLI có dùng cùng `HOMENEST_DATA_DIR` |
| Không có kết quả định giá | Kiểm tra mẫu thật được công khai, khu vực/loại tài sản, đơn vị bán/thuê và bằng chứng vi mô |
| ML API khỏe nhưng không dự báo | Kiểm tra `/ready`, artifact `MODEL_PATH`, dữ liệu và log trainer |
| Docker HomeNest lỗi import `customer_portal` | Bổ sung package vào Dockerfile theo mục 7 rồi build lại |

Tài liệu bổ sung: [mục lục docs](docs/README.md), [kiến trúc](docs/ARCHITECTURE.md), [trạng thái dự án](docs/PROJECT_STATUS.md), [gợi ý bất động sản](docs/RECOMMENDATIONS.md), [nguồn giá toàn quốc](docs/NATIONAL_PRICE_AGENT.md). Hồ sơ [PROJECT_FULL_CONTEXT_FOR_REPORT.txt](PROJECT_FULL_CONTEXT_FOR_REPORT.txt) là snapshot khảo sát trước Customer Portal; khi có khác biệt, đối chiếu source và tài liệu triển khai mới hơn.
