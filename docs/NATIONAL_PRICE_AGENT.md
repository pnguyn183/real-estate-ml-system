# Agent rà soát giá toàn quốc và hồ sơ quyết định cho admin

**Cập nhật 17/11/2026:** Agent có thêm kết quả bảng giá Nhà nước độc lập với market gate; hỗ trợ tài liệu phiên bản PDF/XLSX/CSV/JSON qua UI/API Admin. Chưa đối chiếu đủ phụ lục TP.HCM và không tự seed giá chính thức. Xem [triển khai Government Land Price](GOVERNMENT_LAND_PRICE.md) để biết schema mới, hiệu lực, quyền và giới hạn dữ liệu. Cơ chế nhập CSV/JSON cũ bên dưới vẫn được giữ.
Sau cập nhật này, giao diện React đã được loại bỏ; các dự đoán ML nay hiển thị trong trang Định giá Streamlit. Kết quả build/test React bên dưới là bằng chứng lịch sử tại thời điểm ghi nhận.

## Kết quả và giới hạn

Đã tích hợp Agent vào luồng đăng tin HomeNest: người bán nhập thông tin cơ bản và địa chỉ, gửi bài; worker xử lý trong nền, lưu đánh giá riêng tư và chuyển admin. Agent đề xuất **yêu cầu chỉnh sửa**, **xác minh bổ sung** hoặc **cân nhắc phê duyệt**. Admin xem đơn giá, nguồn đối chiếu, điều kiện vị trí, dữ liệu thiếu và lịch sử đăng trùng trước khi quyết định công khai.

Đây là Agent phân tích dữ liệu và quy tắc có nguồn, có module so sánh vi mô và adapter ML tùy chọn. Không gọi LLM để tạo giá. Không tuyên bố đã thu thập toàn bộ giá nhà đất Việt Nam. Kho hiện tại chưa có dữ liệu thị trường/GIS được kiểm chứng đủ để định giá vi mô chính xác trên toàn quốc; MAE/RMSE/R² thực tế chưa có, để `null` thay vì tạo số liệu. Xem [audit và quy trình ML](MICRO_LOCATION_ML.md).

## Audit và tích hợp

| Thành phần | Hiện trạng và thay đổi |
| --- | --- |
| Giao diện chính | Streamlit 1.62; biểu mẫu người bán giữ đơn giản, thêm hồ sơ và bảng nguồn trong khu admin. |
| API | FastAPI, dùng Bearer token và phân quyền Admin, phản hồi riêng tư `no-store`. |
| Dữ liệu ứng dụng | JSON cho tin; SQLite cho tài khoản, nguồn giá, bằng chứng vị trí, lịch sử đăng lại. |
| Worker | Luồng hiện có, giới hạn 30 giây; tin riêng tư khi chờ, lỗi hoặc thiếu dữ liệu. |
| Pipeline riêng | Scraper/Kafka/MongoDB, scikit-learn và API ML riêng; dự đoán được chọn từ Streamlit, không ghi đè model production. |
| GIS | Danh mục 34 tỉnh/thành và phường/xã có sẵn, bản đồ/tra tọa độ tùy chọn; chưa có nguồn mạng đường, ngập, cao độ và thuộc tính tòa/tầng đủ độ phủ xác minh. |
| ML mới | Provenance, loại dữ liệu giả, gộp tin đăng lại, spatial holdout, đánh giá baseline/micro, candidate/inference guard. |

## Luồng Agent

1. Worker lấy snapshot nguồn đúng tỉnh/phường/đường; không tải toàn bộ quốc gia cho mỗi tin. Mỗi job gắn fingerprint và trạng thái bền vững.
2. Nguồn cần URL hợp lệ, người xác minh, thời gian và hiệu lực phù hợp. Mẫu thị trường còn phải đủ tính độc lập và thời hạn. Phân biệt bán/thuê theo ngày/tháng/năm, diện tích đất/sàn.
3. Bằng chứng vi mô chỉ lấy từ kho máy chủ, gắn fingerprint tài sản. Cờ `verified` trong dữ liệu người đăng không có quyền xác minh. Các dữ kiện xác minh về hẻm, chiều rộng/sâu, địa hình và mặt đường thay khai báo tương ứng trước khi đối chiếu.
4. Hồ sơ ghi kết luận, mức căn cứ `insufficient/limited/supported`, phát hiện bất lợi và việc cần làm. Không tạo điểm chính xác % hoặc hệ số giảm giá cố định.
5. Ngập, ô tô không vào được, tiếng ồn, tiện ích, căn hộ khác dự án/tòa/tầng/view phải kiểm tra thêm khi nguồn giá chưa biểu diễn được. Đủ thuộc tính của căn cần đăng không chứng minh mẫu so sánh phù hợp.
6. Lịch sử tin trùng vẫn theo luồng riêng. Admin xác nhận lý do đăng lại khi có nghi vấn. Giá đã bị chặn theo nguồn phù hợp cần sửa hoặc cập nhật căn cứ rồi rà soát lại.
7. Lúc lưu quyết định, đối chiếu lại phiên bản tin/nguồn và digest bằng chứng. Khóa ghi SQLite bằng chứng trong giai đoạn commit ngăn thay đổi/xóa xác minh xen giữa kiểm tra và duyệt.

±20% mặc định là **quy tắc website**, admin có thể chỉnh. Bảng giá đất chỉ tham khảo đúng mục đích/điều kiện, không phải giá trần chung cho giá chào nhà/căn hộ hoặc tiền thuê tư nhân. Agent không tự công khai bài.

## Dùng giao diện

```powershell
.\venv\Scripts\python.exe run_local.py
```

Đăng nhập Admin, mở **Duyệt tin & giá**:

- **Nguồn giá trên toàn quốc**: số dòng dùng được theo tỉnh/thành, đường có nguồn, dòng chưa dùng được, tải báo cáo. Một số dòng tại một tỉnh luôn được ghi “một phần”, không gọi là bao phủ cả tỉnh.
- **Nạp gói nguồn**: CSV/JSON UTF-8, tối đa 20 MB và 50.000 dòng/lượt, cấu trúc theo CSV mẫu hiện có. Kiểm tra gói trước; chỉ xác nhận nguồn sau khi đối chiếu từng dòng với tài liệu gốc. Toàn bộ gói hợp lệ mới ghi trong một transaction, không xóa nguồn cũ.
- **Hồ sơ tin**: thẻ kết luận, đơn giá/kỳ giá, nguồn, mức xác minh và dữ liệu thiếu. Những nhóm giá đất khác vị trí/đoạn đường chỉ là bối cảnh.
- **Xác minh dữ kiện**: chọn phần có bằng chứng, nhập giá trị, loại/tên tài liệu, tham chiếu và thời điểm quan sát. Lưu rồi **Chạy lại Agent với nguồn mới**, cập nhật hàng chờ.
- **Quyết định**: duyệt, yêu cầu chỉnh sửa hoặc từ chối kèm lý do lưu lịch sử. Nơi thiếu nguồn vẫn cần kiểm tra thực tế; nhận xét tự tin không thay được bằng chứng.

## Nguồn toàn quốc và CLI

`assets/data/national_price_sources.json` là danh mục tìm nguồn cho 34 tỉnh/thành, **chỉ metadata**: 10 hồ sơ văn bản gốc được xác minh metadata, 1 trường hợp xung đột và 23 địa phương chưa xác minh đủ. Một số địa phương có URL ứng viên nhưng chưa có số văn bản/ngày áp dụng xác minh. Không dòng giá nào được tự nhập từ danh mục này. Không được suy ra độ phủ giá từ số liên kết.

Ví dụ nguồn chính thức để bắt đầu: [Hà Nội, Nghị quyết 52/2025/NQ-HĐND](https://vanban.hanoi.gov.vn/chi-tiet-van-ban/ve-viec-quy-dinh-ve-bang-gia-dat-lan-dau-de-cong-bo-va-ap-dung-tu-ngay-01-thang-01-nam-2026-tren-di-228293), [TP.HCM, Nghị quyết 87/2025/NQ-HĐND](https://congbao.hochiminhcity.gov.vn/cong-bao/van-ban/nghi-quyet/so/87-2025-nq-hdnd/ngay/26-12-2025/48983?cbid=49002). Cần kiểm tra phụ lục, đơn vị và văn bản sửa đổi. Chẳng hạn [Đắk Lắk có văn bản sửa đổi 04/2026/NQ-HĐND](https://congbao.daklak.gov.vn/van-ban/nghi-quyet-so-04-2026-nq-hdnd-11565.html?ct=back&t=6125); không dùng bản gốc một cách mù quáng.

CLI chỉ chạy trong môi trường quản trị có quyền ghi kho nguồn. Mặc định **không ghi**, không fetch URL hay mở cổng:

```powershell
.\venv\Scripts\python.exe scripts\import_national_prices.py --file path\nguon_gia_da_chuan_hoa.csv
```

Sau khi kiểm tra nguồn, địa giới, đơn vị, đoạn đường/vị trí, kỳ giá và hiệu lực:

```powershell
.\venv\Scripts\python.exe scripts\import_national_prices.py `
  --file path\nguon_gia_da_chuan_hoa.csv --apply `
  --actor admin@example.com --verify-sources
```

`--database` chỉ định kho riêng để thử nghiệm. Mỗi gói là một transaction. Không OCR PDF/ảnh thành giá đã xác minh; cần chuyển bảng và kiểm tra trước. Không nạp dữ liệu ví dụ/kiểm thử vào kho thật. Không tự crawler nguồn không được phép hay gọi dịch vụ trả phí.

## API Admin

| Endpoint | Hành vi |
| --- | --- |
| `GET /api/v1/admin/price-agent/coverage` | Nguồn dùng được theo tỉnh/thành; không gán % hoàn thành giả. |
| `POST /api/v1/admin/price-agent/import` | `filename`, `content` UTF-8, `apply=false`, `verify_sources=false`; preview mặc định, `apply=true` ghi toàn bộ gói hợp lệ. |
| `GET /api/v1/admin/listings/{id}/price-review` | Đánh giá snapshot hiện tại để kiểm tra; không duyệt hay thay báo cáo đang lưu. |
| `POST /api/v1/admin/listings/{id}/price-review/recheck` | `expected_fingerprint`; kiểm tra phiên bản rồi đưa tin chờ duyệt vào worker lại. |

Actor lấy từ token, metadata xác minh không nhận từ tệp. Xem API định giá/so sánh và bằng chứng tại [MICRO_LOCATION_VALUATION.md](MICRO_LOCATION_VALUATION.md). Launcher kiểm tra capability `micro_location_valuation` và `national_price_agent` để không tái dùng API cũ gây 404.

## File, database và model

- `national_price_agent.py`: độ phủ, provenance, dossier và fingerprint.
- `national_price_import.py`, `scripts/import_national_prices.py`: nhập nguồn nhiều địa phương.
- `national_price_view.py`: giao diện kết luận, độ phủ, nhập nguồn và bằng chứng.
- `publication_review_agent.py`, `publication_service.py`: tích hợp dossier, bằng chứng máy chủ, chạy lại worker, khóa và kiểm tra phiên bản khi duyệt.
- `publication_reference_store.py`: nhập gói lớn additive/atomic vào schema nguồn hiện có; giữ revision và audit.
- `micro_location_store.py`: fingerprint bổ sung tọa độ, người sở hữu, thuộc tính vi mô. Bằng chứng cũ không khớp cần xác minh lại. DB/sidecar được bỏ qua khi Git/build Docker.
- `micro_location_engine.py`, `micro_location_view.py`, `assets/micro_location.css`: định giá/so sánh, map tùy chọn, dữ liệu thật và phương án dự phòng rõ ràng.
- `api.py`, `api_client.py`, `app.py`, `publication_price_view.py`, `run_local.py`: API, giao diện và kiểm tra tương thích.
- `modeling/micro_location_features.py`, `modeling/micro_location_model.py`, evaluator/CLI liên quan: kiểm tra dữ liệu, ngăn leakage, metrics và model ứng viên. Không tự thay model production.

Không migration phá hủy, không xóa tin/tài khoản, không thêm secret. Mô tả feature hỗ trợ/chưa hỗ trợ và API vi mô nằm ở tài liệu được liên kết phía trên.

## Kiểm chứng và bước tiếp theo

Nhóm test trọng tâm: nguồn/hiệu lực/đơn vị, worker/duyệt, tin trùng, bằng chứng đổi trước lúc duyệt, phân quyền API, import atomic, UI và launcher. Các kiểm thử giá dùng fixture trong thư mục tạm. Giao diện được kiểm tra trong trình duyệt theo nhiều kích thước; frontend React được build riêng. Các kiểm thử kỹ thuật này không chứng minh độ chính xác giá thực tế.

Kết quả lần triển khai ngày 06/11/2026 (các nhóm có thể trùng test, không cộng thành tổng duy nhất):

| Nhóm | Kết quả |
| --- | --- |
| Publication, nguồn, duplicate, micro engine/UI, API, launcher | 211 test đạt; log `artifacts/national-agent-test-run.log`. |
| App, storage, đề xuất và feedback regression | 104 test đạt; log `artifacts/national-agent-core-regression.log`. |
| National Agent API/provenance/import/khóa bằng chứng/CLI | 19 test đạt; log `artifacts/national-agent-final-integration.log`. |
| ML và baseline compatibility | 41 test đạt theo nhóm `tests/test_micro_location_ml.py`, `tests/pipeline/test_micro_location_features.py`, `tests/pipeline/test_model.py`. |
| UI AppTest mới | 12 micro + 5 national đạt. Lượt UI tích hợp cuối cùng 44 test đạt, log `artifacts/national-agent-final-ui.log`. |
| Browser micro/admin | Đạt ở 1440, 768, 390, 320 px; ảnh và geometry trong `artifacts/micro-location-ui/`, `artifacts/national-price-agent-ui/`. |
| React | TypeScript đạt. Vite build đạt với `--configLoader runner`; loader esbuild mặc định bị hạn chế đọc thư mục cha trong sandbox kiểm thử. Không sửa cấu hình sản phẩm chỉ vì hạn chế sandbox. |

Lệnh kiểm tra chính:

```powershell
.\venv\Scripts\python.exe -m unittest tests.test_national_price_agent tests.test_national_agent_security tests.test_national_price_ui tests.test_micro_location tests.test_micro_location_engine_hardening tests.test_micro_location_ui -q
.\venv\Scripts\python.exe tests\browser_national_price_agent.py
.\venv\Scripts\python.exe tests\browser_micro_location.py
```

Browser script dùng dịch vụ giả lập trong thư mục tạm và không đăng nhập tài khoản thật, gửi Gmail hay gọi geocoder. Chạy audit ML chỉ đọc bằng `python scripts/evaluate_micro_location.py --input properties.json`; thiếu dữ liệu trả metrics null và mã thoát 2.

Để đạt định giá toàn quốc thực sự cần nạp đủ phụ lục và sửa đổi bảng giá từng địa phương; thêm mẫu thị trường có quyền sử dụng, thời gian và định danh tài sản; GIS đường đi/ngập/cao độ; thuộc tính dự án/tòa/tầng. Sau đó đánh giá holdout địa lý và sai số theo từng vùng/loại hình, mới cân nhắc model mới. SHAP hay phân bổ tiền cho từng thuộc tính chỉ triển khai khi mô hình và dữ liệu có căn cứ.
