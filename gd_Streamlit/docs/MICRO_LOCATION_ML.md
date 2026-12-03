# Micro-location ML: kiểm tra dữ liệu, đánh giá và model ứng viên

Module này bổ sung quy trình ML có thể kiểm thử cho HomeNest. Model đang chạy không được thay thế. Không có hệ số giảm giá hẻm, ngập, tầng hoặc view được đặt bằng tay. Đơn giá bảng đất Nhà nước không được dùng làm target giá bán nhà/căn hộ hoặc tiền thuê.

## Kết quả audit thực tế

Kiểm tra chỉ đọc ngày 06/11/2026, 15:19 UTC: `properties.json` có **15 tin**, **0 property đủ điều kiện huấn luyện**, **0 tọa độ**, **0 giá trị vi mô được cung cấp** và **0 nguồn thị trường được xác minh**. Các tin thiếu ngày quan sát; 14 tin thiếu tỉnh/thành cấu trúc và định danh tài sản ổn định. Không có artifact ML `.joblib` trong thư mục artifacts tại thời điểm audit. Số tin có thể thay đổi khi app đang được sử dụng; chạy lệnh audit để xem hiện trạng.

Vì vậy MAE, RMSE, R² và sai số đơn giá trước/sau đều **null**, không có kết quả cải thiện để công bố. Dữ liệu giả trong unit test chỉ kiểm tra phần mềm, không phải dữ liệu thị trường hay bằng chứng chất lượng định giá.

Pipeline hiện có trong `modeling/price_model.py` dự đoán **tổng giá `price_vnd`**, dùng log target và VotingRegressor gồm Ridge, HistGradientBoosting và SGD; đầu vào gồm thuộc tính cơ bản, địa lý, TF-IDF và embedding HashingVectorizer cục bộ. Trainer cũ chia ngẫu nhiên 80/20 rồi xuất alias model. Quy trình micro-location mới không gọi trainer đó. Scraper hiện chưa cung cấp tọa độ; chuẩn hóa địa lý chỉ sử dụng tọa độ đã được cung cấp. Không có dữ liệu mạng đường, đo hẻm hay lớp ngập/cao độ được tự động tải thêm.

## Dữ liệu và feature

Mỗi dòng huấn luyện phải có diện tích, tổng giá VND, loại tài sản xác định, giao dịch `sale`/`rent`, tỉnh/thành, `observed_at`, nguồn HTTP(S) có tên và `source_verified: true`, cùng định danh tài sản ổn định. Tin thuê bắt buộc chỉ rõ `rental_period` (`day`, `week`, `month`, `year`); không tự mặc định theo tháng. Mỗi lần đánh giá chỉ nhận **một loại tài sản, một loại giao dịch, một chu kỳ thuê**. Giá chào và giá giao dịch cần được người quản trị phân tách thành dataset riêng trước khi đánh giá.

Các trường được chuẩn hóa trong `micro_features`:

| Nhóm | Trường |
| --- | --- |
| Lối tiếp cận | `access_type`, `main_road_distance_m`, `alley_width_m`, `alley_depth_m`, `car_access`, `road_surface` |
| Khu vực | `flood_risk`, `elevation_m`, `terrain`, `amenity_distance_m` |
| Căn hộ | `project_id`, `building_id`, `floor`, `orientation`, `view`, `noise_level`, `furnishing`, `internal_amenity_distance_m` |

`feature_provenance` giữ metadata từng trường. Một thuộc tính chỉ là `verified` khi có nguồn, `verified_by` và `verified_at` có múi giờ, không ở tương lai. Metadata dạng chuỗi `"verified"` không đủ điều kiện. Thuộc tính được nhập mà chưa có bằng chứng là `declared`; thiếu/không hợp lệ là `missing`. Không suy chiều sâu hẻm, chiều rộng, mạng đường, ngập hay cao độ từ tọa độ. Nguồn và dấu xác minh của dataset vẫn cần người có thẩm quyền kiểm tra; kiểm tra schema không chứng minh một nguồn là thật.

Feature chỉ được đưa vào mô hình ứng viên nếu có ít nhất 80% mẫu xác minh và ít nhất hai giá trị khác nhau. Feature chưa đủ nguồn/độ phủ được báo là chưa hỗ trợ. Hiện tại **không feature vi mô nào đủ điều kiện học từ dữ liệu thật**.

## Ngăn rò rỉ dữ liệu và so sánh

1. Loại tin có cờ synthetic/test/demo, tin bị loại khỏi training, candidate không hợp lệ và bảng giá hành chính dùng nhầm làm target thị trường.
2. Gộp các bản đăng lại qua định danh tài sản, URL và địa chỉ/số căn xác định; giữ quan sát mới nhất. Nhóm tài sản không dùng giá làm khóa.
3. Không đưa giá trong tiêu đề/mô tả hay văn bản người bán vào cả hai biến thể. Baseline được huấn luyện lại với kiến trúc estimator hiện tại và văn bản cấu trúc đã kiểm soát; không phải kết quả chấm lại một artifact production vắng mặt.
4. Cả hai biến thể dùng cùng ba lần giữ lại khu vực, seed 42/137/733. Khi toàn bộ tập có tọa độ, chia theo ô địa lý 0,02 độ và loại mẫu train cách test dưới 300 m. Khoảng cách đường chim bay này chỉ bảo vệ đánh giá, không phải khoảng cách tiếp cận hoặc đường đi. Nếu thiếu tọa độ, chia theo property group và ghi rõ không có spatial validation.
5. Preprocessor chỉ fit trên train. Báo cáo từng lần chia và trung bình MAE/RMSE/R², median absolute error, MAE/RMSE/median error theo m² và median percentage error. Target không biến thiên làm R² không xác định sẽ được ghi null.

Cổng xét model yêu cầu ít nhất 200 property đủ nguồn; mỗi lần chia ít nhất 100 train, 30 test, 10 ô và 2 ô test; feature xác minh ít nhất 80% ở cả train/test. Cả ba lần chia phải cải thiện MAE tổng giá và MAE/m² ít nhất 5%, không làm RMSE xấu hơn và R² không âm. Không giảm ngưỡng theo biến môi trường trainer cũ. **Cổng đạt vẫn không tự triển khai production.** Cần đánh giá ngoài thời gian, các phân nhóm địa bàn và nguồn độc lập trước quyết định triển khai thực tế.

## Chạy trên dữ liệu thật

Chạy audit chỉ đọc, không cần scikit-learn, không mở cổng và mặc định không ghi file:

```powershell
.\venv\Scripts\python.exe scripts\evaluate_micro_location.py --input properties.json
```

Đánh giá rõ ràng với một dataset đã được rà soát (JSON, JSONL hoặc CSV):

```powershell
.\venv\Scripts\python.exe scripts\evaluate_micro_location.py --input path\reviewed-real-records.json --evaluate --report artifacts\micro-evaluation.json
```

Thiếu dữ liệu trả `status: insufficient_data`, metrics null và mã thoát khác 0. Báo cáo có sẵn không bị ghi đè. CSV lưu `micro_features`/`feature_provenance` dưới dạng JSON, các cờ boolean là `true`/`false`. Lệnh không tự tải dữ liệu, không gửi email hay gọi API trả phí.

Chỉ khi chủ động muốn lưu ứng viên mới:

```powershell
.\venv\Scripts\python.exe scripts\evaluate_micro_location.py --input path\reviewed-real-records.json --train-candidate artifacts\micro_candidates
```

Mỗi lần tạo thư mục mới `micro-candidate-<UTC>-<random>` với `candidate.joblib`, `manifest.json`, `evaluation.json`. Thiếu dữ liệu không tạo thư mục model. Model lưu từ train của lần chia đầu, không trộn test trở lại. Không ghi alias `price_model.joblib`/`price_model_current.joblib`. Manifest có hash artifact, phiên bản sklearn, cohort, phạm vi dữ liệu, feature, metrics, cổng đánh giá và thời điểm.

`modeling/train_model.py --evaluate-micro-location` vẫn tương thích và chỉ ghi báo cáo; nhánh này không mở Prometheus hay gọi huấn luyện production. Nhánh train cũ ngoài tùy chọn này giữ quy trình cũ.

## Adapter tùy chọn cho backend

```python
from modeling.micro_location_model import (
    micro_model_status, predict_validated_micro_location,
)
```

`HOMENEST_MICRO_MODEL_PATH` trỏ đến **thư mục ứng viên cục bộ đáng tin cậy**. Không nhận đường dẫn model từ request/upload; joblib chỉ được nạp từ cấu hình máy chủ. Không có cấu hình: adapter trả `available: false, reason: model_not_configured` và không import thư viện ML. Status chỉ đọc manifest và kiểm tra hash, không deserialize. Cổng chưa đạt, manifest thiếu bằng chứng, sai hash, model quá 180 ngày hay sai phiên bản sklearn đều không dùng để dự đoán.

Inference yêu cầu đúng cohort, địa bàn đã đánh giá, diện tích nằm trong phạm vi, tọa độ và toàn bộ feature vi mô bắt buộc có giá trị thật trong phạm vi đã học. Không impute các feature vi mô bắt buộc đang thiếu để giả vờ đã biết vị trí. Giá trị người dùng nhập có thể sử dụng sau khi đủ điều kiện, nhưng vẫn được gắn `declared`.

Kết quả khả dụng gồm `predicted_price_vnd`, `price_per_m2_vnd`, `features_used`, `feature_provenance`, `unsupported_features`, `validation_metrics`, `model_version`, và so sánh dự đoán baseline với model bổ sung. Chênh lệch là liên hệ mô hình, không phải nhân quả hoặc mức tiền SHAP riêng cho từng feature. Hiện chưa có ứng viên thật đủ điều kiện; baseline của HomeNest được giữ nguyên.

## Kiểm thử

```powershell
.\venv\Scripts\python.exe -m pytest tests\test_micro_location_ml.py utils\tests\test_micro_location_features.py utils\tests\test_model.py -q
```

Kiểm thử bao gồm nguồn và provenance, chu kỳ thuê, trùng tài sản, ô địa lý và buffer, target leakage văn bản, imputer trên feature thiếu, công thức sai số/m², adapter khi không có dependencies/model, cổng manifest, orchestration cùng split và audit thực tế không tạo metrics giả. Test training cũ chỉ xuất file trong thư mục tạm của pytest.

Quy trình fit-preprocessing-trên-train và chia tập theo nhóm dựa trên hướng dẫn chính thức của [scikit-learn về data leakage](https://scikit-learn.org/stable/common_pitfalls.html) và [cross-validation theo nhóm](https://scikit-learn.org/stable/modules/cross_validation.html). Grid, buffer và ngưỡng chấp nhận ở đây là chính sách kỹ thuật của dự án, cần hiệu chỉnh bằng dữ liệu thật; không phải quy định giá Nhà nước.
