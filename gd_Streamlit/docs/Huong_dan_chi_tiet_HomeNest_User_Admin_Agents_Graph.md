# Hướng dẫn chức năng HomeNest: User, Admin, Agents và Graph

> Tài liệu giải thích trạng thái đọc được từ source code trong workspace. Đây không phải xác nhận rằng dịch vụ, MongoDB, Neo4j hay nguồn giá bên ngoài đang chạy.  
> Nhãn **Đã triển khai trong code** nói về logic/giao diện có trong source; **Có điều kiện** cần dữ liệu hoặc cấu hình; **Chưa có bằng chứng** nghĩa là không tìm thấy luồng tương ứng; **Ví dụ giả định** không phải dữ liệu thật.

## 1. Kết luận nhanh

- HomeNest là ứng dụng Streamlit kết hợp API FastAPI. Danh mục tin và nhiều dữ liệu ứng dụng được đọc từ kho nội bộ; Customer Portal lưu lịch sử riêng trong SQLite.
- User có thể tìm/so sánh tin, lưu tin, lưu bộ lọc, nhận thông báo trong ứng dụng, liên hệ/hỗ trợ, phản ánh tin, định giá và gửi tin mới để Admin duyệt.
- Luồng định giá mặc định của Customer Portal dùng engine vị trí vi mô hiện có. Đây là quy trình dịch vụ và quy tắc dữ liệu, không phải một LLM Agent tự tạo ra giá. Mô hình vị trí vi mô chỉ dùng nếu được cấu hình và vượt các cổng kiểm định.
- HomeNest có giao diện Graph cho Admin. Graph chính dùng **NetworkX `MultiDiGraph` trong bộ nhớ để dựng snapshot**, không phải cơ sở dữ liệu Neo4j sản xuất. Tài khoản, tin và quan hệ không được Graph này ghi ngược vào kho dữ liệu.
- Source còn có một **Neo4j sandbox tách biệt chỉ dành cho dữ liệu thử nghiệm giả lập**. Không được nhầm sandbox đó với danh mục thật hoặc Graph snapshot của Admin.
- Agent rà soát giá và Agent kiểm tra toàn vẹn tin dùng logic quy tắc có thể giải thích; Admin mới là người quyết định. Chúng không tự động công khai, xóa hoặc gộp tin.
- Dữ liệu cục bộ đã kiểm tra: `properties.json` có 15 bản ghi nhưng 0 bản ghi qua bộ lọc danh mục công khai/thật; vì vậy không có mẫu tin công khai cục bộ để chứng minh một kết quả định giá hoặc Graph trên thị trường thật. Nguồn MongoDB và các model đặt ngoài thư mục dự án không được coi là đã kiểm tra.

## 2. User — định giá bất động sản

### 2.1 Đường đi trên giao diện

User/Manager đăng nhập → **Định giá bất động sản** → mặc định chọn **Định giá và lưu** → nhập tài sản hoặc chọn một tin công khai → **Định giá ngay**. Sau đó có thể đọc kết quả, chủ động lưu vào lịch sử, tải PDF từ lịch sử hoặc chuyển thông tin cơ bản sang biểu mẫu đăng tin.

Customer Portal cũng giữ hai công cụ cũ trong danh sách:

1. **Phân tích hiện có**: màn hình phân tích cũ; dữ liệu mẫu/CSV/bản đồ tùy luồng của màn hình này. Không đồng nghĩa đã có model học máy chạy cho User.
2. **Đối chiếu vị trí vi mô**: công cụ so sánh vi mô riêng.

Các màn hình này không được gộp khái niệm với luồng **Định giá và lưu**.

### 2.2 Luồng xử lý

```text
Nhập thông tin / chọn tin công khai
        ↓
API Customer xác thực User/Manager và giới hạn yêu cầu
        ↓
Chuẩn hóa loại tài sản, diện tích, địa chỉ, giao dịch và kỳ thuê
        ↓
Chọn engine theo mode
  ├─ basic: trung vị tin chào bán cùng khu vực + loại hình
  └─ micro: lọc mẫu thật/công khai/cùng ngữ cảnh, model hợp lệ nếu có
        ↓
Kiểm tra kết quả và loại trường nội bộ khỏi snapshot
        ↓
Tra cứu giá đất Nhà nước riêng, không dùng làm giá thị trường
        ↓
Tạo preview riêng tư; User quyết định có lưu vào lịch sử hay không
```

### 2.3 Hai phương pháp không nên nhầm lẫn

| Luồng | Cách tính / dữ liệu | Phạm vi và giới hạn |
|---|---|---|
| `basic` | `estimator.estimate()` tính đơn giá từng tin rồi lấy trung vị; giá tham khảo = trung vị đơn giá × diện tích tài sản. | Chỉ bán; so khớp tên khu vực đầy đủ, loại tài sản và trạng thái bán; không điều chỉnh theo độ mới hay thuộc tính vi mô. Dải thấp/cao là cực trị mẫu, không phải khoảng tin cậy. |
| `micro` | `value_micro_location()` lọc tin thật, công khai, cùng loại/giao dịch/kỳ thuê/ngữ cảnh; bỏ tin đang định giá, bản ghi trùng, giá/diện tích sai, tin cũ quá 90 ngày và diện tích ngoài tỷ lệ 0,5–2. | Ưu tiên mẫu vi mô có thuộc tính phù hợp **đã xác minh** khi có ít nhất 3 mẫu độc lập; nếu thiếu, dùng trung vị mẫu cơ sở tương thích hoặc trả `insufficient_data`. Dữ liệu User nhập vẫn là tự khai. |
| Model vi mô | Adapter `modeling/micro_location_model.py` chỉ trả dự đoán nếu model ứng viên được cấu hình và vượt kiểm tra manifest, cohort, trường đầu vào, phạm vi và trạng thái đánh giá. | Có điều kiện; không phải model React/API độc lập. Không được suy ra rằng model đang có chỉ từ việc module tồn tại. |
| API định giá cũ | `POST /api/v1/valuations` gọi `estimate()` trên danh mục công khai. | Trung vị tin chào bán, không phải giá giao dịch và không gọi Graph. |

Graph chỉ có thể tham gia **lọc trước ứng viên** cho API vị trí vi mô khi `HOMENEST_GRAPH_CANDIDATES_ENABLED=true`. Bộ lọc Graph không tính giá, không xác minh nguồn, không bỏ qua bước lọc/kiểm tra của engine. Nếu Graph bị thiếu hoặc không đầy đủ, adapter trả lại danh mục gốc để engine hiện có tiếp tục xử lý. Phương pháp `basic` không dùng Graph.

### 2.4 Giá đất Nhà nước là dữ liệu riêng

`government_reference()` gọi `lookup_government_land()` độc lập với engine giá thị trường. Kết quả được lưu ở trường `government_land`, tách khỏi `result.price`. Hệ thống không cộng/trừ giá đất Nhà nước vào giá nhà, căn hộ, tiền thuê hoặc giá tham khảo thị trường.

Tra cứu cần đúng địa giới/địa chỉ, mục đích sử dụng đất, đoạn đường, phiên bản văn bản còn hiệu lực và điều kiện vị trí. Kết quả khớp vẫn chỉ xác nhận dòng bảng giá với thông tin được khai báo, không xác minh thửa đất của User. Thiếu dữ liệu thì trả trạng thái thiếu/không áp dụng/không khả dụng thay vì bịa ra giá.

### 2.5 Lưu, riêng tư và chuyển sang đăng tin

- Preview được lưu theo chủ tài khoản, hết hạn sau 24 giờ; chỉ thao tác **Lưu kết quả này vào lịch sử** mới tạo lịch sử định giá. Có khóa yêu cầu để tránh lưu trùng khi gửi lại.
- API giới hạn đọc/xóa theo chủ tài khoản. Snapshot được đánh dấu `training_allowed=False`; không tự biến lịch sử User thành dữ liệu huấn luyện.
- Nút đăng bán chuyển một số trường mô tả sang editor. Không chép ID tin nguồn, chủ tin, ảnh, giá dự đoán hay cờ kiểm duyệt. Giá chào bắt đầu bằng 0; User phải tự nhập giá và thông tin bắt buộc.
- Gửi editor tạo trạng thái chờ rà soát; tin chưa công khai cho tới khi Admin quyết định.

### 2.6 Trạng thái dữ liệu hiện tại

Kiểm tra cục bộ cho thấy 15 bản ghi trong `properties.json`, nhưng **0 tin công khai/thật qua bộ lọc `public_catalog()`**. Vì vậy kết quả mong đợi khi dùng dữ liệu này là không đủ mẫu; không thể dùng giao diện đẹp hoặc số liệu synthetic để chứng minh định giá thị trường thật. Có thể có nguồn/model ngoài thư mục này nhưng chưa được xác minh trong lần kiểm tra.

## 3. Các chức năng User khác

| Chức năng | Cách hoạt động theo source | Trạng thái/ghi chú |
|---|---|---|
| Đăng ký, xác minh email, đăng nhập, khôi phục mật khẩu | API xác thực riêng; mã xác minh, đăng nhập, reset mật khẩu và phiên trình duyệt có các endpoint/store tương ứng. | Đã triển khai trong code; phụ thuộc cấu hình gửi email với một số bước. |
| Khám phá và tìm kiếm | Lọc tin công khai theo giao dịch, loại, từ khóa, tỉnh/phường, giá, diện tích, phòng ngủ/phòng tắm; sắp xếp theo thời gian/giá/diện tích. | Không lấy tin nháp làm kết quả User. |
| Chi tiết, yêu thích, so sánh | Chi tiết tin công khai; yêu thích theo hồ sơ thành viên; so sánh tin được kiểm tra lại theo khả năng còn công khai. | Giá định giá trong so sánh là snapshot User đã lưu, có thời điểm riêng; không phải giá tự cập nhật. |
| Gợi ý theo hồ sơ | `recommend_properties()` áp dụng lựa chọn mua/thuê, khu vực, bán kính khi đủ tọa độ, ngân sách, loại hình và độ mới; hiển thị lý do. | Quy tắc sắp xếp, không phải xác suất, Graph hay dự đoán giá. Không tự mở rộng khu vực khi không có kết quả. |
| Bài đăng của tôi | Xem trạng thái, chỉnh sửa/xóa tin có quyền; xem lý do Admin và lịch sử quyết định phù hợp. | Tin chờ duyệt được giữ riêng tư với chủ tin/Admin. |
| Tìm kiếm đã lưu, thông báo | Bộ lọc lưu theo tài khoản; người dùng chủ động làm mới để nhận thông báo trong ứng dụng. | API ghi `email_enabled=False`; không khẳng định có email báo tin mới. |
| Liên hệ, hỗ trợ, phản ánh tin | Liên hệ người đăng/hỗ trợ và gửi phản ánh; Admin có hàng đợi phản ánh. | Báo cáo lặp có xử lý idempotency; không phải chức năng Graph. |
| Diễn đàn, dịch vụ, thiết kế, mặt bằng giá | Các trang/khối nội dung hiện có trong ứng dụng. | Mặt bằng giá từ tin chào trong danh mục không đại diện toàn thị trường; trang tĩnh không phải Agent định giá. |

## 4. Admin — quản trị và kiểm duyệt

Admin truy cập sidebar theo các nhóm **Quản trị**, **AI & Kiểm duyệt**, **Nội dung**, **Hệ thống**. Endpoint Admin yêu cầu role Admin; các thao tác quyết định có kiểm tra phiên bản dữ liệu/fingerprint.

| Nhóm | Việc Admin có thể làm | Bằng chứng/giới hạn |
|---|---|---|
| Tổng quan và tin đăng | Xem số liệu, tìm/mở/chỉnh sửa/xóa tin theo quyền, xem lý do duyệt. | Thống kê không thay thế kiểm tra dữ liệu nguồn. |
| Tài khoản | Xem hồ sơ/hoạt động, tạo User, cập nhật hồ sơ, khóa/mở tài khoản, đặt lại mật khẩu. | Có audit ở store tài khoản; thao tác yêu cầu Admin. |
| Kiểm duyệt tin đăng và giá | Xem hàng đợi, báo cáo Agent, nguồn, kỳ giá, bằng chứng vị trí; yêu cầu chạy lại; duyệt, từ chối hoặc yêu cầu chỉnh sửa kèm lý do. | Agent không công khai tin. Giá vượt cổng phù hợp có thể bị chặn duyệt; thiếu bằng chứng cần Admin xem thủ công. |
| Bảng giá và nguồn | Kiểm tra tài liệu, trích/xem dữ liệu staging, xác minh/đổi hiệu lực/kích hoạt; nhập gói nguồn thị trường hoặc giá đất. | Nguồn chỉ có giá trị khi đúng provenance, người xác minh, ngày/hiệu lực, vị trí và đơn vị. File metadata nguồn không phải bảng giá đã nhập. |
| Kiểm tra toàn vẹn | Xem nhóm tin nghi trùng/mâu thuẫn, nguồn `catalog`, `pipeline`, `combined`, `sample`; xem từng cặp, lịch sử và audit; lưu quyết định nhóm. | Điểm tương tự là điểm quy tắc, không phải xác suất. Không tự gộp/xóa/sửa tin. Nhóm chưa xử lý bị giữ ngoài dữ liệu huấn luyện theo cổng hiện có. |
| Graph quan hệ | Dựng snapshot từ `demo`, `catalog` hoặc `pipeline`; chọn node/tầng quan hệ; xem bảng quan hệ, nhóm nghi trùng/nguồn giá; tải JSON; mở tin hoặc hàng đợi kiểm tra liên quan. | Snapshot đọc-only; không phải kho Graph lâu bền. |
| Báo cáo, hỗ trợ, phản hồi, cài đặt | Xem phản ánh/hộp thư/feedback và một số báo cáo/cấu hình ứng dụng. | Nội dung tùy module; không phải bằng chứng rằng nguồn bên ngoài đang hoạt động. |

### 4.1 Quy trình duyệt tin của User

```text
User tạo/sửa tin và gửi
        ↓
Kiểm tra trường lõi + lưu private với pending_price_review
        ↓
Worker lấy snapshot tin, nguồn giá và bằng chứng vị trí
        ↓
Publication Review Agent tạo báo cáo giá + rà lịch sử tin cùng chủ sở hữu
        ↓
Admin mở hồ sơ, đọc cảnh báo/nguồn/điểm còn thiếu
        ↓
Admin: duyệt | từ chối | yêu cầu chỉnh sửa (có lý do)
        ↓
Chỉ quyết định duyệt mới chuyển tin sang published
```

Worker chạy phân tích ngoài khóa dữ liệu, có timeout, fingerprint và kiểm tra lại trước khi ghi kết quả. Dữ liệu thay đổi thì kết quả cũ không được áp dụng như thể còn mới. Lỗi Agent giữ tin riêng tư và chuyển sang kiểm tra thủ công.

### 4.2 Hai luồng nghi trùng khác nhau

1. **Lịch sử đăng cùng chủ sở hữu** (`publication_duplicate_history.py`): so dấu địa chỉ có số nhà/căn, loại hình, giao dịch/kỳ thuê trong phạm vi chính User; chỉ tạo ứng viên để Admin kiểm tra. Không đủ địa chỉ thì trả `insufficient_identity`; lỗi lịch sử cũng chuyển kiểm tra Admin.
2. **Listing Integrity** (`listing_integrity_engine.py`, `listing_integrity_service.py`): quét nhóm rộng hơn trên snapshot catalog/pipeline/sample, kiểm tra URL, địa chỉ có số nhà/mã căn, ảnh, nội dung, liên hệ, tọa độ và mâu thuẫn trường. Giá không dùng để xác định danh tính. Ghi nhận giá chênh để kiểm tra, không kết luận gian lận.

Hai tin cùng đường hoặc cùng diện tích không đủ để kết luận trùng. Cặp cần bằng chứng nhận dạng độc lập; nhóm liên thông không đồng nghĩa mọi thành viên cùng một tài sản.

## 5. Phân tích chi tiết từng Agent, engine và mô hình

### 5.0. Phân loại trước khi demo

Trong HomeNest, từ “Agent” được dùng cho một vài tiến trình tạo báo cáo, nhưng **không đồng nghĩa mọi module đều là AI tự suy luận**. Các luồng thực tế gồm quy tắc nghiệp vụ, thống kê, NetworkX, mô hình ML và một worker LLM riêng có thể bật bằng cấu hình.

| Thành phần | Phương pháp thực tế | Kích hoạt / người dùng kết quả | Trạng thái có thể xác nhận từ source |
|---|---|---|---|
| Publication Review Agent | Quy tắc xác thực nguồn, so sánh mẫu độc lập, phép chia và ngưỡng; chạy trong tiến trình con. | User gửi tin; worker xử lý; Admin đọc báo cáo và quyết định. | Có luồng đầy đủ trong code; không phải LLM và không tự công khai tin. |
| Rà lịch sử trùng của người đăng | So khớp địa chỉ vật lý và lịch sử theo cùng tài khoản bằng quy tắc. | Khi tin chờ duyệt và trước khi Admin quyết định. | Có SQLite lưu lịch sử riêng; chỉ tạo ứng viên để Admin xem. |
| Listing Integrity | Quy tắc nhận dạng, so khớp và kiểm tra mâu thuẫn; worker nền. | Quét danh mục tự động hoặc Admin yêu cầu; Admin xử lý nhóm. | Có scan, snapshot, API/UI và audit; không tự sửa hoặc xóa tin. |
| National Price Review | Dossier/đề xuất có thể tái lập từ báo cáo giá, nguồn và bằng chứng đã xác minh. | Được gọi bên trong Publication Review; Admin xem trong hồ sơ. | Là logic quy tắc, không phải một model AI riêng hay độ phủ giá toàn quốc. |
| Government land lookup | Tra bảng theo địa chỉ, phụ lục, vị trí và điều kiện văn bản. | Khi rà giá hoặc gọi chức năng tra cứu; User/Admin xem phần tham khảo. | Có kho staging/activation và lookup; bảng phải do Admin đối chiếu/xác minh. |
| Micro-location valuation | Lọc mẫu công khai, kiểm tra dữ kiện và lấy trung vị; có adapter model tùy chọn. | User gọi API định giá vi mô. | Engine hiện hữu; model chỉ dùng nếu có artifact đạt cổng và được cấu hình. |
| Kafka AI Extraction Worker | LLM bên ngoài trích xuất dữ kiện tường minh từ nội dung tin, sau đó schema và pipeline kiểm tra lại. | Chỉ khi bộ ingestion thiếu trường bắt buộc và các cờ AI được bật. | Có triển khai riêng; ví dụ cấu hình mặc định tắt. Không nối vào User valuation/Graph. |
| Optional LLM Reviewer | Giao diện gọi provider để nhận phân loại và đề xuất. | Chỉ dành cho tin pipeline đã có trạng thái `SUSPICIOUS`. | Trong đường chạy hiện tại provider không được truyền vào; bật biến môi trường không đủ để gọi LLM. |
| Price Anomaly Detector | Thống kê IQR theo nhóm giá/m²; không phải AI Agent. | Ingestion pipeline sau bước xác thực. | Có ngưỡng, trạng thái và chính sách huấn luyện; không sửa giá. |
| `RealEstatePriceModel` | Ensemble hồi quy ML trong API riêng. | Client của API `modeling` gọi `/predict`; yêu cầu artifact model. | Có source huấn luyện/inference riêng; không tìm thấy call-site từ Customer Portal. |
| Recommendation Engine | Lọc sở thích và sắp hạng bằng quy tắc vị trí/khoảng cách/độ mới. | Trang gợi ý cho User. | Không phải LLM, không định giá và điểm sắp hạng không phải xác suất. |

Hai luồng rà soát giá độc lập cần tránh nhầm: **Publication Review** dùng nguồn Admin đã xác minh và ngưỡng website; **Price Anomaly Detector** dùng phân bố lịch sử `training_features`. Hai ngưỡng này không thay thế nhau.

### 5.1. Publication Review Agent — rà soát giá và lập hồ sơ duyệt tin

#### A. Agent này là gì?

Đây là tiến trình kiểm tra theo quy tắc, không phải LLM. Nó hỗ trợ Admin xem giá chào, dữ liệu vị trí và nguồn tham khảo có đủ điều kiện đối chiếu không. Agent không xác nhận căn nhà có thật, không thẩm định pháp lý và không quyết định tin được đăng. Kết quả tốt nhất có thể nói là “phù hợp quy tắc website với tập nguồn đã xác minh hiện có”. Giá vượt cổng có căn cứ có thể bị chặn duyệt; thiếu bằng chứng thì chuyển Admin xác minh thay vì tự đoán.

#### B. Agent chạy khi nào?

1. User gửi tin mới hoặc sửa và gửi lại trong editor.
2. `app.py → render_editor()` gọi `queue_publication()`; trường lõi không hợp lệ sẽ bị từ chối ngay, còn tin hợp lệ được lưu ở trạng thái riêng tư `pending_price_review`.
3. API khởi động `ensure_publication_worker()`; tiến trình nền lấy job. Admin cũng có thể yêu cầu chạy lại qua `request_publication_recheck()`.
4. `process_pending_publications()` chụp dữ liệu tin, lịch sử cùng chủ sở hữu, snapshot nguồn giá và bằng chứng vị trí có fingerprint khớp.
5. `_run_analysis()` gọi `publication_review_agent.py` trong subprocess, truyền JSON qua stdin, giới hạn 30 giây. `analyze_publication()` tạo báo cáo.
6. Kết quả chỉ được ghi nếu tin vẫn còn trong hàng chờ, cùng job ID và fingerprint. Admin duyệt/từ chối/yêu cầu sửa là một thao tác riêng.

Nếu worker chưa chạy, tin vẫn ở hàng chờ; khi phân tích lỗi hoặc quá hạn, trạng thái giữ riêng tư và báo cáo chuyển sang cần kiểm tra thủ công. User không kích hoạt việc công khai bằng cách gửi tin.

#### C. Đầu vào

| Dữ liệu | Nguồn | Mục đích / điều kiện |
|---|---|---|
| Giá, diện tích, loại tài sản, giao dịch | Tin do User gửi hoặc sửa | Phải là số hữu hạn dương; loại và bán/thuê phải xác định, các alias nếu cùng có phải thống nhất. |
| Kỳ thuê, phạm vi giá, cơ sở diện tích | Tin và trường rà soát trên form | Phân biệt tổng giá/giá đất riêng, diện tích đất/sàn và kỳ ngày/tháng/năm. Thiếu hoặc không khớp thì không so. |
| Tỉnh, phường, đường, đoạn đường, loại đất, mặt tiền/hẻm và điều kiện vị trí | Tin đăng | Dùng để tìm cohort nguồn đúng ngữ cảnh. Đây vẫn có thể là khai báo, không mặc nhiên là đã xác minh. |
| Tham chiếu market | `PublicationReferenceStore` do Admin quản lý | Cần `source_verified`, đang active, người và thời gian xác minh, ngày hiệu lực, URL HTTPS hợp lệ, đơn vị và trường ngữ cảnh phù hợp. Mẫu market phải còn mới theo chính sách. |
| Thuộc tính vi mô đã xác minh | `MicroLocationStore`/SQLite | Chỉ dùng nếu provenance, người xác minh, ngày quan sát và fingerprint tài sản còn khớp. Không tin cờ “verified” do client gửi. |
| Bảng giá đất | Government snapshot cùng kho nguồn | Chỉ đối chiếu phần đất theo điều kiện văn bản; mặc định advisory, không thay nguồn market. |

Agent không lấy kết quả LLM, ML hoặc Graph làm giá tham chiếu trong luồng này.

#### D. Quy trình xử lý từng bước

1. **Kiểm tra đầu vào lõi.** `valid_core_listing()` so giá/diện tích/alias và chuẩn hóa loại, giao dịch. Thiếu hoặc mâu thuẫn thì tin không được đưa vào hàng chờ như một đầu vào hợp lệ.
2. **Chụp phiên bản có thể kiểm chứng lại.** Service lưu fingerprint của các trường ảnh hưởng giá, revision nguồn và trạng thái job. `prepare_review_snapshot()` chỉ thêm dữ kiện Admin xác minh đúng tin; nếu store không đọc được thì báo `unavailable`, không nâng dữ liệu khai báo thành verified.
3. **Chuẩn hóa phạm vi so sánh.** `analyze_publication()` đặt `price_scope`/`area_basis` mặc định ở một số trường hợp, nhưng vẫn giữ rõ giá là đất riêng hay toàn tài sản, diện tích đất hay sàn, giao dịch và kỳ giá. Các giá trị bị thiếu/mâu thuẫn khiến báo cáo thiếu căn cứ.
4. **Tính đơn giá.** Đơn giá được tính bằng `giá chào ÷ diện tích đối chiếu`. Ví dụ minh họa: 10 tỷ ÷ 100 m² = 100 triệu đồng/m². Đây chỉ là phép đổi đơn vị, không phải dự đoán giá.
5. **Kiểm tra vị trí và điều kiện.** `review_publication_price()` yêu cầu tỉnh/phường/đường/đoạn, loại đất, lối tiếp cận, địa hình và yếu tố bất lợi; tin hẻm cần đủ hình học hẻm/bề mặt. Mặt tiền nhưng có độ sâu/số lần rẽ khai báo mâu thuẫn thì chuyển rà soát.
6. **Chọn mẫu market đáng tin.** Lọc mẫu cùng giao dịch, loại, kỳ giá, cơ sở diện tích và vị trí; bỏ tin đang xét, cùng chủ sở hữu, nguồn sai/hết hiệu lực và mẫu quá cũ. Tối đa 2.000 reference được xử lý. Những bản repost có chung mã tin/chủ sở hữu/URL/independence key được gom để không đếm thành nhiều quan sát độc lập.
7. **Rẽ nhánh theo số mẫu.** Theo chính sách mặc định cần ít nhất 3 mẫu độc lập đã xác minh, trong tối đa 90 ngày. Ít hơn hoặc không khớp thì `needs_review`, không dùng bảng giá Nhà nước thay market.
8. **So ngưỡng website.** Lấy trung vị đơn giá của mẫu đã lọc. Ngưỡng mặc định ±20% tạo khoảng chấp nhận. Tin nằm trong khoảng trả `passed`; ngoài khoảng trả `rejected`. Đây là quy tắc kiểm duyệt website, không phải ngưỡng pháp luật.
9. **Tạo báo cáo và dossier.** Thêm lý do, cảnh báo, từng check, mẫu tham chiếu, government lookup và `national_assessment`; báo cáo gắn fingerprint để phát hiện dữ liệu thay đổi.
10. **Admin ra quyết định.** Giao diện `render_price_review()` hiển thị giá/m², benchmark, chênh lệch, nguồn và việc cần xác minh. Chỉ `decide_pending_publication()` của Admin mới ghi quyết định; giá bị `blocked` không thể duyệt, dữ liệu mới làm báo cáo cũ hết hiệu lực.

#### E. Cách phân tích

Không có mô hình học hoặc LLM ở đây. Với market, hệ thống lấy **trung vị** đơn giá từ tập mẫu đã qua bộ lọc. Chênh lệch là `(đơn giá tin / benchmark - 1) × 100%`. Khoảng website là `benchmark × (1 ± tolerance_pct/100)`. Với ba mẫu giả định 90, 100 và 110 triệu/m², trung vị là 100 triệu/m², khoảng mặc định ±20% là 80–120 triệu/m². Một giá 100 triệu/m² đi qua cổng này; điều đó không chứng minh giá giao dịch thực.

Mốc 3 mẫu, 90 ngày và ±20% lấy từ `DEFAULT_POLICY`/policy lưu trong kho, có thể điều chỉnh ngưỡng bởi Admin; không được giới thiệu như quy định Nhà nước.

#### F. Kết quả

`decision` (`passed`, `rejected`, `needs_review`), `benchmark`, `market_reference.sample_count/comparables`, `unit_price_vnd_m2`, `deviation_pct`, `reasons`, `warnings`, `checks`, `publication_gate`, fingerprint và `national_assessment`. Báo cáo được lưu trên bản ghi tin; không tự thay giá. UI Admin hiển thị bằng `publication_price_view.py`. Hệ thống không lưu kết quả này thành phản hồi cho model huấn luyện.

#### G. Ví dụ minh họa

**Ví dụ minh họa, không phải dữ liệu thực tế:** User gửi nhà bán 100 m², giá 10 tỷ. Đơn giá là 100 triệu/m². Nếu có ba dòng market cùng ngữ cảnh, độc lập, đã xác minh và trung vị 100 triệu/m², rule ±20% trả `passed`; Admin vẫn phải kiểm tra nội dung và quyết định duyệt. Nếu cùng tin nhưng chỉ có hai mẫu, kết quả không phải “100 triệu/m² là giá đúng”; Agent trả thiếu dữ liệu, giữ tin riêng tư và yêu cầu Admin kiểm tra.

#### H. Lỗi, thiếu dữ liệu và dữ liệu cũ

Giá/diện tích/type sai → check lỗi hoặc cổng blocked; thiếu kỳ thuê/vị trí → `needs_review`; nguồn không xác minh/hết hiệu lực/quá cũ → bị loại; quá 2.000 nguồn → không quyết định tự động; lỗi SQLite/subprocess/timeout → báo cáo thất bại/needs-review, tin vẫn private. Khi tin, nguồn, fingerprint hoặc bằng chứng vị trí đổi, service không gắn kết quả cũ vào bản ghi mới; Admin phải đọc lại hồ sơ.

#### I. Ưu điểm, hạn chế, kiểm thử

Ưu điểm là giải thích được từng điều kiện, tránh dùng nguồn không rõ và bảo toàn vai trò Admin. Hạn chế là phụ thuộc chất lượng/độ phủ mẫu, địa chỉ và khai báo vị trí; nguồn giá chào không phải giao dịch. Có test source cho review policy, queue, timeout, fingerprint, tích hợp editor và giá đất; trong lượt cập nhật tài liệu này không chạy các test nghiệp vụ. Không xác nhận được môi trường dịch vụ đang bật hay nguồn thực đang đầy đủ.

**Cách giải thích ngắn trong 1 phút:** “Khi người dùng gửi tin, HomeNest giữ tin ở trạng thái riêng tư rồi tính đơn giá và tìm các nguồn market đã được Admin xác minh, cùng loại và đúng vị trí. Nếu đủ ít nhất ba mẫu độc lập, Agent lấy trung vị và kiểm tra ngưỡng website; nếu thiếu dữ liệu thì không đoán. Agent gửi báo cáo kèm nguồn và lý do, còn Admin là người quyết định tin có được công khai hay không.”

**Code trail:** `app.py → render_editor()`; `publication_service.py → queue_publication(), process_pending_publications(), _run_analysis(), decide_pending_publication()`; `publication_review_agent.py → valid_core_listing(), analyze_publication()`; `publication_price_review.py → review_publication_price()`; `publication_price_view.py → render_price_review(), render_publication_admin()`.

```mermaid
flowchart TD
    U[User gửi tin] --> Q[queue_publication: kiểm tra lõi, lưu private]
    Q --> W[Worker lấy job và chụp snapshot]
    W --> H[Rà lịch sử cùng chủ sở hữu]
    W --> A[analyze_publication]
    A --> V{Đầu vào và ngữ cảnh đủ?}
    V -- Không --> R[needs_review: giữ tin private]
    V -- Có --> S{Đủ mẫu market độc lập đã xác minh?}
    S -- Không --> R
    S -- Có --> M[Tính trung vị và kiểm tra ngưỡng website]
    M --> D[Báo cáo cho Admin]
    R --> D
    D --> C{Admin quyết định}
    C -- Duyệt hợp lệ --> P[Published]
    C -- Từ chối hoặc sửa --> X[Giữ riêng tư / yêu cầu sửa]
```

### 5.2. Hai luồng phát hiện tin nghi trùng — không gộp thành một Agent

#### 5.2.1. Lịch sử đăng cùng người sở hữu (`publication_duplicate_history`)

**A. Nhiệm vụ.** Đây là phép rà lịch sử hẹp, không phải model. Mục tiêu là báo Admin khi cùng tài khoản gửi lại một tài sản đã đăng, kể cả khi tin gốc sau đó bị xóa. Hệ thống không tự gỡ tin trùng và không khẳng định gian lận.

**B. Kích hoạt.** Khi job publication chạy, `process_pending_publications()` lưu snapshot bằng `remember_submission()`, đọc lại tin hiện có rồi gọi `review_own_history()`. Trước khi Admin quyết định, cùng hàm được gọi lần nữa để bắt thông tin mới phát sinh. User không có nút tự kết luận trùng.

**C. Đầu vào.** Cùng `user_id`, tỉnh/phường, đường, số nhà có số, loại tài sản, bán/thuê và kỳ thuê; căn hộ còn cần đúng số căn/phòng. Nguồn lịch sử là `publication_submissions.sqlite3`, mỗi phiên bản có snapshot/fingerprint; đọc đối chiếu chỉ theo owner và address key. Cùng tên đường hoặc diện tích không đủ.

**D. Các bước.**

1. Lưu phiên bản dữ kiện đăng sau khi có submission hợp lệ; thao tác lặp không đổi không tạo một lần ghi nhận nội dung mới.
2. Chuẩn hóa địa chỉ, giữ khác biệt số nhà như `12/3`, `123`, `12-3`; mã tỉnh/phường sai không được thay bằng suy đoán. Nếu thiếu số nhà hoặc số căn/phòng cần thiết, trả `insufficient_identity`.
3. Tìm lịch sử trước thời điểm tin hiện tại của **cùng chủ sở hữu, cùng địa chỉ nhận dạng**; loại chính listing đang chỉnh sửa để không tự khớp với chính nó.
4. Thêm các tin trước đó còn trong catalog nếu cùng identity; giới hạn tối đa 50 kết quả.
5. Trả `clear`, `insufficient_identity` hoặc `needs_admin_review`, danh sách matches, snapshot bằng chứng và fingerprint. Lỗi SQLite/đọc lịch sử chuyển thành `needs_admin_review`, không trả kết quả “clear” giả.
6. Khi Admin duyệt, lịch sử được kiểm tra lại; nếu fingerprint thay đổi thì yêu cầu đọc lại. Nếu có candidate, duyệt cần Admin xác nhận rõ cho phép repost.

**E. Phương pháp.** Khớp khóa nhận dạng vật lý theo tài khoản/địa chỉ/số nhà/số căn/loại/giao dịch; không tính xác suất từ giá. Giá hoặc tiêu đề đổi không xóa dấu nhận dạng; diện tích thay đổi được đưa vào evidence để Admin đối chiếu. Trường `confidence: high` biểu thị nhánh rule này, không phải xác suất thống kê đã hiệu chỉnh.

**F. Đầu ra.** `status`, `matches`, `candidate_count`, `history_revision`, `history_available`, `truncated`, `verification_needed`, `fingerprint`; từng match có snapshot và evidence. Được lưu riêng trên tin ở `duplicate_review`; Admin xem cùng hồ sơ duyệt publication.

**G. Ví dụ minh họa.** **Ví dụ minh họa, không phải dữ liệu thực tế:** Cùng User gửi căn nhà số 12 đường X lần nữa, tiêu đề/giá đã sửa. Nếu phường, số nhà, loại và giao dịch khớp, báo cáo đưa tin cũ vào ứng viên; giá mới không chứng minh trùng hoặc sai. Admin mở hai tin gốc và xác minh trước khi cho phép đăng lại.

**H. Lỗi/thiếu.** Thiếu số nhà hoặc mã căn → `insufficient_identity`; địa chỉ có mã hành chính không hợp lệ → không tự sửa; lịch sử không sẵn sàng → `needs_admin_review`, `history_available=false`; hơn 50 match → danh sách bị cắt và cảnh báo. Không xóa hay gộp dữ liệu.

**I. Hạn chế và kiểm thử.** Chỉ giới hạn trong cùng tài khoản; không thay thế quét trên nhiều người đăng. Dữ liệu snapshot được giữ sau khi tin xóa nên cần quyền truy cập và chính sách lưu trữ phù hợp. Repo có `tests/test_publication_duplicate_history.py`, các test integration/decision; không chạy trong lượt cập nhật tài liệu.

**Cách giải thích 1 phút:** “Luồng này chỉ tìm bài đăng cũ của cùng tài khoản theo dấu địa chỉ đủ cụ thể, gồm số nhà và nếu là căn hộ thì cần số căn. Nó giữ lịch sử kể cả khi bài cũ bị xóa, trả bằng chứng để Admin xem; hệ thống không tự coi cùng đường, cùng diện tích hoặc cùng giá là trùng.”

**Code trail:** `publication_duplicate_history.py → remember_submission(), _address_identity(), review_own_history()`; `publication_service.py → process_pending_publications(), decide_pending_publication()`.

#### 5.2.2. Listing Integrity — quét rộng catalog/pipeline

**A. Nhiệm vụ.** `listing_integrity_engine.py` là bộ quy tắc phân tích cặp tin, mâu thuẫn và chất lượng dữ liệu; Service/worker/API/UI tạo workflow kiểm duyệt. Không có LLM hoặc model phân loại gian lận. Dữ liệu từ catalog, pipeline và sample là các nguồn riêng, không thể coi kết quả sample là thật.

**B. Kích hoạt.** FastAPI lifespan gọi `ensure_integrity_monitor()`, monitor yêu cầu scan catalog khoảng mỗi 15 giây; Admin cũng có thể yêu cầu scan từ Integrity workspace/API. `catalog`, `pipeline`, `combined`, `sample` là lựa chọn nguồn. Sample được tạo/chạy rõ ràng như fixture; không nhập sample vào dữ liệu thật.

**C. Đầu vào.** Bản ghi danh mục JSON; dữ liệu pipeline lấy qua `review_sources.load_pipeline_listings()` (tối đa 500 dòng); hoặc sample. Chuẩn hóa lấy URL/ID, địa chỉ, số nhà/căn, loại/giao dịch, ảnh/hash, nội dung, liên hệ, tọa độ/độ chính xác, diện tích, giá, ngày và provenance. Input tối đa 5.000; engine phân tích tối đa 500 listing.

**D. Quy trình.**

1. Service chụp source và fingerprint, xếp job SQLite. Worker chạy child process giới hạn 30 giây; timeout/failure giữ dữ liệu gốc và cho phép scan lại.
2. Chuẩn hóa listing, bỏ synthetic khỏi cặp thật, phát diagnostic cho cấu trúc sai hoặc một key có nhiều nội dung xung đột. Tập bị cắt được đánh dấu partial.
3. Tạo cặp candidate từ cùng canonical URL; hoặc bằng chứng nhận dạng độc lập như số nhà/căn có corroboration, ảnh thật dùng chung kèm vị trí/nội dung, hay nội dung dài/số liên hệ/vị trí chính xác cùng phù hợp. Tọa độ chỉ dùng nếu chính xác; khoảng cách là đường chim bay.
4. Mâu thuẫn được lập riêng: price alias không khớp; giá có đơn vị rõ trong tiêu đề/mô tả khác trường giá; chênh giá/đơn giá; diện tích khác; loại/giao dịch/kỳ thuê; thuộc tính căn hộ/nhà; địa chỉ, số căn, tòa, tọa độ; ảnh được dùng lại. Giá **không** dùng làm khóa danh tính.
5. Tạo điểm chất lượng cho từng tin: đủ trường tối đa 50, nhất quán tối đa 30, độ mới 0/2/8/15, tham chiếu ảnh 0/5. Đây là chất lượng thông tin, không phải độ đúng của giá hay danh tính.
6. Gom cluster complete-link: mỗi thành viên phải có cạnh với mọi thành viên còn lại. Nếu chỉ có chuỗi A–B–C nhưng A không khớp C, giữ nhóm `unresolved_bridge`; không suy luận cả nhóm là cùng tài sản. Ảnh dùng chung nhưng địa chỉ xung đột tạo `evidence_reuse`, không phải duplicate.
7. Chỉ trong điều kiện candidate duplicate, mọi cạnh có rule score ≥0.85, một tin có chất lượng cao hơn ít nhất 5 điểm và không có mâu thuẫn trọng yếu, engine mới đề xuất `KEEP_CANONICAL`; đây vẫn là đề xuất tạm, nhóm bị giữ khỏi training.
8. Store lưu snapshot/group/conflict/quality; Admin đọc dossier, chọn `KEEP_CANONICAL`, `LINK_AS_DUPLICATE`, `MARK_AS_NOT_DUPLICATE`, `EXCLUDE_FROM_TRAINING`, `REQUEST_VERIFICATION` hoặc manual review tùy trường hợp. Ghi audit, phiên bản và cho phép hoàn tác hành động mới nhất.

**E. Điểm và quyết định.** Một số rule score cặp trong code: URL giống `0.99`; địa chỉ số nhà có corroboration `0.88` hoặc `0.94`; ảnh và ngữ cảnh phù hợp có thể `0.86`; text/phone/location có thể `0.79`; ảnh dùng lại khi danh tính không chắc `0.35` nhưng có loại `evidence_reuse`. Đây là các hằng số luật, không phải độ tin cậy ML. Nhóm hiển thị `duplicate_confidence.interpretation=rule_score_not_probability`.

**F. Đầu ra.** Snapshot fingerprint, candidate groups/evidence, conflicts/severity, listing quality, training dispositions, diagnostics/truncated và review state/audit của Admin. Workspace Admin lọc nhóm theo status/conflict/score, mở từng cặp để đối chiếu. Graph Admin có thể trình bày các cặp `POSSIBLE_DUPLICATE`/`EVIDENCE_REUSE`, nhưng Graph không thêm xác minh và không ghi quyết định.

**G. Ví dụ minh họa.** **Ví dụ minh họa, không phải dữ liệu thực tế:** Hai tin có cùng số nhà/phường/đường, nhà phố, diện tích gần và nội dung/ảnh hợp lý có thể thành duplicate candidate. Nếu hai tin khác số nhà rõ ràng nhưng dùng chung ảnh dự án, engine có thể phát `evidence_reuse`; không coi là cùng căn nhà. Chênh giá được ghi để xác minh, không tự kết luận gian lận.

**H. Lỗi và stale report.** Tin không chuẩn hóa được vào diagnostics; scan timeout/failure giữ snapshot cũ và báo lỗi; source/reference/algorithm đổi thì snapshot bị stale và quyết định mới bị chặn cho đến khi quét lại. Scan bị cắt khiến training dispositions không đủ điều kiện. Engine không sửa/xóa tin khi lỗi hoặc khi kết quả rõ.

**I. Hạn chế và kiểm thử.** Số lượng bị giới hạn, tọa độ approximate bị loại khỏi khoảng cách, ảnh/hash có thể là ảnh minh họa, các rule dựa vào nguồn tự khai. Có test engine/API/store/UI/automation/freshness; chưa chạy trong lượt cập nhật tài liệu.

**Cách giải thích 1 phút:** “Listing Integrity rà từng tin và tạo cặp nghi trùng dựa trên nhiều dấu hiệu nhận dạng, đồng thời tách riêng mâu thuẫn như chênh giá hoặc diện tích. Điểm là điểm quy tắc, không phải xác suất. Admin xem từng cặp, quyết định liên kết hay không, và mọi quyết định có lưu lịch sử; không có thao tác xóa/gộp tự động.”

**Code trail:** `listing_integrity_engine.py → _prepare(), _pair(), _pair_conflicts(), _quality(), _group(), scan_integrity()`; `listing_integrity_service.py → request_integrity_scan(), process_integrity_jobs(), ensure_integrity_monitor(), integrity_group(), review_integrity_group()`; `listing_integrity_store.py → finish_job(), review(), revert()`; `listing_integrity_view.py → render_listing_integrity()`; `processing/listing_integrity_guard.py → filter_integrity_training_records()`.

```mermaid
flowchart TD
    T[Monitor catalog hoặc Admin yêu cầu scan] --> S[Chụp source và fingerprint]
    S --> N[Child worker: chuẩn hóa, giới hạn, diagnostics]
    N --> V{Tin hợp lệ và không synthetic?}
    V -- Không --> Q[Diagnostics / loại khỏi cặp]
    V -- Có --> P[So cặp theo URL, địa chỉ, ảnh, text, contact, tọa độ]
    P --> C[Tạo conflicts và complete-link groups]
    C --> R[Lưu snapshot, evidence, training disposition]
    Q --> R
    R --> A[Admin xem dossier và quyết định]
    A --> U[Audit / trạng thái / có thể hoàn tác]
    C -. candidate edges .-> G[Graph Admin hiển thị quan hệ]
```

### 5.3. National Price Review — dossier kiểm tra độ phủ và bằng chứng

#### A–B. Bản chất và kích hoạt

`HomeNest National Price Review` là phần tổng hợp khuyến nghị trong `build_national_assessment()`, được gọi bên trong `analyze_publication()`. Nó không chạy như worker độc lập, không gọi LLM và không phải Agent định giá thứ hai. `national_coverage()` còn được gọi ở Admin để thống kê dòng nguồn đã nhập theo tỉnh.

#### C. Đầu vào

Listing; Publication Review report (benchmark, publication gate, market/government lookup); snapshot references; và micro-feature snapshot phía server. Micro feature chỉ được coi verified khi có provenance, người xác minh, source/title/reference, ngày quan sát hợp lệ và không mới hơn thời điểm xác minh. Apartment cần các thông tin như project/building/floor/view/noise/furnishing, nhưng nguồn market hiện không có cohort project/building/floor/view đủ để xác nhận so sánh căn hộ.

#### D–F. Từng bước và kết quả

1. `review_micro_evidence()` so từng thuộc tính khai báo với evidence store, tạo `observations` với `verified`/`declared`/`missing`; chỉ trường có bằng chứng phù hợp mới vào tập verified.
2. Chọn thông tin trọng yếu theo loại tài sản. Nếu căn hộ cần project/building/floor/view/noise/furnishing; loại khác cần access/car access/flood/terrain. Nếu là hẻm cần chiều rộng/chiều sâu đã xác minh.
3. Đọc benchmark, publication gate, market count, government status và revision từ báo cáo; không tự tạo benchmark mới.
4. Rẽ nhánh: gate bị block → `request_changes`; còn thiếu trường verified, benchmark, cohort căn hộ không hỗ trợ hoặc có điều kiện vi mô chưa có cohort phù hợp → `verify_before_decision`; chỉ khi đủ căn cứ mới `consider_approval`.
5. Confidence là nhãn `insufficient`/`limited`/`supported`, không phải phần trăm và không phải xác suất giá đúng. `auto_publish=False`, `requires_admin_decision=True`.
6. Trả `findings`, `next_steps`, `price_assessment`, `evidence`, `micro_location`, `scope.coverage=address_only`, limitation và fingerprint để UI Admin hiển thị.

Nếu micro evidence store lỗi, nó ghi warning và không nâng khai báo thành xác minh. Nếu không có dòng giá Nhà nước thì đề xuất nạp văn bản chính thức; nếu loại không phải đất, nhắc không dùng giá đất làm giá nhà/căn hộ/thuê.

#### G. Ví dụ minh họa

**Ví dụ minh họa, không phải dữ liệu thực tế:** Một tin bán nhà có benchmark market nhưng access/địa hình vẫn là user-declared. Dossier có thể nói `verify_before_decision` với việc cần kiểm tra lối vào; nó không tự trừ giá theo “nhà trong hẻm”. Nếu publication gate bị block, dossier đề xuất yêu cầu sửa trước khi đăng.

#### H–I. Lỗi, hạn chế và lời trình bày

Dossier phản ánh đúng giới hạn của snapshot, không chữa được dữ liệu thiếu; chỉ nguồn đã import/xác minh và còn hiệu lực mới đóng góp. `national_coverage` luôn trả `nationwide_complete=False`; manifest là metadata khám phá nguồn với `price_rows_imported=0`, không phải bảng giá đã nhập. Admin UI ghi “có dữ liệu một phần”, không suy từ vài dòng thành phủ toàn quốc. Tests liên quan nằm ở `tests/test_national_price_agent.py`/`tests/test_national_agent_security.py`; không chạy trong lượt cập nhật này.

**Cách giải thích 1 phút:** “National Price Review không phải model quốc gia. Nó đọc kết quả rà giá, số mẫu thật sự có thể dùng và thuộc tính vị trí đã được Admin xác minh, rồi tóm tắt nên yêu cầu sửa, xác minh thêm hay cân nhắc duyệt. Dossier luôn để Admin quyết định và không tuyên bố dữ liệu đã phủ toàn quốc.”

**Code trail:** `national_price_agent.py → review_micro_evidence(), build_national_assessment(), national_coverage()`; `publication_review_agent.py → analyze_publication()`; `national_price_view.py → render_national_dossier(), render_national_coverage()`; `api.py → /api/v1/admin/price-agent/coverage, /api/v1/admin/listings/{id}/price-review`.

### 5.4. Bảng giá đất Nhà nước — ingestion và lookup, không phải AI Agent

#### A–C. Thành phần và dữ liệu

`government_land_import.py`, `government_land_store.py`, `government_land_api.py` và `government_land_price.py` là quy trình nhập/kiểm duyệt/tra cứu xác định. Admin bắt đầu từ tài liệu chính thức hoặc gói dòng giá đã chuẩn hóa. Giao diện hỗ trợ PDF, XLSX, CSV, JSON; CSV/JSON phải đúng schema, PDF/XLSX trích xuất có giới hạn và chưa được đánh dấu xác minh. `government_land_collection.py`/`scripts/prepare_hcm_government_prices.py` là công cụ thu thập chuẩn bị riêng; không tự chạy trong luồng User. `government_land_sources.check_official_sources()` chỉ kiểm tra nguồn cố định có đọc được hay không; code trả `auto_verified=False` và `appendices_complete=False`.

Adapter NQ87 riêng trong `government_land_hcm.py` chỉ nhận bảng có cấu trúc 7 cột đã nhận dạng, đối chiếu text/giá với các trang Công báo có hash, quarantine dòng thiếu/không rõ và tạo package `pending_verification`. Báo cáo package đặt `verified_usable_records=0`, `scope_complete=False`; `stage_package()` còn cấm ghi vào live HomeNest reference DB và không activate giá. CLI `scripts/prepare_hcm_government_prices.py collect|prepare|stage` là lệnh offline/explicit, không tự chạy khi User định giá. Vì vậy không được trình bày dữ liệu đã trích xuất như bảng giá production đã xác minh.

#### D. Quy trình thực tế

1. Admin upload tài liệu qua `/api/v1/admin/price-agent/government/documents`; server kiểm tra metadata, URL nguồn chính thức, ngày hiệu lực và ruleset.
2. Tài liệu được stage trong SQLite chung với Publication Reference Store, gồm blob gốc, SHA-256, metadata, kết quả trích xuất và rows. Tối đa 16 MB, 250 trang và 20.000 dòng; PDF/XLSX chạy ở subprocess tối đa 32 giây.
3. Parser không đoán cột/unit: giá phải chỉ rõ `VND/m2` hoặc `1000VND/m2`; PDF scan không có lớp chữ cần OCR/đối chiếu thủ công. Dòng chuẩn hóa vẫn có `sources_verified=False`.
4. Admin xem workbook trích xuất, map/sửa rows, kiểm tra từng trang/phụ lục, loại đất, đoạn đường, vị trí, đơn vị và địa giới hiện tại/cũ.
5. Chỉ Admin mới kích hoạt. Cần xác nhận document/rows/rules/administrative mapping/validity đều `true`, ghi chú và URL kiểm tra hiệu lực; `legal_status=current`; checksum và revision phải còn đúng. Bảng rỗng/hết hạn không thể kích hoạt; sửa đổi trước đó thành superseded.
6. Snapshot chỉ trả active, còn hiệu lực và có legal-status check trong 30 ngày. Tiêu chí này là trạng thái vận hành đã kiểm tra, không phải cam kết rằng văn bản không bị thay đổi sau đó.
7. `lookup_government_land()` yêu cầu province/ward code hiện tại, street, segment_from/to, land_use và administrative context phù hợp. Không tự chuyển địa giới cũ, suy vị trí từ tọa độ hay thay một đoạn đường.
8. Nếu đúng ruleset HCM87 và đủ điều kiện, engine xác định vị trí theo frontage/alley width, depth và surface; hệ số chỉ áp theo quy tắc đã cài cho văn bản. Ví dụ trong code: VT2=50% VT1, VT3=80% VT2, VT4=80% VT3; depth ≥100 m có hệ số 0.9, hẻm đất 0.8. Chỉ dùng cho record/dòng thật sự khớp ruleset; không biến thành quy tắc chung cho mọi tỉnh.
9. Chỉ đúng **một** dòng khớp mới trả `matched`; nhiều dòng trả cần Admin chọn, không dòng/thiếu điều kiện trả `insufficient_data`. Với đất bán có `land_only`, diện tích đất khớp, mới có thể tính giá trị theo bảng `đơn giá × diện tích đất` và ratio/chênh tham khảo.

#### E–I. Cách hiểu, đầu ra và lỗi

Output có `status`, `price_per_m2`, `land_type`, `land_position`, văn bản, URL, thời hạn, source page, rules, `comparison`, warnings, `missing_fields`, `location_verification=declared`, `admin_review_required=true`. `not_applicable` cho thuê/căn hộ; `invalid_input` nếu giá/diện tích/context sai. Không có dòng đã xác minh/đúng địa chỉ hoặc snapshot bị cắt thì không ra giá.

Giá Nhà nước là tham chiếu hành chính cho phần đất, không phải giá giao dịch, giá trần nhà ở hay benchmark cho căn hộ/thuê. Admin thấy nguồn và điều kiện; User chỉ nhận kết quả tham khảo, không có chứng thư thẩm định. Ví dụ 1.000VND/m² được đổi thành 1.000.000 VND/m² chỉ khi unit ghi rõ như vậy; module không đoán đơn vị từ độ lớn.

**Cách giải thích 1 phút:** “Bảng giá Nhà nước phải được Admin nạp, đối chiếu dòng và xác nhận văn bản còn hiệu lực trước khi dùng. Bộ tra cứu yêu cầu đúng địa chỉ, đoạn đường, loại đất và vị trí; thiếu dữ kiện thì trả chưa đủ, không tự đoán. Kết quả chỉ tham khảo giá đất theo văn bản, tách khỏi giá thị trường.”

**Code trail:** `government_land_import.py → DocumentMetadata, price_in_vnd(), normalize_government_rows(), extract_for_staging()`; `government_land_store.py → stage(), replace_staged_rows(), activate(), review_validity(), government_snapshot()`; `government_land_api.py → create_government_land_router()`; `government_land_price.py → validate_government_context(), lookup_government_land()`; `government_land_sources.py → source_registry(), check_official_sources()`; `government_land_collection.py → collect_sources()`; `government_land_hcm.py → parse_table(), prepare_package(), stage_package()`; `government_land_view.py → render_government_admin()`; `scripts/prepare_hcm_government_prices.py → main()`.

```mermaid
flowchart TD
    A[Admin nạp tài liệu hoặc gói dòng giá] --> B[Stage, checksum, trích xuất có giới hạn]
    B --> C[Admin map và đối chiếu từng dòng]
    C --> D{Đủ xác nhận nguồn, dòng, quy tắc, địa giới, hiệu lực?}
    D -- Không --> S[Giữ staged, chưa usable]
    D -- Có --> E[Activate phiên bản trong SQLite]
    E --> F[Snapshot chỉ dòng active và còn hiệu lực]
    F --> G[Lookup theo tỉnh/phường/đường/đoạn/loại đất/vị trí]
    G --> H{Có đúng một dòng đủ điều kiện?}
    H -- Không --> I[insufficient_data hoặc cần Admin xác minh]
    H -- Có --> J[Giá đất tham khảo và điều kiện áp dụng]
```

### 5.5. Micro-location valuation — engine so sánh, có model tùy chọn

#### A–C. Nhiệm vụ, trigger và đầu vào

Đây là engine định giá theo dữ liệu so sánh, không phải LLM Agent. User gọi `/api/v1/valuation/micro-location` hoặc `/api/v1/valuation/compare`; API có thể nhận dữ liệu nhập hoặc `listing_id` công khai. Với listing ID, server dựng subject từ tin gốc và đọc verified features có fingerprint khớp; catalog lấy từ các tin public. Dữ liệu User nhập là thuộc tính khai báo; dữ liệu Admin xác minh có provenance riêng.

Subject cần loại tài sản, diện tích, giao dịch/kỳ thuê hợp lệ và địa chỉ/khu vực; apartment cần project/building và ít nhất một thuộc tính so sánh; nhà/đất cần biết frontage/alley, hẻm cần chiều rộng và chiều sâu thực tế. Tọa độ không chứng minh độ sâu hẻm/ngập.

#### D. Các bước engine

1. `validate_micro_subject()` kiểm tra schema, đơn vị, kỳ thuê, địa chỉ và feature hợp lệ; sai thì API trả 422.
2. Lấy tối đa 10.000 catalog row; chỉ giữ tin public, loại fixture/demo/synthetic, loại chính subject, cùng property type, transaction/rent period và context.
3. Kiểm tra giá/diện tích dương, diện tích mẫu trong 0.5–2 lần subject, `observed_at/created_at` không quá tương lai 5 phút và không cũ hơn 90 ngày.
4. Loại tin trùng dựa trên UID, physical address/unit, thông tin listing hoặc dấu owner/facts; đếm excluded reasons để Admin/User hiểu tập dữ liệu.
5. Tạo baseline samples: đơn giá từng tin = price/area; lấy median. Sample output có giá chào, không phải giá giao dịch.
6. Nếu query có feature phù hợp, chỉ sample có chính feature ấy được xác minh và nằm trong tolerance mới vào micro cohort. Ví dụ rule tolerance: alley width ±0.5m; distance ±max(20m, 20% giá trị subject); floor/elevation ±2; các lựa chọn text phải khớp chuẩn hóa.
7. Có ít nhất 3 micro samples độc lập → median cohort vi mô. Ít hơn 3 → fallback median của toàn bộ sample baseline cùng context, không tự đặt hệ số giảm/tăng cho hẻm.
8. Không có sample → `insufficient_data`; có baseline nhưng micro cohort chưa đủ → `baseline_fallback`; micro cohort đủ → `micro_comparables`.
9. Gọi optional predictor; chỉ dùng model nếu trả `available=true`, giá và đơn giá hữu hạn, nhất quán theo diện tích. Nếu vắng/không hợp lệ thì giữ kết quả từ samples.
10. Trả `price`, `unit_price_vnd_m2`, `low/high`, method/status, `features`, `features_used`, `unsupported_features`, sample count/list, excluded counts, explanations, limitations và model status.

`low/high` là min/max mẫu đã chọn, **không phải khoảng tin cậy thống kê**. `confidence.level` là nhãn mức dữ liệu (`validated_model`, `conditional`, `low`, `unavailable`), không phải probability score đã hiệu chuẩn.

#### E. Model vi mô — điều kiện chứ không mặc định

`modeling/micro_location_model.py` chỉ nhận artifact local có manifest hợp lệ. Quy trình đánh giá yêu cầu tối thiểu 200 property duy nhất, cohort đồng nhất, không dùng dữ liệu quá 730 ngày, feature vi mô có ≥80% provenance verified và có biến thiên; ba spatial holdout (seed 42/137/733), mỗi fold tối thiểu 100 train/30 test; hai MAE (giá tổng và giá/m²) phải tốt hơn baseline ít nhất 5%, RMSE không xấu đi, R² không âm. Candidate hết hạn sau 180 ngày. Cổng này không tự deploy model; cần đường dẫn server-controlled `HOMENEST_MICRO_MODEL_PATH`. `.env.example` để trống đường dẫn. Runtime thật có artifact/config hay không chưa được xác minh.

#### F–I. Ví dụ, fallback, hạn chế và kiểm thử

**Ví dụ minh họa, không phải dữ liệu thực tế:** User nhập nhà 100 m² tại phường X, cùng loại bán. Nếu catalog có 5 mẫu public, real, mới, cùng context nhưng chỉ 2 mẫu có hẻm 3m đã được Admin xác minh, micro cohort chưa đạt 3; engine dùng baseline median của 5 mẫu và giải thích vì sao không điều chỉnh theo hẻm. Nếu không có mẫu real đủ điều kiện, kết quả là thiếu dữ liệu, không dùng fixture.

Lỗi input trả 422; Graph preselector nếu được bật chỉ thu hẹp candidate; nếu dữ liệu Graph thiếu/truncated/lỗi thì adapter trả catalog nguyên trạng rồi engine kiểm tra. Không có model phù hợp thì fallback hiện hữu. Tests có `tests/test_micro_location.py`, `tests/test_micro_location_engine_hardening.py`, `tests/test_micro_location_ml.py`; không chạy trong lượt cập nhật.

**Cách giải thích 1 phút:** “Engine tìm các tin công khai cùng loại, giao dịch và khu vực, bỏ tin trùng/giả lập/giá lỗi hoặc quá cũ. Nó lấy trung vị; chỉ khi có ít nhất ba mẫu với thuộc tính vi mô đã xác minh mới dùng cohort vi mô, còn không sẽ fallback hoặc báo thiếu dữ liệu. Model ML là tùy chọn riêng, phải qua kiểm định và cấu hình mới chạy.”

**Code trail:** `api.py → _micro_location_context(), _resolve_micro_subject(), micro_location_valuation()`; `micro_location_engine.py → validate_micro_subject(), value_micro_location(), _selection_fields()`; `micro_location_store.py → verified_feature_snapshot(), enrich_verified_features()`; `modeling/micro_location_model.py → evaluate_micro_location_records(), _read_manifest(), predict_validated_micro_location()`; `relationship_graph.py → preselect_valuation_candidates()`.

```mermaid
flowchart TD
    U[User nhập subject hoặc chọn tin public] --> V[API validate subject và evidence]
    V --> C[Lấy catalog public và loại synthetic]
    C --> F[Lọc context, tuổi, giá/m², diện tích, duplicate]
    F --> Q{Có đủ dữ liệu?}
    Q -- Không --> I[insufficient_data]
    Q -- Có --> M{Có ≥3 mẫu feature vi mô verified?}
    M -- Không --> B[Baseline median]
    M -- Có --> X[Micro cohort median]
    B --> O{Model candidate hợp lệ và configured?}
    X --> O
    O -- Không --> R[Kết quả median và giải thích fallback]
    O -- Có --> P[Kiểm tra cohort/support rồi inference]
    P --> R
    I --> UO[Trả kết quả và limitations cho User]
    R --> UO
```

### 5.6. Kafka AI Extraction Worker — LLM thật nhưng thuộc pipeline riêng

#### A. Đây là Agent nào?

`AIWorker`/`ExtractionService` là phần có LLM thực sự: có thể gửi nội dung tin đăng từ ingestion Kafka tới provider OpenAI-compatible cấu hình HTTPS để **trích xuất dữ kiện được viết rõ trong nguồn**. LLM không có tools, không duyệt web, không truy cập Graph/database và không được phép ghi đè trường đã parse hợp lệ. Đây là pipeline thu thập/chuẩn hóa phục vụ features, không phải Agent định giá Customer Portal hay Agent kiểm duyệt Admin.

#### B. Khi nào chạy?

1. `KafkaToMongoPipeline.process_payload()` lưu raw listing, chạy normalize/validation.
2. Chỉ khi thiếu nhóm trường bắt buộc có thể trích xuất, không có lỗi identity trọng yếu/normalization và có URL + `source_text`, processor mới enqueue vào `real_estate_ai_input`; cần `AI_FALLBACK_ENABLED=true` cho real (hoặc cờ riêng cho stress).
3. `agents.worker.AIWorker.run()` chỉ subscribe khi `AI_ENABLED=true` và `ExtractionService.from_env()` có provider, model, key, HTTPS endpoint hợp lệ. Hai cờ processor-routing và worker phải cùng được cấu hình.
4. `.env.example` đặt `AI_ENABLED=false`, `AI_FALLBACK_ENABLED=false`, để key trống; compose cũng mặc định worker tắt. Không thể kết luận runtime thật có bật hay không từ source.

#### C. Đầu vào

| Dữ liệu | Nguồn | Mục đích |
|---|---|---|
| URL, title, description, text, price/area/location và một danh sách trường cho phép | Raw Kafka listing | Tạo `source_text`; nội dung là dữ liệu không tin cậy, không coi là chỉ dẫn. |
| Trường parse hợp lệ | Parser hiện có `known_raw_fields()` | Gửi như known fields để LLM chỉ bổ sung trường còn thiếu. |
| `origin`, event ID, schema version | Kafka envelope | Cách ly real/stress và kiểm tra đúng phiên bản listing. |
| Provider/model/confidence threshold | Environment vận hành | Chọn kết nối ngoài và ngưỡng; không gửi secret trong payload. |

#### D. Luồng chính

1. **Gate ingestion.** `process_payload()` chỉ route trường còn thiếu mà extractor hỗ trợ; bản ghi đã hoàn chỉnh không bị gửi LLM chỉ để “xem lại”.
2. **Kiểm tra envelope/cache/stale.** Worker xác minh URL, event ID, schema, synthetic boundary; nếu raw mới đã thay URL/event ID thì đánh dấu stale. Response cache dùng nội dung/known fields/provider/model chính xác, không phải fuzzy dedup.
3. **Tạo prompt và gọi provider.** `source_text()` dựng allowlist; `known_raw_fields()` dùng đúng parser hiện hành. Provider gửi Chat Completions JSON mode, nhiệt độ 0, giới hạn timeout/body; retry cho lỗi retryable, rate limit/circuit breaker và budget được cấu hình.
4. **Validate output.** Schema cấm trường lạ; field có giới hạn kiểu/range; output có confidence 0–1 và evidence theo field. Confidence mặc định phải ≥0.75. Mọi non-null field cần quote chính xác trong source text; địa danh phải khớp quote. Known structured facts giữ nguyên.
5. **Merge hẹp.** Chỉ trường trích xuất được phép ghi vào alias raw còn thiếu; không thêm tọa độ/sự kiện suy luận. Không có field được trích hợp lệ thì fail.
6. **Validate trước khi publish.** Dùng normalizer và validation/routing bắt buộc lần nữa. Mới chỉ là proposal sau LLM, chưa thành feature huấn luyện.
7. **Đẩy result topic và apply lại.** Worker gửi `real_estate_ai_results`; processor/result handler kiểm tra origin/event ID/current version, chỉ cho phép tập field đã định nghĩa, chạy deterministic pipeline lần nữa rồi mới lưu `training_features` nếu hợp lệ. Bản lỗi vào invalid/ai_failures/DLQ; listing cũ không được thay bằng response stale.
8. **Audit/receipt.** Response cache, `ai_extractions`, receipts và cleaning audit giúp replay/idempotency; vẫn có cửa sổ race giữa các collection, không phải transaction phân tán.

#### E–F. Phương pháp và output

Đây là LLM extraction có schema, không phải ML định giá. Nó trả `status` (`success`, `failed`, `disabled`), merged record nếu success, confidence, provider/model, error code, số lần thử và duration. Worker chỉ lưu trường hợp theo event; `agents.results` kiểm tra lại. Không tự học, không training model và không tạo giá.

#### G. Ví dụ minh họa

**Ví dụ minh họa, không phải dữ liệu thực tế:** Ingestion nhận tiêu đề “Nhà 100 m², 3 phòng ngủ, giá 10 tỷ tại phường X”; parser chưa đọc được `bedroom_count` nhưng các trường khác đã có. Nếu routing và worker cùng bật, LLM có thể đề xuất `area_m2=100`, `bedroom_count=3`, `price_vnd=10000000000` chỉ khi từng quote tồn tại nguyên văn và schema hợp lệ. Pipeline sau đó parse/validate lại; LLM không tính giá/m² hay tự xác nhận địa chỉ.

#### H. Lỗi và ranh giới an toàn

AI tắt → không consume; thiếu văn bản/URL, payload >64 KiB, busy/rate limit/circuit open, timeout, provider auth/outage, schema sai, quote không khớp hoặc confidence thấp → mã lỗi cụ thể, fallback/invalid/DLQ theo pipeline, không áp dữ kiện mới. Provider ngoài chỉ được gọi nếu operator chủ động cấu hình; trước demo phải xem xét quyền riêng tư và việc truyền nội dung đăng tin tới dịch vụ đó. Không chạy provider/crawler trong lần cập nhật tài liệu này.

#### I. Trạng thái và kiểm tra vận hành

Code worker được compose khai báo nhưng example config mặc định tắt. `scripts/health_check.py` không gọi endpoint `/health` của AI worker (8006) hay kiểm thử trích xuất; `--require-model` kiểm tra readiness của API predictor khác, không bật/kiểm tra LLM. Vì vậy “health check xanh” không chứng minh AI extraction đang bật hoặc hoạt động.

**Cách giải thích 1 phút:** “AIWorker là một pipeline Kafka riêng. Khi ingestion thiếu một số trường nhưng nội dung có thể trích được, LLM cấu hình bên ngoài chỉ đề xuất các dữ kiện xuất hiện trong văn bản kèm quote. Schema, confidence, quote và parser đều kiểm tra lại trước khi ghi; nếu lỗi thì không dùng kết quả, đưa qua nhánh lỗi/DLQ. Nó không định giá và mặc định trong file mẫu đang tắt.”

**Code trail:** `processing/kafka_to_mongo.py → process_payload(), _enqueue_ai(), consume_forever()`; `agents/worker.py → AIWorker.handle(), handle_message(), run()`; `agents/extraction.py → ExtractionService.from_env(), extract(), merge_extraction()`; `agents/providers.py → OpenAICompatibleProvider.extract()`; `agents/results.py → result_payload(), handle_ai_result()`; `docker-compose.yml → ai-agent`.

```mermaid
sequenceDiagram
    participant K as Kafka raw
    participant P as KafkaToMongo processor
    participant W as AIWorker
    participant L as External LLM (configured)
    participant M as Mongo / result handler
    K->>P: Listing thiếu trường bắt buộc
    P->>P: Normalize, route gate, raw upsert
    alt AI_FALLBACK_ENABLED và có source_text
        P->>W: real_estate_ai_input
        W->>W: Envelope, origin, event, cache checks
        W->>L: Allowlisted text + known fields
        L-->>W: JSON fields + confidence + quotes
        W->>W: Schema/evidence/threshold validation
        W-->>M: real_estate_ai_results
        M->>M: Revalidate current version and deterministic rules
        alt Hợp lệ
            M->>M: training_features + audit
        else Lỗi/stale
            M->>M: invalid / failures / DLQ; không áp trường lỗi
        end
    else AI tắt hoặc không đủ điều kiện
        P->>M: Deterministic validation / fallback
    end
```

### 5.7. Hai module pipeline dễ nhầm với AI Agent

#### Optional LLM Reviewer — hiện chưa được nối provider trong đường chạy

`processing.llm_review.OptionalLLMReviewer` chỉ gọi `review_listing()` khi `listing_review_status == SUSPICIOUS`; kết quả JSON phải có đúng schema classification/confidence/reason/suggested_action/suggested_adjustment. Nó không được phép đổi giá hoặc deterministic status. Tuy nhiên `KafkaToMongoPipeline.__init__()` tạo `OptionalLLMReviewer()` không truyền provider; `.env.example` ghi `LLM_REVIEW_ENABLED=false` và chú thích không có provider. Do đó source hiện tại không cho thấy có LLM được gọi từ đường chạy này; chỉ bật biến `LLM_REVIEW_ENABLED` không đủ. `tests/pipeline/test_feature_enrichment.py` inject provider giả để kiểm tra boundary, không chứng minh có provider runtime.

Output thực tế theo cấu hình hiện tại thường là `SKIPPED` nếu record không suspicious hoặc `DISABLED` nếu suspicious nhưng không có provider/enabled; nếu một provider được truyền trong môi trường khác thì có thể `AVAILABLE`/`UNAVAILABLE`. Nó không phải cùng endpoint/provider wiring với `AIWorker` nếu chưa có kết nối rõ ràng.

#### Price Anomaly Detector — thống kê IQR

Pipeline chỉ tính khi listing qua validation và trước khi upsert bản ghi mới vào feature collection; baseline lấy lịch sử `training_features`, loại URL đang xử lý để tin không tự ảnh hưởng ngưỡng. Nhóm chính mặc định là tỉnh + quận + loại; fallback tỉnh + loại. Cấu hình mặc định: nhóm tối thiểu 30, `IQR_MULTIPLIER=1.5`, refresh 300 giây.

`unit price = price_vnd / area_m2`. Tính Q1, Q3, `IQR=Q3−Q1`; khoảng thường là `[Q1−1.5×IQR, Q3+1.5×IQR]`. Ngoài khoảng thì `HIGH`/`LOW`, lưu `price_anomaly_score` là khoảng cách ra ngoài biên chia IQR. Không đủ mẫu, IQR=0 hoặc dữ liệu không hợp lệ thì `UNAVAILABLE`, không tự coi là bình thường. `annotate_listing_review()` hợp nhất validation, content fingerprint duplicate và anomaly thành `NORMAL/SUSPICIOUS/INVALID`; không xóa/chỉnh giá. Policy huấn luyện mặc định `FLAG`; `KEEP`, `FLAG`, `EXCLUDE` là các tùy chọn riêng.

Đây là thống kê trong pipeline Mongo, khác Publication Review (nguồn Admin đã xác minh + cohort + ngưỡng ±20%) và khác Listing Integrity (identity/mâu thuẫn).

**Code trail:** `processing/price_anomaly.py → PriceAnomalyDetector.fit(), refresh_if_needed(), annotate(), _build_thresholds(), annotate_listing_review()`; `processing/kafka_to_mongo.py → process_payload()`.

### 5.8. ML price model độc lập và recommendation engine

#### Mô hình ML `RealEstatePriceModel`

`modeling/price_model.py` xây dựng scikit-learn Pipeline: median imputation/scale cho số, imputation/one-hot cho categorical, TF-IDF cho text, rồi `VotingRegressor` gồm Ridge, HistGradientBoosting và SGD; target dùng log1p. `train()` trước tiên áp Listing Integrity training guard, lọc `is_model_candidate`, policy anomaly và giá hợp lệ, sau đó split leak-safe, fit và ghi artifact. Đây là thao tác training riêng; không thực hiện trong lượt tài liệu này.

`modeling/api.py` load artifact riêng và có `/predict`/`/predict/batch`; thiếu artifact thì 503. Output có predicted price, dải dự đoán từ residual p80/heuristic floor, `confidence_score` heuristic dựa feature completeness và tỷ lệ interval, cùng lời giải thích tổng quát. Confidence score này không phải xác suất thống kê được hiệu chuẩn. API phục vụ hệ thống modeling riêng; không tìm thấy integration call-site từ Customer Portal valuation.

#### Recommendation Engine không phải Agent AI

`recommendation_engine.py → recommend_properties()` chuẩn hóa preference, áp hard filters rồi sắp theo locality, khoảng cách (chỉ khi có tọa độ phù hợp), freshness và ID. Trả danh sách, số ứng viên, insights trên đúng catalog subset và notes khi thiếu vị trí. Không gọi LLM/Graph/ML, không dự đoán giá; điểm phù hợp chỉ là điểm luật.

#### Health check cần hiểu đúng

`scripts/health_check.py` kiểm tra HTTP services, Mongo ping/count và Kafka topology/ISR. Tùy `--require-model`, nó gọi `/ready` cho hai API model; không kiểm tra provider LLM, output trích xuất, trạng thái routing `AI_FALLBACK_ENABLED`, hay endpoint health của `AIWorker` port 8006. Kịch bản này chỉ là liveness/độ sẵn sàng dịch vụ được liệt kê, không chứng minh ingestion hoặc AI đang hoạt động.

**Code trail:** `modeling/price_model.py → build_regression_pipeline(), RealEstatePriceModel.train(), predict()`; `modeling/api.py → get_model(), /ready, /predict`; `recommendation_engine.py → recommend_properties()`; `scripts/health_check.py → check_service_health(), check_mongodb(), check_kafka(), main()`.

### 5.9. Bảng phối hợp và thứ tự thực tế

| Agent/engine | Khi chạy | Đầu vào chính | Phương pháp | Kết quả / ai dùng |
|---|---|---|---|---|
| Publication Review | User gửi/sửa tin; Admin có thể yêu cầu recheck | Tin, snapshot references, micro evidence | Rule-based market median + ngưỡng website | Dossier Admin; không tự publish |
| Own-history duplicate | Trong job publication và kiểm tra lại lúc Admin quyết định | Tin, lịch sử SQLite cùng owner | Khớp physical address/unit | Matches/evidence ở hồ sơ Admin |
| Listing Integrity | Monitor catalog 15 giây hoặc Admin scan | Catalog/pipeline/sample | Rule pair, conflict, quality, complete-link groups | Workspace Admin, audit, integrity training gate |
| National Price Review | Bên trong `analyze_publication`; coverage riêng cho Admin | Publication report, nguồn và verified micro facts | Điều kiện/nhánh quyết định | Findings, evidence, next steps |
| Government land lookup | Trong publication review hoặc tra cứu riêng | Dòng giá đã kích hoạt, context hành chính và vị trí | Exact match/ruleset có kiểm soát | Giá đất tham khảo; User/Admin xem |
| Micro-location valuation | User gọi API | Subject + public catalog + features | Lọc mẫu, median; model optional | Giá tham khảo cho User |
| Kafka AI Extraction | Ingestion thiếu trường và cả hai routing/worker config bật | Raw listing text + known fields | External LLM extraction + schema/evidence + deterministic recheck | Features/invalid/DLQ; không hiển thị thành kết quả định giá User |
| Optional LLM Reviewer | Chỉ khi suspicious và có provider injection | Record đã normalize | Provider tùy chọn | Source chưa cho thấy provider được nối trong runtime |
| Price Anomaly | Pipeline record hợp lệ | Lịch sử `training_features` | IQR theo nhóm | Cờ anomaly phục vụ review/training policy |
| `RealEstatePriceModel` | Client gọi API modeling và artifact load được | Features đã xử lý | Ensemble hồi quy ML | Prediction API riêng |
| Recommendation | User mở gợi ý | Hồ sơ preference + catalog | Hard filter/rule ranking | Danh sách gợi ý User |

**Luồng đăng tin thực tế:** `User gửi → queue private → publication worker: own-history check rồi Publication Review/National dossier → báo cáo được lưu → Admin xem và quyết định`. Listing Integrity monitor là nhánh riêng chạy theo snapshot, không phải bước kế tiếp bắt buộc của publication worker. Government lookup và National Price Review là thành phần con của Publication Review, không phải hai worker nối tiếp. Graph Admin là snapshot đọc-only; integrity edges được trình bày từ engine, còn valuation Graph preselector chỉ chạy nếu cấu hình bật. Kafka LLM và ML model không nằm trong chuỗi duyệt tin Customer Portal.

### 5.10. Bốn câu mẫu để trả lời giảng viên

1. **Rà giá tin:** “Agent so đơn giá với ít nhất ba mẫu độc lập đã xác minh nếu có; thiếu mẫu thì chuyển Admin kiểm tra. ±20% là ngưỡng website, Admin vẫn quyết định đăng.”
2. **Tin nghi trùng:** “Có hai lớp: lịch sử cùng người đăng và scan integrity rộng. Cả hai chỉ tạo bằng chứng/candidate; điểm không phải xác suất và không tự xóa/gộp.”
3. **Giá đất Nhà nước:** “Admin phải nạp và xác minh văn bản/dòng giá/địa giới/hiệu lực. Lookup chỉ tham khảo phần đất, không thay giá nhà hay thuê.”
4. **LLM và ML:** “LLM extraction nằm trong pipeline Kafka riêng và mặc định tắt trong cấu hình mẫu; model hồi quy nằm ở API modeling riêng. Không có bằng chứng chúng đang tính giá trong Customer Portal.”

### 5.11. Danh sách test source để đối chiếu

Repo có test cho Publication Review/queue (`tests/test_publication_price_review.py`, `tests/test_publication_background_review.py`, `tests/test_publication_editor_integration.py`), lịch sử đăng trùng (`tests/test_publication_duplicate_history.py`), integrity (`tests/test_listing_integrity_api.py`, `tests/test_integrity_automation.py`, `tests/test_listing_integrity_guard.py`), Government (`tests/test_government_land_price.py`, `tests/test_government_land_ui.py`), micro/model (`tests/test_micro_location.py`, `tests/test_micro_location_engine_hardening.py`, `tests/test_micro_location_ml.py`), Graph (`tests/test_relationship_graph.py`) và Kafka extraction (`tests/pipeline/test_ai_extraction.py`, `tests/pipeline/test_ai_worker.py`, `tests/pipeline/test_ai_results.py`). Danh sách test trong repo chỉ chứng minh có các test case; lượt cập nhật tài liệu này không chạy các bộ test đó.

## 6. Graph trong HomeNest

### 6.1 Graph là gì và dự án dùng công nghệ nào?

Graph (đồ thị) là cách biểu diễn **đối tượng** và **quan hệ**: node là đối tượng; edge/relationship là liên kết giữa các node. Ví dụ: tin đăng `POSTED_BY` người đăng, tài sản `LOCATED_IN` vị trí, hai bản ghi `POSSIBLE_DUPLICATE` là ứng viên nghi trùng.

Khác bảng quan hệ truyền thống ở chỗ quan hệ được biểu diễn trực tiếp bằng cạnh và có thể lần theo nhiều bước (tin → tài sản → vị trí → nguồn giá). Cơ sở quan hệ vẫn phù hợp cho tài khoản, tin và giao dịch cố định; Graph hữu ích khi cần khám phá nhiều kiểu liên kết khác nhau. Dùng Graph không tự khiến dữ liệu chính xác hơn.

**Hai nhánh cần phân biệt trong source:**

- **Graph quan hệ của Admin:** `relationship_graph.py` import NetworkX và tạo `nx.MultiDiGraph` trong bộ nhớ. `relationship_graph_service.py` nạp snapshot từ catalog JSON, nguồn MongoDB pipeline hoặc bộ demo tổng hợp; API là `/api/v1/admin/graph/snapshot`. Snapshot có giới hạn và không ghi lại vào tin/tài khoản/nguồn giá.
- **Neo4j sandbox:** `graph_store.py`, `compose.graph.yaml`, `scripts/seed_review_graph.py` dành cho bộ dữ liệu `homenest-review-demo-v1` giả lập. Module `graph_view.py` có các thao tác đọc/nạp mẫu Neo4j. Phạm vi này không đồng nghĩa các tin production được lưu trong Neo4j; route Graph snapshot chính không có source Neo4j.

Không có căn cứ gọi Graph này là GraphRAG, graph neural network, mô hình ML hay một kho Neo4j sản xuất.

### 6.2 Node và relationship đang có

| Node | Ý nghĩa trong snapshot |
|---|---|
| `LISTING` | Bản ghi/tin cụ thể, gồm mã tin khi phù hợp, loại, giao dịch, diện tích, giá chào. |
| `PROPERTY` | Quan sát tài sản do tin mô tả; `identity_status=unresolved_observation`, chưa khẳng định là một thực thể vật lý đã xác minh. |
| `USER` | Người đăng đã ẩn danh; định danh hiển thị được HMAC trong snapshot. |
| `LOCATION` | Tỉnh, phường, đường hoặc địa chỉ legacy; tên tự khai không mặc nhiên đã xác minh. |
| `PROPERTY_TYPE` | Loại tài sản chuẩn hóa. |
| `PRICE_REFERENCE` | Nguồn tham khảo market hoặc government, kèm thông tin trạng thái nguồn. |

Relationship quan sát được trong code:

| Relationship | Cách đọc |
|---|---|
| `DESCRIBES` | Tin mô tả một quan sát tài sản. |
| `POSTED_BY` | Tin gắn với định danh người đăng đã ẩn danh. |
| `OF_TYPE`, `LOCATED_IN`, `IN_LOCATION` | Loại tài sản và quan hệ vị trí/khu vực. |
| `POSSIBLE_DUPLICATE`, `EVIDENCE_REUSE` | Cặp ứng viên do integrity engine phát hiện; không phải kết luận. |
| `SIMILAR_TO`, `SIMILAR_MICRO_FEATURES`, `NEARBY` | Tương đồng theo cohort, trường vi mô tự khai hoặc tọa độ đã cung cấp. `NEARBY` là khoảng cách đường chim bay, không phải đường đi/hẻm. |
| `HAS_REFERENCE_CANDIDATE` | Có vẻ cùng tỉnh/phường/đường để xem xét nguồn; chưa đảm bảo đủ điều kiện giá. |
| `SUPPORTED_BY_REFERENCE` | Nguồn market lọt bộ lọc publication-price tương ứng. Đây không phải xác nhận tài sản thật hay giao dịch. |
| `ADMINISTRATIVE_REFERENCE` | Dòng bảng giá hành chính khớp, được tách khỏi market sample. |

### 6.3 Luồng dựng và phân tích Graph

```text
Catalog JSON / Mongo pipeline / fixture demo
        ↓
Giới hạn snapshot, bỏ dữ liệu demo khi là nguồn thật
        ↓
Chuẩn hóa tin và ghi nhận bản ghi lỗi/đụng định danh
        ↓
Tạo LISTING + PROPERTY observation + USER ẩn danh + LOCATION + PROPERTY_TYPE
        ↓
Gọi integrity engine tạo cặp nghi trùng; tạo cạnh tương đồng/vị trí
        ↓
Đọc tối đa 200 dòng tham chiếu giá và tạo PRICE_REFERENCE
        ↓
Liên kết nguồn ứng viên / mẫu đủ điều kiện / tham chiếu hành chính
        ↓
Serialize snapshot và hiển thị cho Admin; không ghi ngược dữ liệu
```

Giới hạn Graph code gồm tối đa 200 bản ghi và 200 tham chiếu; số cạnh tương đồng tối đa 800. Bản dựng bị giới hạn được đánh dấu `analysis_partial` hoặc `view_truncated`. Nguồn catalog không khởi tạo store/migration/worker. Nguồn pipeline chỉ đọc Mongo khi cấu hình và dịch vụ sẵn sàng. Fixture demo được đánh dấu `synthetic`/`training_excluded`.

### 6.4 Graph hỗ trợ gì, không hỗ trợ gì?

- **Admin:** xem snapshot quan hệ, chọn tin/tài sản, điều chỉnh 1–3 bước quan hệ, đọc bảng “từ/quan hệ/đến/trạng thái/căn cứ”, xem nhóm ứng viên, nguồn giá, tải JSON; từ tin catalog có thể mở tin gốc hoặc hàng đợi Integrity.
- **User valuation:** chỉ adapter micro tùy chọn mới dùng Graph để thu hẹp tập đầu vào; micro engine vẫn xác nhận public/real, context, giá, diện tích, độ mới và tính trung vị/model. Graph không tự sinh giá.
- **Tìm kiếm User:** chức năng hiện dùng `matching_listings()` trên catalog công khai, không truy vấn Graph. Không thấy bằng chứng User search đang dùng Graph.
- **Phát hiện trùng:** Graph tái sử dụng cặp từ integrity engine; chỉ liên kết ứng viên. Không hợp nhất property node theo nhóm liên thông.
- **Giá:** Graph hiển thị/liên kết reference; không thay publication review hoặc engine định giá. Quan hệ tới địa chỉ/nguồn không chứng minh độ chính xác của giá.

Giao diện Graph dùng màu theo **loại node** và chú giải loại node. Đường nối hiển thị xám; loại quan hệ/căn cứ/trạng thái đọc trong tooltip và bảng. Chart bố trí node bằng layout tự động và chỉ vẽ tối đa 80 node quanh đối tượng; Admin chọn node bằng danh sách thả xuống, không phải click vào node để mở hồ sơ. Bảng quan hệ là nơi đọc chiều `từ/đến`.

## 7. Ví dụ Graph (toàn bộ là giả định)

> Sơ đồ minh họa khái niệm, không phải dữ liệu HomeNest hay kết quả từ `properties.json`.

### 7.1 Đối tượng giả định

- **3 property observations:** P01, P02, P03.
- **2 người đăng:** U-A, U-B (trên Graph thực sẽ ẩn danh).
- **2 vị trí:** L-A = đường X/phường M; L-B = đường Y/phường M.
- **3 tin:** T01, T02, T03.
- **1 nguồn tham khảo:** R01 (giả định là nguồn market).

| Tin | Người đăng | Tài sản quan sát | Vị trí | Thông tin minh họa |
|---|---|---|---|---|
| T01 | U-A | P01 | L-A | Nhà phố, 100 m², giá chào 8 tỷ |
| T02 | U-B | P02 | L-A | Nhà phố, 100 m², giá chào 9 tỷ; cùng địa chỉ cụ thể với T01 |
| T03 | U-A | P03 | L-B | Nhà phố, 105 m², giá chào 8,4 tỷ |
| R01 | — | — | L-A | Nguồn tham khảo giá giả định; việc có node không đồng nghĩa nguồn đã xác minh |

### 7.2 Sơ đồ

```text
 T01 -- POSTED_BY --> U-A       T02 -- POSTED_BY --> U-B
  |                               |
  +-- DESCRIBES --> P01           +-- DESCRIBES --> P02
                      |                               |
                  LOCATED_IN                     LOCATED_IN
                      v                               v
                  L-A (đường X)                 L-A (đường X)

 T03 -- POSTED_BY --> U-A
  |
  +-- DESCRIBES --> P03 -- LOCATED_IN --> L-B (đường Y)

 P01 <-- POSSIBLE_DUPLICATE --> P02
 P01 -- SIMILAR_TO (ứng viên) --> P03

 R01 (nguồn giá) -- LOCATED_IN --> L-A
 P01/P02 -- HAS_REFERENCE_CANDIDATE --> R01
```

*Trong ví dụ rút gọn, L-A và L-B là hai vị trí khác nhau trong cùng phường; không thêm node cha phường thứ ba để giữ đúng số lượng node minh họa.*

### 7.3 Cách giải thích

- **Cặp cần xem trước:** T01 và T02 có dấu hiệu nghi trùng vì cùng địa chỉ cụ thể, loại hình và diện tích. Chênh lệch giá 8/9 tỷ là vấn đề cần đối chiếu, nhưng **không tham gia xác định danh tính** và không chứng minh trùng/gian lận.
- **Tương đồng:** P01/P03 có thể là ứng viên cùng loại, diện tích gần và vùng lân cận; khác tuyến đường nên vẫn cần kiểm tra đầy đủ điều kiện context/mẫu giá. `SIMILAR_TO` chỉ cho biết candidate.
- **Agent lấy dữ liệu:** integrity engine tạo cặp và căn cứ; Graph serialize thành snapshot. Nếu nguồn giá R01 đạt điều kiện xác minh và cohort, price review có thể dùng trong luồng riêng; Graph không tự quyết định giá nào đúng.
- **Admin ra quyết định:** mở hai tin gốc, kiểm tra số nhà/mã căn/ảnh/giấy tờ/nguồn và thời điểm giá; chọn “cùng tài sản”, “khác tài sản” hoặc yêu cầu xác minh theo hồ sơ hiện hành. Không xóa/gộp tự động.

## 8. Quy trình demo Graph cho giảng viên

Trước demo, đăng nhập Admin. Do danh mục cục bộ hiện không có tin thật qua public filter, chọn **demo** để chứng minh cách hiển thị quan hệ. Luôn nói rõ “fixture hư cấu”; không trình bày giá/nút demo là dữ liệu thị trường.

| Bước | Thao tác | Dữ liệu xử lý / kết quả kỳ vọng | Cách trình bày |
|---|---|---|---|
| 1. Chuẩn bị | Đảm bảo API HomeNest chạy; kiểm tra có danh mục thật hay không. | Graph demo được tạo từ fixture trong mã; catalog thật tại máy hiện có 0 tin public/real. Không cần thêm fixture vào kho thật. | “Demo là snapshot giả lập; không đưa vào định giá thật hoặc huấn luyện.” |
| 2. Mở Graph | Sidebar Admin → **Công cụ nâng cao → Mối liên hệ tin đăng**. | Giao diện gọi endpoint Admin `/api/v1/admin/graph/snapshot`; chỉ Admin được phép. | “Đây là công cụ xem quan hệ, không phải màn hình User và không phải database quản lý tin.” |
| 3. Chọn nguồn | Chọn **Bộ Graph demo (synthetic, trong bộ nhớ)** rồi bấm **Dựng lại Graph từ nguồn**. | Tạo snapshot NetworkX từ dữ liệu fixture; xuất số tin/node/cạnh/nhóm. Nếu chọn Mongo pipeline cần kết nối đã cấu hình; catalog rỗng sẽ không có anchor. | “Nguồn và thời điểm snapshot được ghi rõ; nếu bị giới hạn, không xem là báo cáo toàn bộ.” |
| 4. Xem một node | Chọn tin/tài sản trong danh sách; tăng/giảm **Số bước quan hệ** 1–3. | Chart hiện tối đa 80 node quanh focus; màu phân biệt loại node, cạnh xám. Bảng ngay dưới liệt kê quan hệ, chiều, căn cứ, trạng thái. | “Mỗi cạnh cho biết loại liên hệ và căn cứ; trạng thái candidate/declared không phải verification.” |
| 5. Xem nghi trùng | Mở **Nhóm nghi trùng và mâu thuẫn**. | Nhóm do integrity engine tạo; mở rộng để đọc cặp và xung đột. Nhóm liên thông không phải kết luận cả nhóm là cùng tài sản. | “Hai tin cùng đường/diện tích chỉ là một tín hiệu; Admin phải xem bằng chứng nhận dạng.” |
| 6. Xem nguồn giá / báo cáo | Mở **Nguồn giá và giới hạn**; tải **snapshot Graph JSON**. | Xem reference, loại nguồn, `source_verified`, đơn giá và các giới hạn; export là snapshot dữ liệu. | “Có node nguồn không đồng nghĩa nguồn có thể dùng; bảng giá hành chính tách khỏi mẫu market.” |
| 7. Đối chiếu workflow | Từ tin catalog (nếu có), mở tin gốc/hàng đợi Integrity; nếu không có tin thật, giải thích thao tác trên demo nhưng không ghi quyết định thật. | Báo cáo Integrity và quyết định Admin là luồng riêng; price-review dossier cũng là luồng riêng. | “Graph hỗ trợ điều hướng/quan sát; kết quả định giá hay quyết định kiểm duyệt vẫn đến từ engine/nguồn và Admin.” |

Neo4j có quy trình demo khác qua `scripts/seed_review_graph.py`, `compose.graph.yaml` và module `graph_view.py`; đó là sandbox giả lập tách biệt. Không cần chạy Neo4j để xem Graph snapshot NetworkX của Admin. Nếu giảng viên yêu cầu chứng minh database Neo4j, cần mở đúng sandbox và xác nhận nó chỉ chứa `homenest-review-demo-v1`.

## 9. Trạng thái triển khai và câu hỏi cần kiểm tra

| Câu hỏi | Kết quả đọc source / hành động đề xuất |
|---|---|
| Graph dùng dữ liệu thật hay demo? | Có ba source mode. `demo` là fixture synthetic; `catalog`/`pipeline` đọc nguồn tương ứng và lọc synthetic. Cần kiểm tra nhãn source, `analysis_partial`, `view_truncated` mỗi lần demo. |
| Node/relationship có chính xác không? | Node là bản ghi chuẩn hóa/quan sát và địa chỉ khai báo. Không có xác minh vật lý tự động; `POSSIBLE_DUPLICATE`/`SIMILAR_TO` là ứng viên. |
| Có trùng node không? | ID được băm ổn định theo loại/giá trị trong snapshot; cạnh cùng loại dùng key ổn định. Bản ghi định danh đụng nội dung khác bị ghi diagnostic/quarantine. Mã node có thể khác giữa các snapshot vì định danh/đầu vào có thể đổi. |
| Quan hệ nghi trùng có confidence không? | Có `rule_score` và `score_is_probability=False`; report diễn giải là điểm quy tắc, không phải xác suất đã hiệu chỉnh. Không đọc như “xác suất 88%”. |
| Có lộ dữ liệu người đăng không? | Node USER trong snapshot dùng HMAC và label ẩn danh; raw contact/images/description không được serialize bởi relationship Graph. Tuy vậy Admin có quyền xem tin gốc; snapshot vẫn có mã tin, giá/diện tích, vị trí và URL nguồn. Chỉ tải/chia sẻ JSON trong phạm vi được phép. |
| Tin đổi thì Graph cập nhật? | Graph là snapshot trong memory/Streamlit session; bấm dựng lại hoặc tạo lượt tải mới mới lấy nguồn mới. Không phải change-data-capture hay kho graph liên tục. |
| Graph ảnh hưởng giá thế nào? | Không tính giá. Chỉ tùy chọn thu hẹp candidate cho micro API, khi cờ bật và snapshot đầy đủ; engine hiện có vẫn kiểm tra. |
| Agent có dùng Graph không? | Integrity engine được Graph gọi để tạo cạnh ứng viên. User valuation chỉ dùng adapter optional. Publication/national price agents đọc nguồn/evidence riêng, không truy vấn Graph. |
| Neo4j đang giữ dữ liệu thật? | Không thấy bằng chứng. Neo4j adapter tự ràng buộc bộ `ReviewDemo` synthetic; production Graph route là NetworkX snapshot. |
| Có độ phủ giá toàn quốc không? | Không thể kết luận có. Mã coverage explicitly trả `nationwide_complete=False`; manifest chỉ metadata khám phá nguồn và `price_rows_imported=0`. Chỉ tài liệu/dòng đã nhập, xác minh và còn hiệu lực mới làm evidence. |
| Admin chốt quyết định như thế nào? | Admin kiểm tra tin gốc, nguồn và phiên bản fingerprint rồi ghi quyết định/audit. Dữ liệu thay đổi yêu cầu đọc lại. Graph không quyết định thay Admin. |

## 10. Các phát biểu an toàn khi bảo vệ đồ án

**Nên nói**

- “HomeNest dùng NetworkX để dựng Graph quan hệ tạm thời cho Admin; Neo4j hiện chỉ có sandbox dữ liệu thử nghiệm riêng.”
- “Node biểu diễn bản ghi/tài sản quan sát được; cạnh biểu diễn quan hệ được khai báo hoặc ứng viên do rule engine tìm thấy.”
- “Graph giúp xem liên kết tin–vị trí–nguồn và thu hẹp ứng viên; giá do engine định giá hiện có tính.”
- “Nghi trùng và tương đồng không phải kết luận; Admin kiểm tra bằng chứng trước khi quyết định.”
- “Giá chào không phải giá giao dịch; giá đất Nhà nước là tham chiếu hành chính riêng.”
- “Kết quả thật phụ thuộc dữ liệu public/real, nguồn đã xác minh và model có cấu hình; dữ liệu fixture chỉ để demo.”
- “LLM extraction thuộc pipeline Kafka riêng, các cờ trong cấu hình mẫu đang tắt; health check thông thường không chứng minh LLM đang chạy.”
- “Price Anomaly là thống kê IQR; Optional LLM Reviewer chưa có provider được nối trong đường chạy hiện tại.”

**Không nên nói**

- “HomeNest lưu toàn bộ nghiệp vụ trong Neo4j.”
- “Graph tự định giá”, “GraphRAG”, “AI biết bất động sản nào chắc chắn trùng” hoặc “88% xác suất trùng”.
- “Giá Nhà nước là giá thị trường/trần giá nhà.”
- “Đã có giá nhà đất toàn quốc” chỉ vì có danh sách URL văn bản.
- “Agent luôn dùng LLM” hoặc “model ML đang hoạt động” chỉ vì repo có module tương ứng.

## 11. Bản đồ source để đối chiếu

### Customer Portal, định giá và dữ liệu User

- `app.py`: navigation/dispatch cho User, Admin, editor; `render_editor()` gửi tin vào `queue_publication()`.
- `customer_portal/router.py`: map các trang thành viên.
- `customer_portal/api.py:create_customer_router()`: listing/search/detail/comparison, valuation preview/history, saved search/notifications, reports/contacts và Admin reports.
- `customer_portal/services/catalog.py:public_catalog()`, `real_listing()`, `matching_listings()`: public filter, lọc synthetic và search.
- `customer_portal/services/valuation.py:normalize_subject()`, `government_reference()`, `checked_result()`, `create_snapshot()`: kiểm tra đầu vào/đầu ra và luồng định giá.
- `customer_portal/valuation_view.py:render_valuation()`, `start_listing()`: UI, preview, save, handoff.
- `customer_portal/repositories/store.py:CustomerStore`: SQLite, scope theo owner, TTL preview, idempotency, rate-limit.
- `customer_portal/services/valuation_handoff.py:listing_draft()`: trường được chuyển sang editor.
- `estimator.py:estimate()`: trung vị đơn giá legacy.
- `micro_location_engine.py:validate_micro_subject()`, `value_micro_location()`: sample filters, fallback, model adapter.
- `modeling/micro_location_model.py:predict_validated_micro_location()`: kiểm tra/inference model vi mô có điều kiện.
- `government_land_price.py:lookup_government_land()`: tra cứu tham chiếu hành chính tách market.

### Admin, Agent và Graph

- `api.py`: FastAPI auth, `/api/v1/valuations`, `/api/v1/valuation/micro-location`, `/api/v1/admin/price-agent/*`, Graph/integrity/government routers.
- `publication_service.py:queue_publication()`, `process_pending_publications()`, `_run_analysis()`, `decide_pending_publication()`: hàng chờ private, subprocess worker, fingerprint/stale guard và quyết định Admin.
- `publication_review_agent.py:valid_core_listing()`, `analyze_publication()`: báo cáo rule-based; gọi price review, government lookup và national dossier, không tự publish.
- `publication_price_review.py:review_publication_price()`, `_trusted()`, `_independent_market()`: chính sách, lọc nguồn và benchmark trung vị.
- `publication_price_view.py:render_price_review()`, `render_publication_admin()`: báo cáo và hàng chờ Admin.
- `publication_duplicate_history.py:remember_submission()`, `_address_identity()`, `review_own_history()`: lịch sử owner/address-scoped trong SQLite, không phải detector toàn catalog.
- `listing_integrity_engine.py:_pair()`, `_pair_conflicts()`, `_quality()`, `_group()`, `scan_integrity()`: candidate, mâu thuẫn, điểm chất lượng và training disposition.
- `listing_integrity_service.py:ensure_integrity_monitor()`, `process_integrity_jobs()`, `integrity_group()`, `review_integrity_group()`; `listing_integrity_store.py:finish_job()`, `review()`, `revert()`: background scan, snapshot, quyết định và audit.
- `listing_integrity_api.py:create_integrity_router()`, `listing_integrity_view.py:render_listing_integrity()`: API/Workspace Admin.
- `relationship_graph.py:RelationshipGraph`, `build_relationship_graph()`, `preselect_valuation_candidates()`: NetworkX graph, snapshot và adapter valuation.
- `relationship_graph_service.py:analysis_snapshot()`, `relationship_graph_api.py:create_relationship_graph_router()`, `relationship_graph_view.py:render_relationship_graph()`: nguồn snapshot, API Admin và UI.
- `graph_store.py`, `compose.graph.yaml`, `scripts/seed_review_graph.py`: Neo4j sandbox synthetic riêng.
- `national_price_agent.py:review_micro_evidence()`, `build_national_assessment()`, `national_coverage()`: dossier quy tắc, evidence và thống kê dòng nguồn; không phải model giá quốc gia.
- `government_land_import.py:extract_for_staging(), normalize_government_rows()`; `government_land_store.py:stage(), activate(), review_validity()`; `government_land_price.py:lookup_government_land()`: nhập/xác minh/tra cứu bảng giá hành chính.
- `government_land_collection.py:collect_sources()`; `government_land_hcm.py:parse_table(), prepare_package(), stage_package()`; `scripts/prepare_hcm_government_prices.py:main()`: công cụ chuẩn bị NQ87; package sinh ra vẫn pending verification, không tự activate.
- `government_land_sources.py:source_registry(), check_official_sources()`; `government_land_view.py:render_government_admin()`: registry/check nguồn và giao diện staging/đối chiếu Admin.
- `micro_location_engine.py:validate_micro_subject(), value_micro_location()`: candidate filters, median/fallback; `micro_location_store.py:verified_feature_snapshot()`: bằng chứng Admin gắn fingerprint.
- `modeling/micro_location_model.py:evaluate_micro_location_records(), predict_validated_micro_location()`: đánh giá và inference candidate có điều kiện, không tự promote.
- `agents/worker.py:AIWorker.handle(), run()`; `agents/extraction.py:ExtractionService.extract(), merge_extraction()`; `agents/providers.py:OpenAICompatibleProvider.extract()`; `agents/results.py:handle_ai_result()`: Kafka/external-LLM extraction riêng, không phải Customer Portal valuation.
- `processing/llm_review.py:OptionalLLMReviewer.review()`; `processing/kafka_to_mongo.py:KafkaToMongoPipeline.__init__(), process_payload()`: optional reviewer hiện không được truyền provider; đường pipeline còn có IQR anomaly.
- `processing/price_anomaly.py:PriceAnomalyDetector.refresh_if_needed(), annotate()`; `recommendation_engine.py:recommend_properties()`: thống kê anomaly và gợi ý bằng quy tắc, không phải LLM Agent.
- `modeling/api.py:get_model(), /ready, /predict`; `modeling/price_model.py:build_regression_pipeline(), RealEstatePriceModel.train(), predict()`: ML API riêng; không tìm thấy integration call-site Customer Portal.
- `scripts/health_check.py:check_service_health(), check_mongodb(), check_kafka(), main()`: health check dịch vụ, không xác nhận LLM enabled hoặc output trích xuất.
- Test file hiện có được liệt kê ở mục 5.11; chưa chạy test suite trong lượt cập nhật tài liệu.

## 12. Câu giải thích ngắn để mở đầu khi demo

> “Trong HomeNest, Graph là lớp phân tích quan hệ bổ trợ chứ không phải nơi lưu toàn bộ dữ liệu hay tự tính giá. Bản Graph Admin chính được dựng bằng NetworkX từ snapshot catalog, pipeline hoặc fixture demo. Nó liên kết tin đăng, bản ghi tài sản quan sát được, vị trí, người đăng ẩn danh và nguồn tham khảo; các cạnh nghi trùng/tương đồng chỉ là ứng viên. Engine định giá, Agent rà soát giá và quyết định của Admin vẫn có quy trình riêng. Neo4j trong source chỉ phục vụ sandbox dữ liệu giả lập, chưa chứng minh danh mục thật đang nằm trong Neo4j.”
