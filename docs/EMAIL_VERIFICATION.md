# Xác nhận email khi đăng ký và đặt lại mật khẩu

## Đăng ký tài khoản

1. Chọn **Tạo tài khoản**, nhập đầy đủ hồ sơ và mật khẩu.
2. Chọn **Gửi mã xác nhận**. Máy chủ kiểm tra email chưa được sử dụng trong cơ sở dữ liệu tài khoản hoặc khóa định danh tài khoản trong hồ sơ người dùng. Email đã có tài khoản sẽ không được đăng ký lại; hãy đăng nhập hoặc chọn **Quên tài khoản**. Email liên hệ do một người khác nhập trong hồ sơ không được dùng để giữ chỗ hoặc ngăn chủ email đăng ký.
3. Mở email có tiêu đề **[HomeNest] Mã xác nhận đăng ký tài khoản**, nhập mã 6 chữ số tại bước **Xác nhận email**.
4. Chỉ khi nhập đúng mã, hệ thống mới lưu tài khoản User, hồ sơ và mở phiên đăng nhập. Gửi biểu mẫu hồ sơ chưa tạo tài khoản có thể đăng nhập.

Mã có hiệu lực 10 phút và dùng một lần, tối đa 5 lần nhập sai. Có thể gửi lại sau 60 giây; mã cũ mất hiệu lực. Muốn đổi email hoặc hồ sơ, quay lại chỉnh sửa và yêu cầu mã mới. Gửi lại không yêu cầu giữ mật khẩu dạng rõ trên giao diện.

## Quên tài khoản / đặt lại mật khẩu

Chọn **Quên tài khoản**, nhập email đăng nhập. Máy chủ tra cơ sở dữ liệu tài khoản và chỉ gửi mã tới email đã đăng ký của tài khoản còn hoạt động. Người dùng nhập mã 6 chữ số, xác minh thành công rồi mới được nhập mật khẩu mới. Email không tồn tại không tạo tài khoản mới. Email liên hệ thay đổi trong hồ sơ không thay email đăng nhập hay địa chỉ nhận mã khôi phục.

Thông báo công khai khi yêu cầu khôi phục giống nhau cho email tồn tại và không tồn tại, tránh tiết lộ danh sách người dùng. Đây là thông báo tiếp nhận yêu cầu, không phải xác nhận SMTP đã chuyển thư vào Inbox. Xem thêm [hiệu lực mã, giới hạn và thu hồi phiên](PASSWORD_RECOVERY.md).

## Cấu hình Gmail

Nhập thông tin hộp thư hệ thống vào `.env` trên máy chủ:

```dotenv
HOMENEST_GMAIL_ENABLED=true
HOMENEST_GMAIL_SENDER=hopthu-hethong@gmail.com
HOMENEST_GMAIL_APP_PASSWORD=xxxx xxxx xxxx xxxx
```

Thay giá trị mẫu bằng email và mật khẩu ứng dụng thật. Mật khẩu ứng dụng yêu cầu bật xác minh hai bước theo [hướng dẫn Google](https://support.google.com/accounts/answer/185833). Không dùng mật khẩu đăng nhập Gmail. `HOMENEST_FEEDBACK_ADMIN_EMAIL` chỉ cần cho thông báo đánh giá, không cần cho mã xác nhận người dùng.

Khởi động lại cả API và giao diện:

```powershell
.\venv\Scripts\python.exe run_local.py
```

Nếu ứng dụng đang chạy, dừng bằng `Ctrl+C` rồi chạy lại lệnh để nạp cấu hình `.env`. API do phiên bản `run_local.py` hiện tại tạo sẽ tự khởi động lại khi mô-đun Python ở thư mục gốc thay đổi. Việc sửa `.env` vẫn cần khởi động lại toàn bộ trình chạy; API bên ngoài được khai báo qua `VALUATION_API_URL` cần được cập nhật và khởi động lại riêng. Với Docker, tạo lại dịch vụ bằng `docker compose up -d --build`.

Khi thiếu cấu hình Gmail, chức năng báo chưa sẵn sàng và không cho bỏ qua xác thực. Khi SMTP gửi lỗi, mã không được chấp nhận; kiểm tra cấu hình rồi yêu cầu mã mới sau thời gian chờ. Kiểm tra cả mục Spam. Gmail nhận thư qua SMTP không bảo đảm thư xuất hiện ngay trong Inbox.

## Nội dung email

Cả hai loại thư đều có tên người gửi HomeNest, người nhận cụ thể, tiêu đề phân biệt đăng ký/đặt lại mật khẩu, ngày gửi, lời chào, mục đích, mã 6 chữ số, thời hạn, hướng dẫn bước tiếp theo, lưu ý không chia sẻ mã, chỉ dẫn khi không yêu cầu, chữ ký và thông báo thư tự động. Mã chỉ nằm trong nội dung thư, không nằm trên tiêu đề hay URL.

Ví dụ thư đăng ký, với mã minh họa:

```text
Tiêu đề: [HomeNest] Mã xác nhận đăng ký tài khoản

Kính chào bạn,

HomeNest nhận được yêu cầu đăng ký tài khoản sử dụng địa chỉ email này.

MÃ XÁC NHẬN CỦA BẠN: 123456

Mã có hiệu lực trong 10 phút kể từ khi yêu cầu và chỉ sử dụng một lần.
Vui lòng nhập mã tại bước Xác nhận email trên trang đăng ký HomeNest
đang mở để hoàn tất tạo tài khoản.

Không chia sẻ mã này với bất kỳ ai. HomeNest không yêu cầu bạn cung cấp
mã xác nhận hoặc mật khẩu qua email hay điện thoại.

Nếu bạn không yêu cầu đăng ký tài khoản, vui lòng bỏ qua email này.
Tài khoản sẽ không được tạo khi chưa xác nhận mã.

Trân trọng,
Đội ngũ HomeNest

Đây là email tự động. Vui lòng không trả lời email này.
```

## Lưu trữ và kiểm tra

Hồ sơ chờ đăng ký và mật khẩu băm có thời hạn trong SQLite. Không lưu mã xác nhận, mật khẩu hoặc mã phiên dạng rõ trong cơ sở dữ liệu. Mã được ràng buộc theo yêu cầu và mục đích; mã đăng ký không dùng được để đặt lại mật khẩu. Tài khoản cũ và tài khoản do quản trị viên cấp không bị gắn nhãn đã xác minh email khi chưa xác minh.

Kiểm thử dùng dữ liệu tạm và giả lập hộp thư; không gửi email thật. Chạy kiểm thử đăng ký, thư và khôi phục:

```powershell
.\venv\Scripts\python.exe -m pytest tests/test_registration_verification.py tests/test_registration_mail.py tests/test_registration_verification_ui.py tests/test_registration_profile.py tests/test_registration_profile_ui.py tests/test_email_verification_security.py tests/test_password_reset_store.py tests/test_password_reset_api.py tests/test_password_reset_mail.py tests/test_password_reset_ui.py tests/test_password_reset_integration.py -q
```

Các giới hạn theo email và địa chỉ kết nối được ghi nhận phía máy chủ. Khi triển khai Streamlit và API riêng, các yêu cầu qua máy chủ web có thể dùng chung địa chỉ kết nối và hạn mức; cần cấu hình kiến trúc proxy/hạn mức phù hợp trước khi tăng tải. Các kiểm soát mã và đặt lại mật khẩu tham khảo [OWASP Forgot Password Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Forgot_Password_Cheat_Sheet.html).

Kiểm tra trình duyệt: `venv\Scripts\python.exe tests/browser_password_reset.py`. Kịch bản chạy cả đăng ký → mã email → tạo tài khoản và quên tài khoản → mã email → mật khẩu mới, với hộp thư giả cùng dữ liệu tạm. Ảnh và số đo giao diện tại `.ui-review/password-reset-*` gồm cả bước đăng ký trên 1440/768/390/320 px.
