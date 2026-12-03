# Bộ dữ liệu kiểm thử kiểm duyệt thống nhất

Bộ `homenest-review-scenarios-v1` gồm **63 bản ghi, 26 tình huống**, mô phỏng
tin chào bán/cho thuê tại Hà Nội, Thành phố Hồ Chí Minh, Đà Nẵng, Hải Phòng và
Cần Thơ. Các hồ sơ có địa chỉ, mã căn/lô, diện tích và cơ sở diện tích, giá và
kỳ thuê, tọa độ/độ chính xác, mô tả, người đăng, thời điểm quan sát và tín hiệu
ảnh. Có 12 bất động sản tham chiếu độc lập được chỉ rõ vai trò trong gói.

Đây là dữ liệu **hư cấu có cấu trúc sát nghiệp vụ**, không phải tin thật, giá
giao dịch hay bộ dữ liệu thị trường đã khảo sát. Tên địa phương/đường chỉ tạo
bối cảnh; số nhà, dự án, căn/lô và chủ thể được tạo cho kiểm thử. Email và URL
dùng miền `example.test`, số liên hệ bắt đầu `000`. Ảnh thư viện chỉ minh họa;
mã băm ảnh là tín hiệu được dựng có chủ đích cho từng trường hợp.

## Dùng trong admin

1. Mở **Duyệt & rà soát → Rà soát tin đăng**.
2. Chọn nguồn **Bộ tình huống kiểm thử**. Agent quét nguồn riêng này.
3. Chọn tình huống trong danh sách kiểm thử, đọc kết quả kỳ vọng và các bước
   xác minh, rồi mở nhóm liên quan để đối chiếu từng cặp và lưu kết luận.
4. Trường hợp không nghi trùng vẫn có trong checklist, dù không xuất hiện như
   nhóm cần xử lý. Các trường hợp âm tính này dùng để phát hiện việc ghép nhầm.

`runtime/review-test/` chứa gói đang dùng trên máy:

| File | Nội dung |
|---|---|
| `properties.json` | 63 bản ghi gốc có nhãn riêng và quyền hiển thị riêng tư |
| `scenarios.json` | Quan hệ kỳ vọng, mã tin, mâu thuẫn, cặp được/cấm ghép, bước xác minh |
| `metadata.json` | Nguồn gốc hư cấu, thời gian tạo, số lượng, fingerprint dữ liệu |
| `expected_vs_observed.json` | Kỳ vọng so với detector thực và báo cáo bằng chứng |
| `README.md` | Hướng dẫn ngắn ngay trong gói |

## Danh sách tình huống

| Mã | Mã tin | Tình huống và kết quả cần kiểm tra |
|---|---|---|
| S01 | 910001–910002 | Đăng lại nguyên căn A1208; bỏ tham số theo dõi URL, gom nhóm |
| S02 | 910003–910004 | Cùng nhà, 5,6 và 9,2 tỷ; cảnh báo giá/đơn giá, dùng mẫu độc lập |
| S03 | 910005–910006 | Cùng nhà, diện tích đất 90 và 112 m²; giữ mâu thuẫn trọng yếu |
| S04 | 910007–910008 | Thuê 15 triệu/tháng và 180 triệu/năm; không so hai tổng giá trực tiếp |
| S05 | 910009–910010 | Cùng căn vừa bán vừa thuê; giữ ngữ nghĩa giao dịch riêng |
| S06 | 910011–910012 | Cùng tòa, cùng 70 m² nhưng căn A0801/A0802 khác nhau; không ghép |
| S07 | 910013–910014 | Cùng môi giới/mô tả nhưng khác số nhà 941/943; không ghép |
| S08 | 910015–910017 | Một môi giới đăng ba nhà; liên hệ chung không đủ định danh |
| S09 | 910018–910019 | Dùng cùng ảnh phối cảnh có nhãn, khác mã căn; không ghép |
| S10 | 910020–910021 | Địa chỉ có dấu/không dấu trùng số nhà và đường; gom nhóm |
| S11 | 910022–910023 | Ghim dự án gần nhau, độ chính xác 500 m, thiếu mã căn; chưa đủ định danh |
| S12 | 910024–910025 | Thiếu giá, diện tích, kỳ thuê và `id`; kiểm tra chất lượng, không suy đoán |
| S13 | 910026–910027 | Cùng người đăng cập nhật giá sau 35 ngày; xem như lịch sử có thể hợp lệ |
| S14 | 910028–910030 | Ba môi giới đăng cùng nhà; xem ba cặp nhưng lưu một kết luận nhóm |
| S15 | 910031–910032 | Ảnh dùng chung, số nhà khác; nhóm tái sử dụng bằng chứng, chưa xác nhận trùng |
| S16 | 910033–910034 | Tiêu đề ghi 4,2 tỷ, trường giá 5,6 tỷ; cảnh báo nội dung không nhất quán |
| S17 | 910035–910036 | Đất 50 m² và sàn 150 m²; khác cơ sở diện tích, không tính chênh đơn giá |
| S18 | 910037–910038 | Bản 260 ngày và bản có ngày tương lai; cảnh báo thời điểm không đáng tin |
| S19 | 910039–910040 | Cùng đường dẫn URL nhưng `id=631/id=633` khác; giữ query định danh |
| S20 | 910041–910048 | Tám mẫu nhà/căn hộ độc lập; không trộn vùng và loại tài sản |
| S21 | 910049–910050 | Cùng lô đất, 2,10/2,15 tỷ trên hai kênh; đối chiếu nguồn và giá hiện hành |
| S22 | 910051–910052 | Hai lô đất liền kề giống diện tích, tọa độ gần; số lô khác nên không ghép |
| S23 | 910053–910055 | A–B chung URL, B–C chung ảnh/nội dung; A/C khác nhà, cấm ghép bắc cầu |
| S24 | 910056–910057 | Thuê nhà theo ngày và theo tháng; không gộp đơn vị tính giá |
| S25 | 910058–910059 | URL trùng nhưng tòa và tỉnh/thành khác; điểm URL cao vẫn phải xác minh |
| S26 | 910060–910063 | Bốn lô đất tham chiếu độc lập cùng vùng với S21 |

Tin 910025 cố ý không có trường `id`: dùng `source_listing_id=910025`, kèm mã
hiển thị trong manifest để kiểm tra fallback. S23 dự kiến tạo hai nhóm có chung
bản trung gian, trong đó có một nhóm `unresolved_bridge`; tuyệt đối không gom
A và C vào cùng nhóm.

## Tạo lại và kiểm tra

```powershell
.\.venv\Scripts\python.exe scripts/create_review_samples.py
.\.venv\Scripts\python.exe scripts/create_review_samples.py --check
```

Có thể chọn thư mục riêng bằng `--output`, hoặc tạo gói lặp lại chính xác bằng
`--at "2026-11-11T09:00:00+07:00"`. Gói giữ nguyên các mốc ngày sau khi tạo;
nên tạo lại trước đợt kiểm thử mới để tuổi tin và trường hợp ngày tương lai
vẫn phản ánh đúng kịch bản. Công cụ từ chối thư mục dữ liệu vận hành và từ chối
ghi đè danh mục không thuộc bộ mẫu này.

Evaluation chạy detector thật và kiểm tra sự có mặt của nhóm, loại nhóm, mã
mâu thuẫn, cặp phải có, cặp cấm ghép, số nhóm và trường chất lượng. Báo cáo
phân biệt quan hệ thiết kế trong tình huống với quan sát của thuật toán; điểm
quy tắc không phải xác suất. **26/26 tình huống khớp không phải độ chính xác
thống kê trên thị trường thật.**

## Cách ly dữ liệu

Bản gốc luôn có `is_synthetic`, `test_fixture`, `training_excluded`,
`publication_status=sample_private`, `visibility=private` và `is_public=false`.
Gói không được chèn vào `properties.json` vận hành. Chỉ nguồn sample của admin
tạo bản sao riêng cho phân tích; detector vẫn từ chối bản gốc trong luồng
catalog. Báo cáo sample luôn có 0 bản ghi đủ điều kiện huấn luyện, kể cả sau
quyết định của admin. Kết luận mẫu được lưu trong namespace `sample`, tách khỏi
quyết định catalog/pipeline.

Mẫu có dữ liệu chưa đủ, giá mâu thuẫn, ngày sai và quan hệ bất định có chủ đích.
Không kết luận gian lận, chủ sở hữu, pháp lý hoặc vị trí đúng từ những mẫu này.
