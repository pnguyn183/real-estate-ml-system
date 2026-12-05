# Customer Portal HomeNest

Ngày triển khai: 17/11/2026 (Asia/Bangkok). Workspace được kiểm tra ở nhánh `streamlit`, có nhiều thay đổi chưa commit từ trước. Không chuyển nhánh, commit, push, reset hoặc merge. Tài liệu ngữ cảnh thực tế tìm thấy là `PROJECT_FULL_CONTEXT_FOR_REPORT.txt` (không có hậu tố `(1)`).

## Phạm vi và kiến trúc

Customer Portal được phát triển ngay trong HomeNest Streamlit. `app.py` tiếp tục chịu trách nhiệm đăng nhập, browser session, định tuyến, CSS, media, editor, xác nhận xóa và khu Admin. Package `customer_portal` nhận các callback giao diện qua `PortalUI`, xử lý các trang khách hàng và gọi API HomeNest dưới `/api/v1/customer`.

Không tạo website/SPA riêng, bảng users mới, account store mới, listing store mới, recommendation engine mới hoặc valuation engine mới. Không thay đổi Kafka, MongoDB, training, crawler, Docker hay cấu hình secrets. Không đưa lịch sử cá nhân vào pipeline hoặc tập huấn luyện.

## Chức năng và trạng thái

| Chức năng | Implemented | Tested | Giới hạn |
|---|---|---|---|
| Tổng quan khách hàng | Lời chào, tìm nhanh, đăng tin, định giá, thống kê sở hữu, tin cần xử lý, gợi ý, lịch sử và yêu thích | API + AppTest | Số liệu cá nhân thực; không có lượt xem giả |
| Khám phá | Từ khóa, mua/thuê, loại, catalog tỉnh/phường, giá, diện tích, số phòng, sắp xếp, phân trang, danh sách/bản đồ | API + AppTest + address/map regression | Chọn một tin có tọa độ để xem trên bản đồ; không tự geocode hoặc suy tọa độ chính xác |
| Chi tiết | Ảnh thật hoặc ảnh minh họa có nhãn, giá chào, đơn giá, mô tả, vị trí, liên hệ, yêu thích, so sánh, định giá, phản ánh | AppTest + visibility regression | Chỉ trường công khai hoặc nhận xét được phép gửi cho chủ tin |
| So sánh | Tối đa 4 tin công khai, bỏ từng tin, các tiêu chí có dữ liệu, đơn vị bán/thuê riêng | API + AppTest | Không tính chênh lệch giữa các đơn vị khác nhau; giá ước tính chỉ lấy từ snapshot cùng ngữ cảnh đã lưu |
| Định giá | Giữ phân tích hiện có; bổ sung công cụ Định giá và lưu; dùng lại estimator và API vi mô | API + AppTest + engine regression | Không tạo giá khi insufficient_data; fallback ghi đúng phương pháp cơ sở |
| Lịch sử | Lưu chủ động, snapshot bất biến, tìm kiếm, lọc loại, chi tiết, xóa có xác nhận, định giá lại | API + AppTest + concurrent retry tests | Giao diện tra cứu tối đa 500 bản gần nhất, có nhãn khi vượt giới hạn; thống kê tổng vẫn đếm toàn bộ |
| Tin của tôi | Thống kê trạng thái, tìm/lọc, bảng tóm tắt, card, sửa/xóa/tạo, lịch sử quyết định | Publication integration + AppTest | Không tự phê duyệt. Chưa có chức năng lưu bản nháp bền vững riêng |
| Bối cảnh đăng tin | Diện tích đất/sàn, phạm vi giá, tiếp cận, hẻm, sử dụng đất, bất lợi tự khai | Validation unit + publication regression | Không chuyển thành verified; thông tin không biết giữ null |
| Tìm kiếm đã lưu | Tạo ở Explore, đổi tên/điều kiện, xóa có xác nhận, chạy lại | API + AppTest | Tối đa 50 bộ lọc/tài khoản |
| Thông báo | Matching theo yêu cầu khi mở Tổng quan/Thông báo; đã đọc; chống lặp bền vững | API + AppTest + concurrent matching tests | In-app; không email và không daemon nền |
| Liên hệ/hỗ trợ | Gửi từ chi tiết, hỗ trợ hệ thống, hộp thư gửi/nhận và lịch sử | API + AppTest + support regression | Dùng `messages.json`; không giả lập trạng thái xử lý hoặc chat trực tiếp |
| Phản ánh | Loại phản ánh, nội dung, danh tính xác thực, thời gian, trạng thái tiếp nhận, idempotency/rate limit | API + AppTest | Admin đọc tại Hỗ trợ; không tự đổi quyết định integrity/publication |
| PDF tiếng Việt | Xuất từ snapshot đã lưu, font Unicode đóng gói và giấy phép, nêu nguồn và giới hạn | PDF được đọc lại bằng pypdf và đối chiếu snapshot | Là báo cáo tham khảo, không phải chứng thư thẩm định |
| Tài khoản | Giữ account settings, avatar/cover, sở thích, mật khẩu, revoke sessions, đăng xuất | Existing account/auth/session regression | Tài khoản OIDC tiếp tục theo chính sách provider hiện có |

`Tested` trong bảng là kiểm thử cục bộ với dữ liệu tạm và API trong tiến trình. Không phải chứng nhận production hoặc kiểm thử trình duyệt di động thực.

## Chức năng cũ tái sử dụng

- `storage.py`: JSON, media path và transaction khóa liên tiến trình.
- `auth_store.py`, `internal_auth.py`, `session_auth.py`, browser session và OIDC: giữ nguyên xác thực HomeNest. Router nhận cùng `current_principal` và `require_roles`.
- `app.py`: card, media validation, navigation/URL, editor, kiểm tra chủ tin, dialog xóa và account settings.
- `publication_visibility.py`: luôn áp dụng `public_listings`/quy tắc công khai trước khi lọc dữ liệu khách hàng.
- `publication_service.py`: `queue_publication` và quyết định Admin tiếp tục là luồng công khai tin duy nhất.
- `estimator.py`: trung vị giá chào cùng khu vực/loại, không gọi là mô hình AI.
- `micro_location_engine.py`, `micro_location_store.py` và endpoint vi mô: giữ kiểm tra nguồn, mẫu, verified/declaration, model readiness và fallback hiện có.
- `recommendation_view.py`: gợi ý trên tập tin thật, công khai; không nhân bản engine.
- `listing_address.py`, `property_map.py`, `property_map_view.py`: catalog hiện có, tọa độ hợp lệ và bản đồ local assets.
- Diễn đàn, Dịch vụ, Thiết kế, Mặt bằng giá và công cụ định giá hàng loạt cho Manager vẫn có điểm truy cập.

## Cấu trúc mới

```text
customer_portal/
  api.py                       # APIRouter và HomeNest auth dependency
  client.py                    # Adapter HTTP dùng api_client/session hiện có
  router.py                    # Dispatch các view của thành viên
  ui.py                        # PortalUI và thông báo sau mutation
  dashboard_view.py
  explore_view.py
  property_detail_view.py
  comparison_view.py
  valuation_view.py
  valuation_history_view.py
  my_listings_view.py
  saved_search_view.py
  notification_view.py
  contact_view.py
  report_view.py
  editor_context.py
  schemas/__init__.py          # Pydantic contracts, không nhận identity/role/giá ước tính
  repositories/store.py        # CustomerStore, PortalError, migration SQLite
  services/catalog.py         # Visibility + synthetic/demo exclusion + projection + filtering
  services/valuation.py       # Adapter engines và snapshot đã lọc
  services/contacts.py        # Adapter hộp thư HomeNest hiện có
  services/reports.py         # PDF, không gọi lại engine
  utils/display.py
  assets/fonts/DejaVuSans.ttf
  assets/fonts/LICENSE_DEJAVU
```

Các file hiện có sửa trong nhiệm vụ: `app.py`, `api.py`, `prediction.py`, `requirements.txt`, `requirements-dev.txt`, `.gitignore`, `tests/test_app.py`. Các file đã có thay đổi cục bộ trước nhiệm vụ được bổ sung theo hunk, không phục hồi từ Git hoặc thay cả file. `.gitignore` bổ sung loại trừ database cá nhân mới.

## API mới

Tất cả route dưới `/api/v1/customer` yêu cầu Bearer HomeNest. User/Manager dùng các route khách hàng; Admin chỉ dùng route hàng chờ phản ánh. Không chấp nhận `owner`, `role`, `publication_status`, giá ước tính hoặc snapshot kết quả từ request lưu.

| Method | Route tương đối | Hành vi |
|---|---|---|
| POST | `/listings/search` | SearchFilters + page/page_size, chỉ trả projection công khai |
| GET | `/listings/{listing_id}` | Chi tiết tin công khai |
| GET | `/my-listings` | Tin thuộc subject xác thực, trạng thái/nhận xét chủ tin đã lọc |
| POST | `/comparison` | 1–4 mã tin hợp lệ, kiểm tra lại quyền công khai |
| POST | `/valuation-previews` | Tính thực trên server, lưu preview 24h theo tài khoản |
| POST | `/valuations` | Lưu snapshot của preview thuộc mình, UUID request idempotent |
| GET | `/valuations` | Lịch sử riêng, query/property_type, tổng bản ghi thực |
| GET/DELETE | `/valuations/{id}` | Đọc/xóa theo owner |
| GET | `/valuations/{id}/pdf` | PDF từ bản ghi thuộc mình, no-store |
| GET/POST | `/saved-searches` | Liệt kê/tạo bộ lọc |
| POST/DELETE | `/saved-searches/{id}` | Sửa/xóa theo owner |
| POST | `/notifications/refresh` | Matching hữu hạn theo các bộ lọc của tài khoản |
| GET | `/notifications` | Chỉ thông báo có tin còn công khai và còn phù hợp |
| POST | `/notifications/{search_id}/{listing_key}/read` | Đánh dấu đã đọc, kiểm tra owner |
| GET/POST | `/contacts` | Đọc hộp thư của mình/gửi yêu cầu vào storage hiện có |
| GET/POST | `/reports` | Phản ánh của mình/gửi phản ánh, không thay đổi listing |
| GET | `/admin/reports` | Admin-only, hàng chờ chỉ đọc |

API định giá trung vị cũ và batch được bổ sung lọc tin synthetic/demo trước tính toán. Mẫu trả về từ API trung vị dùng allowlist để tránh lộ trường nội bộ mới. `prediction.validate_subject` chặn tài sản khai là cho thuê trong công cụ trung vị bán; UI phân tích cũ chỉ chọn tin bán, tránh gán kết quả giá bán cho tài sản thuê. Không thay đổi công thức estimator. Các endpoint định giá và kiểm duyệt khác vẫn được giữ.

Lỗi: 401 phiên không hợp lệ; 403 sai vai trò; 404 bản ghi không thuộc tài khoản hoặc không công khai; 409 dùng lại mã request cho nội dung khác; 410 preview quá hạn; 422 input sai; 429 rate limit; 503 persistence/PDF chưa sẵn sàng. Dữ liệu riêng có `Cache-Control: no-store` qua middleware hiện có.

## Dữ liệu và migration

Database mới: `<HOMENEST_DATA_DIR>/customer_portal.sqlite3`. Nếu không đặt biến môi trường, dùng `storage.DATA_DIR` giống các module HomeNest. DB được tạo lười khi tính năng cần dùng, không có bước migrate production đã chạy trong nhiệm vụ.

Migration v1 là additive, dùng `PRAGMA user_version`, transaction `BEGIN IMMEDIATE`, index và foreign keys. Không sửa các DB HomeNest khác. Phiên bản DB cao hơn phiên bản code trả 503, không hạ cấp/xóa dữ liệu.

| Bảng | Nội dung chính |
|---|---|
| `customer_documents` | id UUID, owner `issuer|subject`, kind (`preview`, `valuation`, `search`, `report`), payload JSON, request_key, created_at. Unique(owner,kind,request_key) |
| `customer_matches` | owner, search_id, listing_key bất biến, listing_id, created_at, notify, is_read. Khóa duy nhất(owner,search_id,listing_key), xóa theo search bằng cascade |
| `customer_rate_events` | owner, action, created_at; giới hạn thao tác bền vững |

Snapshot định giá có subject, result đã lọc, mode, schema_version, listing_created_at và `training_allowed=false`. Result lưu phương pháp/trạng thái, giá, đơn giá, số mẫu, nguồn được phép, thuộc tính sử dụng/thiếu/chưa xác minh và model_version chỉ khi model thật sự được sử dụng. Preview hết hạn sau 24h, được dọn khi tạo preview mới. Snapshot đã lưu không bị dọn theo preview.

Thông báo dùng identity bất biến của tin, không chỉ ID số có thể tái sử dụng. Bộ lọc mới lấy các tin hiện có làm baseline; tin chờ duyệt không nằm trong baseline công khai, nên có thể tạo thông báo sau khi thực sự được duyệt. Sửa điều kiện đặt lại baseline; chỉ đổi tên giữ nguyên lịch sử matching. Chạy lại/refresh/concurrent request không tạo lặp. Tin bị gỡ/ẩn hoặc không còn khớp không lộ tiêu đề trong thông báo.

Phản ánh: tối đa 5 phản ánh mới/giờ/tài khoản; retry cùng UUID hoặc cùng nội dung/tin/loại trả bản ghi cũ. Liên hệ: tối đa 10 yêu cầu mới/giờ; định giá preview: 60/giờ. Không có hàng đợi email, SMTP task hay worker mới.

## Luồng chính

1. Đăng nhập như trước → Tổng quan cá nhân → Khám phá → Chi tiết → Yêu thích/So sánh/Liên hệ/Phản ánh.
2. Đăng tin/Sửa tin → editor hiện có + bối cảnh tự khai → kiểm tra identity/ownership trên server → `queue_publication` → Agent/Admin hiện có → công khai khi Admin phê duyệt.
3. Định giá → chọn **Định giá và lưu** → chọn tin công khai hoặc nhập tài sản → chọn trung vị/vi mô → server tính và giữ preview → user chủ động lưu → snapshot thuộc tài khoản → Lịch sử/PDF/Định giá lại.
4. Explore → Lưu bộ lọc → các tin đang có làm mốc → tin mới công khai → mở Tổng quan/Thông báo để matching → một sự kiện cho một tin/bộ lọc → đánh dấu đã đọc.
5. Phản ánh → DB riêng trạng thái received → Admin/Hỗ trợ đọc → quyết định kiểm duyệt vẫn thực hiện ở công cụ Admin hiện có.

## Kiểm thử

Các file test mới:

- `tests/test_customer_portal_api.py`: auth/RBAC, IDOR lịch sử/bộ lọc/PDF/notification, public allowlist, canonical input, không đủ dữ liệu, micro fallback, snapshot bất biến, idempotency, report rate limit/read-only queue, hộp thư riêng, revoke session, DB version và PDF Unicode đọc lại.
- `tests/test_customer_portal_store.py`: concurrent save/refresh, preview quá hạn, rename search không nuốt tin mới, isolation theo issuer, bối cảnh tự khai, projection nguồn nội bộ và insufficient_data không có giá.
- `tests/test_customer_portal_ui.py`: điều hướng/card/chi tiết/so sánh; lưu/xem/xóa/định giá lại; lưu/chạy bộ lọc/thông báo; hỗ trợ/phản ánh/empty state; API unavailable.

`tests/test_app.py` cập nhật các kỳ vọng dashboard theo thống kê cá nhân và chọn nhu cầu trước khi lọc giá. Fixture vẫn ở thư mục tạm, đổi tiêu đề để không trùng chính xác bộ demo tích hợp bị loại khỏi dữ liệu thật.

Kết quả và lệnh kiểm thử cuối cùng được ghi ở phần dưới sau khi chạy xác nhận. Các lần phát hiện lỗi widget/điểm truy cập cũ được dùng để sửa tương thích; không coi các lượt đó là đã đạt.

## Cách chạy

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run_local.py
```

HomeNest API phải chạy cùng phiên bản source với UI; khởi động lại API nếu đang chạy code cũ. Dùng `VALUATION_API_URL` theo cấu hình hiện có; không trỏ sang `modeling/api.py`.

Font PDF Unicode DejaVu được đóng gói cùng giấy phép từ repository chính thức Matplotlib (font DejaVu). Có thể chỉ định font TrueType tương thích qua `HOMENEST_PDF_FONT`. `reportlab` là dependency runtime; `pypdf` chỉ dùng kiểm thử. Không cần dịch vụ PDF bên ngoài.

Cấu hình xác thực, SMTP đăng ký/khôi phục và OIDC vẫn theo tài liệu HomeNest hiện có. Tính năng thông báo tìm kiếm không yêu cầu SMTP vì chưa gửi email. Không tạo tài khoản thật trong quá trình triển khai/kiểm thử.

## Not tested / Blocked / Deferred

- **Not tested:** trình duyệt desktop/mobile thực, tải map tiles trên mạng thật, deployment Linux/Docker và tải PDF qua trình duyệt thật. AppTest xác nhận luồng Python/widget, không thực thi JavaScript Leaflet.
- **Not tested:** SMTP gửi thư thật, OTP qua hộp thư thật, OIDC provider thật. Regression auth/OTP dùng transport giả lập và tài khoản tạm.
- **Blocked khi dữ liệu thiếu:** kết quả thị trường hoặc vi mô đáng tin cậy phụ thuộc mẫu/nguồn xác minh thực. Hệ thống trả insufficient_data/baseline_fallback đúng điều kiện, không lấp bằng giá giả.
- **Deferred có chủ đích:** email cho saved search (chưa có consent và SMTP workflow xác minh riêng), chat hai chiều thời gian thực, SLA/trạng thái xử lý hỗ trợ, lưu bản nháp tin bền vững, dashboard analytics lượt xem, bản đồ nhiều pin và tra cứu lịch sử vượt 500 bản trên UI.
- Không chứng minh mô hình ML đã đủ điều kiện triển khai từ việc dựng Customer Portal; không kết nối mới sang API/auth của pipeline.

## Cập nhật trải nghiệm và quản lý thời gian tin đăng

- Điều hướng chính của khách hàng và Admin ưu tiên bốn tác vụ thường dùng; các mục còn lại nằm trong menu **Khác**. Sidebar nhóm chức năng theo vai trò, các nhóm ít dùng được thu gọn.
- Trang Khám phá giữ từ khóa, nhu cầu, loại và khu vực ở phần đầu; giá, diện tích, số phòng và sắp xếp nằm trong **Bộ lọc nâng cao**. **Xóa bộ lọc** khôi phục mặc định mà không thay đổi danh mục dữ liệu.
- Admin có thể lọc tin theo trạng thái duyệt, người đăng và ngày của mốc tạo/gửi duyệt/công khai/cập nhật; thứ tự thời gian được áp dụng trước phân trang, tie-break theo ID ổn định.
- Hàng chờ duyệt ưu tiên tin đã chờ lâu nhất khi có mốc gửi hợp lệ; tin thiếu mốc được xếp sau. Lượt gửi mới lưu `submitted_at` cùng `publication_review_job.queued_at`; tin cũ không được gán ngày gửi suy đoán. Bảng hồ sơ hiển thị thiếu dữ liệu là **Chưa có dữ liệu**.
- Đây là bổ sung tương thích JSON hiện có, không yêu cầu migration. Mốc thời gian không tạo thêm bằng chứng về quyết định duyệt hay công khai.

## Kết quả xác nhận cuối

| Lượt chạy thực tế | Kết quả |
|---|---|
| Backend, RBAC/ownership, auth/session/OTP, persistence, publication, valuation, address/map, recommendations, feedback: 31 file test | **343 passed**, 615 subtests passed, 87,07 giây |
| Streamlit UI và hồi quy: 11 file test | **164 passed**, 70 subtests passed, 324,61 giây |
| Chạy lại API/SQLite/validation sau các thay đổi cuối | **31 passed**, 19 subtests passed |
| Chạy lại các luồng valuation/batch và các ca liên quan snapshot/report/contact sau khi tách đơn vị giá | **25 passed**, 2 subtests passed; 65 ca không thuộc bộ lọc được deselected |
| Chạy lại cả 3 file Customer Portal mới trên mã cuối cùng | **27 passed**, 17,40 giây |

Nhóm backend gồm: `test_customer_portal_api`, `test_customer_portal_store`, `test_api`, `test_api_route_errors`, `test_prediction`, `test_auth`, `test_session_auth`, `test_identity`, `test_browser_sessions`, `test_web_session`, `test_password_reset_api`, `test_password_reset_store`, `test_password_reset_integration`, `test_email_verification_security`, `test_registration_verification`, `test_account_settings_api`, `test_account_media`, `test_storage`, `test_storage_concurrency`, `test_publication_visibility`, `test_publication_service`, `test_delete_security`, `test_micro_location`, `test_micro_location_engine_hardening`, `test_listing_address`, `test_property_map`, `test_listing_media`, `test_recommendation_engine`, `test_recommendation_preferences`, `test_feedback`, `test_feedback_integration` (đều dưới `tests/`, đuôi `.py`).

Nhóm UI gồm: `test_customer_portal_ui`, `test_app`, `test_account_settings_ui`, `test_publication_editor_integration`, `test_micro_location_ui`, `test_recommendation_ui`, `test_recommendation_integration`, `test_registration_verification_ui`, `test_password_reset_ui`, `test_feedback_ui`, `test_listing_address_ui`.

Phân kỳ thực hiện có code và kiểm thử tương ứng:

1. **Phase 1:** package/PortalUI/router, menu, URL và phân quyền; kiểm thử navigation, account, login/session và quyền Admin.
2. **Phase 2:** dashboard, explore/detail, quản lý tin, so sánh, định giá; kiểm thử AppTest, visibility/publication và estimator/micro regression.
3. **Phase 3:** SQLite migration, snapshot history, saved searches, notification matching, PDF; kiểm thử ownership, retry/concurrency, PDF Unicode đối chiếu snapshot.
4. **Phase 4:** hộp thư/hỗ trợ, phản ánh và hàng chờ chỉ đọc, validation/error/empty/confirmation; kiểm thử support failure/retry, report rate limit và API unavailable.
5. **Phase 5:** các lượt backend/UI/regression nêu trên và rà soát dữ liệu/quyền. Chỉ bao phủ kiểm thử cục bộ đã liệt kê, không đánh dấu toàn bộ repository/pipeline hoặc browser E2E là đã kiểm thử.

Lệnh chạy lại các ca mới:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_customer_portal_api.py tests/test_customer_portal_store.py tests/test_customer_portal_ui.py
.\.venv\Scripts\python.exe -m compileall -q customer_portal app.py api.py prediction.py
```

`compileall` và `git diff --check` cho các file có sửa không báo lỗi. Pytest có cảnh báo deprecation từ adapter FastAPI/Starlette dùng httpx hiện tại; không thay đổi dependency transport ngoài phạm vi nhiệm vụ. Các lỗi giao diện phát hiện trong lượt chạy trước đã được sửa và xác nhận bằng các lượt đạt bên trên.

Không chạy crawler, training, stress test hoặc tác vụ production. Các test dùng thư mục tạm/tài khoản tạm/HTTP trong tiến trình, SMTP giả lập theo harness hiện có. Không ghi `properties.json`, `users.json`, `messages.json`, `accounts.sqlite3` của workspace; không tạo/migrate database khách hàng thật trong quá trình kiểm thử. DB mới sẽ được tạo khi người dùng thực sự dùng tính năng sau khi khởi động ứng dụng.
