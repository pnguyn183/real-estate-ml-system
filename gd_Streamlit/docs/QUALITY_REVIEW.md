# Rà soát và hoàn thiện HomeNest

Ngày thực hiện: **27/10/2026**. Phạm vi gồm ứng dụng Streamlit/API, lưu trữ dùng chung, ảnh tải lên, Docker, cấu hình khởi tạo, frontend React và bộ kiểm tra của pipeline tùy chọn.
Đây là báo cáo lịch sử trước khi loại bỏ React; các bước build và kiểm thử frontend không mô tả cấu hình hiện tại.

## Kiểm chứng thực tế

- Lần chạy đầy đủ cuối cùng trên Windows/Python 3.14: **728 test passed, 189 subtests passed**, không có test thất bại; thời gian 197,40 giây. Có 9 cảnh báo deprecation từ TestClient và API cũ của pipeline ML, chưa ảnh hưởng kết quả thực thi.
- Đối chiếu trên Linux/Python 3.12 trong container: toàn bộ **197 ca ứng dụng** đã được kiểm tra, gồm ghi nhiều tiến trình, ảnh, phân quyền, cấu hình và luồng giao diện.
- Build image HomeNest trên Linux/Python 3.12 thành công. Kiểm tra lại trong container dùng `--network none`, không mount dữ liệu người dùng, xác nhận API import và trang Streamlit khởi động được.
- Build image Processor trên Linux/Python 3.11 thành công; import các module Processor, API ML, scraper và AI worker thành công khi không có mạng.
- Kiểm tra nội dung image xác nhận không có `.env`, `secrets.toml`, database tài khoản, JSON/ảnh người dùng hoặc công cụ local. Hash của `app.py`, `api.py`, `storage.py` trong image HomeNest trùng source được kiểm tra.
- `npm ci`, ESLint, TypeScript và production build React thành công với Node 22.23.4. Chrome xác nhận `85.5`, `4.5`, `3.75` được gửi nguyên giá trị đến API fixture và hiển thị kết quả.
- Chrome xác nhận xóa hợp lệ thành công, đồng thời chặn xác nhận xóa nếu tài khoản bị khóa khi hộp thoại còn mở. Bản tin được giữ lại và phiên trở về đăng nhập. Thông điệp WebSocket xác nhận đây là lần chạy riêng của dialog, không phải chạy lại toàn bộ app.
- Các kiểm tra trình duyệt dùng tài khoản và dữ liệu tạm. Hash của JSON/SQLite thật được đối chiếu trước và sau kiểm tra xóa và không thay đổi.

## Các vấn đề đã khắc phục

| Vấn đề | Cách khắc phục | Kiểm tra hồi quy |
|---|---|---|
| Image Docker thiếu module giao diện | Đóng gói toàn bộ module Python cấp gốc; chạy kiểm tra import API và trang Streamlit ngay trong quá trình build | `tests/test_deployment.py`, `deployment_check.py`, build Docker thực tế |
| Ghi đồng thời làm mất tin hoặc trùng ID | Khóa toàn bộ chuỗi đọc–sửa–ghi bằng khóa file giữa các tiến trình; áp dụng cho tin, hồ sơ, yêu thích, diễn đàn và hộp thư | `tests/test_storage_concurrency.py` dùng nhiều tiến trình và nhiều luồng |
| Form sửa cũ ghi đè bản mới | Giữ bản gốc khi mở form; so sánh lại bên trong khóa trước khi lưu; yêu cầu tải bản mới nếu có xung đột | `test_stale_editor_cannot_overwrite_a_concurrent_change` |
| Danh mục trong phiên không thấy thay đổi của phiên khác | Nạp lại danh mục ở mỗi lần chạy đầy đủ; thao tác yêu thích đọc danh sách đã lưu mới nhất | Test cập nhật danh mục và yêu thích từ phiên khác |
| Hộp thoại xóa dùng quyền đã hết hiệu lực | Xác thực lại trong chính hộp thoại, cập nhật vai trò và định danh rồi mới kiểm tra quyền; đọc lại tin dưới khóa trước khi xóa | `tests/test_delete_security.py` |
| Ảnh giả/hỏng làm lỗi trang | Giải mã và chuẩn hóa toàn bộ ảnh trước khi lưu; từ chối lô có ảnh không hợp lệ; bỏ qua ảnh cũ không đọc được | `tests/test_listing_media.py`, các test tương tác tải ảnh trong `tests/test_app.py` |
| Secret OIDC bị đưa vào image | Loại secret, dữ liệu cá nhân và môi trường local khỏi build context; giữ cách mount cấu hình khi chạy | Kiểm tra nội dung image thực tế không có các file bí mật/dữ liệu |
| Mẫu `.env` thiếu khóa ký và hướng dẫn tạo khóa không xử lý được dòng bị thiếu | Bổ sung biến mẫu và lệnh `run_local.py --init-env`; giữ nguyên khóa hợp lệ, không in khóa; dừng sớm nếu cấu hình không hợp lệ | Các test cấu hình khởi tạo trong `tests/test_deployment.py` |
| CI và pipeline thiếu dependency | Tách `requirements.txt`, `requirements-pipeline.txt`, `requirements-dev.txt`; khai báo pytest; sửa Dockerfile của các dịch vụ pipeline | Cài dependency, `pip check`, bộ pytest đầy đủ |
| Hai file Compose gây chọn nhầm stack | HomeNest dùng `compose.yaml`; mọi lệnh/script pipeline chỉ rõ `-f docker-compose.yml` | Kiểm tra cấu hình của cả hai stack |
| Frontend React không cho gửi số đo thập phân | Các trường diện tích, mặt tiền và chiều rộng đường dùng bước nhập thập phân | Lint, TypeScript, build frontend và kiểm tra trình duyệt |

## Quy tắc lưu dữ liệu

Các file JSON hiện có được giữ nguyên định dạng để tương thích với dữ liệu và chức năng xuất báo cáo. Thao tác thay đổi dữ liệu phải dùng cùng một khóa cho cả chuỗi đọc–sửa–ghi:

```python
from homenest.data.storage import transaction, load_properties, save_properties

with transaction("properties"):
    records = load_properties()
    # Kiểm tra quyền, dữ liệu và cập nhật records tại đây.
    save_properties(records)
```

Các tên kho hợp lệ là `properties`, `users`, `messages`, `forum`. Khóa có thể lồng trong cùng một luồng; những tiến trình khác dùng chung thư mục dữ liệu phải chờ khóa được nhả. Nếu chờ quá hạn, ứng dụng trả thông báo để thử lại. Việc ghi vẫn dùng file tạm và thay thế nguyên tử, bảo vệ bản đã lưu khi ghi thất bại.

Khóa này phục vụ triển khai **một máy chủ**, bao gồm API và web dùng chung volume Docker. Không xóa file `.lock` bằng tay khi hệ thống đang chạy. Nếu triển khai nhiều máy chủ với hệ thống file mạng, cần chuyển phần dữ liệu ứng dụng sang cơ sở dữ liệu có transaction và kiểm tra lại mô hình đồng thời.

## Quy tắc xử lý ảnh

- Tối đa 5 ảnh/tin đăng và 3 ảnh/chủ đề diễn đàn.
- Tối đa 5 MB và 25 triệu điểm ảnh cho mỗi ảnh đầu vào.
- Ảnh được giải mã, sửa hướng theo EXIF, giới hạn cạnh dài 2.000 pixel và chuyển sang JPEG.
- Metadata của ảnh đầu vào không được đưa vào ảnh lưu mới.
- Toàn bộ lô ảnh được kiểm tra trước khi tạo file hoặc lưu tin. Ảnh cũ bị hỏng không làm dừng trang; giao diện dùng ảnh tham khảo có nhãn.

## Cài đặt và kiểm chứng

### Chạy HomeNest trên Windows

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe run_local.py --init-env
.\venv\Scripts\python.exe run_local.py
```

Lệnh `--init-env` chỉ tạo khóa khi còn thiếu, rỗng hoặc là `CHANGE_ME`. Khóa đang dùng không bị tự động đổi. Không chia sẻ file `.env` hay `.streamlit/secrets.toml`.

### Chạy toàn bộ kiểm tra Python

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\venv\Scripts\python.exe -m pip check
.\venv\Scripts\python.exe -m pytest -q -ra
.\venv\Scripts\python.exe deployment_check.py
```

Các test ứng dụng và kiểm tra khởi động sử dụng dữ liệu tạm; test pipeline sử dụng fixture hoặc mô phỏng kết nối. Chúng không yêu cầu bật crawler hoặc gọi API AI trả phí.

Để chạy lại bài kiểm tra hộp thoại trong Chrome/Chromium:

```powershell
.\venv\Scripts\python.exe tests\browser_delete_security.py
```

Có thể chỉ định đường dẫn trình duyệt bằng `--chrome`. Bài kiểm tra tạo dữ liệu và các tiến trình fixture riêng, tự dừng chúng khi kết thúc. Đây là bài kiểm tra tùy chọn, không tự chạy khi gọi pytest.

### Kiểm tra frontend React

```powershell
cd frontend
npm ci
npm run lint
npm run type-check
npm run build
```

Sau khi build, quay lại thư mục gốc để kiểm tra luồng nhập số thập phân trên Chrome bằng API fixture:

```powershell
.\venv\Scripts\python.exe tests\browser_react_decimals.py
```

Lệnh hỗ trợ `--chrome` và không gọi backend thật hoặc thay đổi dữ liệu người dùng.

### Phân biệt hai stack Docker

```powershell
# Ứng dụng HomeNest: API và Streamlit
docker compose -f compose.yaml config --quiet
docker compose -f compose.yaml up --build -d

# Pipeline Kafka/MongoDB/ML tùy chọn
docker compose -f docker-compose.yml config --quiet
```

Không chạy đồng thời hai stack trên các cổng mặc định đang trùng nhau. Các kiểm tra offline không thay thế bài thử tích hợp với Kafka/MongoDB/Airflow thực tế hoặc kiểm tra chất lượng dữ liệu từ nguồn crawl. Những bài thử này cần môi trường và dữ liệu dành riêng trước khi vận hành.

## Tài liệu liên quan

- [Cài đặt và tính năng HomeNest](../README.md)
- [Docker và API HomeNest](DOCKER.md)
- [Triển khai pipeline tùy chọn](DEPLOYMENT.md)
- [Tài liệu filelock](https://py-filelock.readthedocs.io/en/latest/) cho thư viện khóa dùng giữa các tiến trình.
