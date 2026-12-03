# Hướng dẫn demo đầy đủ HomeNest

## Chế độ dữ liệu

Bộ demo chạy trong thư mục cô lập `runtime/homenest_demo` và không được dùng cho dữ liệu production.
Mỗi tin có `is_synthetic=true`, `source_type=synthetic` và `demo_dataset_id=homenest-full-demo-v1`.

## Chuẩn bị

```powershell
Set-Location C:\Users\ADMIN\Downloads\gd_Streamlit
.\.venv\Scripts\python.exe scripts\seed_homenest_demo.py --dry-run
.\.venv\Scripts\python.exe scripts\seed_homenest_demo.py --seed
.\.venv\Scripts\python.exe scripts\seed_homenest_demo.py --verify
```

Chạy nhiều lần thay thế đúng các bản ghi demo, không tạo bản ghi trùng. Mật khẩu tài khoản được ghi
một lần trong `runtime/homenest_demo/demo_credentials.json`; file này không được commit.

## Khởi động demo

```powershell
$env:HOMENEST_DATA_DIR = "C:\Users\ADMIN\Downloads\gd_Streamlit\runtime\homenest_demo"
$env:HOMENEST_DEMO_MODE = "1"
.\.venv\Scripts\python.exe run_local.py
```

`HOMENEST_DEMO_MODE=1` chỉ có hiệu lực khi thư mục dữ liệu đang được ứng dụng sử dụng trùng khớp
với `HOMENEST_DATA_DIR`, tên thư mục có `demo`, manifest xác nhận `isolated=true`, và toàn bộ tin
trong `properties.json` thuộc đúng dataset synthetic. Nếu thiếu bất kỳ điều kiện nào, ứng dụng từ
chối DEMO MODE. Client không thể bật hoặc tắt chế độ bằng tham số request.

Trong DEMO MODE, chỉ các tin thuộc `homenest-full-demo-v1` được dùng; không đọc dữ liệu xác minh
vị trí, Graph, mô hình production hoặc bảng giá Nhà nước. Kết quả không được dùng để huấn luyện.
Màn hình định giá, lịch sử và PDF đều hiển thị:
"DỮ LIỆU DEMO – KẾT QUẢ MÔ PHỎNG, KHÔNG PHẢI GIÁ THỊ TRƯỜNG THỰC TẾ."

## Tài khoản

Script tạo 10 tài khoản User và 2 tài khoản Admin. Địa chỉ email kết thúc bằng `@demo.homenest.invalid`.
Không có tài khoản demo trong database production.

## Tin đăng

Bộ seed tạo 180 tin synthetic trên TP.HCM, Hà Nội, Đà Nẵng, Đồng Nai, Cần Thơ và Hải Phòng.
Phân bố gồm căn hộ, nhà phố, đất nền, biệt thự. Có tin bán và cho thuê cùng trạng thái:

- `published`
- `pending_price_review`
- `changes_requested`
- `price_rejected`

## Kiểm thử định giá

Bộ dữ liệu có các căn hộ synthetic tại `Phường Sài Gòn, TP.HCM` (27 tin bán và 5 tin thuê công khai
trong seed hiện tại), diện tích 55–110 m². Chọn loại `Căn hộ`, khu vực `Phường Sài Gòn, TP.HCM`,
diện tích 100 m² để kiểm tra lấy mẫu. Các mức giá synthetic chỉ dùng để kiểm thử phương pháp trung vị,
không đại diện thị trường thật.

Tin `900001` là căn hộ demo cho thuê, 55 m², 12 triệu đồng/tháng. Khi chọn tin này trong
Customer Portal, engine chỉ dùng tin cho thuê cùng kỳ tháng; loại chính tin đang định giá;
không đọc giá bán hoặc giá thuê theo ngày/năm. Nếu có ít nhất ba mẫu hợp lệ, engine lần lượt
chọn cùng tòa nhà, cùng dự án, rồi cùng khu vực chính xác. `project_id`/`building_id` do seed
tạo ổn định và chỉ dùng để mô phỏng quan hệ; khi thiếu ID engine không đoán dự án hay tòa nhà.
Nếu còn dưới ba mẫu sau lọc, kết quả là `insufficient_data`, không sinh giá thay thế.

Sau khi cập nhật code, chạy `--seed` trên đúng thư mục demo để thêm các ID dự án/tòa nhà ổn
định; không chạy trên thư mục dữ liệu production. Lệnh này chỉ thay thế các bản ghi có đúng
`demo_dataset_id` trong thư mục demo đã xác nhận.

Trong REAL MODE, API luôn loại bỏ synthetic. Không bật `HOMENEST_DEMO_MODE` để kiểm tra ranh giới này.

## Kiểm thử Agent và Graph

Các script và tài liệu Graph hiện có nằm trong `scripts/seed_review_graph.py` và `docs/GRAPH_TEST_DATABASE.md`.
Bộ Graph là sandbox riêng biệt, không thay thế catalog hoặc dùng làm nguồn giá thật.

## Kiểm thử tự động

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_homenest_demo_seed.py tests/test_customer_portal_store.py -q
```

## Reset

```powershell
.\.venv\Scripts\python.exe scripts\seed_homenest_demo.py --reset --data-dir .\runtime\homenest_demo
```

Reset chỉ xóa record có `demo_dataset_id=homenest-full-demo-v1`, tài khoản demo và manifest.
