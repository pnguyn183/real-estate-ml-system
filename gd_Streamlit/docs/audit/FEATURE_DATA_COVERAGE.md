# HomeNest — Ma trận dữ liệu theo chức năng

**Ngày đối chiếu:** 2026-11-19  
**Tóm tắt:** Code có nhiều chức năng User/Admin, nhưng dữ liệu hiện thời chỉ hỗ trợ một phần demo synthetic. Không có bằng chứng cho một database dùng chung end-to-end.
Phần giao diện ML đã chuyển từ SPA riêng sang trang Định giá Streamlit; API và tài khoản ML vẫn độc lập.

## 1. Mô hình dữ liệu thực tế

HomeNest Streamlit/FastAPI dùng `properties.json`, `users.json`, ảnh và nhiều SQLite trong `HOMENEST_DATA_DIR`. Một số thao tác UI truy cập storage/service trực tiếp. Customer Portal lưu snapshot JSON có owner-scoping trong SQLite. Pipeline ML là hệ thống khác: Kafka → processor → MongoDB → trainer/artifact → `modeling.api`, được gọi bởi Streamlit khi chọn phương pháp ML. README xác định tin HomeNest không tự đồng bộ MongoDB và xác thực pipeline không cấp quyền HomeNest ([`README.md`](../../README.md#L1-L31)).

Shared-data PostgreSQL/PostGIS có schema và repository để tìm tin công khai, nhưng route listing mặc định `legacy`; `shadow`/`postgresql` yêu cầu database TEST. Không có DSN/runtime PostgreSQL trong môi trường audit, và chưa có cutover cho listing detail, owner CRUD, saved search, valuation, admin, auth hay các store khác.

## 2. Ma trận User/Admin

| Chức năng | Dữ liệu/quan hệ cần có | Bằng chứng hiện tại | Đánh giá |
|---|---|---|---|
| User đăng nhập, profile, role, session | Identity ổn định, role/active, credential/session, liên kết profile và listing owner | SQLite accounts root 9/demo 14; browser sessions 3 mỗi bên; `users.json` 22/12. Không đọc hồ sơ/credential. OIDC là nguồn identity riêng ([`auth_store.py`](../../homenest/auth/auth_store.py#L75-L132), [`api.py`](../../api.py#L362-L436)) | Code có; demo login chưa chạy end-to-end. Tài khoản không đồng nghĩa listing owner đã map đúng |
| Admin quản lý User | Account, role, trạng thái, audit, user→listings | API admin và `AccountStore` có create/update/status/password/audit; `account_audit` 6 root/1 demo ([`api.py`](../../api.py#L560-L662)) | Có thể demo màn hình nếu login và dữ liệu đúng; chưa xác nhận live session/role |
| Listing search/detail/map | Listing công khai, loại/giao dịch/giá/diện tích, địa chỉ mã hóa, tọa độ/provenance và media | Demo 180 synthetic, 123 public; root 195 (180 synthetic, 15 unclassified). 0 tọa độ hợp lệ, source URL/record ID, verified marker hoặc image reference/file ở cả hai catalog ([`customer_portal/api.py`](../../customer_portal/api.py#L27-L110)) | Search/listing demo có dữ liệu; không có ảnh/source listing; bản đồ chỉ overview/geocode gợi ý, chưa có pin đáng tin từ listing |
| User CRUD / “Tin của tôi” | Listing→owner identity nhất quán, status workflow, snapshot/version | Seed tạo `user_id` như demo username; auth internal dùng email identity, OIDC dùng `issuer|subject`. `/my-listings` còn gọi `real_listing()`, loại synthetic kể cả khi demo ([`seed_homenest_demo.py`](../../scripts/seed_homenest_demo.py#L30-L43), [`customer_portal/api.py`](../../customer_portal/api.py#L104-L112), [`catalog.py`](../../customer_portal/services/catalog.py#L24-L45)) | **BLOCKED/PARTIAL:** listing synthetic có thể không xuất hiện trong “Tin của tôi”; cần xử lý trước demo CRUD |
| Favorite/compare | Listing công khai, ID bền, owner/favorite relation và cùng đơn vị giao dịch | Customer API có compare; favorite hiện thuộc profile/state legacy; SQLite customer matches 0 | Có code; relationship/counterparts chưa thống nhất database; chưa có E2E |
| Saved search/notification | Saved filter có owner, baseline listing key, match/read state | `customer_documents` 10 root/11 demo; `customer_matches` 0 cả hai; không đọc payload để suy loại document ([`customer_portal/api.py`](../../customer_portal/api.py#L155-L218), [`CustomerStore`](../../customer_portal/repositories/store.py#L20-L58)) | Có thể lưu/search bằng code, nhưng chưa có bằng chứng notification đang có dữ liệu |
| Contact/report/support | Người gửi/nhận, listing ID, request/reply/status, audit/notification | API routes có; customer documents có count nhưng payload không đọc; `feedback` 0 hai môi trường; JSON messages root 7/demo 0 ([`customer_portal/api.py`](../../customer_portal/api.py#L218-L248)) | Chức năng một phần; chưa chứng minh liên tục gửi/nhận/admin resolve |
| Basic valuation | Tin public cùng loại/trạng thái/vị trí, giá chào và diện tích hợp lệ | Demo: 104 sale groups, mỗi group 1 sample; root có các tin unmarked không được xác minh. Estimator yêu cầu location/type/status `Bán` và tính median đơn giá ([`estimator.py`](../../homenest/valuation/estimator.py#L13-L37), [`services/valuation.py`](../../customer_portal/services/valuation.py#L172-L223)) | Demo-only; một mẫu không hỗ trợ dải giá có ý nghĩa. **0 mẫu được xác nhận là real** |
| Micro-location valuation | ≥3 mẫu tương thích; địa chỉ canonical/identity; dữ kiện vi mô có nguồn và dấu thời gian; tọa độ khi dùng GIS | Demo engine in-memory trả ≥3 mẫu `same_area` cho 104 sale input, không có building/project cohort. SQLite verified features/evidence 0/0 root và demo; không có tọa độ ([`micro_location_engine.py`](../../homenest/valuation/micro_location_engine.py#L413-L514), [`micro_location_store.py`](../../homenest/valuation/micro_location_store.py#L85-L108)) | Có thể mô phỏng `same_area`; không đủ cho điều chỉnh giá real hoặc kết luận GIS |
| Bảng giá Nhà nước / price agent | Văn bản/bảng giá theo địa bàn, land use, đoạn đường/vị trí, hiệu lực, người xác minh và hàng giá | Publication reference rows 0; government rows 0 demo; catalog chỉ metadata 10/34 tỉnh, 1 conflict, 23 thiếu ([`national_price_sources.json`](../../assets/data/national_price_sources.json#L1-L21), [`api.py`](../../api.py#L847-L878)) | **NOT READY** để làm benchmark; metadata link không phải bảng giá |
| Admin publication/moderation | Tin, status transition, fingerprint, actor/reason, history, source evidence | `publication_submission_history` 22 root/38 demo; `publication_references` 0; integrity snapshots/jobs có dữ liệu metadata ([`publication_service.py`](../../homenest/listings/publication_service.py), [`api.py`](../../api.py#L546-L560)) | Code và một số lịch sử tồn tại, nhưng không chứng minh mọi workflow/status liên kết cùng listing |
| Admin listing integrity | Snapshot catalog, duplicate/conflict groups, quality scores, review actions/audit | Root: snapshots 9, duplicate groups 34, conflicts 113, quality scores 591; demo: snapshots 7, nhóm/conflicts 0, quality scores 1,260 ([`listing_integrity_service.py`](../../homenest/listings/listing_integrity_service.py), [`listing_integrity_api.py`](../../homenest/listings/listing_integrity_api.py)) | Có dữ liệu cho một số màn hình; không đọc payload nên không xác nhận kết luận/độ đúng; admin actions 0 cả hai |
| Admin micro-location review | Listing fingerprint, evidence/source, verifier, audit, revoke | Verified features/evidence audit 0/0 cả hai | UI/API có; chưa có bằng chứng vi mô cần để trình diễn xác minh dữ kiện |
| Admin feedback | Feedback, actor, status, audit, schedule/notification | `feedback`/audit 0; schedule 1 root/2 demo ([`feedback_api.py`](../../homenest/community/feedback_api.py)) | Màn hình có thể hiển thị rỗng; không thể demo review feedback thực |
| Agent AI / extraction | Source listing raw, Kafka event, extraction result/evidence, status, Mongo collection, provider configuration | Pipeline services đang chạy; Mongo raw/features/invalid/DLQ-related collections hiện có đều 0; AI là tùy chọn | Không có dữ liệu để chứng minh ingest→AI→review→Mongo; liveness không chứng minh end-to-end |
| Map/GIS | Canonical address, valid point, source/accuracy, coordinate-to-boundary evidence, map tiles/geocoder | Offline catalog 34 tỉnh + 3.321 phường; 0 listing có cặp tọa độ hợp lệ. Photon chỉ trả gợi ý do user chọn; source cảnh báo không xác minh đúng nhà/thửa ([`listing_address.py`](../../homenest/listings/listing_address.py#L15-L54), [`property_map.py`](../../homenest/listings/property_map.py#L102-L126)) | Form địa chỉ dùng mã; map hiện không xác nhận parcel/căn nhà |
| HomeNest Streamlit | Cùng data dir, phiên auth, API/storage và catalog | Code UI tồn tại; `HOMENEST_DATA_DIR`/demo mode chưa bật trong môi trường; không có listener 8501 ([`app.py`](../../app.py#L1800-L1867)) | Chưa chạy trong audit, không xác nhận trải nghiệm end-to-end |
| HomeNest FastAPI | Auth, JSON/SQLite, catalog, publication, customer, valuation | `api.py` chứa auth/customer/admin/valuation routes; port HomeNest 8000 không lắng nghe ([`api.py`](../../api.py#L341-L436), [`api.py`](../../api.py#L679-L777)) | Source có; runtime chưa kiểm chứng |

## 3. Ma trận hệ thống dùng chung / ML

| Thành phần | Nguồn dữ liệu và quan hệ cần có | Trạng thái hiện tại |
|---|---|---|
| Customer listing backend PostgreSQL | `listings → properties → locations`, published/deleted flags, synthetic/source filter, pagination; owner/provenance liên kết | Migrations có schema. Repository có query public search. Route mặc định JSON legacy; PostgreSQL chỉ TEST. Không có database/count runtime |
| PostgreSQL/PostGIS | users/identity, property/listing versions, address aliases, price observations, government prices, valuations/samples, agent runs, audit, outbox/quarantine | Schema thiết kế mạnh, nhưng không có bằng chứng dữ liệu đã migrate hoặc ứng dụng toàn hệ thống đọc/ghi vào đây |
| Neo4j | Projection của user/location/property/listing/valuation/agent, target/schema/owner marker, outbox lag/replay | Service graph review demo chạy nhưng nội dung không được truy vấn. Neo4j không phải catalog source-of-truth |
| Kafka/processor/Mongo | Raw event, strict validation/provenance, features, invalid/DLQ, offset; real/stress database tách biệt | Code có ranh giới synthetic/stress; hai Mongo database hiện 0 documents; topic/offset không được kiểm |
| ML trainer/model API | Mongo training candidates đủ schema/provenance/target; tối thiểu 500 record theo config; versioned artifact có metrics | Candidate count 0, artifact không sẵn sàng; `/health=initializing`, `/ready=503`. Không huấn luyện trong audit |
| Streamlit ML mode | Token/model API riêng và model artifact | Giao diện dùng chung với HomeNest; API ML và tài khoản vẫn riêng. Không thể thay thế dữ liệu listing/HomeNest |

## 4. Điểm thiếu end-to-end và xung đột

1. **Không có một source of truth:** JSON + bảy SQLite cục bộ/dataset, Mongo/Kafka cho ingest/ML, PostgreSQL/PostGIS chỉ là schema/TEST path, Neo4j là projection/sandbox. Không có đồng bộ đầy đủ hoặc transaction xuyên store.
2. **Provenance root không fail-closed:** 15 record không đủ marker; 14 vẫn xuất hiện trong tập public theo visibility. `real_listing()` loại các marker/fixture đã biết nhưng thiếu kiểm tra nguồn đã xác minh. Audit không phân loại các record này là real.
3. **Ownership demo chưa khớp:** seed dùng username cho `user_id`; User API dùng email hoặc `issuer|subject`, và `/my-listings` lọc synthetic bằng `real_listing()`. Cần kiểm chứng lại mapping trước khi demo User→listing→Admin.
4. **Map không có điểm bất động sản:** địa chỉ canonical không thay thế tọa độ; gợi ý geocoder không chứng minh đúng căn/thửa. Không thể tuyên bố bản đồ/các đặc trưng GIS đã đồng bộ dữ liệu.
5. **Valuation không có nguồn thật:** dữ liệu demo đủ cho mô phỏng; 0 verified micro evidence, 0 official price rows, 0 listing real đã xác minh. Basic estimator là asking-price median, không phải ML hoặc transaction valuation.
6. **ML readiness không đồng nghĩa container healthy:** Mongo rỗng và API model `/ready` 503. Không có E2E scraper→Kafka→Mongo→trainer→predict.
7. **Admin coverage có thể rỗng/không liên kết:** feedback và reference data rỗng; publication/integrity counts không chứng minh payload chính xác hoặc các entity có cùng ID xuyên các store.
8. **Schema drift root/demo:** micro-location/publication-reference migrations khác nhau; account/listing/profile owner IDs còn khác namespace.

## 5. Có thể demo và chưa thể demo

**Có thể chuẩn bị demo có điều kiện:** tìm kiếm/list catalog synthetic; trang địa chỉ theo danh mục mã; basic valuation một mẫu; micro valuation `same_area` mô phỏng với disclaimer; admin xem một phần snapshot/integrity metadata.

**Chưa nên trình bày như đã hoạt động hoàn chỉnh:** định giá real/ML, giá giao dịch thật, benchmark giá Nhà nước, vị trí căn nhà/thửa chính xác, user quản lý listing của chính mình, feedback resolve end-to-end, Graph dùng chung, hoặc pipeline ingest/model production. Trong môi trường audit, UI HomeNest chưa chạy và demo mode chưa bật.

## 6. Source evidence

- Store selection: [`storage.py`](../../homenest/data/storage.py#L12-L18); catalog/guard: [`customer_portal/services/catalog.py`](../../customer_portal/services/catalog.py#L48-L103).
- Address validation: [`listing_address.py`](../../homenest/listings/listing_address.py#L15-L54), [`is_current_address_record()`](../../homenest/listings/listing_address.py#L160-L176); map/geocoder: [`property_map.py`](../../homenest/listings/property_map.py#L102-L126), [`geocode_address()`](../../homenest/listings/property_map.py#L200-L229).
- Valuation eligibility: [`estimator.py`](../../homenest/valuation/estimator.py#L13-L37), [`api.py`](../../api.py#L107-L117), [`micro_location_engine.py`](../../homenest/valuation/micro_location_engine.py#L413-L514).
- SQLite schemas: [`auth_store.py`](../../homenest/auth/auth_store.py#L75-L132), [`CustomerStore`](../../customer_portal/repositories/store.py#L20-L58), [`shared_data/migrations/0001_canonical_core.sql`](../../shared_data/migrations/0001_canonical_core.sql).
- Pipeline and training gates: [`agents/safety.py`](../../agents/safety.py#L8-L38), [`processing/kafka_to_mongo.py`](../../processing/kafka_to_mongo.py#L399-L480), [`scripts/auto_train.py`](../../scripts/auto_train.py#L31-L80), [`modeling/api.py`](../../modeling/api.py#L423-L456).

