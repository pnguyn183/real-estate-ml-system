# Đối chiếu và bổ sung từ he — 01/12/2026

## Chiều sao chép

Nguồn: `he/real-estate-ml-system`.
Đích: `real-estate-pipeline` và `real-estate-price-model-20261120_092027`.
HomeNest tiếp tục dùng hai thư mục đích như trước.

165 file còn thiếu được bổ sung vào pipeline. Lượt sao chép không ghi đè
120 file đã tồn tại cùng đường dẫn. Các chỉnh sửa nhỏ để nối luồng được liệt kê
riêng bên dưới. Source trong `he` đã được hoàn nguyên sau khi điều chỉnh lại
chiều tích hợp theo yêu cầu.

| Nhóm | Số file bổ sung |
|---|---:|
| `agents/` | 5 |
| `research/` | 32 |
| `frontend/` | 30 |
| `scripts/` | 3 |
| `tests/` | 29 |
| `docs/` | 60 |
| Cấu hình, sơ đồ và tài liệu ở gốc pipeline | 6 |

Năm agent mới là `compose_resources.py`, `container_lifecycle.py`,
`control_agent.py`, `resource_actuator.py` và `traffic_control.py`.
Các file research gồm thu thập phiên tải, telemetry, dự báo, điều khiển dự đoán,
thí nghiệm LLM và báo cáo.

Model export không thiếu file so với `he/model-export`.
Artifact model có cùng SHA-256:
`9c21a695703e21bc1411b2f50dfd870a4d21c51bf8dae716350d486d64f6c766`.
Một số file văn bản trong bản `he` có kiểu xuống dòng khác, vì vậy giữ nguyên
bản export gốc đã vượt kiểm tra checksum.

## Các điểm nối cần bổ sung

- `utils/metrics.py`: thêm gauge phiên bản telemetry mà các công cụ research từ
  `he` cần dùng; giữ nguyên metrics và các xử lý dữ liệu hiện có.
- Dependencies: bổ sung `curl_cffi`, `psutil`, `matplotlib` vào nhóm phù hợp.
- Test chuyển từ `he/utils/tests` sang `real-estate-pipeline/tests`, nên chỉnh
  đường dẫn thư mục gốc và import fixture trong các file mới chép.
- Các mặc định project Compose trong research chuyển thành
  `real-estate-pipeline`, khớp container hiện có. Thí nghiệm lean giữ project riêng.
- Dockerfile pipeline dùng Python 3.12 và đóng gói thêm danh mục địa chỉ HomeNest
  trong `assets/data`, để chuẩn hóa địa chỉ không thiếu tài nguyên trong container.
- Compose pipeline bổ sung frontend React, chuyển cổng API mô hình sang 8010,
  gắn dữ liệu rà soát HomeNest cho trainer/Airflow và dùng lại volume hiện có.
- `compose.yaml` và `scripts/run_system.py` ở gốc workspace nối pipeline với
  API/web HomeNest và dịch vụ model export. Khóa dịch vụ được lấy từ cấu hình
  HomeNest hiện có hoặc sinh mới khi còn thiếu; không ghi giá trị khóa vào báo cáo.

Các file nghiệp vụ hiện có của HomeNest được giữ nguyên. Những chức năng riêng
của hai thư mục đích như phân loại bán/thuê, nhập dữ liệu ngoài, kiểm tra tin trùng
và định giá vị trí vi mô tiếp tục sử dụng source của bạn.

## Kiểm tra

| Kiểm tra tại thư mục đích | Kết quả |
|---|---:|
| Toàn bộ test pipeline sau khi bổ sung | 1.625 đạt |
| HomeNest: HTTP model thật, gateway, báo cáo model, nhập tin thị trường | 49 đạt |
| Contract cấu hình tích hợp ở gốc workspace | 3 đạt |
| Frontend React: TypeScript/Vite và trình duyệt headless | Build đạt, 1 test đạt |
| Docker: build image processor và ML | Đạt |
| Container tạm không mạng: import processor/agent/danh mục địa chỉ | Đạt |
| Container ML Python 3.12: kiểm checksum, nạp và dự đoán mẫu | Đạt |
| Cấu hình Compose chạy chung | Hợp lệ |

Kết quả cuối được ghi trong [validation.json](validation.json).
Danh sách file nguồn/đích cùng SHA-256 nằm trong
[source-merge.json](source-merge.json). Danh mục Python nằm trong
[source-inventory.json](source-inventory.json).

Các bước kiểm tra không thay thế các container đang chạy. Chưa thực hiện chuyển
stack đang phục vụ sang bản mới, crawl thật, gọi LLM có phí hoặc chạy thí nghiệm tải.
Xem [README gốc](../../README.md) để khởi động bản tích hợp sau khi giải phóng
các cổng mà API/web/ML cũ đang sử dụng.
