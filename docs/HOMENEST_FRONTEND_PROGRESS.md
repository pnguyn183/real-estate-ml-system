# HomeNest React User Frontend — Progress

**Cập nhật:** 2026-11-20
**Trạng thái tổng thể:** Đang triển khai theo nhóm; chưa hoàn tất toàn bộ User Frontend.
Đây là báo cáo tiến độ React trước migration. React đã bị loại bỏ; phần mô tả và lệnh chạy bên dưới chỉ là lịch sử triển khai.

## Nhóm vừa hoàn thành

### Public dashboard

- Trang `/` dùng được khi chưa đăng nhập.
- Có tìm nhanh và cards điều hướng tìm nhà, định giá, đăng ký.
- Bản đồ và đăng tin được đánh dấu chưa khả dụng trong React; không tạo nút giả hoặc ghi dữ liệu trực tiếp.
- Tin đăng chỉ tải sau xác thực vì Customer API hiện yêu cầu User/Manager; guest không thấy listing/count mẫu.

### Customer valuation

- Thêm route `/valuation` với wizard ba bước, validation và các trạng thái loading/error/insufficient-data.
- Nối `POST /api/v1/customer/valuation-previews` và `POST /api/v1/customer/valuations` qua typed HomeNest client.
- Cho guest nhập thông tin rồi đăng nhập inline trước khi gửi; form giữ trong state của trang, không lưu dữ liệu draft vào browser storage.
- Kết quả lấy hoàn toàn từ API; demo, thiếu dữ liệu, range mẫu và giá Nhà nước được trình bày riêng, không tạo confidence hoặc giá giả.
- CTA định giá từ trang chủ và chi tiết tin trỏ sang `/valuation`; `/estimate` vẫn là ứng dụng ML độc lập.
- Chưa có React history screen, xem/xóa/định giá lại, PDF hoặc luồng browse danh mục tỉnh/phường.

## File đã tạo/chỉnh sửa

| File | Nội dung |
|---|---|
| `frontend/src/homenest/api/homenestClient.ts` | Thêm kiểu dữ liệu và hàm gọi valuation preview/save; kiểm tra response cơ bản |
| `frontend/src/homenest/ValuationExperience.tsx` | Wizard, auth gate inline, render preview/save/error states |
| `frontend/src/homenest/HomeExperience.tsx` | Public dashboard/action cards, route `/valuation`, cập nhật CTA HomeNest |
| `frontend/src/index.css` | Dashboard cards, form/result valuation và responsive styles |
| `frontend/README.md` | Cập nhật route, API, yêu cầu auth và giới hạn catalog |
| `docs/HOMENEST_USER_FEATURE_AUDIT.md` | Audit 27 nhóm tính năng User và quyền/API |
| `docs/HOMENEST_PUBLIC_DASHBOARD_PLAN.md` | Kế hoạch/contract và trạng thái triển khai |
| `docs/HOMENEST_FRONTEND_PROGRESS.md` | Báo cáo tiến độ này |
| `docs/USER_FRONTEND_FEATURE_INVENTORY.md` | Đồng bộ trạng thái public dashboard/valuation |
| `docs/USER_FRONTEND_IMPLEMENTATION_PLAN.md` | Đồng bộ tiến độ các giai đoạn |

Không sửa backend, database, Docker, pipeline, model, Kafka, scraper hay dữ liệu.

## API được nối

- `POST /api/v1/customer/valuation-previews` — yêu cầu User/Manager, `mode=basic|micro`.
- `POST /api/v1/customer/valuations` — lưu snapshot theo `preview_id` và request UUID.
- Các endpoint search/detail hiện có tiếp tục dùng Bearer token HomeNest; không gọi listing endpoint từ trang chủ guest.
- Không gọi API mới hoặc đổi contract backend.

## Kiểm chứng đã chạy

- `npm run type-check` — đạt.
- `npm run lint` — đạt.
- `npm run build` — đạt; có cảnh báo dữ liệu Browserslist/caniuse-lite cũ.
- `.venv\Scripts\python.exe -X utf8 -m pytest tests\test_user_valuation.py tests\test_customer_portal_api.py -q --basetemp=<session-temp>` — **70 passed**. Có warning Starlette/httpx và pytest cache không ghi được vào `.pytest_cache`; không làm test thất bại.
- Browser: trang chủ và `/valuation` mở ở trạng thái guest; có thể đi qua wizard đến bước đăng nhập mà không mất thông tin.
- Browser fixture (không phải production API): kiểm tra request preview, render một response có giá, lưu với UUID hợp lệ và trạng thái `insufficient_data` không hiển thị giá/range.
- Responsive: yêu cầu các chiều rộng 1440/768/390/320 px, kiểm tra trang chủ và `/valuation`; không thấy tràn ngang. Browser content viewport nhỏ hơn yêu cầu khoảng 15 px do scrollbar.

Chưa thực hiện end-to-end với tài khoản/API production; backend test xác nhận contract trong môi trường cô lập. Giá trong fixture chỉ dùng để kiểm tra render, không phải dữ liệu HomeNest hay kết quả định giá thực.

## Việc còn lại

- Tìm kiếm: thêm bộ lọc tỉnh/phường theo mã API và đồng bộ đầy đủ schema/validation.
- Tin: hoàn thiện chi tiết, bản đồ, so sánh, saved search, notification, tin của tôi và lịch sử định giá.
- Tài khoản: profile/settings, đổi mật khẩu/thu hồi phiên, media.
- Cần impact assessment/backend adapter trước khi làm create/edit listing, favorites, forum hoặc upload vì hiện chưa thấy Customer REST API tương ứng.
- Feedback/contact/report/recommendation/market data cần UI hoặc endpoint thích hợp; không tạo dữ liệu thay thế.
- Chưa tuyên bố các màn hình còn lại hoặc toàn bộ 9 màn Figma đã hoàn tất; các bước sau cần triển khai nhóm nhỏ và kiểm thử riêng.

## Chạy

Từ repository root trên Windows:

```powershell
.\.venv\Scripts\python.exe run_local.py --react
```

Launcher chạy API HomeNest và React theo cấu hình hiện có. Có thể chạy Vite riêng bằng `npm run dev` trong `frontend/` nếu API/proxy đã được cấu hình; xem [frontend README](../frontend/README.md).
