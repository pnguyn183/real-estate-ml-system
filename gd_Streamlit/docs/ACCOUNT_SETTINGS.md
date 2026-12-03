# Header và cài đặt tài khoản

Cập nhật ngày **29/10/2026**, áp dụng cho tài khoản **User, Manager và Admin**.

## Cách sử dụng

Nhấn tên hoặc ảnh đại diện ở góc phải header, chọn **Cài đặt tài khoản**. Sidebar cũng có nút cùng tên. Với User/Manager, mục **Hồ sơ cá nhân** tiếp tục dẫn đến trang hồ sơ trong bộ cài đặt này. Với Admin, trang cá nhân tách khỏi mục **Quản lý tài khoản User**, không làm thay đổi quyền quản trị hay cho phép chuyển vai trò của chính mình.

Hai hàng header dùng một khung chung, cùng chiều rộng và lề. Ảnh nền có lớp phủ xanh đậm để chữ và nút luôn dễ đọc; các nút điều hướng có cùng chiều cao. Trên màn hình nhỏ, hàng menu cuộn ngang bên trong header.

## Chức năng đã triển khai

| Khu vực | Chức năng |
|---|---|
| Hồ sơ | Đổi tên hiển thị, số điện thoại, email liên hệ và giới thiệu; lưu theo tài khoản |
| Ảnh cá nhân | Tải, thay hoặc xóa ảnh đại diện và ảnh bìa riêng biệt; hiển thị lại khi đăng nhập hoặc tải lại trang |
| Bảo mật | Đổi mật khẩu bằng mật khẩu hiện tại; kiểm tra nhập lại mật khẩu mới; đăng xuất tất cả thiết bị bằng xác nhận mật khẩu |
| Tùy chọn | Chọn nền header, nhu cầu mặc định khi đăng tin, số tin/mục mặc định mỗi trang |
| Menu tài khoản | Mở cài đặt, mở hồ sơ thành viên và đăng xuất |

Email liên hệ không thay email đăng nhập. Vai trò và định danh đăng nhập không phải các trường người dùng tự sửa. Với OIDC, thông tin liên hệ, ảnh và tùy chọn được lưu theo subject đã xác thực; việc đổi mật khẩu được thực hiện ở nhà cung cấp đăng nhập.

### Nền header

- **Ảnh bìa cá nhân:** dùng ảnh bìa đã tải; dùng ảnh HomeNest khi chưa có ảnh bìa hợp lệ.
- **Ảnh HomeNest:** dùng ảnh bất động sản đóng gói cùng ứng dụng.
- **Màu xanh tối giản:** dùng nền xanh đậm, không có ảnh.

Đổi nền header không thay ảnh bìa trong trang tài khoản. Có thể giữ ảnh bìa cá nhân nhưng dùng nền header HomeNest hoặc nền xanh.

### Các tùy chọn có tác dụng thật

- Nhu cầu mặc định **Bán / Cho thuê** được áp dụng khi mở form đăng tin mới. Việc chỉnh sửa tin đã tồn tại giữ nhu cầu của tin đó.
- User/Manager chọn **9 / 18 / 27 tin** trên một trang khám phá.
- Admin chọn số mục mặc định cho các bảng tin đăng, báo cáo và hộp thư; vẫn có thể điều chỉnh số mục ngay tại bảng.

## Lưu trữ và bảo mật

Ảnh được kiểm tra nội dung, giới hạn 5 MB và 25 triệu điểm ảnh, chuẩn hóa JPEG và gỡ metadata trước khi lưu. Ảnh của tài khoản dùng tên file do máy chủ tạo; đường dẫn ảnh không lấy từ nội dung người dùng nhập. Nếu một ảnh trong lô không hợp lệ, toàn bộ lô bị từ chối trước khi ghi file. Nếu lưu hồ sơ thất bại, ảnh mới được dọn dẹp và ảnh cũ được giữ lại.

Thông tin liên hệ, ảnh và tùy chọn được lưu trong `users.json` dưới định danh đã xác thực, dùng khóa đọc–sửa–ghi chung. Tên hiển thị của tài khoản nội bộ được đồng bộ với SQLite. Các thay đổi hồ sơ giữ nguyên tin yêu thích, quyền sở hữu bài đăng và ghi chú quản trị.

Đổi mật khẩu và đăng xuất mọi thiết bị yêu cầu mật khẩu hiện tại. Máy chủ kiểm tra lại trạng thái và phiên bản phiên ngay trong transaction SQLite; thao tác thành công thu hồi token và xóa các phiên trình duyệt cũ. Giao diện kết thúc phiên hiện tại và đưa về đăng nhập. Nhật ký không ghi mật khẩu hay token.

## API tài khoản nội bộ

| Phương thức và đường dẫn | Chức năng |
|---|---|
| `GET /api/v1/account/settings` | Đọc thông tin cài đặt của chính tài khoản |
| `POST /api/v1/account/settings` | Lưu hồ sơ và tùy chọn |
| `POST /api/v1/account/password` | Đổi mật khẩu hiện tại và thu hồi các phiên cũ |
| `POST /api/v1/account/sessions/revoke` | Thu hồi mọi phiên sau khi xác nhận mật khẩu |

Các endpoint yêu cầu bearer token hợp lệ; không nhận định danh tài khoản đích hoặc vai trò mới từ payload.

## Kiểm tra lại

```powershell
.\venv\Scripts\python.exe -m pytest -q tests/test_account_media.py tests/test_account_settings_api.py tests/test_account_settings_ui.py
.\venv\Scripts\python.exe -m pytest -q -ra
```

Các bài kiểm tra tạo dữ liệu và tài khoản tạm, bao gồm User/Manager/Admin, ảnh hỏng, lỗi lưu hồ sơ, mật khẩu sai, thu hồi phiên và áp dụng tùy chọn vào màn hình thực tế.

Kiểm tra trình duyệt thật, bao gồm F5, cookie, tải ảnh và bố cục tại các chiều rộng màn hình:

```powershell
.\venv\Scripts\python.exe tests\browser_account_settings.py
```

Có thể chỉ định Chrome bằng `--chrome PATH`. Bài kiểm tra tự tạo/dừng các tiến trình fixture, không dùng tài khoản hoặc dữ liệu thật.
