# Nguồn giá phục vụ rà soát trước khi đăng tin

**Cập nhật 17/11/2026:** Gate đăng tin chỉ dùng mẫu thị trường phù hợp. Bảng giá Nhà nước là kết quả hành chính riêng, không phải trần thị trường và không tự chặn công khai. Luồng tài liệu PDF/XLSX/CSV, phiên bản và tra cứu mới: [Government Land Price](GOVERNMENT_LAND_PRICE.md). Schema cũ bên dưới vẫn hỗ trợ, không tự trở thành bộ tài liệu mới đã xác minh đầy đủ.

Kho tham chiếu bắt đầu trống. Ứng dụng không tạo sẵn giá Nhà nước hoặc tự biến kết quả tìm kiếm thành đơn giá đã xác minh. Admin nhập CSV/JSON và xác nhận đã đối chiếu giá, đơn vị, vị trí và văn bản gốc; chỉ dữ liệu được xác nhận, đang bật và còn hiệu lực mới được Agent dùng trong nhận xét hỗ trợ admin. Mọi bài đăng vẫn chờ admin phê duyệt, kể cả khi mức giá trong ngưỡng tham chiếu.

## Phân biệt nguồn

- `government_land`: giá đất/m² theo văn bản cơ quan nhà nước. Dòng nhập dùng `property_type=Đất nền`, `area_basis=land`, `transaction=sale`, `price_period=total`. Việc đối chiếu là quy tắc của nền tảng, không phải kết luận về giá trần giao dịch theo pháp luật.
- `market`: quan sát giá chào đã được admin xác minh. Mỗi dòng giữ rõ loại bất động sản, cơ sở diện tích, giao dịch bán/thuê, kỳ giá, thời điểm quan sát, mã tin và định danh người đăng. Các tin của cùng một người hoặc cùng một tin không tạo thêm mẫu độc lập.

Ngưỡng mặc định là ±20%; admin có thể điều chỉnh. Giá vượt ngưỡng theo các **mẫu thị trường** tương thích đã được xác minh sẽ bị chặn công khai, yêu cầu chỉnh sửa hoặc cập nhật nguồn trước khi duyệt. Đối chiếu sơ bộ và dữ liệu không đủ được ghi rõ để admin kiểm tra. Mặc định nguồn thị trường được xem xét trong 90 ngày và cần ít nhất 3 mẫu độc lập. Giá bán và thuê cũng như diện tích đất và diện tích sàn không được thay thế lẫn nhau.

## Cấu trúc dữ liệu

Tải mẫu CSV tại khu quản trị để có đủ cột, hoặc nhập một mảng đối tượng JSON. Tệp UTF-8 tối đa 2 MB, mỗi lần tối đa 1.000 dòng.

| Nhóm | Trường |
|---|---|
| Vị trí | `province`, `ward`, `street`, `segment_from`, `segment_to`, `land_use`, `property_type`, `access_type` |
| Cơ sở giá | `price_vnd_per_m2`, `area_basis`, `transaction`, `price_period` |
| Nguồn Nhà nước | `document_number`, `source_clause`, `source_url`, `effective_from`, tùy chọn `effective_to` |
| Nguồn thị trường | `observed_at`, `listing_id`, `owner_id`, `source_url` |
| Điều kiện vị trí | `position_code`, `terrain`, `road_surface`, các cận chiều rộng hẻm, chiều sâu và số ngã rẽ |
| Yếu tố bất lợi | `adverse_factors`, mảng mã điều kiện đã xác minh |

Hai đầu đoạn đường phải được nhập rõ. Với nguồn áp dụng trọn đường, nhập `Trọn đường` ở cả `segment_from` và `segment_to`; bỏ trống không có nghĩa là nguồn áp dụng cho mọi đoạn đường.

`access_type` là `frontage` hoặc `alley`; `area_basis` là `land` hoặc `floor`; `price_period` là `total`, `month`, `day` hoặc `year`. `terrain` dùng `flat`, `slope`, `low_lying`; `road_surface` dùng `paved`, `unpaved`. Không điền tùy ý một hệ số giảm giá chỉ dựa vào tên đường hoặc mô tả tự do.

Cận dưới chiều rộng/chiều sâu được tính bao gồm, cận trên không bao gồm: ví dụ `[3,5)` là từ 3 m đến dưới 5 m. Cận số ngã rẽ tính bao gồm cả hai đầu. Đơn giá trong dòng phải là giá đã được đối chiếu đúng điều kiện; kho dữ liệu không tự áp hệ số địa phương cho tỉnh/thành khác.

Các cột `source_verified`, `verified_by`, `verified_at`, `active`, `version` do máy chủ quản lý và bị từ chối nếu xuất hiện trong tệp tải lên. Xác nhận nguồn trong giao diện không phải việc ứng dụng tự tải và xác minh nội dung trang web.

## Đối chiếu văn bản chính thức

[Công báo TP.HCM – Nghị quyết 87/2025/NQ-HĐND](https://congbao.hochiminhcity.gov.vn/cong-bao/van-ban/nghi-quyet/so/87-2025-nq-hdnd/ngay/26-12-2025/48983) ghi nhận hiệu lực từ 01/01/2026. Phần đầu PDF đã đọc có quy định vị trí tại Điều 4, giá theo vị trí tại Điều 6 và giải thích cách đo tại Phụ lục I. Chiều sâu phải theo quy định/lối đi thực tế; chiều rộng xét đoạn hẹp nhất phải qua, không thay bằng khoảng cách đường chim bay. Chưa đối chiếu đủ các phần phụ lục giá; xem phạm vi và bằng chứng tải trong tài liệu Government Land Price.

Các quy định này chỉ là ví dụ về việc phải chọn đúng văn bản địa phương; ứng dụng không mặc định sao chép hệ số TP.HCM sang nơi khác. Khi văn bản điều chỉnh, admin nhập phiên bản mới hoặc tắt nguồn hết phù hợp. Ngày hết hiệu lực và tình trạng bật nguồn được kiểm tra mỗi lần lấy dữ liệu.

## Lưu trữ và kiểm tra

Nguồn, chính sách, phiên bản và nhật ký nằm trong `publication_references.sqlite3` tại thư mục dữ liệu HomeNest. Mỗi lượt nhập được kiểm tra toàn bộ trước khi ghi; một dòng sai không làm cập nhật một phần lô dữ liệu. Thay thế lô tắt các dòng cũ nhưng vẫn giữ lịch sử. Kho không truy cập mạng khi nhập hoặc đọc nguồn.

```powershell
.\venv\Scripts\python.exe -m pytest tests/test_publication_reference_store.py -q
```

Kiểm thử dùng đường dẫn SQLite tạm và giá minh họa, không sửa nguồn thực tế hoặc gửi dữ liệu ra ngoài.
