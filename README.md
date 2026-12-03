# HomeNest và hệ thống dữ liệu bất động sản

Source chạy chính vẫn nằm trong `gd_Streamlit/`, `real-estate-ml-system/` (gồm gói mô hình trong
`model-export/real-estate-price-model-20261120_092027/`). Thư mục `he/` là nguồn đối chiếu:
165 file còn thiếu đã được chép từ đó vào pipeline, không dùng `he` làm thư mục chạy.
Model export đã đủ file và giữ nguyên checksum.

Luồng tích hợp:

```text
Nguồn tin → scraper → Kafka → processor → MongoDB
                                          ├→ HomeNest: tin thị trường, đối chiếu và rà soát
                                          └→ trainer → artifact mô hình mới

Model export đã xác minh → dịch vụ ML → API HomeNest → định giá trên HomeNest
API mô hình của pipeline → giao diện React bổ sung từ he
Prometheus/Grafana ← metrics của scraper, processor, trainer và agent
```

Các module điều phối tải, tài nguyên, vòng đời container và nghiên cứu từ `he`
đã được bổ sung vào `real-estate-ml-system/agents` và `research`. Chúng giữ các cổng
bật/tắt hiện có; khởi động thông thường không tự chạy thí nghiệm tải hoặc gọi LLM.

Từ thư mục `final`, kiểm tra cấu hình bằng:

```powershell
.\gd_Streamlit\.venv\Scripts\python.exe scripts/run_system.py init-env
.\gd_Streamlit\.venv\Scripts\python.exe scripts/run_system.py check
```

Khi chuyển sang bản tích hợp, dừng API/web HomeNest cũ đang chiếm cổng 8000/8501
và dịch vụ ML cũ đang chiếm cổng 8011 trước. Không xóa volume.
Pipeline dùng cùng Compose project `real-estate-pipeline`, nên lệnh `up` sẽ cập nhật
các container pipeline hiện có sang source vừa bổ sung.

```powershell
.\gd_Streamlit\.venv\Scripts\python.exe scripts/run_system.py up
.\gd_Streamlit\.venv\Scripts\python.exe scripts/run_system.py status
```

| Dịch vụ | Địa chỉ |
|---|---|
| HomeNest | http://localhost:8501 |
| API HomeNest | http://localhost:8000/docs |
| Model export phục vụ HomeNest | http://localhost:8011/ready |
| API mô hình của pipeline | http://localhost:8010/docs |
| Giao diện React | http://localhost:3000 |
| Grafana | http://localhost:3001 |
| Prometheus | http://localhost:9090 |

Cấu hình dùng lại volume `real-estate-pipeline_mongo_data` và
`gd_streamlit_homenest-data`. Đổi `PIPELINE_MONGO_VOLUME` hoặc
`HOMENEST_DATA_VOLUME` trong `.env` nếu môi trường dùng tên khác.
API, web và trainer cùng thấy dữ liệu/quyết định rà soát HomeNest trong volume này.

Trainer tạo artifact mới trong `real-estate-ml-system/artifacts`; model phục vụ
khách hàng vẫn là export được khóa checksum. Việc huấn luyện không tự ghi đè
model export đã xác minh.

Chi tiết file đã chép và kiểm tra nằm trong
[báo cáo tích hợp](docs/integration/README.md) và
[danh sách source/đích/checksum](docs/integration/source-merge.json).
