# Danh mục địa chỉ Việt Nam

`vn_administrative_units.json` là danh mục tên và mã 34 đơn vị cấp tỉnh, 3.321 đơn vị cấp xã dùng cho bộ chọn địa chỉ. Ứng dụng đọc hoàn toàn ngoại tuyến; tọa độ không nằm trong danh mục và không được suy ra từ mã hành chính.

Nguồn gốc chính thức: [Danh mục hành chính Cục Thống kê](https://danhmuchanhchinh.nso.gov.vn/), [danh sách văn bản cập nhật](https://danhmuchanhchinh.nso.gov.vn/NghiDinh.aspx), và [Quyết định 19/2025/QĐ-TTg](https://vanban.chinhphu.vn/?pageid=27160&docid=214409) có hiệu lực 01/07/2025.

Bản số hóa được trích từ [Vietnamese Provinces Database v5.2.0](https://github.com/thanglequoc/vietnamese-provinces-database/tree/v5.2.0/json) của Thang Le Quoc, giấy phép MIT tại `vn_administrative_units.LICENSE.txt`. Giữ lại tên đầy đủ, mã tỉnh và quan hệ tỉnh–phường/xã; bỏ các trường dịch tiếng Anh, mã bưu điện, tọa độ và dữ liệu bổ sung. Phiên bản này cập nhật đến ngày 20/09/2026, bao gồm các thay đổi năm 2026 được danh mục NSO liệt kê về Đồng Nai, Quảng Ninh và Bắc Ninh. Metadata JSON lưu URL, phiên bản, Git blob và SHA-256 của tệp nguồn để đối chiếu.

Nguồn NSO không truy cập được trực tiếp từ môi trường tải dữ liệu trong phiên triển khai; đã kiểm tra văn bản cập nhật qua trang chính thức và lấy bản số hóa MIT đã đánh phiên bản. Danh mục không tự cập nhật khi ứng dụng chạy. Khi cơ quan ban hành thay đổi, cần đối chiếu nguồn NSO và thay phiên bản dữ liệu, đồng thời cập nhật kiểm thử số lượng nếu có thay đổi thực tế.
