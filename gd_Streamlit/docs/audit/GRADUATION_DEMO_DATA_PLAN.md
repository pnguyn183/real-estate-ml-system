# HomeNest — Kế hoạch dữ liệu demo đồ án

**Trạng thái:** Đề xuất dựa trên audit read-only ngày 2026-11-19. Không seed, reset, tạo dữ liệu hoặc chỉnh sửa nghiệp vụ trong lượt này.

## 1. Mục tiêu và quyết định

Giữ nguyên các nguồn hiện có và tách rõ ba lớp:

1. **Root/legacy:** `properties.json`, users và SQLite đang có; giữ nguyên, không coi các bản ghi thiếu marker là thật.
2. **Demo synthetic:** `runtime/homenest_demo`, dataset ID `homenest-full-demo-v1`, bật riêng qua manifest và `HOMENEST_DEMO_MODE=1`; mọi giá kết quả đều ghi rõ mô phỏng.
3. **Dữ liệu real/quarantine:** chỉ nhận nguồn có provenance và trạng thái xác minh; record thiếu nguồn/owner/địa chỉ được giữ nguyên nhưng không tham gia real valuation/ML cho đến khi xử lý.

Không nhập root/demo vào PostgreSQL, không đồng bộ Mongo/Neo4j và không dùng dữ liệu synthetic để train production khi chưa có quyết định, backup, mapping/crosswalk và kiểm thử parity.

## 2. Tình trạng bộ demo hiện có

- `runtime/homenest_demo` hiện có 180 listing synthetic, ID duy nhất; manifest/dataset marker/địa chỉ mã hóa khớp. 123 tin công khai gồm 104 bán và 19 thuê; 0 tọa độ.
- Cả root và demo đều không có source URL/record ID, verified marker hoặc image reference/file cho listing; ảnh và bằng chứng nguồn phải được xem là thiếu, không được suy ra từ fixture.
- Đọc builder `build_listings()` trong bộ nhớ (không gọi seed/write) cho 180 listing; `USERS` định nghĩa 12 tài khoản demo. Số listing public trong builder trùng aggregate runtime: 123 public, 104 sale-public và 19 rent-public. SQLite demo có 14 account tổng, trong đó 12 email demo-domain; manifest cũng khai báo 12.
- Basic valuation có 104 nhóm sale theo vị trí/loại, mỗi nhóm một mẫu. Engine vi mô chạy trong bộ nhớ trên 104 input sale dạng nhập tự do (không truyền `listing_id`) cho ≥3 mẫu `same_area`, tối đa 27; không có cohort cùng dự án/tòa trong cấu hình kiểm tra. Nếu định giá chính listing, self-sample bị loại và số mẫu có thể giảm. Kết quả chỉ chứng minh demo path, không phải thị trường thật.
- Trong môi trường audit, demo mode **đang tắt** và HomeNest UI/API không lắng nghe. Dataset sẵn sàng có điều kiện, không đồng nghĩa website hiện đang chạy được.
- Không đọc `demo_credentials.json`. Không đưa password/email/tên người dùng vào báo cáo hoặc fixture công khai.

Tài liệu sử dụng hiện có là [`HOMENEST_FULL_SYSTEM_DEMO_GUIDE.md`](../HOMENEST_FULL_SYSTEM_DEMO_GUIDE.md); seed builder là [`scripts/seed_homenest_demo.py`](../../scripts/seed_homenest_demo.py). Không chạy lệnh `--seed`, `--reset` hoặc tạo tài khoản trong audit.

## 3. Mô hình dữ liệu demo đề xuất

| Entity | Khóa/quan hệ bắt buộc | Trường dữ liệu tối thiểu |
|---|---|---|
| `DemoUser` | ID ổn định; role; mapping chính xác tới identity HomeNest | `demo_dataset_id`, `is_synthetic`, role, active state; credential chỉ lưu qua cơ chế auth, không trong report/fixture plaintext |
| `Property` | ID tài sản độc lập; 1 property có thể có nhiều listing | canonical address, legacy/source address nếu có, `address_status`, province/ward code/version; point tùy chọn cùng accuracy/source |
| `Listing` | ID tin ổn định; FK logic tới Property và owner | transaction/status, property type, price/area/currency, publication lifecycle, source/provenance, timestamps, synthetic marker |
| `Location` | code + cấp + parent; ward thuộc đúng province | canonical name/code, source/version, validity dates; alias cũ chỉ khi có evidence |
| `PriceObservation` | listing/source identity và thời điểm quan sát | asking/transaction distinction, price, area, currency, source URL/record ID, observed/effective date, verification state |
| `MicroLocationEvidence` | listing/property fingerprint + verifier + audit | road/access/project/building/flood facts; source và thời điểm; status verified/unresolved; không suy đoán từ tọa độ |
| `ValuationSnapshot` | owner + subject/property + exact sample IDs + model/method version | input snapshot, unit, status, sample count, result, limitations/disclaimer, `data_mode=demo`; `training_allowed=false` |
| `SavedSearch/Notification` | owner → search → listing identity | filters, baseline listing keys, read/notify state, timestamps |
| `Moderation/AdminAction` | actor, target, transition, reason, before/after, idempotency | fingerprint/version, status, audit timestamps; không cập nhật public status từ client |
| `Contact/Report/Feedback` | sender/recipient/listing + owner/status/audit | kind, lifecycle, request key, notification state; chỉ dữ liệu giả lập |
| `DatasetManifest` | dataset ID/version/checksum/seed version | isolated path, row counts, generated timestamp, schema/address catalog version, provenance policy, disclaimer |

Quan hệ đích nên là `User 1—N Listing`, `Property 1—N Listing`, `Location parent/alias`, `Listing 1—N PriceObservation/versions`, `Valuation → requester + subject + sample listings`, và các customer document phải có owner cùng reference kiểm tra được. Đây tương ứng với các quan hệ PostgreSQL đã khai báo nhưng chưa được chứng minh đang chứa dữ liệu ([`0001_canonical_core.sql`](../../shared_data/migrations/0001_canonical_core.sql)).

### Quy tắc seed lại an toàn

- Dùng ID ổn định, thứ tự sinh và nội dung deterministic; seed lặp là upsert/idempotent. Manifest lưu checksum, version và row counts.
- Chỉ thao tác trên đúng thư mục đã resolve có tên demo và manifest dataset ID hợp lệ; mọi lệnh seed/reset cần dry-run, backup, verify và phạm vi reset chỉ gồm record đúng dataset ID.
- `is_synthetic=true`, `source_type=synthetic`, `demo_dataset_id` phải có trên từng row; không tạo “real” bằng cách bỏ marker. Bản đồ chỉ có point nếu fixture tuyên bố rõ `coordinate_source=synthetic` và độ chính xác mô phỏng; point này không được chuyển sang real GIS/valuation.
- Dữ liệu trải qua các trạng thái draft/pending/published/rejected để demo Admin; các public sample phải có đủ số mẫu lặp cho basic/micro valuation, cả giao dịch bán/thuê và chu kỳ thuê, nhưng không trộn đơn vị giá.
- Nếu cần demo ảnh, dùng placeholder/ảnh được cấp phép và gắn media provenance rõ; không gắn ảnh tìm thấy ngoài hệ thống vào listing như thể ảnh thật của tài sản.
- Seed user phải tham chiếu đúng identity mà API dùng. Không dùng username thay cho email/issuer-subject; không lưu credential trong properties payload.
- Seed customer history/search/report/feedback chỉ khi cần demo; mọi reference listing phải còn tồn tại, owner khớp, key ổn định và delete/reset có kiểm soát.
- Tách synthetic khỏi Mongo training/production model. Demo API trả disclaimer và `training_allowed=false`; không giả vờ có benchmark giá Nhà nước hoặc xác minh địa lý.

## 4. Vấn đề cần xử lý trước khi gọi demo “đầy đủ”

1. **Owner identity không khớp:** seed tạo `user_id` theo demo username, nhưng HomeNest internal auth dùng email làm identity; OIDC customer owner là `issuer|subject`. [`customer_portal/api.py`](../../customer_portal/api.py#L104-L112) `/my-listings` lọc theo identity, đồng thời gọi `real_listing()` nên synthetic demo bị loại khỏi danh sách của user. Vì vậy 180 tin hiện có chưa chứng minh được luồng User sở hữu tin và Admin xem đúng tin.
2. **`verify` cần bao phủ chất lượng dữ liệu:** seed script kiểm tra listing/account count và disclaimer; quy trình demo nên còn xác minh marker từng hàng, ID duy nhất, code/parent của địa chỉ, catalog version, price/area, owner crosswalk, visibility, tọa độ/provenance và đối chiếu kết quả sample.
3. **Tọa độ và micro evidence:** demo hiện không có tọa độ; SQLite verified micro evidence 0/0. Có thể dùng map overview/geocode suggestion làm trải nghiệm, nhưng phải hiển thị đây không phải pin đã xác nhận. Muốn demo micro feature cần evidence fixture gắn nhãn synthetic riêng, không dùng làm real evidence.
4. **Basic valuation còn yếu:** hiện 104 nhóm public sale chỉ có một sample mỗi nhóm. Cần thêm nhiều mẫu synthetic độc lập cho cùng context để trình diễn median nhiều mẫu; phân biệt dải min/max quan sát với confidence interval.
5. **Root unverified:** 15 root record thiếu marker; 14 xuất hiện trong tập public theo visibility. Giữ quarantine, không copy vào demo/real catalog theo suy luận.
6. **Graph/ML không dùng chung:** Neo4j review sandbox, Mongo/Kafka pipeline và PostgreSQL shared-data là luồng riêng. Đừng dùng graph snapshot/health container để khẳng định data sync hoặc model readiness.

## 5. Thứ tự triển khai trước khi hoàn thiện Phase 3

### P0 — Khóa ranh giới môi trường

- Chốt ai là owner của root legacy, runtime demo, Mongo real/stress, PostgreSQL Test/Development và Neo4j sandbox.
- Kiểm tra demo guard theo exact resolved path, manifest, marker và checksum; không bật chế độ demo trên root.
- Xác định identity canonical và mapping user/listing trước mọi migration.

### P1 — Hoàn thiện trải nghiệm demo trên dữ liệu synthetic

- Sửa thiết kế identity/owner để User thấy đúng tin của mình và Admin xem được owner/listing.
- Duy trì manifest/version/checksum; bổ sung kiểm tra toàn bộ row và quan hệ.
- Bổ sung public comparables cùng context để basic median có nhiều mẫu; giữ micro output ở `same_area` nếu không có project/building evidence.
- Demo CRUD, publication review, saved search/notification, valuation history, report/feedback với owner/status/audit liên kết được.

### P2 — Chứng minh map và dữ liệu địa chỉ

- Giữ danh mục 34 tỉnh/3.321 phường mã hóa và versioned; mọi tên/mã phải được kiểm tra ở write boundary.
- Chỉ bổ sung điểm có nguồn/accuracy và trạng thái; không suy tọa độ từ admin code hoặc geocoder suggestion.
- Bổ sung tình huống không có tọa độ/unresolved để chứng minh UI không bịa vị trí.

### P3 — Chuẩn bị shared-data cutover riêng biệt

- Chốt crosswalk `legacy user/property/listing → canonical UUID`, owner identity, publication state, source provenance và quarantine rule.
- Chạy dry-run theo từng source với tổng số, importable, duplicates, unresolved/conflicts và backup/rollback; chỉ dùng database TEST được bảo vệ.
- Bổ sung reader/writer parity cho owner listings/detail, favorite, valuation, moderation và customer documents; không tuyên bố shared database cho tới khi toàn luồng dùng cùng source.
- Neo4j chỉ là projection có outbox/replay và marker target; không thay thế PostgreSQL.

### P4 — Dữ liệu thật và ML (sau phê duyệt)

- Bổ sung nguồn listing/price observations có provenance, thời gian quan sát và trạng thái xác minh; phân biệt giá rao với giao dịch hoàn tất.
- Nạp bảng giá Nhà nước chỉ sau khi xác minh văn bản, segment, land use, hiệu lực, địa bàn và người duyệt; hiện có 0 hàng giá.
- Chỉ cho phép train khi có đủ candidate hợp lệ (hiện config tối thiểu 500, Mongo hiện 0), kiểm thử chất lượng/holdout/parity; không train/đổi model trong Phase demo.

### P5 — Acceptance end-to-end

1. User đăng nhập → tìm tin public → xem map với nguồn chính xác → tạo/sửa tin → Admin duyệt → User thấy trạng thái mới.
2. User lưu search → phát sinh notification chỉ từ tin public mới → đánh dấu đọc → xóa search.
3. User định giá input tự do và listing của mình; hiển thị nguồn/số mẫu/method/disclaimer; không có mẫu thì `insufficient_data`.
4. Admin xử lý report/feedback, integrity và price review; mỗi quyết định có actor/reason/history.
5. Xác minh tất cả stores không rò rỉ synthetic sang real mode, không rò credential/PII trong logs/reports, reset chỉ xóa dataset demo.
6. Kiểm thử riêng HomeNest Streamlit/FastAPI, pipeline ML và graph sandbox; báo rõ service nào đã chạy và store nào được dùng.

## 6. Kết luận cho đồ án

**Đủ để trình diễn một phần:** dataset demo isolated có 180 listing synthetic, 123 public; basic one-sample và micro `same_area` có thể trả kết quả mô phỏng; catalog địa chỉ hiện hành có codes.

**Chưa đủ để gọi website hoàn chỉnh:** demo chưa active trong môi trường kiểm tra; owner identity/synthetic filter cản luồng “Tin của tôi”; không có tọa độ, verified micro evidence, official price rows, real listings đã xác minh hoặc model ready; PostgreSQL chưa có runtime data; Mongo ML collections rỗng.

Trước Phase 3, ưu tiên P0–P2 và acceptance User/Admin bằng demo data. Không migrate root/demo hoặc tuyên bố dữ liệu thật/shared DB/ML readiness trước khi có phê duyệt, crosswalk, backup/rollback và bằng chứng end-to-end.

