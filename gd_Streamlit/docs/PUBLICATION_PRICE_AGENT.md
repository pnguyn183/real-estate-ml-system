# Agent hỗ trợ admin duyệt bài đăng

**Cập nhật 17/11/2026:** Bảng giá đất Nhà nước được phân tích riêng, không tạo ngưỡng chặn giá thị trường. Gate giá dùng mẫu thị trường độc lập phù hợp; quyết định công khai vẫn thuộc Admin. Xem [Government Land Price](GOVERNMENT_LAND_PRICE.md) về nguồn NQ87, nhập tài liệu, API và những phụ lục chưa xác minh đủ.

Người dùng nhập thông tin căn bán hoặc cho thuê, chọn địa chỉ và bấm **Đăng tin**. Hệ thống nhận yêu cầu ở trạng thái riêng tư, sau đó Agent rà soát ở phía máy chủ. **Mọi bài đăng mới hoặc vừa chỉnh sửa đều chờ admin phê duyệt**. Giá không hợp lý theo nguồn đối chiếu tương thích và đủ dữ kiện sẽ bị chặn công khai; chủ tin thấy lý do để sửa và gửi lại. Các mức tham khảo còn thiếu căn cứ vị trí được chuyển admin xác minh.

## Người đăng tin

Người đăng chỉ cung cấp các thông tin thông thường: tiêu đề, loại hình, bán/cho thuê, giá, diện tích, mô tả, liên hệ, ảnh và địa chỉ. Địa chỉ gồm tỉnh/thành, phường/xã thuộc tỉnh/thành đã chọn, đường, số nhà và số căn/phòng khi cần. Bản đồ giúp kiểm tra vị trí; kết quả tìm địa chỉ là gợi ý và không xác minh quyền sở hữu hay pháp lý.

Không còn yêu cầu người đăng tự chọn đoạn áp dụng bảng giá, mục đích sử dụng đất theo văn bản, nhóm vị trí đối chiếu, chiều rộng/chiều sâu hẻm, số lần rẽ, địa hình hoặc hệ số giá. Đơn giá được máy chủ tính từ giá chào và diện tích. Các dữ kiện vị trí chưa có bằng chứng được đánh dấu cần kiểm tra, không tự điền thành sự thật.

Các expander bổ sung cho phép kê khai cơ sở diện tích, mục đích sử dụng đất, lối vào, đoạn đường và điều kiện vị trí nếu biết. Nút **Kiểm tra giá bất động sản** tra cứu hai nguồn riêng trước khi gửi; thiếu dữ kiện vẫn có thể gửi tin để Admin yêu cầu bổ sung. Kết quả xem trước bị ẩn khi sửa thông tin, không thay giá hoặc trạng thái bài.

Sau khi gửi, chủ tin vẫn xem được bài và trạng thái. Người dùng khác không thấy bài trong trang giới thiệu, tìm kiếm, yêu thích công khai, **Dành cho bạn**, bảng giá mô tả, mẫu định giá hoặc qua đường dẫn ID trực tiếp cho đến khi admin chấp thuận. Dữ liệu cũ trước khi áp dụng tính năng được giữ; lần chỉnh sửa tiếp theo đi qua quy trình duyệt mới.

## Agent xử lý nền

Mỗi bài gửi tạo một công việc có mã dữ kiện, thời điểm nhận và giới hạn **30 giây cho một lượt rà soát**. Hàng chờ được lưu cùng bài đăng để tiếp tục xử lý sau khi dịch vụ khởi động lại. Tính toán không chạy trong khóa ghi danh mục, giúp thao tác gửi bài không phải chờ Agent phân tích xong.

| Trạng thái | Ý nghĩa |
|---|---|
| Đang chờ Agent | Bài đã lưu, chờ một lượt xử lý |
| Agent đang rà soát | Đang đối chiếu dữ kiện và nguồn giá |
| Đã có nhận xét | Admin có thể xem hồ sơ và quyết định |
| Cần kiểm tra thủ công | Lượt rà soát lỗi/quá thời gian; bài vẫn riêng tư, admin xem tài liệu trước khi quyết định |

Báo cáo bao gồm đơn giá, mức/dải giá tham khảo khi có, nguồn và thời hạn hiệu lực, điểm cần kiểm tra, những dữ kiện chưa xác minh và đề xuất của Agent. Giới hạn thời gian tính theo lượt xử lý, không phải cam kết bài sẽ được phê duyệt trong 30 giây.

Agent đang sử dụng bộ quy tắc có thể kiểm tra lại cùng nguồn tham chiếu do admin xác minh. Chưa có mô hình ngôn ngữ tự khảo sát thực địa. Hệ thống không tự khẳng định ngập, sạt lở, quy hoạch, chiều sâu hẻm, chiều rộng lối vào hoặc rủi ro khu vực khi thiếu dữ liệu phù hợp.

## Nguồn giá và cách hiểu nhận xét

Kho nguồn bắt đầu trống; không có giá Nhà nước giả lập. Admin nhập nguồn theo từng tỉnh/thành, đoạn đường và nhóm vị trí; ghi rõ văn bản, điều khoản, đơn vị, thời hạn và xuất xứ. Chỉ nguồn đã xác minh, còn hiệu lực mới tham gia đối chiếu. Xem [cấu trúc CSV/JSON và cách nhập](PUBLICATION_PRICE_REFERENCES.md).

Ngưỡng mặc định **±20%** là quy tắc chặn của website khi đã có mẫu **thị trường** tương thích và đủ số lượng, admin có thể điều chỉnh. Đây không phải giá trần/sàn giao dịch do pháp luật quy định. Chênh lệch bảng giá Nhà nước chỉ tham khảo khi cùng phần đất, diện tích, mục đích và điều kiện vị trí; không tạo chặn giá thị trường. Giá căn hộ, nhà có công trình hoặc tiền thuê cần dữ liệu tương ứng; không lấy giá đất/m² làm giá thuê/m² hoặc trộn kỳ giá ngày/tháng/năm. Chặn giá từ mẫu thị trường đủ căn cứ phải được xử lý trước khi duyệt, bằng cách sửa giá hoặc cập nhật nguồn rồi rà soát lại.

Khi chỉ biết cùng tên đường, Agent có thể trình bày nhiều dòng giá ứng viên để admin xem, nhưng không mặc định nhà mặt tiền và nhà sâu trong hẻm có cùng giá. Những dòng này là tài liệu tham khảo, chưa phải kết luận đã xác định đúng căn/đoạn/nhóm vị trí.

## Admin duyệt bài

1. Mở **Duyệt tin & giá**. Xem tin chờ duyệt, mở hồ sơ để đọc thông tin và quyết định. Có thể tìm theo chủ tin/địa chỉ/mã tin, lọc trạng thái và nhấn **Cập nhật hàng chờ** để lấy kết quả mới.
2. Chọn bài, xem thông tin người đăng, địa chỉ, giá/diện tích, nội dung và vị trí đã lưu. Đọc nhận xét Agent, các điểm cần xác minh và tài liệu nguồn.
3. Chờ Agent kết thúc lượt rà soát. Nếu đã lỗi hoặc thiếu dữ liệu, kiểm tra thủ công trước khi quyết định. Giá hoặc diện tích cốt lõi không hợp lệ phải được sửa trước khi phê duyệt.
4. Nhập lý do từ 10 đến 2.000 ký tự. Chọn **Phê duyệt và hiển thị** sau khi xác nhận đã kiểm tra, yêu cầu chỉnh sửa hoặc **Từ chối tin**. Nếu có chặn giá xác định, cần sửa trước khi duyệt; nhận xét ban đầu vẫn được lưu riêng.

## Lịch sử và đăng trùng

Định danh tài sản của bài mới không phụ thuộc ID hiển thị, tiêu đề hoặc giá. Lịch sử được lưu trong `publication_submissions.sqlite3`, vẫn còn sau khi xóa bài khỏi danh mục. Sửa bài hiện có giữ định danh tài sản và không bị coi là lần đăng mới.

Tin cùng chủ, trùng tỉnh/phường/đường/số nhà và đúng số căn/phòng, loại hình, giao dịch, kỳ thuê sẽ được chuyển admin. Bài căn hộ thiếu số căn chỉ được đánh dấu chưa đủ nhận diện, không kết luận cả tòa nhà là trùng. Không tự gộp căn có số phòng khác nhau hay chỉ giống số điện thoại/tiêu đề.

Admin xem bảng thông tin bài cũ và bài mới, bằng chứng khớp, thay đổi giá/diện tích và nội dung gốc. Muốn cho phép đăng lại phải xác nhận riêng và ghi lý do; nếu bằng chứng thay đổi, xác nhận cũ bị xóa để kiểm tra lại. Lịch sử quyết định có tìm kiếm, phân trang và xuất CSV.

Tham khảo [các nền tảng đã nghiên cứu và cách áp dụng](VALUATION_RESEARCH.md). Chưa có API kết nối trực tiếp với dữ liệu riêng của các trang định giá; nguồn đối chiếu trong hệ thống phải được admin nhập và xác minh.

Khi tin hoặc nguồn/chính sách thay đổi, quyết định dựa trên dấu dữ kiện cũ không được áp dụng. Hệ thống yêu cầu xem kết quả cập nhật rồi xác nhận lại. Mỗi quyết định lưu người thực hiện, lý do, thời gian và phiên bản nguồn; hai phiên duyệt đồng thời chỉ ghi nhận một quyết định.

## Kiểm tra

```powershell
.\venv\Scripts\python.exe -m pytest tests/test_publication_price_review.py tests/test_publication_reference_store.py tests/test_publication_service.py tests/test_publication_background_review.py tests/test_publication_duplicate_history.py tests/test_publication_visibility.py tests/test_publication_price_ui.py tests/test_publication_editor_integration.py tests/test_publication_duplicate_integration.py -q
```

Kiểm thử sử dụng tài khoản, giá minh họa và thư mục tạm, không gửi email hoặc thay dữ liệu thật. Kiểm thử xác nhận chặn giá đủ căn cứ không thể bị bỏ qua khi duyệt; đối chiếu sơ bộ không biến thành kết luận sai. Tin trùng cần xác nhận riêng, lịch sử mới buộc xem lại và bài chỉ công khai sau quyết định hợp lệ của admin.
