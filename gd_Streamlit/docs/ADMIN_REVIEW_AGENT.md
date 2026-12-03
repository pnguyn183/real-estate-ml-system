# Kiểm duyệt tin đăng cho admin

Từ ngày 11/11/2026, phát hiện nhóm tin trùng, đối chiếu từng cặp và ghi kết luận được hợp nhất tại **Duyệt & rà soát → Rà soát tin đăng**. Trang tổng quan hiển thị số nhóm cần xem và mở trực tiếp hàng đợi. Xem [hướng dẫn hợp nhất và dữ liệu mẫu](UNIFIED_LISTING_REVIEW.md).

Trang tổng quan hiển thị số nhóm cần xem và nút mở hàng đợi rà soát. Tiến độ, bằng chứng và quyết định được xem trong hồ sơ; nhóm **Yêu cầu xác minh** hoặc **Kiểm tra thủ công** vẫn nằm trong hàng đợi. Khi bằng chứng thay đổi, quyết định trước chỉ còn là lịch sử.

Màn hình có tìm kiếm, bộ lọc trạng thái/độ tin cậy/mâu thuẫn và phân trang nhóm. Trong hồ sơ, chọn cặp để đối chiếu hai tin, biểu đồ giá và nguồn độc lập; chuyển cặp không tạo hồ sơ hay nháp quyết định khác. Form kết luận nằm ngay dưới bằng chứng và áp dụng cho cả nhóm. **Quét lại ngay** yêu cầu một lượt phân tích mới. Bằng chứng và nguồn so sánh được chụp theo lượt quét; lịch sử quyết định nhóm nằm trong SQLite.

Giao diện vận hành dùng tin thật trong danh mục và các nguồn được admin nạp. Đồ thị bằng chứng của hồ sơ được tạo từ chính các tin đang đối chiếu.

## Luồng xử lý

### Cách đọc và xử lý một trường hợp

1. **Hàng đợi:** xem mức cần chú ý, cặp mã tin, vấn đề chính và trạng thái xử lý. Có thể tìm theo mã, tiêu đề, địa chỉ hoặc lọc mức ưu tiên.
2. **Vấn đề chính:** thẻ đầu trang nói rõ tin A hay B cần kiểm tra trước, đơn giá cao/thấp hơn bao nhiêu và dựa trên bao nhiêu mẫu độc lập. Trường hợp thiếu bằng chứng được ghi rõ, không tự chọn một tin sai.
3. **Bằng chứng và thông tin còn thiếu:** đọc các dấu hiệu trùng, độ chênh tổng giá/đơn giá, cơ sở đối chiếu và những điểm chưa xác minh. Điểm tương tự là điểm quy tắc, không phải xác suất.
4. **Bảng và biểu đồ:** đối chiếu từng trường A/B; chấm tròn thể hiện đơn giá chào, vạch là trung vị và dải xanh nhạt là dải sàng lọc. Chênh giữa hai tin được tách khỏi độ lệch so với mẫu tham chiếu.
5. **Hai bài đăng gốc:** tin A và B đặt cạnh nhau, có tiêu đề, ảnh thực tế khả dụng, nội dung, tổng giá/đơn giá, diện tích, địa chỉ, mã căn, người đăng và liên hệ. Tin cần ưu tiên xác minh giá có nhãn đỏ trên chính thẻ của nó. Mô tả dài có thể mở để đọc đầy đủ; bài trong danh mục có nút mở chi tiết, bài từ nguồn ngoài có liên kết gốc khi có. Cách hiển thị này áp dụng cho cả tin thật và bộ thử nghiệm; dữ liệu đồ thị được dùng bên dưới mà không vẽ node trong màn hình so sánh.
6. **Bước xử lý:** thực hiện các đề xuất cụ thể, xem nguồn/bản đồ nếu cần, ghi quyết định và ghi chú xác minh. Có thể tải **Phiếu rà soát HTML** để đọc hoặc in, cùng báo cáo JSON tiếng Việt.

Mức ưu tiên là thứ tự cần kiểm tra, không tự động khóa hoặc xóa tin. Tin thật và kịch bản đồ thị dùng chung bộ giải thích; phần thử nghiệm không ghi quyết định vào lịch sử thật.

### Từ dữ liệu đến đề xuất

```mermaid
flowchart LR
    A[Tin người dùng tạo hoặc sửa] --> C[Chuẩn hóa dữ liệu]
    B[Module data MongoDB hoặc tệp thị trường] --> C
    C --> D[Đối chiếu địa chỉ, mã căn, ảnh, nội dung, liên hệ]
    D --> E[Cặp nghi trùng và bằng chứng]
    E --> F[So sánh tổng giá và đơn giá mỗi m²]
    F --> G[Mẫu giá độc lập cùng loại và khu vực]
    G --> H[Đề xuất tin cần xác minh hoặc chưa đủ dữ liệu]
    H --> I[Admin quyết định và ghi chú]
```

Agent kiểm tra nhóm tin trùng chạy nền tại API, kiểm tra thay đổi danh mục mỗi 15 giây; trạng thái trong admin tự cập nhật. Hồ sơ từng cặp dùng bản chụp thuộc cùng nhóm và nguồn đã quét. Tệp tham chiếu giá được lưu theo nguồn và phiên bản; admin quét lại để lấy phiên bản MongoDB mới. Nguồn kiểm thử riêng có nhãn và bảng kỳ vọng. Agent không tự xóa hoặc khóa tin.

## Phát hiện tin trùng

Giá không tham gia việc xác định danh tính căn nhà, vì cùng một căn có thể được đăng lại với giá rất khác. Điểm tương tự là điểm quy tắc giải thích được, chưa phải xác suất đã hiệu chỉnh hay kết luận xác nhận.

- Chuẩn hóa loại hình, nhu cầu, địa chỉ, diện tích và các trường từ hai schema của giao diện và pipeline.
- Kiểm tra URL nguồn; địa chỉ có số nhà và mã căn; ảnh nguồn dùng chung; tổ hợp nội dung dài, liên hệ và tiêu đề; hoặc tọa độ gần nhau cùng các tín hiệu bổ sung.
- Không coi hai căn hộ trong cùng dự án là một căn chỉ vì cùng diện tích, tiêu đề và vị trí gần nhau. Mã căn khác hoặc số nhà khác ngăn việc ghép cặp.
- Tách tin bán, tin thuê và kỳ thuê. Thiếu dữ liệu không được coi là trùng dữ liệu.
- Loại dữ liệu gắn nhãn giả lập. Các dấu hiệu vẫn cần admin kiểm tra vì môi giới có thể dùng lại nội dung hoặc ảnh.

## Đối chiếu giá và vị trí

Mỗi cặp hiển thị tổng giá VNĐ, diện tích, đơn giá/m², mức chênh giá, địa chỉ và khoảng cách đường chim bay khi cả hai tin có tọa độ hợp lệ. Tìm địa chỉ bằng Photon chỉ đưa ra gợi ý; agent không tự gán tâm quận thành vị trí căn nhà. Form đăng/sửa tin có thêm địa chỉ đầy đủ, tên đường, quận/huyện, tỉnh/thành, mã căn, tọa độ và kỳ thuê.

Mẫu giá tham chiếu phải có cùng nhu cầu, cùng kỳ thuê và cùng loại bất động sản; diện tích trong khoảng 0,5–2 lần tin cần xét. Phạm vi ưu tiên tọa độ trong bán kính 1.500 m; nếu thiếu tọa độ, chỉ dùng thông tin địa phương được ghi rõ. Nếu có ít nhất 3 mẫu độc lập cùng đường, agent ưu tiên riêng nhóm này; nếu thiếu, báo cáo nêu rõ việc mở rộng khu vực. Khi chỉ có dữ liệu cấp quận/huyện, báo cáo không coi đó là giá riêng của một con đường.

Agent loại cả hai tin đang xét và các bản đăng lại của chúng khỏi tập tham chiếu. Mỗi nhóm tin trùng của mẫu khác chỉ đóng góp một quan sát, dùng trung vị đơn giá trong nhóm. Tin ngoài hệ thống phải có ngày nguồn hợp lệ, không ở tương lai và không quá 180 ngày. Tin nội bộ thiếu ngày có thể được dùng với cảnh báo độ tin cậy thấp, nhưng không được dùng để chọn tin nào bất hợp lý hơn.

Cần ít nhất **3 bất động sản tham chiếu độc lập**. Dải sàng lọc dùng IQR, mở rộng tối thiểu ±30% quanh trung vị; đây là ngưỡng phát hiện để rà soát, không phải khoảng tin cậy thống kê hay chứng thư thẩm định. Khi cả hai tin có đủ bằng chứng có ngày, trợ lý chỉ chọn tin nằm ngoài dải tham chiếu của chính nó. Nếu chỉ một tin nằm ngoài dải, ưu tiên tin đó; nếu cả hai cùng ngoài dải, chỉ ưu tiên khi độ lệch tuyệt đối khác nhau ít nhất 10 điểm phần trăm. Thiếu dữ liệu, thiếu ngày hoặc hai ngoại lệ gần tương đương thì báo cáo chưa chọn một tin để ưu tiên.

Giá tham chiếu là **giá chào**, không phải giá giao dịch. Pháp lý, tầng, mặt tiền/hẻm, nội thất, hướng, tình trạng và khả năng thương lượng chưa được điều chỉnh bằng mô hình đã hiệu chỉnh. Admin cần xem bằng chứng và xác minh các khác biệt này.

## Nguồn thị trường

| Nguồn | Cách dùng | Vai trò |
| --- | --- | --- |
| Danh mục HomeNest | Tự nạp theo danh mục hiện tại | Phát hiện trùng và mẫu giá nội bộ |
| MongoDB module data | Chọn **Nạp dữ liệu đã thu thập (MongoDB)** | Đối chiếu tin đã thu thập từ các website |
| Tệp CSV/JSON có nguồn | Nạp và chọn **Dùng tệp đối chiếu** | Mẫu giá có URL và ngày quan sát rõ ràng |
| Tavily | Chọn cặp → **Vị trí và nguồn ngoài thị trường → Tìm nguồn giá ngoài thị trường** | Tìm liên kết để admin xác minh; không tự biến đoạn trích thành giá số |

Tính toán định lượng hiện dùng quy tắc và thống kê, không gọi mô hình ngôn ngữ. Tìm kiếm trực tiếp ngoài web là tích hợp tùy chọn. Agent chưa tự trích xuất hoặc xác minh giá từ kết quả tìm kiếm. Muốn dùng giá ngoài thị trường trong phép tính, nạp tin có cấu trúc từ module data hoặc tệp có nguồn. Không có khóa/dữ liệu bên ngoài thì vẫn dùng được luồng rà soát danh mục.

### Cấu hình

Chạy cục bộ: cài `requirements.txt`, rồi đặt các biến môi trường hoặc thêm vào `.env` khi dùng `run_local.py`:

```dotenv
MONGO_URI=mongodb://localhost:27017/
MONGO_DB=real_estate_db
MONGO_FEATURE_COLLECTION=training_features
TAVILY_API_KEY=<khóa của bạn>
```

Với `compose.yaml`, dịch vụ web dùng `HOMENEST_REVIEW_MONGO_URI` riêng để bật kết nối module data; URI cần trỏ đến máy MongoDB mà container web truy cập được. Không bắt buộc chạy pipeline để mở giao diện. Không lưu khóa thật vào git.

MongoDB chỉ được đọc, có timeout và giới hạn dữ liệu; có thể chọn số tin gần nhất cần nạp. Mỗi lần quét tối đa 500 tin, ưu tiên giữ tin trong danh mục rồi mới thêm nguồn bổ sung; báo cáo tối đa 100 cặp ưu tiên, có thông báo nếu vượt giới hạn. Báo cáo không phải kết quả rà soát đầy đủ khi bị cắt. Với tập lớn hơn cần chia phạm vi hoặc triển khai chỉ mục ứng viên và worker riêng.

Tệp nhập tối đa 2 MB và 500 dòng, UTF-8. Các cột có thể dùng:

```text
id,title,type,status,price,area,street,district,province,url,observed_at
```

`price` là tổng giá VNĐ, `area` là m²; cũng hỗ trợ `price_vnd`, `area_m2`, `property_type`, `transaction_type`, `address_raw` của pipeline. Số không có ký hiệu tiền tệ hoặc dấu phân cách hàng nghìn; ngày theo ISO 8601, nên có múi giờ. Tin thuê cần `rental_period=month`, `day` hoặc `year`. Tệp lỗi bị từ chối toàn bộ để tránh âm thầm dùng phần dữ liệu chưa xác nhận. Tệp mẫu tải trên giao diện chỉ minh họa định dạng.

Tra cứu Tavily gửi loại hình, nhu cầu và vị trí; không gửi trường liên hệ, ảnh hay mô tả của người đăng. Kết quả giới hạn các nguồn Batdongsan, Homedy, Alonhadat và Guland. Photon dùng adapter bản đồ sẵn có của ứng dụng. Tham khảo [Tavily Search API](https://github.com/tavily-ai/skills/blob/main/skills/tavily-best-practices/references/search.md) và [Photon API](https://github.com/komoot/photon/blob/master/docs/api-v1.md).

## Quyết định và API

Admin chọn hành động cho nhóm, ghi lý do và xác nhận phạm vi tác động. `listing_integrity.sqlite3` lưu một trạng thái nhóm và audit gồm người xử lý, thời gian, phiên bản bằng chứng. Thao tác lặp có khóa chống gửi trùng; thay đổi bằng chứng khiến kết luận cần được xem lại. File `listing_review_decisions.json` trước đây chỉ còn là lịch sử tham khảo trong hồ sơ, không là nơi ghi quyết định mới. Tin gốc không bị gộp hoặc xóa tự động.

Gửi lại quyết định gần nhất có cùng người xử lý, bằng chứng, kết luận và ghi chú trả về bản ghi đã lưu, tránh nhân đôi lịch sử khi thử lại. Lịch sử sai cấu trúc chặn ghi tiếp và được giữ nguyên để khôi phục. Dấu phiên bản v3 bao gồm các trường liên hệ, ảnh, mã căn và điều kiện sử dụng mẫu; quyết định từ phiên bản thuật toán cũ cần được rà soát lại.

- `GET /api/v1/admin/duplicates/groups?source=...`: hàng đợi nhóm hiện hành; hồ sơ chi tiết chứa các cặp, phân tích giá và lịch sử.
- `POST /api/v1/admin/duplicates/groups/{group_id}/review?source=...`: lưu duy nhất quyết định nhóm; người xử lý lấy từ danh tính đã xác thực.
- `GET /api/v1/admin/listing-review`: endpoint tương thích để đọc báo cáo cũ.
- `POST /api/v1/admin/listing-review/decisions`: trả HTTP 410 và hướng sang quyết định nhóm, tránh tạo hai kho kết luận.
- Chỉ vai trò Admin được gọi. User/Manager bị từ chối; chưa đăng nhập trả 401. Bằng chứng đã đổi trả 409.
- API rà soát HomeNest, pipeline, nguồn kết hợp và nguồn mẫu được tách riêng. Bằng chứng nguồn và revision của tệp tham chiếu được gắn vào lượt quét.
- Báo cáo xuất JSON loại payload gốc, nội dung liên hệ và mô tả; vẫn chứa thông tin tin đăng và vị trí phục vụ rà soát.
- Phản hồi API `/api/v1/` có `Cache-Control: no-store`; lỗi xác thực quyết định trả 422, bằng chứng cũ trả 409. Nội dung tin được hiển thị dạng văn bản để tránh chèn liên kết hoặc ảnh qua Markdown. Phiếu HTML kiểm tra URL nguồn, giới hạn nội dung bằng CSP và không gửi referrer khi mở liên kết.

## Phạm vi và giới hạn xử lý

Đầu vào không đúng cấu trúc hoặc nội dung vượt giới hạn bị loại khỏi lượt quét và được đếm trên giao diện. Các bản ghi cùng mã nhưng khác bằng chứng trong cùng nguồn được cách ly, thay vì âm thầm chọn bản ghi cuối. Bộ đọc tiêu thụ tối đa 5.000 bản ghi mỗi nguồn đầu vào; chỉ 500 tin và 100 cặp được đưa vào báo cáo. Luôn kiểm tra cảnh báo dữ liệu bị loại hoặc giới hạn quét trước khi đánh giá phạm vi hoàn thành.

Các trường văn bản thông thường giới hạn 2.000 ký tự, mô tả giới hạn 20.000 ký tự; mỗi trường danh sách ảnh hoặc mã ảnh tối đa 100 phần tử, mỗi chuỗi tối đa 2.000 ký tự. So sánh chuỗi gần giống chỉ chạy với chuỗi tối đa 2.048 ký tự; chuỗi dài giống hệt vẫn có thể đóng góp bằng chứng. Các giới hạn này giúp kiểm soát chi phí tính toán, không thay thế giới hạn dung lượng yêu cầu, TLS, sao lưu và giám sát tại môi trường triển khai. Các kiểm thử trong kho mã không phải chứng nhận không có lỗ hổng hay kiểm thử xâm nhập độc lập.

## Kiểm tra

```powershell
.\venv\Scripts\python.exe -m pytest tests/test_listing_review.py tests/test_review_sources.py tests/test_review_service.py tests/test_review_api_ui.py -q
.\venv\Scripts\python.exe -m pytest tests/test_review_agent_hardening.py tests/test_review_security_hardening.py tests/test_review_workspace_upgrade.py tests/test_admin_agent_workbench.py -q
```

Các kiểm thử dùng dữ liệu và dịch vụ giả lập, không gọi MongoDB/Tavily/Photon thật, không sửa danh mục hiện có. Bao phủ tin đăng lại đổi giá, tránh ghép nhầm căn hộ, loại mẫu trùng và dữ liệu giả lập, xếp hạng khi đủ bằng chứng, quyền admin, dữ liệu thay đổi, ghi lịch sử đồng thời và thao tác trên giao diện.
