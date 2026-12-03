# Hướng dẫn chạy toàn bộ hệ thống HomeNest + real-estate-ml-system

Toàn bộ hệ thống (pipeline dữ liệu, mô hình, agent, giám sát và website HomeNest) chạy bằng
Docker Compose từ thư mục `final`. Mọi lệnh dưới đây chạy trong PowerShell.

## 1. Chuẩn bị (làm một lần)

1. Mở **Docker Desktop** và chờ đến khi báo *Engine running*.
2. Tắt các tiến trình cũ có thể chiếm cổng: `run_local.py`, `run_export_ml.py`, uvicorn/streamlit
   đang chạy tay (cổng 8000, 8501, 8011). Không chạy song song bản chạy tay và bản Docker vì
   hai bản dùng hai bộ dữ liệu khác nhau.
3. Di chuyển vào thư mục gốc:

```powershell
cd C:\Users\ADMIN\Downloads\final
```

4. Tạo/kiểm tra file `.env` (sinh khóa bí mật nếu còn thiếu, không in khóa ra màn hình):

```powershell
.\gd_Streamlit\.venv\Scripts\python.exe scripts\run_system.py init-env
```

5. Kiểm tra checksum gói mô hình và cấu hình Compose:

```powershell
.\gd_Streamlit\.venv\Scripts\python.exe scripts\run_system.py check
```

## 2. Khởi động toàn bộ hệ thống

```powershell
.\gd_Streamlit\.venv\Scripts\python.exe scripts\run_system.py up
```

Lệnh này build image và bật khoảng 22 container: Zookeeper, 3 Kafka broker, MongoDB,
scraper, 3 processor, trainer, predictor, API mô hình, Airflow, Prometheus, Grafana,
React frontend, dịch vụ ML của HomeNest, API và web HomeNest. Lần đầu mất vài phút.

Xem trạng thái (chờ đến khi các dịch vụ báo `healthy`):

```powershell
.\gd_Streamlit\.venv\Scripts\python.exe scripts\run_system.py status
```

Xem 80 dòng log gần nhất khi có lỗi:

```powershell
.\gd_Streamlit\.venv\Scripts\python.exe scripts\run_system.py logs
```

## 3. Địa chỉ truy cập

| Thành phần | Địa chỉ |
|---|---|
| Website HomeNest (Streamlit) | http://localhost:8501 |
| API HomeNest (Swagger) | http://localhost:8000/docs |
| Dịch vụ mô hình phục vụ HomeNest | http://localhost:8011/ready |
| API mô hình của pipeline | http://localhost:8010/docs |
| Giao diện React | http://localhost:3000 |
| Grafana (user `admin`, mật khẩu `GRAFANA_ADMIN_PASSWORD` trong `gd_Streamlit\.env`) | http://localhost:3001 |
| Prometheus | http://localhost:9090 |
| Airflow | http://localhost:8080 |
| Mongo Express | http://localhost:8081 |
| Metrics processor / trainer / predictor | :8003–8005 / :8001 / :8002 |

Mật khẩu Airflow do chế độ `standalone` tự sinh, xem bằng:

```powershell
docker exec real_estate_airflow cat /opt/airflow/state/standalone_admin_password.txt
```

## 4. Luồng chạy sau khi khởi động

```text
Nguồn tin (alonhadat, homedy) → scraper → Kafka (3 broker) → 3 processor → MongoDB
   MongoDB → trainer → artifact mô hình mới (real-estate-ml-system/artifacts)
   MongoDB → HomeNest tự nhập tin thị trường mỗi 30 phút
Gói mô hình đã khóa checksum → homenest-ml (8011) → API HomeNest (8000) → web (8501)
Prometheus/Grafana ← metrics của scraper, processor, trainer, agent
```

Các công tắc trong `final\.env` (sửa rồi chạy lại lệnh `up`):

| Biến | Hiện tại | Ý nghĩa |
|---|---|---|
| `CRAWL_ENABLED` | `true` | Cho phép scraper thu thập tin thật |
| `SCRAPE_LIMIT`, `SCRAPE_MAX_PAGES` | `100`, `5` | Giới hạn mỗi lượt thu thập |
| `AI_ENABLED`, `AI_FALLBACK_ENABLED` | `false` | Trích xuất bằng LLM (tốn phí API) |
| `STRESS_ENABLED`, `AI_STRESS_ENABLED` | `false` | Tạo tải giả lập để thử nghiệm |
| `CONTROL_ENABLED` | `false` | Agent điều tiết tải |

Lưu ý: trainer cần tối thiểu 3.000 bản ghi mới huấn luyện, nên API 8010 và predictor có thể
chưa có mô hình. Website HomeNest vẫn định giá bình thường vì dùng gói mô hình đã xuất (8011).

## 5. Dừng hệ thống

```powershell
.\gd_Streamlit\.venv\Scripts\python.exe scripts\run_system.py down
```

Lệnh `down` chỉ xóa container, **giữ nguyên dữ liệu** trong volume
`real-estate-pipeline_mongo_data` và `gd_streamlit_homenest-data`.
Không dùng `docker compose down -v` vì sẽ xóa dữ liệu.

## 6. Chạy kiểm thử (tùy chọn)

```powershell
cd C:\Users\ADMIN\Downloads\final\gd_Streamlit
.\.venv\Scripts\python.exe -m pytest -q --basetemp "$env:TEMP\hn_pytest"
```

```powershell
cd C:\Users\ADMIN\Downloads\final\real-estate-ml-system
..\gd_Streamlit\.venv\Scripts\python.exe -m pytest -q --basetemp "$env:TEMP\pl_pytest"
```

## 7. Lỗi thường gặp

| Hiện tượng | Cách xử lý |
|---|---|
| `failed to connect to the docker API` | Docker Desktop chưa bật; mở và chờ *Engine running* |
| Cổng 8000/8501/8011 đang được sử dụng | Tắt `run_local.py` / `run_export_ml.py` hoặc container cũ `gd_streamlit-api-1` |
| React (3000) báo `502` khi gọi `/api/` | `docker restart real_estate_frontend` |
| Máy chậm, thiếu RAM | Docker dùng khoảng 6 GB; tăng RAM cho Docker Desktop hoặc tắt bớt ứng dụng |
| Đầy ổ đĩa | `docker builder prune` để xóa cache build (không ảnh hưởng dữ liệu) |
