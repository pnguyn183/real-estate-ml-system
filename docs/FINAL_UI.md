# Giao diện hoàn thiện HomeNest

Cập nhật ngày 11/11/2026. Quy trình kiểm duyệt và nguồn mẫu mới được mô tả trong [Kiểm duyệt tin đăng hợp nhất](UNIFIED_LISTING_REVIEW.md).
Phần dưới đây là báo cáo lịch sử của giao diện tại ngày cập nhật; giao diện React được loại bỏ sau đó và các dự đoán ML nay dùng Streamlit.

Các trang Streamlit dùng chung màu nền kem, chữ nâu, điểm nhấn cam, kiểu nút,
thẻ nội dung và bố cục co giãn trên điện thoại. Trang giới thiệu, diễn đàn,
khôi phục mật khẩu, định giá, gợi ý, tài khoản và các màn quản trị dùng cùng
các biến màu trong `assets/style.css`. Giao diện React dùng thương hiệu
HomeNest, nhãn tiếng Việt và bảng màu tương ứng.

## Admin

- **Tổng quan:** hiển thị số tin đăng, tài khoản User và yêu cầu hỗ trợ; tách
  hai lối vào rõ ràng cho rà soát tin và duyệt tin.
- **Duyệt & rà soát → Rà soát tin đăng:** kiểm tra nhóm tin có thể trùng hoặc
  thông tin chưa khớp; agent luôn bật tại backend,
  kiểm tra danh mục mỗi 15 giây. Dữ liệu/policy/ngày quét chưa đổi thì tái sử
  dụng kết quả thành công; lỗi tạm thời được chạy lại. Không có công tắc tắt.
  Quét và kết quả tự cập nhật, vẫn có nút quét lại ngay.
  Bấm hàng để mở hồ sơ nhóm, đối chiếu từng cặp, xem giá và nguồn độc lập,
  rồi lưu một kết luận ngay bên dưới. Đồ thị được tạo từ hồ sơ đang xử lý;
  không còn một menu hay kho kết luận từng cặp riêng.
- **Duyệt tin & giá:** hàng chờ và trạng thái kiểm tra tự động hiển thị trước
  cấu hình nâng cao; có chuyển bài trước/sau. Dữ kiện đã xác minh có thao tác
  lưu và chạy lại Agent cùng lúc. Các xác nhận cần thiết trước phê duyệt vẫn
  được giữ; hệ thống nêu rõ điều kiện còn thiếu.

Monitor được khởi động/dừng cùng lifespan API, không phụ thuộc việc admin có
mở trang hay không. Agent chỉ ghi bằng chứng và trạng thái rà soát, không tự
xóa hoặc hợp nhất tin gốc. Kết luận của admin được giữ nếu bằng chứng vẫn còn
phù hợp sau lần quét mới.

## Người dùng

- **Dành cho bạn:** sửa và lưu nhu cầu ngay tại trang, thấy lý do gợi ý chính,
  tải thêm kết quả khi cần.
- **Phân tích & định giá:** kết quả cập nhật theo đầu vào, công cụ quản lý và
  định giá hàng loạt nằm sau khu vực kết quả.
- **Vị trí vi mô:** định giá/so sánh có báo cáo tải xuống.
- **Tiện ích:** mở trực tiếp cả gợi ý cá nhân và định giá theo vị trí vi mô.

## Dữ liệu vận hành

Theo yêu cầu kiểm thử mới, admin có thể chọn nguồn **Bộ tình huống kiểm thử**
ngay trong cùng màn hình. Dữ liệu mẫu có kỳ vọng và nhãn riêng, không trộn vào
danh mục thật. Bản cài mới
không tự sinh tin đăng, hồ sơ, tin nhắn hay bài diễn đàn. File dữ liệu đã tồn
tại được giữ nguyên. Nguồn kiểm thử chỉ có trong workspace admin được xác
thực, tách khỏi tin công khai và các luồng gợi ý/huấn luyện của hệ thống.

## Kiểm tra

`tests/test_integrity_automation.py` kiểm tra monitor, vòng đời API, tái sử dụng
lượt quét, tự phục hồi lỗi và chạy nền khi chưa mở trang admin.
`tests/test_integrity_snapshot_freshness.py` kiểm tra quét lại qua ngày và khi
nguồn thay đổi mà bằng chứng phân tích không đổi.

`tests/browser_final_ui.py` mở các trang admin/thành viên bằng Chrome ở các
chiều rộng 1440, 768, 390 và 320 px; kiểm tra lỗi giao diện, tràn ngang và trạng
thái luôn bật. Khi thêm tin từ phiên khác, trang đang mở tự nhận kết quả quét
mới mà không cần bấm cập nhật. Bài kiểm tra còn kiểm tra nhãn vai trò không bị
cắt và chú thích không bị giảm độ rõ bởi opacity của phần tử cha. Bài kiểm tra
dùng tài khoản, dữ liệu và tiến trình tạm; đối chiếu hash dữ liệu thật
trước/sau. Ảnh chụp và kết quả nằm ở `.ui-review/final/`.

Kết quả ngày 10/11/2026: toàn bộ bộ pytest đạt **1.527 test và 1.820 subtest**,
không có test thất bại; có 9 cảnh báo deprecation từ các thư viện/API cũ.
Các thay đổi cuối về watcher, trạng thái admin và bố cục gợi ý được chạy lại
bằng các bộ kiểm tra tương ứng. React đã qua lint, kiểm tra TypeScript,
production build và kiểm tra trình duyệt cho dữ liệu thập phân.
Lượt Chrome cuối đạt **19 màn/trạng thái ở 4 kích thước, tổng 76 lượt kiểm tra
viewport**; bao gồm cập nhật tin từ phiên khác, độ rõ chú thích và header.
