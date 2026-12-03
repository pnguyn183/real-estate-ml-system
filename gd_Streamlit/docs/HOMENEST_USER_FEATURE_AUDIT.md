# HomeNest User Frontend — Feature Audit

**Cập nhật:** 2026-11-20  
**Phạm vi:** React User Frontend, Customer API và các luồng Streamlit hiện có.  
**Nguyên tắc:** Giữ nguyên nghiệp vụ/backend; không đưa Admin, pipeline hoặc dữ liệu giả vào giao diện User.
Đây là ảnh chụp kiểm kê trước migration; UI React đã bị loại bỏ. Các trạng thái UI trong bảng không mô tả giao diện hiện tại.

## Luồng dữ liệu và phân quyền

- React chạy trong `frontend/`; HomeNest gọi API qua proxy `/homenest-api` đến `/api/v1`. Token HomeNest tách riêng khỏi token của ứng dụng ML tại `/estimate`.
- Customer Portal API dùng `User` hoặc `Manager`; quyền vẫn do API cưỡng chế. Ẩn nút trên React không thay thế kiểm tra quyền server.
- Không có endpoint tin đăng/danh mục ẩn danh được xác nhận. Vì vậy trang chủ guest hiển thị công cụ và trạng thái, không tải tin hay số liệu mẫu; tìm kiếm/chi tiết chỉ tải sau đăng nhập.
- Không có endpoint danh mục tỉnh/phường cho React. Form định giá nhập tên hiện hành và gửi tới `listing_address.py` để backend chuẩn hóa; không tạo một bản danh mục thứ hai ở frontend.
- `/estimate` là ứng dụng ML độc lập. Không chuyển token, endpoint hoặc kết quả ML vào luồng Customer valuation.

## Bảng chức năng User

| ID | Chức năng | API/service và quyền | React hiện tại | Trạng thái / lưu ý |
|---|---|---|---|---|
| U01 | Trang chủ và dashboard công khai | Nội dung giới thiệu public; tin cần Customer API User/Manager | Trang chủ public, tìm nhanh, cards điều hướng và trạng thái khả dụng | Đã có phần dashboard; không hiển thị dữ liệu listing khi guest |
| U02 | Tìm và lọc tin | `POST /api/v1/customer/listings/search` — User/Manager | Tìm kiếm, loại, giao dịch, khoảng giá/diện tích, phòng và phân trang | Đang có; bộ lọc tỉnh/phường bằng mã và các trường Streamlit còn thiếu |
| U03 | Bản đồ bất động sản | Tái sử dụng tin tìm kiếm; chỉ tọa độ hợp lệ; User/Manager | Chưa có màn React | Streamlit có trải nghiệm bản đồ; không suy tọa độ từ tên địa chỉ |
| U04 | Chi tiết tin | `GET /api/v1/customer/listings/{id}` — User/Manager | Trang chi tiết và trường công khai | Đang có; bản đồ, lưu tin, so sánh và báo cáo chưa nối |
| U05 | Tin yêu thích | Chưa thấy REST Customer endpoint | Chưa có | Streamlit/storage có luồng riêng; cần đánh giá adapter và ownership |
| U06 | So sánh tối đa 4 tin | `POST /api/v1/customer/comparison` — User/Manager | Chưa có | Backend sẵn có; UI React còn thiếu |
| U07 | Đăng ký và xác minh email | Auth register/resend/verify — public trước xác minh | `/register`, mã xác minh và đăng nhập sau xác minh | UI có; gửi email production phụ thuộc cấu hình dịch vụ |
| U08 | Đăng nhập, xác thực, đăng xuất | `POST /auth/login`, `GET /auth/me` | Login/logout và HomeNest token riêng | Đang có; role được kiểm tra thêm bởi API Customer |
| U09 | Khôi phục mật khẩu | `/auth/password-reset/request|verify|confirm` — public | `/recovery` có các bước email, mã và mật khẩu mới | UI có; SMTP production chưa được xác minh trong lượt này |
| U10 | Hồ sơ và cài đặt tài khoản | `/api/v1/account/settings`, `/auth/profile`; một số luồng chỉ tài khoản nội bộ | Chưa có UI React | Không giả định cài đặt API áp dụng cho OIDC |
| U11 | Đổi mật khẩu và thu hồi phiên | `/api/v1/account/password`, `/account/sessions/revoke` | Chưa có UI React | Streamlit có luồng; cần xác nhận người dùng và ảnh hưởng các phiên |
| U12 | Ảnh đại diện/ảnh bìa | Hiện đi qua Streamlit/storage; chưa thấy REST upload | Chưa có | Không upload trực tiếp từ browser khi chưa có adapter an toàn |
| U13 | Tin của tôi | `GET /api/v1/customer/my-listings` — User/Manager | Chưa có | Backend có projection theo chủ sở hữu; UI React còn thiếu |
| U14 | Tạo/sửa/gửi duyệt/xóa tin | Streamlit gọi service; chưa thấy Customer REST write API | Nút/card đăng tin được đánh dấu chưa khả dụng | Không ghi thẳng từ browser vào storage; giữ publication gate |
| U15 | Định giá basic/micro | `POST /api/v1/customer/valuation-previews` — User/Manager | `/valuation`: wizard 3 bước, guest nhập trước, xác thực khi submit, hiển thị preview | Đã nối Customer API; `basic` chỉ mua bán, thuê dùng `micro`; không giả giá |
| U16 | Giá đất Nhà nước | Tách riêng trong Customer valuation snapshot hoặc endpoint kiểm tra riêng | Hiển thị khối riêng nếu response có dữ liệu đã khớp | Không dùng giá đất Nhà nước để điều chỉnh giá thị trường |
| U17 | Lưu/lịch sử định giá, PDF | `POST /customer/valuations`, `GET /customer/valuations`, detail/delete/PDF — User/Manager | Có nút lưu snapshot bằng endpoint hiện có | React history/detail/delete/PDF chưa có; không tuyên bố đã hoàn tất |
| U18 | Tìm kiếm đã lưu/thông báo | `/customer/saved-searches`, `/customer/notifications` — User/Manager | Chưa có UI React | Thông báo hiện trong ứng dụng; `email_enabled: false` |
| U19 | Liên hệ/hộp thư | `GET/POST /customer/contacts` — User/Manager | Chưa có UI React | Hộp thư, không phải chat |
| U20 | Báo cáo tin | `POST/GET /customer/reports` — User/Manager | Chưa có UI React | Biên nhận không có nghĩa tin đã bị kết luận vi phạm hoặc bị ẩn |
| U21 | Gợi ý bất động sản | Engine/preference hiện chạy trong Streamlit; chưa thấy endpoint trả danh sách gợi ý | Chưa có | Không dựng gợi ý giả hoặc xác suất chất lượng |
| U22 | Thống kê thị trường | Tính trong Streamlit; chưa thấy endpoint khách hàng phù hợp | Chưa có | Không công bố số liệu hoặc biểu đồ mẫu |
| U23 | Trang tiện ích | Điều hướng Streamlit, không phải một API riêng | Chưa có | Chỉ thêm khi xác định được từng đích/permission |
| U24 | Bộ sưu tập cảm hứng | Nội dung tĩnh và dữ liệu Streamlit | Chưa có | Ảnh minh họa không được trình bày như ảnh của tin cụ thể |
| U25 | Diễn đàn cộng đồng | CRUD qua Streamlit/storage; chưa thấy REST Customer API | Chưa có | Cần đánh giá quyền, media và chống ghi trùng trước adapter |
| U26 | Phản hồi trải nghiệm | `/api/v1/feedback/*`; quyền User/Manager cho luồng người dùng | Chưa có UI React | Backend có; UI còn thiếu |
| U27 | Định giá CSV hàng loạt | `POST /api/v1/valuations/batch` — Manager-only | Không có trong User React | Giữ riêng cho Manager; không đưa vào menu User |

Inventory chi tiết và đối chiếu các module cũ: [USER_FRONTEND_FEATURE_INVENTORY.md](./USER_FRONTEND_FEATURE_INVENTORY.md). Kế hoạch theo giai đoạn: [USER_FRONTEND_IMPLEMENTATION_PLAN.md](./USER_FRONTEND_IMPLEMENTATION_PLAN.md).

## Contract định giá React hiện tại

- Request: `{ mode: 'basic' | 'micro', subject: {...} }`; subject lấy loại, diện tích, giao dịch/kỳ thuê, tỉnh/phường, địa chỉ chi tiết và yếu tố vi mô được engine hỗ trợ.
- API xác thực User/Manager, chuẩn hóa địa chỉ và từ chối dữ liệu sai. Form khách được giữ trong React state; không lưu draft hay thông tin đăng nhập vào browser storage.
- Giá bán/thuê, đơn giá, số mẫu, phương pháp, giải thích, nguồn, giới hạn và giá đất Nhà nước chỉ render từ response API.
- `insufficient_data` hiển thị empty state, không hiển thị số giá. `low/high` được gọi là khoảng quan sát trong mẫu, không phải confidence interval. Demo response có cảnh báo rõ.
- Lưu kết quả gọi `POST /api/v1/customer/valuations` với `preview_id` và request UUID; quyền sở hữu/idempotency do server xử lý.

## Ranh giới ngoài phạm vi User

Admin review/account management, agent workbench, model training, scraper, Kafka, pipeline và Manager batch valuation không được đưa vào menu User. Các API backend hiện có tiếp tục là nguồn xác thực/ủy quyền.
