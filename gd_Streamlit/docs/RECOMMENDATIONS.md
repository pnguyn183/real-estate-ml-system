# Gợi ý bất động sản theo hồ sơ

Thành viên User và Manager có mục **Dành cho bạn** trong sidebar. Trang chủ hiển thị tối đa 3 gợi ý, trang riêng hiển thị tối đa 9 tin, mỗi tin có lý do phù hợp, nút xem chi tiết, lưu và liên hệ như danh mục hiện có.

Khối **Thông tin phù hợp với bạn** bổ sung nội dung theo nhu cầu mua, thuê, đăng bán, đăng cho thuê, đầu tư hoặc tìm hiểu thị trường. Khi người dùng chọn nhóm bán/thuê thủ công, thông tin theo nhóm đang chọn. Khối này hiển thị số tin khớp tiêu chí, giá chào thấp nhất/trung vị/cao nhất, diện tích trung vị và số tin theo loại hình. Giá bán là tổng giá VNĐ; giá thuê được tách riêng theo VNĐ/tháng, không trộn vào một mức giá chung.

Thống kê dùng toàn bộ tin đủ điều kiện trong lượt quét, kể cả tin vượt giới hạn 3/9 thẻ đang hiển thị. Đây là mẫu tin đã lọc theo khu vực, nhu cầu, ngân sách và loại hình; không phải giá giao dịch hay thống kê toàn thị trường. Số liệu đếm tin đăng, chưa xác minh mỗi tin tương ứng một bất động sản khác nhau. Tin có đủ tọa độ trong bán kính và tin chỉ khớp khu vực được đếm riêng. Tin thuê cũ chưa ghi kỳ giá có ghi chú ngay trong phần tóm tắt. Không có dữ liệu phù hợp thì không tự tạo mức giá tham khảo.

## Thiết lập

1. Cập nhật **Hồ sơ cá nhân → Hồ sơ**: tỉnh/thành phố và nhu cầu sử dụng.
2. Từ mục Dành cho bạn, chọn **Cập nhật khu vực và nhu cầu** để mở thẳng **Cài đặt tài khoản → Tùy chọn**.
3. Trong **Khu vực và nhu cầu gợi ý**, nhập quận/huyện, địa chỉ hoặc đường quan tâm, loại bất động sản, ngân sách và bán kính; chọn **Lưu nhu cầu gợi ý**.
4. Muốn xem khoảng cách theo km, chọn **Tra cứu vị trí theo địa chỉ**, tự chọn một kết quả địa chỉ cụ thể và bấm **Dùng vị trí đã chọn**, sau đó lưu. Chỉ thao tác tra cứu này mới gửi địa chỉ, quận/huyện và tỉnh/thành tới dịch vụ bản đồ Photon; không gửi email, số điện thoại hay giới thiệu cá nhân.

Không cần bật định vị thiết bị. Có thể chọn **Chỉ dùng khu vực, bỏ vị trí cụ thể** và tiếp tục gợi ý theo quận hoặc tỉnh/thành. Đổi địa chỉ/quận trong biểu mẫu sẽ xóa điểm đã chọn. Đổi tỉnh/thành ở hồ sơ cũng xóa tọa độ cũ để tránh gợi ý từ vị trí trước; cần kiểm tra lại địa chỉ và quận còn lưu.

## Cách chọn tin

- Nhu cầu **mua/đầu tư/đăng bán** tự chọn tin bán; **tìm thuê/đăng cho thuê** tự chọn tin thuê theo tháng. Người đăng bán hoặc cho thuê được ghi rõ đây là tin tham khảo thị trường khu vực. Nhu cầu tìm hiểu thị trường hoặc chưa cập nhật có thể xem cả hai, với ghi chú cần làm rõ nhu cầu. Có thể đổi nhóm tin thủ công trong tùy chọn.
- Loại bất động sản và ngân sách là điều kiện lọc khi được đặt. Ngân sách là giá tổng VNĐ cho tin bán hoặc giá VNĐ/tháng cho tin thuê. UI dùng 0 để không đặt giới hạn. Không dùng kỳ thuê ngày hoặc năm để thay cho giá tháng; tin thuê nội bộ cũ chưa ghi kỳ được gắn ghi chú cần xác minh.
- Khi cả điểm đã chọn và tin đăng có tọa độ hợp lệ, hệ thống tính khoảng cách đường chim bay và chỉ giữ tin trong bán kính. Bán kính mặc định 10 km, có thể chọn từ 1 đến 100 km. Không phải thời gian hay khoảng cách lái xe.
- Khi thiếu tọa độ, chỉ đối chiếu quận/huyện và tỉnh/thành bằng văn bản; nhãn **Cùng quận/huyện** hoặc **Cùng tỉnh/thành phố** thay cho số km. Các tin này không được khẳng định nằm trong bán kính, kể cả khi xuất hiện bên cạnh tin có khoảng cách cụ thể.
- Ưu tiên tin có khoảng cách tính được, sau đó độ gần, mức khớp tiêu chí và độ mới; ID giúp giữ thứ tự ổn định khi dữ liệu không đổi. Điểm quy tắc không phải xác suất hay xác nhận chất lượng tin.
- Bỏ tin của chính người xem, tin giả lập, tin đã ẩn/đóng/xóa, tin sai số liệu và các ID có dữ liệu mâu thuẫn. Không tự mở rộng sang thành phố khác, vượt ngân sách hoặc bỏ tiêu chí khi thiếu kết quả.

Nếu chưa có khu vực hoặc chưa có tin phù hợp, giao diện hướng dẫn cập nhật hồ sơ. Các dự án tiêu biểu chung vẫn nằm ở phần riêng trên trang chủ; không được gắn nhãn cá nhân hóa thay cho kết quả trống.

## Dữ liệu và giới hạn

Tùy chọn nằm tại trường `recommendation_preferences` trong hồ sơ tài khoản của `users.json`. Thay đổi hồ sơ hoặc tùy chọn hiển thị khác giữ nguyên tiêu chí gợi ý. API cài đặt chỉ đọc/ghi hồ sơ của danh tính đã đăng nhập; hồ sơ quản trị tài khoản không trả địa chỉ quan tâm hoặc tọa độ này. Không đưa vị trí hoặc ngân sách cá nhân vào URL.

Gợi ý tính lại phía máy chủ từ danh mục và hồ sơ hiện tại khi trang chạy lại, không cần Gmail, mô hình ngôn ngữ hoặc dịch vụ định vị tự động. Lượt quét giới hạn 10.000 bản ghi và có ghi chú nếu dữ liệu bị giới hạn. Chuẩn hóa địa danh hỗ trợ các cách viết thông dụng, không phải mô hình ranh giới hành chính; dữ liệu sai địa chỉ hoặc tọa độ vẫn cần được sửa tại nguồn.

## Lỗi khi lưu nhu cầu

Nếu bấm **Lưu nhu cầu gợi ý** và thấy `Not Found` / HTTP 404, yêu cầu đã tới một API chưa có đường dẫn `/api/v1/account/settings`, thường do API đang chạy mã cũ hoặc địa chỉ dịch vụ bị cấu hình sai. Đây khác với trạng thái chưa có tin phù hợp.

Với máy cá nhân: dừng terminal đang chạy bằng `Ctrl+C`, mở PowerShell tại thư mục dự án và chạy lại `venv\Scripts\python.exe run_local.py`. Phiên bản trình chạy mới kiểm tra API hỗ trợ lưu cài đặt trước khi mở giao diện và tự tải lại API do nó tạo khi mã Python thay đổi. Không tự dừng hoặc thay thế dịch vụ khác trên cổng 8000.

Nếu có `VALUATION_API_URL` trong terminal hoặc `.env`, địa chỉ đó phải trỏ tới API HomeNest, không phải trang Streamlit hay API dự đoán của pipeline. URL local mặc định vẫn tự khởi động API; dùng `--external-api` nếu cố ý dùng API đã chạy riêng. URL máy chủ/cổng khác hoặc có tiền tố proxy vẫn dùng API riêng. Nếu dùng proxy, giữ tiền tố proxy; phần `/api/v1` ở cuối được chuẩn hóa để không bị lặp. Cập nhật API riêng trước khi chạy giao diện mới.

Thông tin đang nhập được giữ khi API báo lỗi. Sau khi API được cập nhật, có thể bấm lưu lại; chỉ có thông báo thành công khi máy chủ xác nhận đã lưu. Không chuyển sang ghi hồ sơ trực tiếp hoặc bỏ qua xác thực khi API lỗi.

## Kiểm tra

```powershell
.\venv\Scripts\python.exe -m pytest tests/test_recommendation_engine.py tests/test_recommendation_insights.py tests/test_personalized_information.py tests/test_recommendation_preferences.py tests/test_recommendation_ui.py tests/test_recommendation_integration.py -q
.\venv\Scripts\python.exe tests/browser_recommendations.py
```

Kiểm thử dùng dữ liệu và tài khoản tạm, không gọi geocoder hoặc SMTP thật. Luồng trình duyệt kiểm tra bố cục 1440/768/390/320 px, xem chi tiết, lưu tin, lưu tiêu chí qua API và thay đổi kết quả. Ảnh lưu tại `.ui-review/recommendations-*`.
