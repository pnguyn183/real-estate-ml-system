# Hồ sơ đăng ký, đánh giá trải nghiệm và Gmail

## Đăng ký và hồ sơ

Đăng ký công khai yêu cầu họ tên, email, mật khẩu, số điện thoại Việt Nam, tỉnh/thành phố, nhu cầu sử dụng và giới thiệu từ 10 đến 2.000 ký tự. Sau khi gửi hồ sơ, người dùng phải nhập đúng mã email 6 chữ số mới được tạo tài khoản và đăng nhập. Xem [xác thực email đăng ký](EMAIL_VERIFICATION.md). Nhu cầu gồm mua, thuê, đăng bán, đăng cho thuê, đầu tư hoặc tìm hiểu thị trường. Số điện thoại được chuẩn hóa, chưa xác minh bằng OTP. API kiểm tra các trường như giao diện và không nhận vai trò do người đăng ký cung cấp.

Hồ sơ được lưu trong `users.json`; tài khoản đăng nhập trong `accounts.sqlite3`. Nếu ghi hồ sơ thất bại, tài khoản mới chưa được ghi nhận. Người dùng xem và sửa hồ sơ ở **Hồ sơ cá nhân**; admin xem tại **Quản lý tài khoản User → Hồ sơ**. Lưu ảnh và tùy chọn giữ nguyên thông tin đăng ký. Tài khoản cũ và luồng admin/CLI tạo tài khoản tiếp tục hoạt động.

## Mời đánh giá và tiếp nhận

- Lời mời đầu tiên tự xuất hiện sau khoảng **3 phút sử dụng thực tế**. Ứng dụng ghi nhận hoạt động mỗi 15 giây khi tab đang hiển thị và có tiêu điểm; thời gian ngắt quãng dài hoặc để tab chạy nền không được cộng. Chuyển trang, tải lại hoặc đăng nhập lại không làm mất thời gian đã tích lũy. Mở nhiều tab không nhân đôi thời gian.
- Thông báo **Bạn hài lòng với HomeNest chứ?** tự mở khi người dùng đã tạm ngừng thao tác, có lựa chọn mức 1–5 và phần góp ý tùy chọn. Không có mục đánh giá riêng trong menu User/Manager; thông báo giữ nguyên trang đang xem.
- Chọn **Để sau**, đóng bằng nút X, nhấn Escape hoặc bấm ra ngoài đều hoãn lời mời **24 giờ** theo tài khoản. Nếu dịch vụ tạm lỗi, thông báo vẫn đóng và không mở lại liên tục trong phiên đó.
- Sau khi gửi đánh giá, lời mời tiếp theo được xét sau **30 ngày**, kèm thời gian sử dụng mới. Chỉ điểm 1–5 là bắt buộc; chủ đề và nội dung góp ý đều tùy chọn. Giữ giới hạn tối đa một phản hồi mới trong 24 giờ và mã chống gửi lặp khi thử lại.
- Đồng hồ hoạt động chạy trong một phần giao diện độc lập. Lời mời chờ khi đang đăng tin, sửa hồ sơ/cài đặt, soạn bài diễn đàn/liên hệ hoặc nhập thông tin định giá; không chen vào hộp thoại khác. Các trường đang nhập được giữ nguyên khi lời mời mở/đóng.
- Admin vào **Đánh giá người dùng** để lọc, xem thống kê, đọc nội dung, đánh dấu đã xem và xuất trang đang xem ra CSV. Chỉ Admin được đọc hộp phản hồi; người gửi lấy từ phiên đăng nhập.

Lịch nhắc, đánh giá, trạng thái gửi email và nhật ký xử lý lưu tại `feedback.sqlite3` trong thư mục dữ liệu HomeNest. SQLite và các tệp phụ được loại khỏi Git. Đánh giá được lưu trước khi gửi email; không mất đánh giá khi Gmail lỗi. Mã yêu cầu giúp lần thử lại của cùng thao tác không tạo thêm đánh giá hoặc thêm email. Phản hồi trả về cho thành viên không chứa người xử lý hoặc chẩn đoán email nội bộ.

Lịch 7 ngày của phiên bản cũ được chuyển sang chính sách tích lũy sử dụng bằng thay đổi bổ sung trong SQLite; giữ nguyên phản hồi đã có, mốc nhắc sau đánh giá và lịch hoãn. API `POST /api/v1/feedback/heartbeat` chỉ nhận `{}`; người dùng và thời gian được lấy từ phiên xác thực và đồng hồ máy chủ, không nhận `actor` hay số giây từ trình duyệt.

## Bật thông báo Gmail thật

Ứng dụng dùng một hộp thư Gmail/Google Workspace hệ thống để gửi mã đăng ký, mã khôi phục mật khẩu và thông báo đánh giá. Mã xác nhận được gửi tới email đăng nhập của người dùng; chỉ thông báo đánh giá mới gửi tới admin. Kết nối Gmail của ChatGPT không cung cấp thông tin đăng nhập cho máy chủ HomeNest.

1. Bật xác minh hai bước cho tài khoản gửi và tạo mật khẩu ứng dụng dành riêng cho HomeNest. Google yêu cầu xác minh hai bước để dùng mật khẩu ứng dụng; một số tài khoản tổ chức hoặc tài khoản có Advanced Protection có thể không có tùy chọn này. Xem [hướng dẫn chính thức của Google](https://support.google.com/accounts/answer/185833).
2. Thêm bốn dòng dưới đây vào `.env` tại thư mục dự án. Dùng mật khẩu ứng dụng 16 ký tự, không dùng mật khẩu đăng nhập Google. Không dán mật khẩu vào chat hoặc commit `.env`.

```dotenv
HOMENEST_GMAIL_ENABLED=true
HOMENEST_GMAIL_SENDER=hopthu-hethong@gmail.com
HOMENEST_GMAIL_APP_PASSWORD=xxxx xxxx xxxx xxxx
HOMENEST_FEEDBACK_ADMIN_EMAIL=hopthu-admin@example.com
```

Các giá trị trên chỉ là chỗ điền; thay bằng dữ liệu thật. Mật khẩu ứng dụng có thể nhập dạng bốn nhóm có dấu cách; hệ thống loại dấu cách trước khi xác thực. Không cần thay máy chủ hay cổng: adapter cố định `smtp.gmail.com:465`, dùng SSL với xác minh chứng chỉ. Xem [tài liệu SMTP của Google](https://developers.google.com/workspace/gmail/imap/imap-smtp).

3. Khởi động lại bằng `venv\Scripts\python.exe run_local.py`. Với Docker, chạy lại `docker compose up -d --build`; các biến Gmail chỉ được chuyển cho dịch vụ API.
4. Admin mở **Đánh giá người dùng → Trạng thái thông báo email**. “Cấu hình sẵn sàng” chỉ xác nhận trường cấu hình hợp lệ; trạng thái **Đã gửi email** trên phản hồi mới xác nhận SMTP đã nhận thư. Đây không phải xác nhận thư đã vào Inbox.
5. Gửi một đánh giá bằng tài khoản User để kiểm tra hộp thư admin, kể cả thư mục Spam. Nếu phản hồi được tạo khi chưa cấu hình Gmail, admin có thể chọn **Thử gửi thông báo email** sau khi cấu hình hoàn tất.

Trạng thái gồm chờ gửi, đang gửi, đã gửi, gửi thất bại và chưa bật email. Mỗi phản hồi tối đa 5 lần thử gửi thật. Cơ chế thuê khóa 10 phút ngăn nhiều worker gửi đồng thời; không giữ khóa SQLite khi gọi Gmail. SMTP không cung cấp giao dịch chung với SQLite: nếu tiến trình chết sau khi SMTP nhận thư nhưng trước khi ghi nhận thành công, lần thử lại có thể gửi lặp; Message-ID của phản hồi được giữ cố định để hỗ trợ đối chiếu.

Nếu Google thu hồi mật khẩu ứng dụng sau khi đổi mật khẩu tài khoản, tạo mật khẩu ứng dụng mới, cập nhật `.env` và khởi động lại dịch vụ. Các lỗi hiển thị được rút gọn, không chứa mật khẩu hoặc phản hồi xác thực thô từ Gmail. Mặc định Gmail tắt; không có email nào được gửi trong bộ kiểm thử tự động.

## Kiểm tra

```powershell
.\venv\Scripts\python.exe -m pytest tests/test_registration_profile.py tests/test_registration_profile_ui.py tests/test_feedback.py tests/test_feedback_ui.py tests/test_feedback_mail.py tests/test_feedback_integration.py -q
```

Kiểm thử dùng thư mục dữ liệu tạm, kiểm soát thời gian và giả lập SMTP; không gửi email thật. Luồng trình duyệt tùy chọn nằm trong `tests/browser_feedback.py`, lưu ảnh kiểm tra tại `.ui-review` và luôn tắt Gmail trong fixture.
