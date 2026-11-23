# Định giá theo vị trí vi mô

## Hiện trạng tích hợp

HomeNest chính dùng Streamlit cho giao diện, FastAPI cho API, JSON cho danh mục tin và SQLite cho tài khoản / dữ kiện vị trí được quản trị viên xác minh. Pipeline ML riêng dùng Kafka, MongoDB và scikit-learn; model hiện có dự đoán `price_vnd` bằng các thuộc tính cơ bản, địa lý và văn bản. Tập dữ liệu phù hợp, đánh giá thật và artifact model không có sẵn trong workspace.

Các tin JSON hiện có không có bộ dữ kiện vi mô đủ tin cậy; mẫu mặc định, tin quá cũ và tin trùng không được dùng làm chứng cứ vi mô. Vì vậy UI/API mới giữ baseline so sánh theo đơn giá tin công khai khi thiếu mẫu vi mô, hiển thị rõ trạng thái và không áp hệ số giảm/tăng cố định. Tọa độ chỉ hỗ trợ bản đồ, không được dùng để suy chiều sâu/độ rộng hẻm, đường đi, ngập hay cao độ.

## Tính năng và dữ liệu

- Nhà đất: loại lối tiếp cận, bề rộng/chiều sâu hẻm, khả năng ô tô, khoảng cách theo đường đã xác định, mặt đường, địa hình, ngập và cao độ.
- Căn hộ: mã dự án/tòa, tầng, hướng, view, tiếng ồn, nội thất và khoảng cách tiện ích nội khu.
- Dữ kiện người dùng nhập được ghi `declared`; dữ kiện thiếu là `missing`. Chỉ metadata được lưu qua API quản trị mới có `verified`, kèm người xác minh, thời gian, loại/tên căn cứ, tham chiếu và URL tùy chọn.
- Chỉ dùng để so khớp vi mô khi có ít nhất 3 mẫu độc lập có đủ các trường cần so khớp và từng trường đối chiếu đã xác minh. Nếu không đủ, giữ trung vị theo khu vực/loại hình; nếu không có mẫu hợp lệ thì trả `insufficient_data`.
- Dữ liệu là giá chào, không phải giá giao dịch. Khoảng thấp/cao là dải quan sát, không phải khoảng tin cậy. So sánh không khẳng định nhân quả và không phân rã tiền theo thuộc tính khi chưa có model hỗ trợ.
- Bản đồ dùng OpenStreetMap/Photon tra cứu tùy chọn, chỉ sau khi người dùng bấm tìm; không tích hợp API bản đồ trả phí. Hãy tuân thủ điều khoản và giới hạn truy cập của nhà cung cấp.

## API

Các endpoint theo prefix hiện tại `/api/v1` yêu cầu Bearer token:

- `GET /api/v1/valuation/location-features`: danh mục feature, phạm vi và quy tắc so khớp.
- `POST /api/v1/valuation/micro-location`: body `{"subject": {...}}`. Có thể gửi `listing_id` công khai hoặc thông tin tự nhập gồm `type`, `area`, `location` (hoặc `province` và `ward`), giao dịch, tọa độ tùy chọn và `micro_features`.
- `POST /api/v1/valuation/compare`: body `{"left":{"listing_id":1},"right":{"listing_id":2}}`; chỉ nhận hai tin công khai.
- `POST /api/v1/admin/listings/{id}/micro-location-features`: Admin xác minh feature cho tin, body ví dụ:

```json
{
  "features": {"access_type": "alley", "alley_width_m": 3.2, "alley_depth_m": 80},
  "sources": {
    "access_type": {
      "kind": "field_inspection",
      "title": "Khảo sát hiện trường",
      "reference": "Biên bản khảo sát nội bộ 2026-10-12",
      "observed_at": "2026-10-12T09:00:00+07:00"
    },
    "alley_width_m": {
      "kind": "field_inspection",
      "title": "Đo bề rộng lối vào",
      "reference": "Biên bản khảo sát nội bộ 2026-10-12",
      "observed_at": "2026-10-12T09:00:00+07:00"
    },
    "alley_depth_m": {
      "kind": "field_inspection",
      "title": "Đo chiều dài theo tuyến đi",
      "reference": "Biên bản khảo sát nội bộ 2026-10-12",
      "observed_at": "2026-10-12T09:00:00+07:00"
    }
  }
}
```

URL nguồn nếu có phải là HTTPS công khai; hệ thống chỉ lưu URL, không tự tải/fetch. Có thể thu hồi riêng một feature bằng `DELETE /api/v1/admin/listings/{id}/micro-location-features/{feature}`. Bảng SQLite `verified_micro_location_features` và audit được tạo additive tại `HOMENEST_MICRO_LOCATION_DB` hoặc `HOMENEST_DATA_DIR/micro_location.sqlite3`; mỗi bằng chứng được gắn với fingerprint của tin để không áp dụng nhầm sau khi tin đổi tài sản. Không thay đổi/xóa các bảng hay file dữ liệu cũ.

## ML và đánh giá

Model hiện tại không được đổi làm mặc định. `modeling.micro_location_features` kiểm tra nguồn market, thời gian, target, danh tính property và loại dữ liệu tổng hợp; deduplicate tin đăng lại; yêu cầu metadata feature xác minh (nguồn, người xác minh, timestamp). Pipeline MongoDB phải cung cấp `micro_features` cùng `feature_provenance` đã được xác minh; SQLite HomeNest không tự đồng bộ sang MongoDB. Feature thiếu được để trống, không suy từ tọa độ.

Đánh giá ablation dùng ba lần giữ lại khu vực, cùng tập test cho hai biến thể, loại train sample trong vùng đệm 300 m; nếu thiếu tọa độ thì chia theo nhóm property và ghi rõ không phải spatial validation. Dữ liệu phải cùng loại tài sản, giao dịch và chu kỳ thuê; văn bản chứa giá bị loại khỏi cả hai biến thể. Cần tối thiểu 200 property độc lập đủ nguồn, feature xác minh phủ ít nhất 80% và tập test đủ lớn. Báo cáo MAE/RMSE/R² cùng sai số theo m²; khi thiếu dữ liệu các metrics là null. Xem đầy đủ chính sách, audit thực tế và adapter tùy chọn trong [MICRO_LOCATION_ML.md](MICRO_LOCATION_ML.md). Kết quả không tự promote model:

```powershell
python modeling/train_model.py --evaluate-micro-location `
  --input-json path\to\reviewed-real-market-records.json `
  --micro-location-metrics-path artifacts\micro_location_feature_metrics.json
```

Hoặc bỏ `--input-json` để đọc MongoDB theo cấu hình pipeline. Lệnh chỉ fit các biến thể để đánh giá và ghi báo cáo, không publish/ghi đè model hay mở cổng Prometheus. Không có dataset được xác minh thì báo thiếu dữ liệu với metrics null. CLI `scripts/evaluate_micro_location.py` mặc định chỉ audit, hỗ trợ xuất ứng viên vào thư mục riêng khi gọi rõ `--train-candidate`. Adapter tùy chọn chỉ nhận model đã qua cổng kiểm tra và được cấu hình trên máy chủ; hiện chưa có ứng viên thật đủ điều kiện. SHAP/đóng góp tiền từng feature và tự động promotion chưa bật.

## Chạy và kiểm thử

Chạy HomeNest như hiện tại bằng `python run_local.py`, đăng nhập tài khoản User/Manager và mở **Vị trí vi mô** ở sidebar. API docs tại `/docs`. Admin xác minh dữ kiện bằng giao diện trong **Duyệt tin & giá** hoặc API/Swagger; mọi input do User/Manager nhập chỉ dùng cho lần định giá đó. Xem [Agent rà soát và nguồn toàn quốc](NATIONAL_PRICE_AGENT.md).

Các test tập trung:

```powershell
pytest tests\test_micro_location.py tests\test_api.py
pytest utils\tests\test_micro_location_features.py utils\tests\test_model.py
```

## Hạn chế và bước tiếp theo

Chưa có pipeline thu thập/kiểm chứng GIS đường đi, ranh giới hẻm, ngập/cao độ, tiện ích hoặc thuộc tính căn hộ; chưa có dữ liệu market đủ điều kiện để đo metrics; chưa có bản đồ tương tác phục vụ đo network distance. Giao diện admin hiện đã nhập bằng chứng và chạy lại Agent. Bước tiếp theo là nạp dữ liệu khảo sát có quyền sử dụng, hoàn tất xác minh nguồn và property identity, chạy evaluation spatial trên tập holdout độc lập, kiểm tra sai số theo địa bàn/loại hình rồi mới xem xét model serving/promotion và giải thích feature.
