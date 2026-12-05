# HomeNest User Frontend Implementation Plan

**Ngày lập:** 2026-11-20  
**Trạng thái tổng thể:** Đang triển khai theo nhóm; không tuyên bố User Frontend đã hoàn tất.  
**Nguồn inventory:** [USER_FRONTEND_FEATURE_INVENTORY.md](./USER_FRONTEND_FEATURE_INVENTORY.md)
Kế hoạch này đã được thay thế: React không còn trong sản phẩm; các chức năng ML được tích hợp vào Streamlit và giao diện User hiện có tiếp tục dùng Streamlit.

## Kiến trúc và nguyên tắc

1. Tiếp tục dùng React/TypeScript/Vite trong `frontend/`; không tạo frontend độc lập và không chuyển Streamlit.
2. Giữ ứng dụng định giá ML hiện có và API/token của nó tách khỏi tài khoản/API HomeNest. Route `/estimate` hiện là ML React; trải nghiệm định giá Customer Portal phải dùng API Customer, không được ngầm thay thế nghiệp vụ.
3. Dùng HomeNest API thực đã xác minh; không thêm dữ liệu mẫu vào production. Ghi rõ trường hợp thiếu endpoint hoặc cần service adapter.
4. Không sửa storage, API, database, Docker, model, Kafka, scraper hay pipeline để thuận tiện cho UI. Mọi endpoint Customer write còn thiếu cần đánh giá riêng về auth, ownership, idempotency, media, publication gate và tương thích Streamlit trước khi đề xuất thay đổi.
5. Backend tiếp tục là nơi cưỡng chế quyền; ẩn route/nút trên React không thay thế kiểm tra quyền API.
6. Giữ source thay đổi hiện có trong worktree. `SAFE_CLEANUP_MANIFEST.md` ghi nhận worktree có nhiều thay đổi chưa commit; không dọn file hoặc dữ liệu không thuộc phạm vi.

## Giai đoạn

### Giai đoạn 1 — Khám phá và kiểm kê (đã thực hiện trong lượt này)

- Đọc `app.py`, React App/API client, `customer_portal/` router/API/schemas/services/views, auth/settings/registration/recovery, feedback, recommendation và các route/module liên quan.
- Đối chiếu 22 route trong `MEMBER_VIEWS`, 13 màn trong `customer_portal.router.PAGES`, các endpoint Customer và role gates.
- Đọc `SAFE_CLEANUP_MANIFEST.md`; xác nhận không thay đổi backend hoặc dữ liệu.
- Đối chiếu chín PNG User đã đọc trực quan ở phiên trước.
- Chạy 82 test liên quan customer API, auth, settings và feedback; tất cả đạt.
- Tạo feature inventory này và bảng triển khai.

### Giai đoạn 2 — Nền React và xác thực (đang thực hiện)

- Đã duy trì ranh giới HomeNest API và ML API; typed client đã có register/resend/verify và password-reset request/verify/confirm.
- Đã thêm `/register` với hồ sơ, xác minh email, hết hạn mã, resend và `/recovery` với xác minh rồi đặt mật khẩu mới; loading/validation/lỗi API có trạng thái rõ.
- Đã có dashboard HomeNest public-first; các tính năng chưa có Customer API được gắn trạng thái thay vì giả lập.
- Chưa xác minh email production; hồ sơ/cài đặt tài khoản, OIDC và quản lý phiên vẫn cần triển khai theo đúng quyền API.
- Bảo đảm refresh route và Back/return URL an toàn; tránh ghi token hoặc thông tin nhạy cảm vào log.

### Giai đoạn 3 — Tìm và chọn bất động sản

- Hoàn thiện bộ lọc theo `SearchFilters`, bao gồm tỉnh/phường, giao dịch/kỳ thuê, giá, diện tích, phòng và sort.
- Dùng dữ liệu `/customer/listings/search` và `/customer/listings/{id}`; bổ sung trang chi tiết theo projection công khai.
- Thêm bản đồ chỉ với tọa độ hợp lệ và chú thích độ chính xác.
- Tích hợp so sánh (tối đa bốn tin), saved searches và notifications qua các endpoint sẵn có.
- Đánh giá favorites riêng vì chưa có Customer REST endpoint.

### Giai đoạn 4 — Định giá HomeNest

- Đã triển khai `/valuation` dạng wizard 3 bước, gửi `basic|micro` đến Customer API hiện có; thuê chỉ dùng micro.
- Guest nhập và kiểm tra thông tin trước; yêu cầu định giá chỉ gửi sau đăng nhập User/Manager. Không cần thêm endpoint/backend.
- Render giá, phương pháp, mẫu, giới hạn, kết quả thiếu dữ liệu và giá đất Nhà nước riêng theo response; demo được gắn cảnh báo, không dựng confidence.
- Đã nối lưu snapshot qua API hiện có. Trang history/detail/delete/revalue/PDF React vẫn là phần tiếp theo.
- Các CTA HomeNest đã chuyển đến `/valuation`; `/estimate` tiếp tục là ứng dụng ML riêng, không trộn auth/API.

### Giai đoạn 5 — Tin của tôi và đăng tin

- Dùng `GET /customer/my-listings` cho danh sách/trạng thái chủ sở hữu.
- Trước UI tạo/sửa/xóa, hoàn tất impact assessment cho endpoint write: ownership, validation địa chỉ, file upload/cleanup, chống ghi đè đồng thời, idempotency và `publication_service` approval gate.
- Nếu không có endpoint được phê duyệt, chỉ cung cấp điều hướng/trạng thái giải thích; không giả lập thành công hoặc ghi trực tiếp từ browser vào store.

### Giai đoạn 6 — Hỗ trợ và hồ sơ

- Nối contact/inbox, reports, feedback, profile/settings và credential recovery đến API hiện có.
- Giữ UI trung thực: contact không phải chat, report không tự thay đổi listing, notifications chưa gửi email.
- Đánh giá riêng avatar/cover vì hiện chỉ có luồng upload Streamlit.

### Giai đoạn 7 — Các trải nghiệm bổ sung

- Kiểm tra khả năng dùng adapter cho recommendations; endpoint hiện có mới lưu preferences, chưa trả danh sách gợi ý.
- Đưa market/services/design/forum lên React chỉ khi xác định được nguồn dữ liệu/API và quyền; forum hiện chưa có REST Customer API.
- Giữ manager batch và Admin/agent tools ngoài User navigation.

### Giai đoạn 8 — QA và báo cáo

- Sau từng nhóm: type-check, lint, build, test tương ứng và kiểm thử browser desktop/tablet/mobile. Nhóm dashboard/valuation đạt type-check/lint/build, test valuation/API `70 passed`, guest wizard và tràn ngang 1440/768/390/320 px đã được kiểm tra.
- Kiểm tra unauthenticated, 401/403, rỗng, dữ liệu thiếu, API unavailable, validation và role boundary.
- Đối chiếu PNG thật khi thực hiện từng trang; không tuyên bố pixel-perfect nếu chưa có ảnh đối chiếu.
- Tạo completion report chỉ dựa trên nhóm đã làm và test chạy thật; liệt kê blocker còn lại.

## Các điều kiện cần theo dõi

| Điều kiện | Ảnh hưởng | Cách xử lý |
|---|---|---|
| HomeNest API chưa được xác nhận live trong phiên trước | Không thể xác thực dữ liệu thật qua browser | Kiểm tra endpoint/đăng nhập với môi trường được cấu hình; không dùng mock làm bằng chứng. |
| `/estimate` hiện dùng ML API và auth riêng | CTA HomeNest có nguy cơ đưa User sang luồng tài khoản khác | Đã chuyển CTA HomeNest sang `/valuation`; giữ route legacy tương thích riêng. |
| Không có Customer write API cho listing/favorites/avatar/forum | Chưa thể hoàn thành các luồng này trên React an toàn | Đánh giá adapter/API impact; không ghi trực tiếp vào JSON/storage từ trình duyệt. |
| Recommendations tính trong Streamlit, chưa có API trả kết quả | Chưa thể hiển thị gợi ý React bằng dữ liệu thực | Xem xét adapter chỉ sau khi xác định contract và quyền. |
| Worktree có thay đổi sẵn ngoài phạm vi | Nguy cơ ghi đè công việc đang làm | Chỉ sửa file frontend/docs được yêu cầu và kiểm tra status trước khi tiếp tục. |
