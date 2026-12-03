# Kiểm duyệt tin đăng hợp nhất

Cập nhật ngày 11/11/2026.

Mở **Admin → Duyệt & rà soát → Rà soát tin đăng**. Hai màn cũ “Tin trùng &
mâu thuẫn” và “Đối chiếu từng cặp tin” được thay bằng một hàng đợi và một hồ sơ
nhóm. Liên kết cũ `?view=duplicates` tự chuyển về `?view=integrity`.

## Cách xử lý

1. Agent tự theo dõi danh mục, tạo nhóm tin nghi trùng hoặc có mâu thuẫn.
   Hàng đợi hiển thị trạng thái xử lý và cập nhật khi có kết quả mới.
2. Mở một nhóm. Các tin được đặt cạnh nhau; nhóm nhiều tin có bộ chọn cặp và
   nút chuyển cặp. Thông tin, ảnh khả dụng, bằng chứng danh tính, độ chênh giá,
   biểu đồ và nguồn so sánh nằm trong cùng hồ sơ.
3. Xem các mâu thuẫn của cả nhóm, chọn hành động và ghi lý do ở **Quyết định
   của admin**. Một lần lưu áp dụng cho nhóm và hiển thị thống nhất khi chuyển
   cặp; không có form kết luận độc lập cho từng cặp.

Nháp được giữ khi chỉ chuyển cặp. Khi nguồn hoặc bằng chứng đổi, hệ thống yêu
cầu xem lại phiên bản mới trước khi ghi quyết định. Lịch sử cũ được giữ để
tham khảo; endpoint ghi kết luận từng cặp trước đây trả về HTTP 410 và chỉ ra
endpoint kết luận nhóm hiện hành.

## Nguồn giá và phạm vi

Nguồn HomeNest, pipeline và nguồn kết hợp có báo cáo riêng. Tệp giá tham chiếu
được nhập vào nguồn đang chọn, có phiên bản để phát hiện khi kết luận đã cũ.
Mẫu giá phải độc lập với cả nhóm tài sản đang đối chiếu; hai bản đăng lại của
cùng một căn không được dùng làm hai bằng chứng giá độc lập.

Giá chào, diện tích đất/diện tích sàn, nhu cầu bán/thuê và kỳ thuê cần được
đọc cùng nhau. Khi thiếu thông tin hoặc thiếu mẫu độc lập, hồ sơ nêu giới hạn
thay vì tự xác nhận một tin sai.

## Thử bộ dữ liệu mẫu

Trong màn hình trên, chọn nguồn **Bộ tình huống kiểm thử**. Agent phân tích bộ
dữ liệu riêng, cùng giao diện và các thao tác như dữ liệu thật. Chọn tình
huống để xem bối cảnh, các mã tin, kết quả kỳ vọng, kết quả quan sát và những
bước cần xác minh.

Các tình huống gồm bản đăng giống nhau, môi giới đăng lại, cập nhật giá, nhóm
nhiều bản đăng, cùng tòa nhưng khác căn, bán và thuê cùng tài sản, kỳ thuê
khác nhau, diện tích đất/sàn, chênh giá/diện tích, thiếu thông tin và các dấu
hiệu ảnh/nội dung có thể gây nhầm lẫn. Ca không nên gom nhóm cũng có thể xem
để kiểm tra khả năng tránh báo trùng sai.

File dữ liệu và bảng kỳ vọng nằm trong `runtime/review-test/`; cấu trúc và
từng tình huống được giải thích tại [Dữ liệu mẫu kiểm duyệt](REVIEW_SAMPLE_DATA.md).
Chạy lại `scripts/create_review_samples.py` khi cần tạo một bộ riêng. Không
cần thay `properties.json` thật để thử nguồn mẫu.

Dữ liệu này là hư cấu với nội dung, quy mô và mức giá mô phỏng để thử nghiệp
vụ; không phải tin bán thực hay giá thị trường đã được xác minh. Các bản ghi
được gắn nhãn riêng, giữ riêng tư và luôn loại khỏi huấn luyện, kể cả khi
admin chọn một hành động cho phép sử dụng tin thật tương ứng.

## Theo dõi và lưu trữ

Monitor quét danh mục tự động mỗi 15 giây khi API hoạt động. Giao diện theo
dõi kết quả mỗi 3 giây; tiến độ không làm tải lại toàn bộ form khi bằng chứng
chưa đổi. Quét tay có thể dùng **Quét lại ngay**.

`listing_integrity.sqlite3` giữ bản chụp bằng chứng, trạng thái nhóm và audit
quyết định. Nguồn mẫu được tách khỏi catalog/pipeline/combined; quyết định ở
một nguồn không được dùng để xử lý hoặc mở huấn luyện cho nguồn khác.

## Kiểm chứng

Gói được tạo gồm **63 bản ghi và 26 tình huống**, có 17 nhóm cần kiểm tra.
Đối chiếu detector thực đạt **26/26 kỳ vọng**. Mã tình huống là chỉ dẫn kiểm
thử; phần kết quả trong giao diện đọc từ lượt quét hiện tại, không tự điền
quyết định của admin theo bảng kỳ vọng.

`tests/browser_unified_review.py` kiểm tra bằng Chrome với dịch vụ và dữ liệu
tạm: một menu, chuyển liên kết cũ, xem giá/nguồn trong hồ sơ, giữ nháp khi
chuyển cặp, ghi một audit mẫu, xem ca không trùng và quay về nguồn thật.
Sáu trạng thái được kiểm tra ở 1440, 768, 390 và 320 px, tổng 24 lượt kiểm tra
viewport; JSON/SQLite/cấu hình của project được đối chiếu hash trước/sau.
Ảnh chụp và báo cáo nằm trong `.ui-review/unified-review/`.

Để kiểm tra lại gói mẫu mà không ghi lại dữ liệu:

```powershell
.\.venv\Scripts\python.exe scripts/create_review_samples.py --check
```

Lượt kiểm thử hồi quy đầy đủ ngày 11/11/2026 đạt **1.605 test và 1.825 subtest**,
không có test thất bại. Có 9 cảnh báo deprecation từ các API/thư viện cũ.
Kiểm tra import API và khởi động trang Streamlit cũng đạt. Báo cáo pytest nằm
tại `.ui-review/unified-review/python-tests.xml`.
