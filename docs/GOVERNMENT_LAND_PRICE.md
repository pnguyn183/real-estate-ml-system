# Đối chiếu bảng giá đất Nhà nước trong HomeNest

Tình trạng triển khai/khảo sát nguồn: **17/11/2026**. Tính năng thuộc HomeNest Streamlit/FastAPI, dùng xác thực HomeNest và Publication Review hiện có. Không thay đổi MongoDB/Kafka/ML pipeline hoặc tạo Agent/tài khoản độc lập.

## Kết quả và giới hạn

Hai kết quả trong hồ sơ Agent được giữ riêng:

- `government_price`: đơn giá hành chính từ tài liệu Admin đã đối chiếu, theo địa chỉ/loại đất/vị trí **được kê khai**. Nguồn được xác minh không có nghĩa thửa đất được xác minh độc lập.
- `market_price`: tái sử dụng trung vị nguồn thị trường độc lập đã xác minh của `publication_price_review.py`, giữ điều kiện tương đồng, thời hạn và số mẫu tối thiểu.

Chênh lệch nhiều lần với bảng giá Nhà nước **không tạo market outlier hoặc gate chặn công khai**. Gate giá dựa vào mẫu thị trường phù hợp hoặc dữ liệu đầu vào không hợp lệ. `review_publication_price` mặc định `government_is_advisory=True`; tùy chọn `False` chỉ còn để tương thích consumer offline cũ, không được dùng trong worker đăng tin.

Mọi tin mới/sửa vẫn vào `pending_price_review`. Chỉ Admin quyết định qua `publication_service.py`. Thiếu nguồn hoặc lỗi Agent không tự công khai tin và không tạo giá giả.

## Khảo sát nguồn chính thức

Đã đọc [trang văn bản trên chuyên trang Chính phủ](https://tphcm.chinhphu.vn/van-ban-dieu-hanh/4856.htm), [thuộc tính Công báo TP.HCM](https://congbao.hochiminhcity.gov.vn/cong-bao/van-ban/nghi-quyet/so/87-2025-nq-hdnd/ngay/26-12-2025/48983?cbid=48991) và [sơ đồ liên hệ văn bản](https://congbao.hochiminhcity.gov.vn/cong-bao/van-ban/nghi-quyet/so/87-2025-nq-hdnd/ngay/26-12-2025/so-do/48983?cbid=48991).

Metadata ghi NQ 87/2025/NQ-HĐND ban hành 26/12/2025, hiệu lực 01/01/2026. Công báo ghi đang có hiệu lực tại lần khảo sát; sơ đồ chưa liệt kê sửa đổi/thay thế. Điều này **không chứng minh chắc chắn không có văn bản mới**; cần đối chiếu lại khi sử dụng.

Toàn văn/phụ lục được đăng nối tiếp qua **12 số Công báo 62–63 đến 84–85, ngày 01/03/2026**. [URL tải Công báo được cung cấp](https://congbao.hochiminhcity.gov.vn/DKC.MFiles.CB/Gazette/DownLoadFileResult/48991) và các trang số Công báo trả HTML lỗi trong kết nối trực tiếp của môi trường thực thi; HTTP 200 không đồng nghĩa tải được PDF. Trình đọc web truy cập được một số trang/tệp, nhưng chưa thu thập và đối chiếu đủ mọi phụ lục.

[PDF trên CDN chính thức liên kết từ chuyên trang Chính phủ](https://tphcm.cdnchinhphu.vn/document/2026/4/16/872025nq-hdnd-17763241963391293537169.pdf) tải được, có **98 trang**, SHA-256:

```text
c001bfb4ccd9288bcd81e37a573c01c955b2b8c2e8e26281607041bcbe871dad
```

Tệp này chứa quy định ban đầu, Phụ lục I và phần đầu Phụ lục II; cuối tệp chỉ dẫn xem tiếp Công báo 64–65. Đã đọc chữ trích xuất và ảnh các trang quy định liên quan. Trích xuất thử thực tế nhận **98 trang, 0 dòng giá chuẩn hóa, `needs_mapping`**; không đoán cột giá từ PDF. Đây chưa phải bảng giá hoàn chỉnh TP.HCM.

**Chưa seed/kích hoạt giá chính thức trong database thực.** Admin có thể nạp tài liệu chính thức thay thế, chuẩn hóa các dòng trong phạm vi được ghi rõ và xác minh trước khi kích hoạt. Nút kiểm tra nguồn chỉ kiểm tra truy cập các host HTTPS cố định, PDF giả HTML/redirect/timeout; không tự xác minh hiệu lực, không tự nhập giá và không chạy crawler nền.

Metadata `source_url` dùng URL trang văn bản chính thức theo bộ kiểm tra nguồn HomeNest (`.gov.vn`, `.chinhphu.vn` hoặc `.vbpl.vn`). Với tệp từ CDN Chính phủ, tải lên tệp gốc nhưng khai URL trang văn bản trên chuyên trang Chính phủ; CDN không tự được chấp nhận như một miền văn bản pháp lý. SHA-256 giữ liên hệ với đúng tệp đã nhập.

## Module được tạo và tái sử dụng

| File mới | Chức năng |
|---|---|
| `government_land_import.py` | Schema, đơn vị, chuẩn hóa CSV/JSON/XLSX/PDF, workbook đối chiếu, parser có timeout |
| `government_land_store.py` | Tệp gốc, staging, dòng giá, activation, phiên bản, hiệu lực và audit |
| `government_land_price.py` | Lookup xác định, quy tắc vị trí và tính chênh lệch cùng cơ sở |
| `government_land_sources.py` | Nguồn chính thức và kiểm tra truy cập có giới hạn |
| `government_land_api.py` | APIRouter dùng xác thực/RBAC HomeNest |
| `government_land_view.py` | Trường kê khai, preview và quản lý nguồn Admin |
| `tests/test_government_land_price.py`, `tests/test_government_land_ui.py` | Unit/API/Streamlit và kiểm tra tích hợp |

Điểm tích hợp được chỉnh tối thiểu:

- `publication_reference_store.py`: snapshot nguồn mới trong cùng transaction/revision với nguồn cũ.
- `publication_price_review.py`, `publication_review_agent.py`: government advisory, market gate, hồ sơ schema v4; fingerprint gồm bối cảnh Nhà nước.
- `national_price_agent.py`: trạng thái/count nguồn mới; không tăng confidence thị trường chỉ vì có bảng giá đất.
- `publication_price_view.py`, `national_price_view.py`: nguồn phiên bản, hồ sơ Nhà nước, Listing ID và mã lượt gửi duyệt.
- `customer_portal/editor_context.py`, `app.py`: thêm trường tự khai và nút xem trước, giữ workflow đăng tin hiện hữu.
- `customer_portal/property_detail_view.py`: chủ tin xem tóm tắt đúng fingerprint, không lộ dossier người khác.
- `api.py`, `requirements.txt`: đăng ký router và thư viện parser; README/các tài liệu giá và mục lục docs cập nhật cách đọc kết quả.

Các regression test cũ được chỉnh theo hai cơ chế giá: `test_publication_price_review.py`, `test_publication_service.py`, `test_publication_background_review.py`, `test_national_agent_security.py`, `test_publication_editor_integration.py`, `test_publication_price_ui.py`, `test_publication_reference_store.py` trong `tests/`. Tài liệu liên quan cập nhật: README, `PUBLICATION_PRICE_AGENT.md`, `PUBLICATION_PRICE_REFERENCES.md`, `NATIONAL_PRICE_AGENT.md`.

Tái sử dụng `PublicationReferenceStore`, `publication_service.py`, catalog `listing_address.py`, visibility/ownership, AccountStore/session và bằng chứng vi mô hiện hữu. Không sao chép engine định giá, không tích hợp model chưa sẵn sàng.

## Database/schema

Dùng **`publication_references.sqlite3` trong `HOMENEST_DATA_DIR`**; khi chưa đặt biến này, dùng thư mục dữ liệu JSON hiện hữu. Schema additive v1 được tạo khi mở quản lý tài liệu; không xóa/ghi đè bảng cũ.

| Bảng | Nội dung |
|---|---|
| `government_land_schema` | Migration version; từ chối version chưa hỗ trợ |
| `government_land_documents` | UUID, metadata văn bản, tên/tệp gốc BLOB, SHA-256, extraction, trạng thái, checksum, người/thời gian nhập và xác minh |
| `government_land_rows` | Dòng chuẩn hóa theo UUID/ordinal; giữ địa danh cũ/căn cứ ánh xạ nếu có |
| `publication_reference_meta`, `publication_reference_audit` hiện hữu | Revision và log dùng chung; activation/đổi hiệu lực tăng revision để vô hiệu kết quả rà soát cũ |

Metadata: số/tên văn bản, mã tỉnh, ngày ban hành/hiệu lực từ/đến, URL chính thức, ruleset, phạm vi phụ lục. Dòng: mã/tên tỉnh/phường, đường/đoạn, loại đất, vị trí, đơn vị/giá gốc, VND/m² quy đổi, trang nguồn, điều kiện áp dụng và hệ địa giới. `legacy_mapped` cần địa danh cũ, URL chính thức và ghi chú ánh xạ; không ghép tự động tên trùng sau sáp nhập.

Trạng thái: `staged → active → superseded`. Active giữ nguyên bản gốc/dòng giá; muốn sửa tạo phiên bản mới. Admin chọn rõ các UUID bị thay thế, không tự ghi đè. Bảng chưa đến ngày hiệu lực không được thay thế bảng hiện tại. Nhiều dòng/phiên bản cùng khớp chưa phân định trả `insufficient_data`.

Nguồn usable khi đúng ngày hiệu lực UTC+7, `legal_status=current`, và đối chiếu hiệu lực không quá **30 ngày**. Đây là chính sách làm mới bằng chứng, không phải hạn pháp lý của nghị quyết. `amended`, `repealed`, `unknown`, hết hiệu lực hoặc quá hạn kiểm tra đều bị loại khỏi tra cứu. Bản gốc/lịch sử vẫn được giữ.

## Nhập và xác minh tài liệu

Vào **Duyệt tin & giá → Bảng giá đất Nhà nước · Tài liệu và phiên bản**:

1. Nhập metadata, ruleset, phạm vi phụ lục và tải PDF/XLSX/CSV/JSON; lưu `staged`.
2. Tải workbook `prices`/`extracted_pages`/`extracted_tables`, đối chiếu trang gốc; sửa bảng nhỏ hoặc nạp lại bảng chuẩn hóa.
3. Xác nhận riêng năm nhóm: tài liệu, từng dòng/đơn vị, quy tắc/ngoại lệ, địa giới và hiệu lực/sửa đổi; ghi URL/ghi chú kiểm tra hiệu lực.
4. Kích hoạt với checksum/revision hiện tại. Nếu nguồn thay đổi phải tải lại để xác nhận.
5. Khi văn bản đổi, đánh dấu nguồn cũ cần đối chiếu lại, nhập phiên bản mới đã kiểm tra; không tự xóa dữ liệu cũ.

Header chuẩn của CSV/sheet `prices`:

```csv
province_code,ward_code,street,segment_from,segment_to,land_type,position_code,price,unit,source_page,administrative_system,legacy_province,legacy_ward,mapping_source_url,mapping_note,conditions
```

Không cung cấp dòng giá mẫu làm dữ liệu production. Đơn vị bắt buộc `VND/m2` hoặc `1000VND/m2`; chuỗi số theo định dạng Việt Nam, không đoán dấu thập phân hoặc triệu/tỷ/USD. Giá quy đổi phải là số nguyên VND dương hữu hạn. XLS cũ cần chuyển XLSX; công thức Excel không thực thi. PDF scan giữ để đối chiếu, **chưa có OCR tự động đã xác minh**. PDF không khớp header giữ chữ/bảng thô thay vì tự tạo dòng giá.

Giới hạn: tệp 16 MB, 20.000 dòng, PDF 250 trang, XLSX 30 sheet/40 cột và giới hạn giải nén. PDF/XLSX staging có tiến trình parser riêng, tối đa 32 giây; timeout giữ tệp gốc ở staged, không tạo dòng giá. Workbook dùng chuỗi literal để tránh thực thi công thức từ nội dung trích xuất.

## Địa chỉ, vị trí và phép tính

Lookup cần địa phương hiện tại, đúng đường và hai đầu đoạn sau chuẩn hóa chữ; không fuzzy-match đoạn gần giống. Nếu bảng ghi `Trọn đường`, cần điền đúng cả hai mốc. Loại đất phải cụ thể; `agricultural` chung hoặc `other` chưa đủ. Có mã riêng cho nhóm cây trồng, rừng, thủy sản và làm muối.

- **`explicit_positions`** dùng đúng dòng giá vị trí đã đối chiếu; không tự áp hệ số, kể cả nhóm nông nghiệp. Chưa biết vị trí trả `insufficient_data`.
- **`hcm87_standard_nonagricultural_v1`** chỉ gắn mã tỉnh 79, đúng NQ 87, hiệu lực 01/01/2026, nhận giá VT1 đất ở/thương mại/sản xuất phi nông nghiệp tiêu chuẩn. Điều 4 khoản 2 và Điều 6 khoản 1–3: VT1 mặt tiền, VT2 hẻm nhỏ nhất ≥5 m, VT3 ≥3 và <5 m, VT4 còn lại; hệ số 1/0,5/0,4/0,32. Độ sâu từ 100 m dùng 0,9 theo điều kiện văn bản; Phụ lục I mục 5 hẻm đất dùng 0,8. Code tính bằng Decimal, giữ từng căn cứ trong `rules`.

Ruleset HCM cần khai rõ trường hợp tiêu chuẩn, độ sâu theo cách đo văn bản và bề mặt hẻm. Không suy từ tọa độ/số nhà hoặc tự nâng dữ kiện thành verified. Thửa nhiều vùng độ sâu, nhiều mặt đường, hẻm thông nhiều tuyến, thời hạn/mục đích đặc thù và các ngoại lệ cần kiểm tra riêng; không đủ điều kiện thì không tính.

Chỉ tính tỷ lệ/chênh lệch cho **bán đất riêng**, `price_scope=land_only`, `area_basis=land`, diện tích đất dương khớp diện tích giá. Nhà/công trình tổng giá không đối chiếu trực tiếp; thuê/căn hộ trả `not_applicable`. Giá quá nhỏ theo VND được cảnh báo nhầm đơn vị và không tính tỷ lệ; không tự nhân triệu/tỷ. Chênh lệch hành chính không phải kết luận sai giá thị trường.

## API và quyền

Router dùng `current_principal`/`require_roles` HomeNest, không nhận role/actor tự khai. Prefix Admin: `/api/v1/admin/price-agent/government`.

| Method | Suffix/path | Chức năng |
|---|---|---|
| GET | `/sources` | Admin: danh mục và giới hạn nguồn |
| POST | `/sources/check` | Admin: kiểm tra truy cập, không tự xác minh |
| GET / POST | `/documents` | Admin: danh sách / nạp base64 thành staged |
| GET | `/documents/{uuid}` | Admin: metadata/extraction |
| GET | `/documents/{uuid}/source`, `/documents/{uuid}/workbook` | Admin: tải bản gốc/workbook |
| POST | `/documents/{uuid}/rows` | Admin: sửa dòng staged, cần checksum |
| POST | `/documents/{uuid}/activate` | Admin: năm xác nhận strict boolean, checksum/revision, nguồn/ghi chú hiệu lực |
| POST | `/documents/{uuid}/validity` | Admin: kiểm tra hiệu lực mới, cần revision |
| POST | `/api/v1/customer/government-price-check` | Path đầy đủ, User/Manager: preview tự khai hoặc tin có quyền xem |

Schema chính: `DocumentMetadata`, `DocumentUpload`, `RowsRequest`, `ActivationRequest`, `ValidityRequest`, `PriceSubject`. Preview không ghi tin hay cấp quyền publish. Có `listing_id` thì server kiểm tra visibility và lấy dữ liệu thật, bỏ các thuộc tính client thay thế. Response khách hàng chỉ có hai kết quả giá an toàn, giá chào/đơn giá, thời điểm và yêu cầu Admin kiểm tra; không trả actor, audit, fingerprint, tệp gốc hoặc dossier nội bộ. Tin riêng tư người khác trả 404; thiếu/hết phiên 401, sai role 403, dữ liệu sai 422, kho lỗi 503.

API hiện có `GET /api/v1/admin/price-agent/coverage` cũng tính các dòng từ tài liệu phiên bản đang dùng được. Không cộng nguồn staged/hết hạn; snapshot bị giới hạn dòng được ghi rõ, không trình bày như tổng bao phủ hoàn chỉnh.

Fingerprint gồm `government_context` và đoạn đường. Khi nội dung/nguồn/hiệu lực đổi, worker và commit Admin dùng stale check, khóa nguồn và revision hiện hữu để không dùng lại kết quả cũ. Preview UI cũng bị ẩn khi nội dung đổi hoặc hết 5 phút.

## Cách chạy và cấu hình

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:HOMENEST_DATA_DIR = "C:\HomeNestData"
.\.venv\Scripts\python.exe run_local.py
```

Streamlit/API phải dùng cùng thư mục dữ liệu và API hoạt động. Dùng quy trình tạo Admin HomeNest hiện có. Dependencies mới: `openpyxl`, `pdfplumber`, `pypdf`; không cần SMTP/MongoDB/Kafka/LLM/ML artifacts. Không có migration vào database production trong quá trình phát triển/test; chỉ storage tạm. Docker chưa build/kiểm thử, xem giới hạn đóng gói Customer Portal trong README.

## Kiểm thử và bàn giao

Test mới kiểm tra địa chỉ/đoạn/loại, mặt tiền/hẻm và ranh 3/5/100 m, địa giới cũ, không nguồn, thời hạn/sửa đổi, phiên bản bất biến/chồng, NaN/vô hạn/bool/âm/0, đơn vị tiền, nhà/thuê/căn hộ, chênh lệch lớn, timeout giữ bản gốc, roundtrip workbook, PDF giả/redirect, xác nhận strict, ownership/RBAC, preview không ghi tin, sửa nội dung ẩn preview, worker giữ riêng tư, Admin kích hoạt/đánh dấu sửa đổi qua UI. Test gate cũ được đổi sang **ba mẫu thị trường độc lập**, giữ kiểm tra RBAC/stale review/quyền Admin. Regression hiện hữu bao gồm lỗi Agent, không tự publish, auth/session/OTP và chức năng Customer Portal.

Kết quả thực tế ngày 17/11/2026:

- **451 tests passed, 430 subtests passed, 0 failed**, trong 227,50 giây ở lượt regression cuối. Bao gồm 39 case mới về bảng giá Nhà nước và các regression Publication/National Agent, API, ownership, dữ liệu, định giá vi mô, Customer Portal, đăng nhập/OTP/khôi phục mật khẩu và Streamlit.
- Một cảnh báo `StarletteDeprecationWarning` về phiên bản transport httpx của TestClient; không có lỗi test. Chưa đổi dependency auth/HTTP ngoài phạm vi để xử lý cảnh báo này.
- `compileall` các module được tích hợp thành công; `pip check`: `No broken requirements found`.
- Dry run **PDF chính thức 98 trang** qua `GovernmentLandStore.stage` và tiến trình parser mới trên SQLite tạm: 7,95 giây, giữ nguyên byte/SHA-256, `staged`, 0 dòng, `needs_mapping`; snapshot không có dòng dùng được. Database tạm được dọn sau thử nghiệm. Không kích hoạt dữ liệu từ PDF chưa chuẩn hóa.

Chạy riêng chức năng mới:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_government_land_price.py tests/test_government_land_ui.py -q
```

Lượt regression đầy đủ dùng tất cả `tests/test_government_land*.py`, `tests/test_publication_*.py`, `tests/test_national_*.py` và các file sau trong `tests/`: `test_api.py`, `test_auth.py`, `test_storage.py`, `test_api_route_errors.py`, `test_account_settings_api.py`, `test_registration_verification.py`, `test_email_verification_security.py`, `test_password_reset_api.py`, `test_password_reset_store.py`, `test_micro_location.py`, `test_micro_location_engine_hardening.py`, `test_customer_portal_api.py`, `test_customer_portal_store.py`, `test_customer_portal_ui.py`, `test_delete_security.py`, `test_app.py`.

| Trạng thái | Nội dung |
|---|---|
| **Implemented** | Store phiên bản, nhập tài liệu/xác minh có kiểm soát, lookup, API, preview, hồ sơ Admin và tích hợp workflow |
| **Tested** | 451 test + 430 subtest trên JSON/SQLite tạm; dry run PDF thật, compileall và dependency check |
| **Not tested** | Production, trình duyệt thật/mobile, Docker build, hiệu năng toàn bộ bộ giá chính thức |
| **Blocked** | Chưa tải/đọc/đối chiếu đủ 12 số Công báo; chưa có dataset TP.HCM đầy đủ được kích hoạt |
| **Deferred** | OCR scan, ánh xạ tự động mọi PDF, trường hợp pháp lý đặc thù, tự phát hiện mọi sửa đổi pháp luật |

Không coi dữ liệu chính thức đã hoàn thành. Địa chỉ thiếu nguồn/điều kiện trả `insufficient_data`, không có giá giả để lấp chỗ trống.
