# Khôi phục tài khoản qua mã email

Tại trang đăng nhập, chọn **Quên tài khoản**. Quy trình gồm ba bước:

1. Nhập email đăng nhập đã dùng để đăng ký HomeNest và chọn **Nhận mã xác minh**.
2. Mở email, nhập mã 6 chữ số và chọn **Xác minh mã**. Kiểm tra cả thư mục Spam nếu chưa thấy thư.
3. Nhập mật khẩu mới hai lần, chọn **Lưu mật khẩu mới**, rồi quay lại đăng nhập.

Mật khẩu mới cần từ 12 đến 128 ký tự, khác mật khẩu hiện tại và không có dấu cách ở đầu/cuối. Đổi thành công thu hồi toàn bộ bearer token và phiên trình duyệt cũ; hệ thống không tự đăng nhập. Hồ sơ, tin đăng và quyền của tài khoản được giữ nguyên.

## Gửi mã bằng Gmail thật

Dùng lại hộp thư hệ thống đã cấu hình cho phản hồi. Khôi phục tài khoản cần ba biến trong `.env`:

```dotenv
HOMENEST_GMAIL_ENABLED=true
HOMENEST_GMAIL_SENDER=hopthu-hethong@gmail.com
HOMENEST_GMAIL_APP_PASSWORD=xxxx xxxx xxxx xxxx
```

Hộp thư này đồng thời gửi [mã xác nhận đăng ký](EMAIL_VERIFICATION.md). Thư đặt lại mật khẩu có tiêu đề **[HomeNest] Mã xác nhận đặt lại mật khẩu**, lời chào, mã 6 chữ số, thời hạn, hướng dẫn xác minh trước khi nhập mật khẩu mới, lưu ý không chia sẻ mã và chữ ký HomeNest.

Thay các giá trị mẫu bằng thông tin thật và khởi động lại `venv\Scripts\python.exe run_local.py`, hoặc tạo lại container API khi dùng Docker Compose. Mã gửi tới **email đăng nhập lưu trong cơ sở dữ liệu tài khoản**; không gửi tới email liên hệ thay đổi trong hồ sơ hoặc hộp thư admin. `HOMENEST_FEEDBACK_ADMIN_EMAIL` chỉ cần cho thông báo đánh giá, không cần cho khôi phục mật khẩu.

Mật khẩu ứng dụng Gmail có 16 ký tự; có thể nhập thành bốn nhóm có dấu cách. Xem [hướng dẫn Google](https://support.google.com/accounts/answer/185833) và [cấu hình Gmail trong dự án](FEEDBACK_AND_GMAIL.md). Không cần cài thư viện gửi email bổ sung. Kênh gửi cố định `smtp.gmail.com:465`, dùng SSL và xác minh chứng chỉ. Không có cấu hình Gmail hợp lệ thì giao diện báo chức năng chưa sẵn sàng và không giả vờ đã gửi mã.

## Hiệu lực và giới hạn

- Mã chỉ dùng một lần, hết hạn sau 10 phút kể từ khi yêu cầu và có tối đa 5 lần nhập sai.
- Sau khi mã được xác minh, quyền đặt mật khẩu mới chỉ có hiệu lực 10 phút. Quyền này chỉ đổi mật khẩu, không dùng để đăng nhập hoặc gọi API tài khoản khác.
- Có thể yêu cầu mã mới sau ít nhất 60 giây; tối đa 5 yêu cầu mỗi email trong một giờ. Mã mới hủy mã và quyền đặt mật khẩu được cấp trước đó.
- API giới hạn thêm 20 yêu cầu gửi mã và 30 lần xác minh mỗi địa chỉ kết nối trong một giờ. Khi Streamlit gọi API thay người dùng, nhiều người dùng có thể dùng chung địa chỉ máy chủ web; cần tính tới giới hạn này khi triển khai sau proxy hoặc mở rộng hệ thống. Không tin header `X-Forwarded-For` do client tự gửi.
- Nhập sai hoặc hết mã không khóa tài khoản đăng nhập. Tài khoản đã bị admin khóa không được mở khóa bằng chức năng khôi phục.
- Mã và quyền đặt mật khẩu không hợp lệ nếu mật khẩu, phiên bản phiên đăng nhập, quyền hoặc trạng thái tài khoản đã thay đổi từ lúc yêu cầu.

Máy chủ kiểm tra email tồn tại và đang hoạt động. Giao diện trả cùng một thông báo cho email đang hoạt động, không tồn tại hoặc bị khóa, để tránh lộ danh sách tài khoản. Gửi SMTP chạy sau khi trả phản hồi HTTP; chỉ mã được ghi nhận gửi thành công mới được xác minh. Nếu tiến trình gửi bị dừng hoặc Gmail không gửi được, người dùng có thể yêu cầu mã mới sau thời gian chờ.

Chức năng dành cho tài khoản email/mật khẩu nội bộ. Tài khoản chỉ đăng nhập bằng OIDC cần khôi phục tại nhà cung cấp đăng nhập.

## Lưu trữ và kiểm tra

Các bảng `password_reset_challenges`, `password_reset_grants`, `password_reset_events` được tạo bổ sung trong `accounts.sqlite3`. Mã được bảo vệ bằng HMAC với khóa máy chủ; quyền đặt mật khẩu được lưu dạng digest. Không lưu mã hoặc reset token dạng rõ trong SQLite. Mã, mật khẩu và reset token không được đưa vào URL, thông báo lỗi xác thực hoặc nhật ký. Rời luồng khôi phục, hoàn tất hay hết hạn sẽ dọn trạng thái nhạy cảm của giao diện.

Đổi mật khẩu, tăng phiên bản phiên đăng nhập, xóa phiên trình duyệt và vô hiệu mã/quyền khôi phục thực hiện trong cùng giao dịch SQLite. Nhật ký ghi nhận thao tác **Khôi phục mật khẩu qua email**, không lưu mật khẩu hay mã. Khi triển khai ra Internet, sử dụng HTTPS cho cả trang web và kênh truy cập API.

Các biện pháp tham khảo [OWASP Forgot Password Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Forgot_Password_Cheat_Sheet.html), không phải chứng nhận kiểm thử xâm nhập độc lập.

```powershell
.\venv\Scripts\python.exe -m pytest tests/test_password_reset_store.py tests/test_password_reset_api.py tests/test_password_reset_mail.py tests/test_password_reset_ui.py tests/test_password_reset_integration.py -q
```

Kiểm thử dùng tài khoản và cơ sở dữ liệu tạm, giả lập Gmail, bao phủ mã sai/hết hạn/dùng lại, gửi lại, giới hạn yêu cầu, thao tác đồng thời, đổi mật khẩu và thu hồi phiên. Không gửi email thật hoặc thay đổi tài khoản thật.

Kiểm tra trình duyệt tùy chọn: `venv\Scripts\python.exe tests/browser_password_reset.py`. Script dùng hộp thư giả trong thư mục tạm, dừng các tiến trình do nó tạo và đối chiếu hash dữ liệu dự án. Ảnh cùng số đo bố cục được lưu tại `.ui-review/password-reset-*`; mã và mật khẩu không được ghi vào các ảnh hoặc nhật ký.
