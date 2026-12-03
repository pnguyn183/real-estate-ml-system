# Định giá bất động sản dành cho User

## 1. Chức năng hiện có và khảo sát

HomeNest dùng `web.py` → `app.py`, FastAPI trong `api.py` và Customer Portal trong `customer_portal/`. Trang User được dispatch qua `customer_portal/router.py` vào `customer_portal/valuation_view.py`.

Các chức năng đã có được nâng cấp trực tiếp:

- `estimator.py`: trung vị đơn giá tin chào bán cùng khu vực và loại tài sản.
- `valuation.py`, `valuation_view.py`: công cụ phân tích tin có sẵn, CSV và bản đồ. Vẫn truy cập được qua **Phân tích hiện có**.
- `micro_location_engine.py`: mẫu theo vị trí vi mô, bộ lọc độ mới, diện tích, tin trùng/demo và adapter model đã kiểm định.
- `customer_portal/services/valuation.py`: định giá độc lập, preview và snapshot riêng của tài khoản.
- `modeling/api.py`, `modeling/price_model.py`: pipeline ML riêng, dùng artifact và hệ xác thực riêng; không phải API của HomeNest.

Khảo sát chỉ đọc ngày 18/11/2026: nhánh `streamlit`; working tree đã có nhiều thay đổi chưa commit trước nhiệm vụ. `properties.json` có 15 tin, **0 tin vượt qua bộ lọc công khai/không demo**; `artifacts/` có **0 file `.joblib`**; adapter model trả `model_not_configured`. Do đó dữ liệu hiện tại chưa tạo được một định giá thị trường thực tế. Không nạp mẫu vào kho thật, chạy pipeline training/crawler, chuyển nhánh, commit hoặc push trong nhiệm vụ.

## 2. Module và API tái sử dụng

| Thành phần | Vai trò |
| --- | --- |
| `POST /api/v1/customer/valuation-previews` | Xác thực User/Manager, kiểm tra dữ liệu, tính và tạo preview riêng tư |
| `POST /api/v1/customer/valuations` | Chủ động lưu kết quả từ preview trên server, có kiểm tra chủ sở hữu/idempotency |
| `GET /api/v1/customer/valuations` và `/{id}` | Lịch sử và snapshot đã lưu |
| `GET /api/v1/customer/valuations/{id}/pdf` | Xuất PDF từ snapshot, không tính lại |
| `api.customer_micro_valuation` | Callback đến API/engine vi mô đang có, dùng quyền HomeNest |
| `modeling.micro_location_model` | Chỉ dùng ứng viên được cấu hình trên server và vượt cổng kiểm định |
| `listing_address.py` | Danh mục offline, chuẩn hóa tỉnh/thành và phường/xã, kiểm tra quan hệ mã/tên |
| `government_land_price.py`, `PublicationReferenceStore` | Bảng giá chính thức theo phiên bản đã kích hoạt/xác minh |
| `publication_service.queue_publication` | Đăng tin tiếp tục qua hàng chờ kiểm duyệt hiện có |

Không tạo endpoint định giá song song hoặc hệ thống xác thực mới. Các Agent, API Admin và pipeline ML giữ luồng hiện tại.

## 3. File thay đổi

| File | Thay đổi |
| --- | --- |
| `app.py` | Nút điều hướng rõ tên; editor nhận bản nháp định giá theo phiên bản biểu mẫu |
| `customer_portal/dashboard_view.py` | Định giá là tác vụ nổi bật trên trang chủ User |
| `customer_portal/valuation_view.py` | Nâng cấp trang hiện có: mặc định nhập độc lập, hai khu vực nhập/kết quả, dữ kiện theo loại tài sản, nút đăng bán |
| `customer_portal/valuation_history_view.py` | Giá/đơn giá, nguồn, phương pháp, thời gian UTC+7, giới hạn và bảng giá Nhà nước riêng |
| `customer_portal/services/valuation.py` | Chuẩn hóa/kiểm tra đầu vào và đầu ra, loại chính tin được định giá khỏi mẫu, tra cứu Nhà nước độc lập |
| `customer_portal/services/valuation_handoff.py` (mới) | Chỉ sao chép thông tin tài sản sang bản nháp; không sao chép giá/quyền/trạng thái công khai |
| `customer_portal/services/reports.py` | PDF lưu thông tin bảng giá Nhà nước riêng nếu snapshot có dữ liệu |
| `government_land_price.py` | Thêm `require_asking_price=False` cho tra cứu độc lập; mặc định kiểm duyệt vẫn yêu cầu giá chào như trước |
| `tests/test_customer_portal_api.py` | Sửa mã fixture Phường Tân Định từ 26740 (Sài Gòn) thành 26737 |
| `tests/test_app.py` | Các test phân tích/bản đồ cũ chọn rõ công cụ Phân tích hiện có |
| `tests/test_user_valuation.py` (mới) | Kiểm thử định giá độc lập, dữ liệu lỗi, model/output lỗi và nguồn Nhà nước |
| `tests/test_user_valuation_ui.py` (mới) | Kiểm thử User → định giá → editor → tin chờ duyệt bằng API/storage tạm |
| `tests/browser_user_valuation.py` (mới) | Trình duyệt với dữ liệu tạm, engine thật, kiểm tra không tràn ngang ở bốn kích thước |
| `README.md`, `docs/USER_VALUATION.md` (mới) | Hướng dẫn sử dụng, triển khai, kiểm thử và giới hạn |

Ảnh và số đo trình duyệt được xuất dưới `artifacts/user-valuation-ui/`. Dữ liệu đó chỉ minh họa kiểm thử phần mềm, không phải bằng chứng giá thị trường.

## 4. Truy cập giao diện User

Đăng nhập User/Manager → trang **Tổng quan** → nút chính **Định giá bất động sản**, hoặc chọn mục cùng tên trên thanh điều hướng/sidebar.

Mặc định mở **Định giá và lưu**, tài sản tự nhập và phương pháp tự động. Không yêu cầu chọn một tin đã đăng hoặc nhập giá bán. Công cụ phân tích cũ và đối chiếu vi mô nâng cao vẫn có trong bộ chọn công cụ.

Hai khu vực đặt cạnh nhau trên desktop và xếp dọc trên mobile. Có spinner, thông báo lỗi tiếng Việt, và giữ kết quả theo thông tin tại lần bấm gần nhất. Sửa ô nhập không sửa snapshot; cần bấm định giá lại.

## 5. Dữ liệu User nhập

Bắt buộc: loại tài sản HomeNest hỗ trợ, diện tích dương hữu hạn (m²), và đủ tỉnh/thành + phường/xã hoặc khu vực đầy đủ để đối chiếu dữ liệu cũ.

Loại tài sản: Căn hộ, Nhà phố, Đất nền, Biệt thự, Khác. Tùy chọn địa chỉ: tên đường/khu vực, số nhà/lô/thửa, số căn và tên tài sản. Khi đổi tỉnh/thành, phường/xã được xóa để tránh sai địa bàn. Mã/tên được kiểm tra lại trên server.

- Nhà/đất: mặt tiền/hẻm/đường nội bộ, bề rộng/độ sâu hẻm, đường đi tới đường chính, ô tô tiếp cận, mặt đường, địa hình và ngập nếu biết.
- Căn hộ: dự án/tòa, tầng, hướng, view, tiếng ồn, nội thất và tiện ích nội khu nếu biết.
- Cho thuê là tùy chọn nâng cao, cần kỳ thuê rõ ràng; không dùng phương pháp trung vị bán để tính tiền thuê.
- Tra cứu Nhà nước là phần bổ sung: loại đất, mốc đoạn đường, vị trí/độ sâu/bề mặt và điều kiện áp dụng nếu biết. Không tự xác nhận các điều kiện này.

Không thêm phòng ngủ/phòng tắm, pháp lý hay diện tích sàn thứ hai vào biểu mẫu nếu engine hiện tại chưa sử dụng chúng. Đơn giá vẫn cần đối chiếu cùng cơ sở diện tích đất hoặc sử dụng/sàn; không cộng hai loại diện tích và không tự suy diện tích đất còn thiếu.

## 6. Phương pháp định giá

Luồng mặc định gọi engine vi mô có sẵn. Bộ lọc lấy tin thật, công khai, cùng địa bàn/loại/giao dịch và kỳ thuê; loại chính tin đang định giá, tin trùng/demo, số liệu giá/diện tích không hợp lệ, mẫu quá 90 ngày và mẫu có tỷ lệ diện tích ngoài 0,5–2 so với tài sản cần định giá.

Nếu có ứng viên ML được cấu hình và vượt cổng kiểm định/phạm vi, sử dụng dự đoán đó. Nếu chưa có model, dùng nhóm vi mô khi có ít nhất ba tài sản độc lập với các trường đối chiếu đã xác minh. Nếu chưa đủ nhóm vi mô, giữ trung vị đơn giá của mẫu cơ sở phù hợp:

`Giá tham khảo = median(giá chào mẫu / diện tích mẫu) × diện tích tài sản`

Không áp tỷ lệ giảm giá hẻm hoặc tăng giá mặt tiền tự đặt. Thông tin User nhập là tự khai; chỉ trường engine có đủ bằng chứng mới được dùng. Thiếu cả model hợp lệ lẫn mẫu đối chiếu thì giá/đơn giá/dải giá đều trống và hiển thị:

> Hiện hệ thống chưa đủ dữ liệu để định giá chính xác bất động sản này. Vui lòng bổ sung thông tin hoặc thử lại sau.

Phương pháp **Trung vị tin chào bán cùng khu vực (dữ liệu cũ)** được giữ như tùy chọn nâng cao. Nó chỉ so khớp toàn bộ tên khu vực, loại tài sản và giao dịch bán; chưa kiểm tra độ mới/diện tích như engine mặc định. Giới hạn được ghi rõ trong UI.

Đầu ra phải có tổng giá/đơn giá dương hữu hạn và nhất quán với diện tích. Kết quả lỗi không được lưu thành preview thành công.

## 7. Hiển thị kết quả và giá Nhà nước

Giá tham khảo nổi bật bằng tỷ/triệu đồng, có số tiền đầy đủ VNĐ, đơn giá/m², địa chỉ, diện tích, phương pháp, số mẫu, thời điểm UTC+7, giải thích và nguồn/giới hạn. Cho thuê luôn có hậu tố kỳ thuê.

Chỉ hiển thị dải thấp/cao khi có ít nhất hai mẫu và giá trị hợp lệ; ghi rõ đây là dải quan sát, không phải khoảng tin cậy hay giá giao dịch bảo đảm. Không tạo dải dự báo cho model khi chưa có cơ sở hiệu chỉnh, không hiển thị phần trăm tin cậy tự đặt.

Giá đất Nhà nước nằm trong khối riêng và được giữ trong snapshot/PDF. Khi xác minh/so khớp được sẽ có đơn giá, văn bản, hiệu lực, trang nguồn và liên kết chính thức. Tra cứu không cần giá chào hoặc giá ML để làm dữ liệu đầu vào. Khi chưa có nguồn phù hợp hoặc kho bảng giá lỗi:

> Chưa có dữ liệu giá đất Nhà nước đã xác minh cho vị trí này.

Không dùng giá Nhà nước làm giá thị trường, không điều chỉnh dự đoán theo chênh lệch và không để việc thiếu nguồn Nhà nước làm hỏng kết quả chính. Xác minh nguồn không đồng nghĩa đã xác minh thửa đất tự khai của User.

## 8. Chuyển sang đăng tin

**Đăng bán bất động sản này** chuyển đến editor hiện có. Chỉ sao chép loại, diện tích, địa chỉ, tên và các yếu tố vị trí mà editor xử lý được. Không sao chép ID, chủ sở hữu, ảnh của tin nguồn, trạng thái duyệt hoặc giá chào/dự đoán.

Giá chào trong bản nháp bắt đầu bằng 0; User phải nhập số dương, bổ sung liên hệ/mô tả/địa chỉ và chủ động gửi. Chưa bấm gửi thì không có tin mới. Khi gửi, editor gọi `queue_publication`, tin ở `pending_price_review` và chưa công khai. Không có endpoint hay nút cho User tự phê duyệt.

Bản nháp giữ các chỉnh sửa qua rerun nhưng được gắn với phiên bản editor; **Xóa form** hoặc mở editor mới không dùng lại bản nháp cũ. Lưu lịch sử định giá là lựa chọn riêng, không bắt buộc để đăng tin. Lịch sử không được tự dùng cho training.

## 9. Kiểm thử

Chạy từ thư mục gốc với môi trường dự án:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m pytest tests/test_user_valuation.py tests/test_user_valuation_ui.py tests/test_customer_portal_api.py tests/test_customer_portal_ui.py tests/test_government_land_price.py tests/test_publication_editor_integration.py tests/test_micro_location_ui.py tests/test_micro_location_ml.py -q
.\.venv\Scripts\python.exe -X utf8 -m pytest tests/test_app.py tests/test_api.py tests/test_publication_service.py tests/test_admin_dashboard.py tests/test_micro_location.py tests/test_micro_location_engine_hardening.py -q
.\.venv\Scripts\python.exe -X utf8 tests/browser_user_valuation.py
```

Kết quả thực chạy: bộ kiểm thử định giá/tích hợp trên **169 passed**; bộ hồi quy rộng đã chạy đạt **120 passed, 93 subtests passed**, có **1 test Admin lỗi sẵn có** như mô tả bên dưới. Kiểm tra trình duyệt đạt cả bốn chiều rộng. Python compilation và `git diff --check` cho các file thay đổi đạt.

Các test mới dùng SQLite/JSON/thư mục và hồ sơ Chrome tạm; không mở dữ liệu production để tạo kết quả mẫu. Bao phủ số 0/âm/NaN/vô hạn/sai định dạng, thiếu trường, địa chỉ/loại không hỗ trợ, lỗi API/model/đầu ra, fallback vi mô, không có/lỗi/có bảng giá chính thức, lưu nguồn riêng, chống giả mạo kết quả/quyền và luồng editor chờ Admin.

Kiểm tra trình duyệt dùng view và engine thật với fixtures tạm, chặn HTTPS ra ngoài và kiểm tra các chiều rộng 1440/768/390/320 px. Đây là kiểm thử responsive của trang định giá; kiểm thử đăng nhập/đăng tin dùng AppTest với API thật trong tiến trình.

Một test hồi quy Admin đã lỗi trước nhiệm vụ: `AdminDashboardTests.test_support_search_pagination_and_channel_keep_other_users_messages_private` đếm 21 subheader thay vì 20 vì phần phản ánh có thêm tiêu đề. Đã tái hiện cùng assertion bằng bản `app.py` lưu trước thay đổi trong thư mục tạm. Không thay đổi chức năng Admin để xử lý lỗi nằm ngoài nhiệm vụ.

## 10. Hạn chế và vận hành

- Kho hiện tại không có tin thật đủ điều kiện hoặc artifact ML. Mức giá thực tế chỉ có khi có dữ liệu thị trường phù hợp hoặc model hợp lệ; không tự biến tin demo thành bằng chứng.
- Giá chào chưa phải giao dịch xác nhận. Không có số đo MAE/RMSE thực tế để công bố cho kho hiện tại.
- Chưa có dữ liệu GIS đã khảo sát để tự đo hẻm/ngập; dữ kiện không xác minh không được áp hệ số.
- Phải có bảng giá Nhà nước đã đối chiếu, còn hiệu lực và khớp đúng địa bàn/loại đất/đoạn đường/điều kiện mới tra cứu được. Không tải hoặc nhập bảng giá mới trong nhiệm vụ.
- Cần thống nhất cơ sở diện tích của dữ liệu nguồn. Engine hiện tại không có mô hình tách giá đất/công trình hoặc quy đổi diện tích đất sang tổng sàn.
- Kiểm tra responsive mới tập trung trang định giá; không thay thế kiểm thử toàn bộ website trên mọi thiết bị.

Để sử dụng, chạy launcher HomeNest như README hiện có. Sau khi sửa package `customer_portal/`, khởi động lại backend để nạp service mới; giữ cùng cấu hình/dữ liệu giữa API và UI. Không cần bật pipeline ML hoặc crawler để chạy chức năng này.
