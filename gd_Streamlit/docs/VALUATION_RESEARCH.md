# Căn cứ cải thiện rà soát giá và đăng trùng

Ngày đối chiếu: 05/11/2026. Các nguồn bên dưới được dùng để tham khảo cách thiết kế sản phẩm. HomeNest không có kết nối API hay quyền truy cập kho dữ liệu định giá riêng của các đơn vị này.

## Nguồn tham khảo

- [Công cụ định giá OneHousing](https://onehousing.vn/cong-cu/dinh-gia): trình bày các yếu tố vị trí, đặc điểm tài sản, bất động sản tương tự, tiện ích và thời điểm. Áp dụng trong HomeNest bằng việc giữ rõ loại hình, địa chỉ, đơn vị giá, nguồn và điều kiện so sánh; dữ kiện chưa biết không được tự suy thành đã xác minh.
- [Lịch sử giá Batdongsan.com.vn](https://wiki.batdongsan.com.vn/tin-tuc/xem-lich-su-gia-de-dang-voi-tinh-nang-moi-tren-batdongsan.com.vn-783040): tách giá theo địa bàn, loại hình và nhu cầu mua bán/cho thuê. HomeNest kiểm tra riêng kỳ thuê, ngày quan sát, độ mới, mẫu độc lập và xuất xứ, thay vì gộp các loại giá.
- [Quy định đăng tin Batdongsan.com.vn](https://trogiup.batdongsan.com.vn/docs/quy-dinh-dang-tin-bat-dong-san): nhận diện bất động sản cụ thể qua vị trí và thông tin tài sản, yêu cầu nội dung nhất quán. HomeNest dùng địa chỉ có số nhà và đúng số căn/phòng để đối chiếu lịch sử của cùng tài khoản; chỉ giống tiêu đề, số điện thoại hay tên đường chưa đủ để kết luận đăng trùng.
- [Bản đồ nhà đất Batdongsan.com.vn](https://trogiup.batdongsan.com.vn/docs/tinh-nang-ban-do-nha-dat): vị trí do người đăng cung cấp hỗ trợ xem tin trên bản đồ. Trong HomeNest, kết quả tra cứu bản đồ luôn được ghi rõ là gần đúng; đổi địa chỉ sẽ xóa ghim cũ.

## Áp dụng trong hệ thống

1. Người dùng nhập thông tin thông thường và địa chỉ, rồi gửi tin. Agent xử lý nền trong giới hạn 30 giây mỗi lượt, bài vẫn riêng tư.
2. Đơn giá được tính ở máy chủ. Ngưỡng ±20% mặc định là quy tắc của website, admin có thể điều chỉnh. Giá không hợp lý theo nguồn tương thích, đã xác minh và đủ dữ kiện sẽ bị chặn công khai. Admin không được bỏ qua chặn giá bằng thao tác phê duyệt.
3. Khi thiếu dữ kiện xác định đúng vị trí hoặc thiếu nguồn so sánh tương thích, Agent nêu rõ phần chưa biết và chuyển admin kiểm tra. Giá đất, giá nhà có công trình và giá thuê không được sử dụng thay nhau. Nhiều nhóm vị trí trên một tuyến đường được giữ thành các dòng riêng, không lấy trung bình để gán cho căn trong hẻm.
4. Tin đăng lại của cùng tài khoản được giữ chờ admin, kèm ảnh chụp thông tin bài gốc, bằng chứng nhận diện và so sánh giá/diện tích. Một căn hộ khác số căn/phòng được xem là tài sản khác. Sửa tin hiện có vẫn giữ định danh tài sản và không bị coi là lần đăng mới.
5. Quyết định của admin lưu lý do, người thực hiện, thời gian và dấu dữ liệu đã xem. Nguồn giá, bài đăng hoặc bằng chứng trùng thay đổi thì cần xem lại trước khi xác nhận.

## Dữ liệu vận hành

Nguồn thực tế cần được admin nhập và xác minh theo [hướng dẫn CSV/JSON](PUBLICATION_PRICE_REFERENCES.md). Các trang tham khảo không được tự biến thành mẫu giá chỉ bằng cách đọc tiêu đề hay đoạn trích tìm kiếm. Những ví dụ giá trong kiểm thử chỉ tồn tại ở thư mục tạm, không phải giá thị trường thật.

Lịch sử nhận diện bài đăng nằm trong `publication_submissions.sqlite3` ở thư mục dữ liệu. Lưu cùng bản sao lưu tài khoản và danh mục; không đưa vào Git hoặc Docker image. Việc xóa bài khỏi danh mục không xóa dấu nhận diện lịch sử cần cho xử lý đăng trùng.
