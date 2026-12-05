# HomeNest Public Dashboard & Valuation Plan

**Cập nhật:** 2026-11-20  
**Trạng thái:** Nhóm public dashboard và Customer valuation đã triển khai ở frontend; các phần mở rộng được ghi riêng.
Đây là ghi nhận lịch sử cho giao diện React trước migration. React đã bị loại bỏ; UI hiện tại là Streamlit, còn các yêu cầu nghiệp vụ và ranh giới dữ liệu dưới đây chỉ là tài liệu tham khảo.

## Mục tiêu

- Khách chưa đăng nhập có thể vào trang chủ, hiểu các chức năng, đi tới tìm kiếm/đăng ký/định giá.
- Dữ liệu bất động sản và giá không được giả lập hoặc lấy từ luồng ML khác.
- Dùng Customer API và cơ chế phân quyền đang có; không thêm endpoint hoặc sửa backend để làm giao diện hoạt động.
- Giữ UI đơn giản theo bố cục HomeNest, rõ trạng thái và dùng được trên desktop, tablet, mobile.

## Trang chủ công khai `/`

### Đã triển khai

- Giữ hero ảnh minh họa, tiêu đề “Tìm nhà dễ hơn. Hiểu giá rõ hơn.”, tìm nhanh và CTA sang Customer valuation.
- Thêm thẻ hành động cho tìm bất động sản, định giá, đăng ký; các thẻ bản đồ/đăng tin hiển thị rõ chưa khả dụng trong React.
- Không hiển thị số lượng tin, giá thị trường, gợi ý hoặc listing mẫu cho khách.
- Dùng `POST /api/v1/customer/listings/search` để tải tin thực chỉ khi có phiên User/Manager hợp lệ. Guest thấy trạng thái yêu cầu đăng nhập.
- Header, CTA trang chi tiết và các điểm dẫn định giá HomeNest trỏ tới `/valuation`; `/estimate` được giữ nguyên cho ML app.

### Ranh giới dữ liệu

Customer search/detail yêu cầu User/Manager và hiện không có endpoint listing ẩn danh phù hợp. Vì vậy trang chủ public không giả vờ rằng dữ liệu đã tải công khai; người dùng có thể tiếp tục đến trang tìm nhà nhưng cần đăng nhập trước khi truy vấn.

## Định giá HomeNest `/valuation`

### Luồng đã triển khai

1. **Loại tài sản:** Căn hộ, Nhà phố, Đất nền, Biệt thự, Khác; chọn mua bán hoặc cho thuê và kỳ thuê nếu cần.
2. **Thông tin:** diện tích dương hữu hạn, tỉnh/thành, phường/xã và các trường tùy chọn hiện được engine hỗ trợ.
3. **Xem lại:** chọn `micro` hoặc `basic`; basic bị giới hạn cho mua bán.
4. Guest hoàn tất thông tin trước; khi gửi, form hiển thị đăng nhập inline, giữ draft trong React state và chỉ gửi sau khi xác thực User/Manager.
5. Gọi `POST /api/v1/customer/valuation-previews`; render response, không tự tính giá ở browser.
6. Nếu có mức giá hợp lệ, User/Manager có thể lưu snapshot bằng `POST /api/v1/customer/valuations`; server kiểm tra owner và request ID.

### Kết quả và trạng thái

- Hiển thị giá, đơn giá, phương pháp, số mẫu, phạm vi so sánh, thời điểm, giải thích, mẫu tham khảo, giới hạn và dữ liệu Nhà nước riêng khi API trả.
- `insufficient_data` hiển thị trạng thái thiếu dữ liệu, không render số giả. Nếu response không có giá hợp lệ, UI cũng fail closed.
- Demo được gắn cảnh báo; không công bố độ chính xác/confidence. Dải thấp/cao chỉ hiển thị khi có ít nhất hai mẫu, không phải mô hình đã hiệu chỉnh, và được gọi là khoảng quan sát trong mẫu.
- Giá Nhà nước không trộn vào giá thị trường; đường dẫn nguồn ngoài chỉ nhận HTTPS.
- Có loading, lỗi API, validation, quyền, empty state và thông báo lưu thành công.

### Giới hạn được xác nhận

- Không có API danh mục tỉnh/phường cho React. Form dùng tên hiện hành và backend `listing_address.py` chuẩn hóa; nếu tên không khớp, server từ chối yêu cầu. Chưa tự cung cấp danh sách địa giới ở frontend để tránh lệch phiên bản.
- Customer valuation yêu cầu User/Manager. Guest chỉ nhập/kiểm tra thông tin, không gửi preview.
- Không có tài khoản/live API trong lượt triển khai để thực hiện valuation end-to-end qua môi trường production. Hợp đồng API được xác nhận bằng test backend hiện có.
- History screen, xem/xóa/định giá lại, PDF, bản đồ, đăng tin React, tin đã lưu và các tính năng còn thiếu được theo dõi trong [HOMENEST_USER_FEATURE_AUDIT.md](./HOMENEST_USER_FEATURE_AUDIT.md); chưa được tuyên bố hoàn tất.

## QA và chạy ứng dụng

- Đã chạy type-check, lint, production build; đã chạy test valuation và Customer API.
- Browser kiểm tra guest flow và chiều rộng yêu cầu 1440/768/390/320 px trên trang chủ và `/valuation`; không thấy tràn ngang.
- Response fixture trong browser xác nhận cách render kết quả/lưu snapshot và empty state; fixture không phải dữ liệu live.
- Chạy toàn hệ thống từ repository root trên Windows:

```powershell
.\.venv\Scripts\python.exe run_local.py --react
```

Hoặc xem [hướng dẫn frontend](../frontend/README.md) để chạy Vite riêng sau khi API HomeNest sẵn sàng.
