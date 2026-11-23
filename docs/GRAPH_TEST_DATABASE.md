# Cơ sở dữ liệu đồ thị để thử trợ lý rà soát

Bộ thử nghiệm có **236 đối tượng nghiệp vụ, 361 mối quan hệ, 40 tin đăng và 8 kịch bản**, dùng Neo4j Community 5.26. Có thêm một đối tượng **Thông tin bộ dữ liệu**, nên tổng số đối tượng của bộ thử nghiệm trong Neo4j là 237. Người đăng, liên hệ, ảnh, địa chỉ chi tiết, tọa độ và giá đều là dữ liệu giả lập.

Tên loại đối tượng, mối quan hệ và thuộc tính lưu trong Neo4j dùng **tiếng Việt có dấu**. Ví dụ: **Tin đăng**, **Bất động sản**, **Người đăng**, **giá_chào_đồng**, **diện_tích_m2**. Các tên này xuất hiện trực tiếp khi xem dữ liệu bằng Neo4j Browser.

Có hai cách dùng:

- **Thử ngay trong phiên:** mở màn hình quản trị và bật chế độ đồ thị. Dữ liệu nằm trong bộ nhớ của phiên, chưa được lưu vào Neo4j.
- **Thử với Neo4j:** chạy cơ sở dữ liệu, nạp mẫu rồi chọn **Đọc từ Neo4j** trên giao diện. Có thể truy vấn và sửa dữ liệu bằng Neo4j Browser.

Danh mục thật, tài khoản và lịch sử quyết định hiện tại không bị thay thế. Đối tượng thử nghiệm mang nhãn **Dữ liệu thử nghiệm**, có `mã_bộ_dữ_liệu='homenest-review-demo-v1'` và `là_giả_lập=true`. Mã bộ dữ liệu là định danh kỹ thuật cố định để tách biệt dữ liệu.

## Cấu trúc đồ thị

```mermaid
flowchart LR
    T[Tin đăng] -->|ĐĂNG_CHO| B[Bất động sản]
    T -->|ĐƯỢC_ĐĂNG_BỞI| N[Người đăng]
    T -->|CÓ_LIÊN_HỆ| L[Liên hệ]
    N -->|SỬ_DỤNG_LIÊN_HỆ| L
    T -->|SỬ_DỤNG_ẢNH| A[Hình ảnh]
    T -->|CÓ_LỊCH_SỬ_GIÁ| G[Lịch sử giá]
    G -->|GHI_NHẬN_CHO| B
    B -->|NẰM_TRÊN_ĐƯỜNG| D[Đường]
    B -->|THUỘC_PHƯỜNG_XÃ| P[Phường/Xã]
    D -->|THUỘC_PHƯỜNG_XÃ| P
    P -->|THUỘC_QUẬN_HUYỆN| Q[Quận/Huyện]
    Q -->|THUỘC_TỈNH_THÀNH| H[Tỉnh/Thành]
```

Mỗi đối tượng có `mã_bộ_dữ_liệu` và `mã_đối_tượng`. Tin `1002` còn có `mã_tin=1002`. Ràng buộc duy nhất trên hai trường định danh giúp nạp lặp mà không tạo thêm đối tượng cùng danh tính.

| Loại đối tượng | Thuộc tính chính |
|---|---|
| **Tin đăng** | `mã_tin`, `tiêu_đề`, `loại_bất_động_sản`, `nhu_cầu`, `giá_chào_đồng`, `diện_tích_m2`, `địa_chỉ`, `tên_đường`, `quận_huyện`, `tỉnh_thành`, `vĩ_độ`, `kinh_độ`, `liên_hệ`, `các_mã_băm_ảnh`, `ngày_quan_sát`, `kỳ_thuê`, `mã_căn_hộ` khi có |
| **Bất động sản** | Tên hiển thị, địa chỉ, loại hình, tọa độ và mã căn khi có |
| **Người đăng**, **Liên hệ**, **Hình ảnh** | Tên người đăng mô phỏng, liên hệ hoặc mã băm ảnh giả lập |
| **Đường**, **Phường/Xã**, **Quận/Huyện**, **Tỉnh/Thành** | Tên địa phương; các mối quan hệ thể hiện vị trí hành chính |
| **Lịch sử giá** | `giá_ghi_nhận_đồng`, `diện_tích_ghi_nhận_m2`, `đơn_giá_ghi_nhận_đồng_m2`, `ngày_quan_sát`, `nhu_cầu`, `kỳ_thuê` |

Thông tin mô tả bộ dữ liệu và đáp án kỳ vọng được lưu riêng trong **Thông tin bộ dữ liệu**. Chúng không được đưa vào đầu vào tính điểm của trợ lý.

## Khởi động cơ sở dữ liệu

Chuẩn bị môi trường HomeNest theo README, có `venv` và các thư viện trong `requirements.txt`. Mở Docker Desktop với Linux containers. Tại thư mục gốc dự án, chạy:

```powershell
.\venv\Scripts\python.exe scripts/seed_review_graph.py --init-env
docker compose -p homenest-review-graph --env-file .env.graph-demo -f compose.graph.yaml up -d
docker compose -p homenest-review-graph --env-file .env.graph-demo -f compose.graph.yaml ps
```

Lệnh đầu tạo `.env.graph-demo` với mật khẩu ngẫu nhiên, không in mật khẩu và không thay khóa hợp lệ đã có. File này không được đưa vào Git. Các tên biến môi trường `HOMENEST_GRAPH_URL`, `HOMENEST_GRAPH_USER`, `HOMENEST_GRAPH_PASSWORD` được giữ để cấu hình chương trình.

Khi dịch vụ `neo4j` báo khỏe, nạp dữ liệu:

```powershell
.\venv\Scripts\python.exe scripts/seed_review_graph.py --seed
```

Cũng có thể dùng các tên tùy chọn tiếng Việt `--tao-cau-hinh` và `--nap-neo4j`. Nếu cơ sở dữ liệu chưa sẵn sàng, xem nhật ký rồi chạy lại lệnh nạp:

```powershell
docker compose -p homenest-review-graph --env-file .env.graph-demo -f compose.graph.yaml logs --tail=100 neo4j
```

Chương trình tạo các tệp tại `runtime/graph_demo/`:

- **`graph_tieng_viet.json`:** bản xuất dành cho người đọc, với tên trường, loại đối tượng, mối quan hệ và kịch bản bằng tiếng Việt.
- **`manifest.json`:** mô tả các kịch bản và đáp án kỳ vọng bằng tiếng Việt.
- **`queries.cypher`:** các truy vấn dùng đúng tên tiếng Việt đang lưu trong Neo4j.
- **`graph.json`:** bản kỹ thuật để phục hồi và đối chiếu với chương trình; các khóa nội bộ giữ tương thích với thuật toán hiện có.

Chạy script không có `--seed` chỉ xuất tệp. Lệnh `--seed` dùng `MERGE` trong bộ dữ liệu thử nghiệm, không xóa toàn bộ cơ sở dữ liệu. Nạp lại sẽ khôi phục giá mẫu trong cùng bộ dữ liệu và có thể thay giá thử bạn đã sửa.

Mở **http://localhost:7474**, đăng nhập tên `neo4j` và lấy mật khẩu từ `.env.graph-demo`. Kết nối Bolt dùng `localhost:7687`. Hai cổng chỉ mở trên máy chủ cục bộ.

## Thử trợ lý trên website

Với HomeNest local, `run_local.py` tự đọc `.env.graph-demo`; biến môi trường đã đặt trong terminal được ưu tiên. Nếu website đã chạy trước khi tạo file, dừng và chạy lại:

```powershell
.\venv\Scripts\python.exe run_local.py
```

1. Đăng nhập quản trị viên và mở **Nội dung → Trợ lý rà soát tin**.
2. Bật **Thử trợ lý với dữ liệu đồ thị**.
3. Chọn **Đọc từ Neo4j** để lấy dữ liệu đang lưu. Nếu chưa chọn, màn hình dùng bộ mẫu trong phiên.
4. Chọn kịch bản và xem hai bài đăng đặt cạnh nhau; kịch bản có nhiều tin cho phép chọn hai bài cần đối chiếu.
5. Chọn **Chạy trợ lý và kiểm tra các kịch bản**. Bộ mẫu gốc kỳ vọng đạt 8/8 kịch bản.

Màn hình so sánh trình bày **hai bài đăng cạnh nhau**, gồm nội dung gốc, ảnh khả dụng, giá, diện tích, địa chỉ và mã căn. Tin có đủ bằng chứng cần ưu tiên xác minh giá mang nhãn đỏ trên thẻ. Các node và đường nối không được vẽ trong luồng đối chiếu; Neo4j vẫn lưu các quan hệ để xử lý và kiểm thử. Trước khi chạy rà soát, hai bài vẫn được hiển thị nhưng chưa tự gắn nhãn ưu tiên dựa vào đáp án mẫu.

Thẻ giải thích phía trên cho biết vấn đề chính, tin cần kiểm tra, bằng chứng, điều còn thiếu và bước xử lý. Bảng A/B và biểu đồ dải giá hỗ trợ đọc số liệu; **Phiếu rà soát HTML** cho phép tải để đọc/in. Thông báo kết quả toàn bộ kịch bản được tách khỏi nhận xét của trường hợp đang xem.

Nếu HomeNest chạy bằng Docker, nạp cả cấu hình ứng dụng và đồ thị khi tạo lại dịch vụ web:

```powershell
docker compose --env-file .env --env-file .env.graph-demo -p homenest -f compose.yaml up -d web
```

Web Docker Desktop mặc định kết nối Neo4j qua `http://host.docker.internal:7474`. Có thể đặt `HOMENEST_GRAPH_DOCKER_URL` nếu cơ sở dữ liệu ở địa chỉ khác.

### Các trường hợp có sẵn

| Kịch bản | Kỳ vọng |
|---|---|
| Hai tin cùng nhà, một tin giá gấp đôi | Phát hiện nghi trùng; ưu tiên xác minh tin `1002` theo mẫu độc lập cùng đường |
| Hai tin cùng nhà, một tin giá rất thấp | Ưu tiên xác minh tin `1102` |
| Hai căn hộ cùng tòa nhưng khác mã căn | Không ghép hai tin thành một căn |
| Một môi giới đăng hai nhà khác số nhà | Không kết luận trùng chỉ vì cùng liên hệ |
| Nội dung sao chép nhưng ở hai thành phố | Không ghép trùng khi địa lý không tương thích |
| Tin trùng nhưng chỉ có hai mẫu đất độc lập | Báo chưa đủ dữ liệu để chọn tin giá bất hợp lý hơn |
| Cùng nhà có tin bán, thuê tháng và thuê ngày | Tách nhu cầu và kỳ tính giá |
| Đăng lại đúng cùng căn hộ | Phát hiện nghi trùng; ưu tiên tin `1602` có giá cao bất thường trong bộ mẫu |

## Tự thay giá để quan sát kết quả

Trên giao diện, mở **Đổi giá thử trong phiên**, chọn tin, nhập giá rồi chọn **Áp dụng giá thử trong phiên**. Chạy lại trợ lý để xem độ lệch và kết luận. Thao tác này chỉ đổi bản sao trong phiên.

Muốn lưu bản đang thử, mở **Lưu và khám phá Neo4j → Nạp đồ thị hiện tại vào Neo4j**. Muốn trở về dữ liệu gốc, chọn **Tạo lại đồ thị mẫu** rồi nạp lại nếu cần. Đọc từ Neo4j sau khi chỉ đổi giá trong phiên sẽ lấy lại giá đang có trong cơ sở dữ liệu.

Trong Neo4j Browser, xem các mối quan hệ của bộ thử nghiệm:

```cypher
MATCH (a:`Dữ liệu thử nghiệm` {`mã_bộ_dữ_liệu`: 'homenest-review-demo-v1'})
      -[quan_hệ {`mã_bộ_dữ_liệu`: 'homenest-review-demo-v1'}]->
      (b:`Dữ liệu thử nghiệm` {`mã_bộ_dữ_liệu`: 'homenest-review-demo-v1'})
RETURN a, quan_hệ, b
LIMIT 200;
```

Đối chiếu các tin cùng **Bất động sản** theo đáp án được cài sẵn:

```cypher
MATCH (tin:`Dữ liệu thử nghiệm`:`Tin đăng` {
        `mã_bộ_dữ_liệu`: 'homenest-review-demo-v1'})
      -[:`ĐĂNG_CHO`]->
      (nhà:`Dữ liệu thử nghiệm`:`Bất động sản` {
        `mã_bộ_dữ_liệu`: 'homenest-review-demo-v1'})
WITH nhà, collect({`mã_tin`: tin.`mã_tin`,
                   `giá_chào_đồng`: tin.`giá_chào_đồng`}) AS các_tin_đăng
WHERE size(các_tin_đăng) > 1
RETURN nhà.`mã_đối_tượng` AS bất_động_sản, các_tin_đăng;
```

Đây là truy vấn kiểm tra đáp án, không phải cách trợ lý tự suy ra tin trùng. Đổi giá tin `1002` thành 7 tỷ đồng và đồng bộ lịch sử giá:

```cypher
MATCH (tin:`Dữ liệu thử nghiệm`:`Tin đăng` {
        `mã_bộ_dữ_liệu`: 'homenest-review-demo-v1', `mã_tin`: 1002})
      -[:`CÓ_LỊCH_SỬ_GIÁ`]->
      (giá:`Dữ liệu thử nghiệm`:`Lịch sử giá` {
        `mã_bộ_dữ_liệu`: 'homenest-review-demo-v1'})
SET tin.`giá_chào_đồng` = 7000000000,
    giá.`giá_ghi_nhận_đồng` = 7000000000,
    giá.`đơn_giá_ghi_nhận_đồng_m2` = 7000000000.0 / giá.`diện_tích_ghi_nhận_m2`
RETURN tin.`mã_tin` AS mã_tin,
       tin.`giá_chào_đồng` AS giá_chào_đồng,
       giá.`đơn_giá_ghi_nhận_đồng_m2` AS đơn_giá_đồng_m2;
```

Quay về website, chọn **Đọc từ Neo4j** và chạy lại trợ lý. Có thể thử giá gần 5 tỷ đồng để quan sát việc hết cờ lệch giá. Khi cố ý sửa dữ liệu, bảng kiểm tra có thể không còn đạt 8/8 vì đáp án chuẩn vẫn mô tả bộ mẫu gốc.

## Phạm vi của phép thử

Neo4j lưu các đối tượng và mối quan hệ thật trong cơ sở dữ liệu. Chương trình đọc thuộc tính hiện tại của **Tin đăng**, chuyển tên trường sang định dạng nội bộ và chạy thuật toán rà soát hiện có. Tên tiếng Việt trên cơ sở dữ liệu và giao diện được giữ nguyên; các tên nội bộ chỉ phục vụ khả năng tương thích của mã nguồn.

Các quan hệ phục vụ duyệt và truy vấn dữ liệu. Đây chưa phải trợ lý tự sinh Cypher, GraphRAG hoặc suy luận bằng mô hình ngôn ngữ. Đối tượng **Bất động sản**, mã kịch bản và đáp án kỳ vọng không được dùng làm tín hiệu chấm điểm trùng hoặc giá.

Dấu giả lập chỉ được xử lý trên bản sao trong chế độ thử riêng. Bản gốc vẫn được đánh dấu giả lập và bị loại khỏi luồng tham chiếu, huấn luyện thật. Không nạp các tệp mẫu vào danh mục hoặc nguồn giá thị trường.

Phép thử chứng minh hành vi trên dữ liệu được thiết kế trước, không đo độ chính xác với thị trường thực tế. Việc kết nối Neo4j cần kiểm tra bằng trạng thái dịch vụ, lệnh nạp và thao tác **Đọc từ Neo4j**; kiểm thử bằng kết nối mô phỏng không tự chứng minh cơ sở dữ liệu đang chạy.

## Dừng và kiểm thử

```powershell
docker compose -p homenest-review-graph --env-file .env.graph-demo -f compose.graph.yaml down

.\venv\Scripts\python.exe -m pytest tests/test_graph_demo_data.py tests/test_graph_store.py tests/test_graph_demo_ui.py tests/test_graph_vietnamese.py -q
```

Lệnh `down` giữ dữ liệu và nhật ký trong volume. Không thêm `-v` nếu còn cần dữ liệu đã chỉnh. Mật khẩu trong Neo4j đã khởi tạo không tự đổi khi sửa file môi trường; giữ cấu hình cũ hoặc đổi mật khẩu bằng chức năng quản trị Neo4j trước khi cập nhật file.
