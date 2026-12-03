# Hướng dẫn chạy hệ thống: backend + React demo (3000) + HomeNest Streamlit (8502)

Nhánh `Merge` gồm ba phần, cùng chạy trên **một** backend:

| Phần | Thư mục | Cách chạy | Cổng |
|---|---|---|---|
| Backend (pipeline, Kafka, MongoDB, API mô hình, agent, giám sát) | thư mục gốc (`docker-compose.yml`, `docker-compose.full.yml`) | như nhánh `dev` | API `8000` |
| Giao diện React demo | `frontend/` (service `frontend`) | như nhánh `dev` | `3000` |
| Website HomeNest (Streamlit) | `gd_Streamlit/` + overlay `docker-compose.homenest.yml` | `scripts/run_system.py` | `8502` |

Overlay `docker-compose.homenest.yml` chỉ **thêm** ba service `homenest-ml`, `homenest-api`,
`homenest-web` vào cùng Compose project với `docker-compose.yml`; không định nghĩa lại service
backend hay React nào. HomeNest dùng chung MongoDB `real_estate_db.training_features` do pipeline
ghi (tự nhập tin thị trường mỗi 30 phút) và dùng model export
`model-export/real-estate-price-model-20261120_092027` của backend.

Mọi lệnh dưới đây chạy trong PowerShell, tại thư mục gốc của repo.

## 1. Chuẩn bị (làm một lần)

1. Mở **Docker Desktop** và chờ *Engine running*.
2. Tạo môi trường Python cho HomeNest (nếu chưa có):

   ```powershell
   python -m venv gd_Streamlit\.venv
   .\gd_Streamlit\.venv\Scripts\python.exe -m pip install -r gd_Streamlit\requirements-dev.txt
   ```

3. Kiểm tra/tạo khóa bí mật trong `.env` ở thư mục gốc (chỉ thêm khóa còn thiếu, không in ra màn hình):

   ```powershell
   .\gd_Streamlit\.venv\Scripts\python.exe scripts\run_system.py init-env
   ```

4. Chuẩn bị model export cho HomeNest và kiểm tra cấu hình Compose:

   ```powershell
   .\gd_Streamlit\.venv\Scripts\python.exe scripts\run_system.py check
   ```

   HomeNest khóa checksum từng file của export. Git chuẩn hóa ký tự xuống dòng trong
   `model-export/real-estate-price-model-20261120_092027/`, nên bản checkout không khớp checksum.
   Lệnh `check` (hoặc `export`) giải nén bản gốc đúng từng byte từ
   `model-export/real-estate-price-model-20261120_092027.zip` vào `gd_Streamlit/runtime/model-export/`
   (git bỏ qua thư mục này), rồi xác minh checksum. Không file nào trong `model-export/` bị sửa.

## 2. Khởi động

**Backend + React demo** — giữ nguyên cách chạy của nhánh `dev`:

```powershell
.\scripts\start_full.ps1
# hoặc: docker compose -f docker-compose.yml -f docker-compose.full.yml up -d
```

**HomeNest Streamlit** — thêm vào backend đang chạy:

```powershell
.\gd_Streamlit\.venv\Scripts\python.exe scripts\run_system.py up
```

`up` chỉ build và chạy `homenest-ml`, `homenest-api`, `homenest-web` (và bật `mongodb` nếu nó
chưa chạy); các container backend và React khác không bị tạo lại.

**Hoặc bật tất cả bằng một lệnh** (sau khi đã chạy `check`):

```powershell
docker compose -f docker-compose.yml -f docker-compose.full.yml -f docker-compose.homenest.yml up -d --build
```

Xem trạng thái và log:

```powershell
.\gd_Streamlit\.venv\Scripts\python.exe scripts\run_system.py status   # mọi container của project
.\gd_Streamlit\.venv\Scripts\python.exe scripts\run_system.py logs     # 80 dòng log của HomeNest
```

## 3. Địa chỉ truy cập

| Thành phần | Địa chỉ |
|---|---|
| Giao diện React demo | http://localhost:3000 |
| API backend (Swagger) | http://localhost:8000/docs |
| Website HomeNest (Streamlit) | http://localhost:8502 |
| API HomeNest (Swagger) | http://localhost:8012/docs |
| Dịch vụ ML của HomeNest | http://localhost:8011/ready |
| Grafana (`admin` / `admin`) | http://localhost:3001 |
| Prometheus | http://localhost:9090 |
| Mongo Express | http://localhost:8081 |
| Airflow (chỉ khi bật `--profile orchestration`) | http://localhost:8080 |
| Metrics trainer / predictor / processor | :8001 / :8002 / :8003–8005 |

Đổi cổng HomeNest bằng `HOMENEST_WEB_PORT`, `HOMENEST_API_PORT`, `HOMENEST_ML_PORT` trong `.env`
ở thư mục gốc. Cổng `8000` và `3000` thuộc backend và React demo.

## 4. Luồng dữ liệu

```text
Nguồn tin → scraper → Kafka (3 broker) → 3 processor → MongoDB (real_estate_db)
   MongoDB → trainer → artifact mô hình mới (artifacts/) → API backend (8000) → React demo (3000)
   MongoDB.training_features → API HomeNest tự nhập tin thị trường mỗi 30 phút
Model export (zip gốc, đã khóa checksum) → homenest-ml (8011) → API HomeNest (8012) → Streamlit (8502)
Prometheus/Grafana ← metrics của scraper, processor, trainer, agent
```

## 5. Chạy HomeNest không cần Docker (tùy chọn)

```powershell
.\gd_Streamlit\.venv\Scripts\python.exe scripts\run_system.py export   # một lần
cd gd_Streamlit
.\.venv\Scripts\python.exe run_local.py
```

`run_local.py` mở Streamlit ở cổng `8502` (tự chọn cổng trống kế tiếp nếu bận). API HomeNest
ưu tiên cổng `8000`; khi API backend đang giữ cổng này, launcher tự chọn cổng trống khác và in
địa chỉ ra terminal. Để dùng chung MongoDB của backend, đặt `MONGO_URI=mongodb://127.0.0.1:27017/`
trong `gd_Streamlit\.env`. Định giá ML khi chạy local:
`.\.venv\Scripts\python.exe scripts\run_export_ml.py --port 8011` và
`ML_PREDICTION_API_URL=http://127.0.0.1:8011`.

## 6. Dừng hệ thống

```powershell
.\gd_Streamlit\.venv\Scripts\python.exe scripts\run_system.py down        # chỉ HomeNest
docker compose -f docker-compose.yml -f docker-compose.full.yml down        # backend + React
```

`down` không xóa volume: dữ liệu pipeline ở volume MongoDB của project, dữ liệu HomeNest ở volume
`gd_streamlit_homenest-data` (đổi bằng `HOMENEST_DATA_VOLUME`). Không dùng `down -v`.

## 7. Kiểm thử

```powershell
python -m pytest -q                                    # bộ test backend như CI của dev
python -m pytest -q tests\test_system_integration.py   # HomeNest dùng chung backend
cd gd_Streamlit; .\.venv\Scripts\python.exe -m pytest -q --basetemp "$env:TEMP\hn_pytest"
```

`conftest.py` ở thư mục gốc loại `gd_Streamlit/` và test tích hợp khỏi lượt `pytest` của backend,
vì chúng cần thư viện riêng của HomeNest.

## 8. Lỗi thường gặp

| Hiện tượng | Cách xử lý |
|---|---|
| `failed to connect to the docker API` | Docker Desktop chưa bật; mở và chờ *Engine running* |
| `Export SHA-256 mismatch` hoặc `homenest-ml` không `healthy` | Chạy `scripts\run_system.py export` (hoặc `check`) rồi `up` lại |
| `required variable AUTH_JWT_SECRET is missing` | Chạy `scripts\run_system.py init-env` |
| Cổng 8502/8012/8011 đang bận | Tắt `run_local.py`/`run_export_ml.py` đang chạy, hoặc đổi cổng trong `.env` |
| Đăng nhập Google báo sai `redirect_uri` | Dùng `http://localhost:8502/oauth2callback` trong `gd_Streamlit\.streamlit\secrets.toml` và trên Google Console |
| React (3000) báo `502` khi gọi `/api/` | `docker restart real_estate_frontend` |
| Máy chậm, thiếu RAM | Docker cần khoảng 6 GB; tăng RAM cho Docker Desktop hoặc tắt bớt ứng dụng |
