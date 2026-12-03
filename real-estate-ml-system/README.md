# Real-estate pipeline

Đã bổ sung 165 file còn thiếu từ `../he/real-estate-ml-system` vào ngày 01/12/2026.
Pipeline và model export vẫn chạy từ hai thư mục gốc; `he` chỉ là nguồn đối chiếu.
Xem [cấu hình chạy chung với HomeNest](../README.md) và
[danh sách file đã chép](../docs/integration/source-merge.json).

Thu thập tin bất động sản, làm sạch, lưu MongoDB và huấn luyện model giá.
Tách khỏi web HomeNest ngày 23/11/2026.

```
final/
├── gd_Streamlit/                          # Web HomeNest: giao diện, API, các agent duyệt/rà soát tin
├── real-estate-pipeline/                  # THƯ MỤC NÀY: thu thập → xử lý → MongoDB → huấn luyện
└── real-estate-price-model-20261120_092027/  # Model đã xuất (chỉ đọc, có SHA256SUMS)
```

## Luồng dữ liệu

```
scraper/ (alonhadat, homedy) → Kafka → processing/ (3 processor) → MongoDB real_estate_db.training_features
                                                                     │
                     web HomeNest tự nạp mỗi 30 phút (homenest/data/market_import.py)
                                                                     │
modeling/ (trainer) → model mới → xuất thư mục real-estate-price-model-* → web dùng để định giá
```

## Thư mục

| Thư mục | Nội dung |
| --- | --- |
| `scraper/` | Crawler lịch sự (robots.txt, giới hạn tốc độ, dừng khi bị 429) |
| `processing/` | Kafka → Mongo, chuẩn hóa, phát hiện giá bất thường |
| `agents/` | Agent AI trích xuất (tùy chọn) và agent stress-test |
| `modeling/` | Huấn luyện model, API dự đoán (`api.py`, `auth.py` cũng được web dùng để phục vụ model đã xuất) |
| `airflow/`, `monitoring/` | Điều phối (tùy chọn), Prometheus/Grafana |
| `scripts/` | `auto_scrape.py`, `auto_train.py`, công cụ kiểm tra nguồn |
| `tests/` | Kiểm thử pipeline |

Pipeline dùng lại một số quy tắc nghiệp vụ của web (chuẩn hóa địa chỉ, rà soát tin trùng) trong
`../gd_Streamlit/homenest` và `../gd_Streamlit/shared_data`. Vì vậy:
- image Docker được build với context là thư mục `final/` (xem `../.dockerignore`);
- `pytest.ini` và các script thêm `../gd_Streamlit` vào đường dẫn Python.

## Chạy

File `.env` trong thư mục này (không commit) chứa `AUTH_SECRET_KEY`, `GRAFANA_ADMIN_PASSWORD`
và cấu hình crawler (`CRAWL_ENABLED=true`, giới hạn số tin mỗi lượt).

```powershell
cd C:\Users\ADMIN\Downloads\final\real-estate-pipeline
docker compose -p real-estate-pipeline -f docker-compose.yml -f compose.pipeline.local.yaml up -d --build
docker compose -p real-estate-pipeline -f docker-compose.yml -f compose.pipeline.local.yaml ps
docker logs -f real_estate_scraper
```

Dữ liệu MongoDB nằm trong volume `real-estate-pipeline_mongo_data`, không mất khi build lại.
Không dùng `down -v` nếu muốn giữ dữ liệu.

Container `real_estate_api` dùng cổng 8010. Web HomeNest vì vậy chạy model đã xuất ở cổng 8011
(`ML_PREDICTION_API_URL` trong `../gd_Streamlit/.env`).

## Kiểm thử

```powershell
..\gd_Streamlit\.venv\Scripts\python.exe -m pytest -q
```
