"""Read-only view model for the verified price-model export.

Everything here is pure data mapping for the UI: no Streamlit, no network and
no pickle loading. Metrics come from the export's JSON files, and the
checksum status comes from the same pinned hashes the ML API uses.
"""
from __future__ import annotations

import json
import math
from bisect import bisect_left
from datetime import datetime, timedelta, timezone
from pathlib import Path

from homenest.valuation.ml.export_runtime import MODEL_SHA256, TRUSTED_FILES, VERSION, export_root, verify_export

# Quality thresholds for the plain-language grade. They describe the test
# split only; they are not a promise about any single property.
GOOD_R2, GOOD_MDAPE = 0.75, 0.12
FAIR_R2, FAIR_MDAPE = 0.55, 0.20

# Model input fields a customer can supply, with how much they matter.
INPUT_FIELDS = (
    # (model field, subject keys, label, importance)
    ('area_m2', ('area', 'area_m2'), 'Diện tích', 'required'),
    ('property_type', ('type', 'property_type'), 'Loại bất động sản', 'required'),
    ('province_slug', ('province_code', 'province', 'province_slug'), 'Tỉnh/thành phố', 'required'),
    ('ward_slug', ('ward_code', 'ward', 'ward_slug'), 'Phường/xã', 'important'),
    ('bedroom_count', ('bedrooms', 'bedroom_count'), 'Số phòng ngủ', 'important'),
    ('bathroom_count', ('bathrooms', 'bathroom_count'), 'Số phòng tắm', 'optional'),
    ('floor_count', ('floors', 'floor_count'), 'Số tầng', 'important'),
    ('front_width_m', ('frontage', 'front_width_m'), 'Chiều ngang mặt tiền', 'important'),
    ('road_width_m', ('road_width', 'road_width_m'), 'Độ rộng đường trước nhà', 'important'),
    ('latitude', ('latitude',), 'Tọa độ', 'optional'),
    ('legal', ('legal',), 'Pháp lý', 'optional'),
    ('direction', ('direction',), 'Hướng nhà', 'optional'),
    ('description', ('description',), 'Mô tả', 'optional'),
)
IMPORTANCE_LABELS = {'required': 'Bắt buộc', 'important': 'Ảnh hưởng nhiều', 'optional': 'Bổ sung'}

FEATURE_GROUP_LABELS = {
    'area_m2': 'Diện tích', 'bedroom_count': 'Phòng ngủ', 'bathroom_count': 'Phòng tắm',
    'floor_count': 'Số tầng', 'front_width_m': 'Mặt tiền', 'road_width_m': 'Độ rộng đường',
    'latitude': 'Vĩ độ', 'longitude': 'Kinh độ', 'property_type': 'Loại bất động sản',
    'direction': 'Hướng', 'legal': 'Pháp lý', 'listing_type': 'Bán/cho thuê',
    'province_slug': 'Tỉnh/thành', 'district_slug': 'Quận/huyện (địa giới cũ)', 'ward_slug': 'Phường/xã',
    'project_hint': 'Dự án', 'geo_grid_2dp': 'Ô lưới tọa độ', 'geo_coordinate_status': 'Trạng thái tọa độ',
    'extracted_bedrooms': 'Phòng ngủ đọc từ mô tả', 'extracted_bathrooms': 'Phòng tắm đọc từ mô tả',
    'extracted_amenity_count': 'Số tiện ích đọc từ mô tả', 'extracted_direction': 'Hướng đọc từ mô tả',
    'extracted_furnishing': 'Nội thất đọc từ mô tả', 'extracted_legal_status': 'Pháp lý đọc từ mô tả',
    'text_features': 'Tiêu đề và mô tả (TF-IDF)',
}

METHOD_LABELS = {
    'ml': 'Model ML',
    'basic': 'Trung vị tin chào bán',
    'micro': 'Đối chiếu vị trí vi mô',
}
METHOD_SOURCES = {
    'ml': 'Model scikit-learn huấn luyện trên tin đăng đã làm sạch',
    'basic': 'Tin chào bán công khai cùng khu vực và loại',
    'micro': 'Tin có đặc điểm vị trí đã được Admin xác minh',
}


def _number(value):
    if isinstance(value, bool) or type(value) not in (int, float):
        return None
    return float(value) if math.isfinite(value) else None


def _read_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _vn_time(value):
    try:
        stamp = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone(timedelta(hours=7))).strftime('%d/%m/%Y %H:%M')


def load_model_card(root=None):
    """Summarize the export for display. Missing or altered files are reported, not hidden."""
    root = Path(root) if root is not None else export_root()
    metadata = _read_json(root / 'model' / 'metadata.json')
    metrics = _read_json(root / 'model' / 'metrics.json') or (metadata or {}).get('metrics') or {}
    if metadata is None:
        return {'available': False, 'version': VERSION, 'root': str(root),
                'integrity': {'status': 'missing',
                              'message': 'Không tìm thấy bản export model tại ' + str(root) + '.'}}
    try:
        verify_export(root)
        integrity = {'status': 'verified', 'message': 'Mã SHA-256 của mọi tệp khớp giá trị đã ghim trong mã nguồn.'}
    except (RuntimeError, OSError, ValueError) as error:
        integrity = {'status': 'mismatch', 'message': str(error)}
    schema = metadata.get('feature_schema') or {}
    numeric = [name for name in schema.get('numeric') or [] if not str(name).startswith('text_embedding_')]
    embeddings = sum(1 for name in schema.get('numeric') or [] if str(name).startswith('text_embedding_'))
    train_size, test_size = _number(metrics.get('train_size')), _number(metrics.get('test_size'))
    return {
        'available': True,
        'root': str(root),
        'version': metadata.get('version') or VERSION,
        'trained_at': _vn_time(metadata.get('updated_at')),
        'sample_count': int(_number(metadata.get('sample_count')) or _number(metrics.get('sample_count')) or 0),
        'train_size': int(train_size) if train_size is not None else None,
        'test_size': int(test_size) if test_size is not None else None,
        'metrics': {
            'r2': _number(metrics.get('r2')),
            'mae_vnd': _number(metrics.get('mae_vnd')),
            'rmse_vnd': _number(metrics.get('rmse_vnd')),
            'mdape': _number(metrics.get('median_absolute_percentage_error')),
        },
        'residual_quantiles': {key: _number(value)
                               for key, value in (metadata.get('residual_quantiles_vnd') or {}).items()},
        'target_quantiles': {key: _number(value)
                             for key, value in (metadata.get('target_quantiles_vnd') or {}).items()},
        'features': {
            'numeric': numeric,
            'categorical': list(schema.get('categorical') or []),
            'text': schema.get('text'),
            'text_embedding_dimensions': schema.get('text_embedding_dimensions') or embeddings,
        },
        'sha256': MODEL_SHA256,
        'files': sorted(TRUSTED_FILES),
        'integrity': integrity,
    }


def quality_summary(card):
    """A grade and one honest sentence a non-specialist can read."""
    metrics = (card or {}).get('metrics') or {}
    r2, mdape = metrics.get('r2'), metrics.get('mdape')
    if r2 is None or mdape is None:
        return {'grade': 'unknown', 'label': 'Chưa đánh giá',
                'headline': 'Chưa có số liệu kiểm thử cho model này.',
                'explanation': 'Không nên dựa vào kết quả ML khi chưa có kết quả kiểm thử.'}
    if r2 >= GOOD_R2 and mdape <= GOOD_MDAPE:
        grade, label = 'good', 'Khá tốt'
    elif r2 >= FAIR_R2 and mdape <= FAIR_MDAPE:
        grade, label = 'fair', 'Trung bình'
    else:
        grade, label = 'limited', 'Còn hạn chế'
    percent = round(mdape * 100)
    explained = round(r2 * 100)
    headline = (f'Trên tập kiểm thử, một nửa số dự đoán lệch dưới {percent}% so với giá thật; '
                f'model giải thích được khoảng {explained}% mức chênh lệch giá giữa các tin.')
    explanation = {
        'good': 'Có thể dùng làm tham chiếu ban đầu, vẫn cần đối chiếu với tin tương tự.',
        'fair': 'Chỉ nên dùng để ước lượng khoảng giá, cần đối chiếu thêm với tin tương tự.',
        'limited': ('Sai số còn lớn, nhất là với tài sản giá cao. Hãy xem kết quả ML như một tham chiếu '
                    'bên cạnh giá trung vị và các tin tương tự, không dùng làm căn cứ chốt giá.'),
    }[grade]
    return {'grade': grade, 'label': label, 'headline': headline, 'explanation': explanation}


def residual_interval(price, card, level='p80'):
    """Price ± the test residual quantile. Not a calibrated confidence interval."""
    price = _number(price)
    spread = ((card or {}).get('residual_quantiles') or {}).get(level)
    if price is None or price <= 0 or spread is None or spread < 0:
        return None
    return {'low': max(0.0, price - spread), 'high': price + spread, 'level': level,
            'coverage': {'p50': 50, 'p80': 80, 'p90': 90}.get(level)}


def _provided(subject, keys):
    for key in keys:
        value = subject.get(key)
        if value is None or value == '' or value is False:
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value <= 0 and key != 'latitude':
            continue
        return True
    return False


def input_coverage(subject, features_used=None):
    """Which model inputs the user supplied, and which missing ones lower confidence."""
    subject = subject or {}
    used = set(features_used or [])
    rows = []
    for field, keys, label, importance in INPUT_FIELDS:
        provided = field in used if used else _provided(subject, keys)
        rows.append({'field': field, 'label': label, 'importance': importance,
                     'importance_label': IMPORTANCE_LABELS[importance], 'provided': provided})
    weights = {'required': 3, 'important': 2, 'optional': 1}
    total = sum(weights[row['importance']] for row in rows)
    score = sum(weights[row['importance']] for row in rows if row['provided']) / total
    missing_important = [row['label'] for row in rows
                         if not row['provided'] and row['importance'] in {'required', 'important'}]
    if missing_important:
        note = ('Thiếu ' + ', '.join(missing_important).lower()
                + '. Model sẽ dùng giá trị phổ biến thay cho các trường này nên kết quả kém tin cậy hơn.')
    else:
        note = 'Các trường ảnh hưởng nhiều đến giá đã được cung cấp.'
    return {'rows': rows, 'score': score, 'missing_important': missing_important, 'note': note}


def method_comparison(outcomes):
    """Rows for a side-by-side table. `outcomes` maps mode -> {'result': ...} or {'error': ...}."""
    rows = []
    for mode in ('ml', 'basic', 'micro'):
        outcome = (outcomes or {}).get(mode)
        if outcome is None:
            continue
        row = {'mode': mode, 'method': METHOD_LABELS[mode], 'source': METHOD_SOURCES[mode],
               'price': None, 'unit_price': None, 'sample_count': None, 'status': 'error', 'note': ''}
        if outcome.get('error'):
            row['note'] = str(outcome['error'])
        else:
            result = outcome.get('result') or {}
            if result.get('status') == 'insufficient_data':
                row.update(status='insufficient', note='Chưa đủ dữ liệu để ra giá.')
            else:
                row.update(status='ok', price=_number(result.get('price')),
                           unit_price=_number(result.get('unit_price_vnd_m2', result.get('unit_price'))))
                if result.get('comparison_level') == 'legacy_district':
                    row['note'] = 'Dùng tin cùng quận/huyện cũ vì phường/xã chưa đủ tin.'
                elif result.get('status') == 'baseline_fallback':
                    row['note'] = 'Chưa đủ mẫu vi mô, đang dùng mức cơ sở.'
            count = result.get('sample_count')
            row['sample_count'] = count if type(count) is int else None
            if mode == 'ml':
                row['note'] = row['note'] or 'Không dùng tin so sánh trực tiếp; giá suy ra từ model.'
            if result.get('source'):
                row['source'] = str(result['source'])
        rows.append(row)
    prices = [row['price'] for row in rows if row['price']]
    spread = (max(prices) - min(prices)) / min(prices) if len(prices) > 1 else None
    return {'rows': rows, 'spread': spread, 'ml_vs_market': ml_vs_market(rows)}


ML_DEVIATION_LIMIT = 3.0


def ml_vs_market(rows):
    """ML price as a share of the comparable price from listings (micro, else basic), or None.

    Measured on 657 crawled listings the export model, fed only form fields, predicted about a tenth
    of the asking price, while the district median of comparable listings was within 30% for half."""
    by_mode = {row['mode']: row for row in rows if row.get('price')}
    market = by_mode.get('micro') or by_mode.get('basic')
    if 'ml' not in by_mode or market is None:
        return None
    ratio = by_mode['ml']['price'] / market['price']
    return {'ratio': ratio, 'market_method': market['method'],
            'unreliable': not 1 / ML_DEVIATION_LIMIT <= ratio <= ML_DEVIATION_LIMIT}


def _province_key(record):
    from homenest.listings.listing_address import resolve_province
    province = resolve_province(record.get('province_code') or record.get('province'))
    if province is None and isinstance(record.get('location'), str) and ',' in record['location']:
        # Legacy listings only carry "Khu vực, Tỉnh"; the last part names the province.
        province = resolve_province(record['location'].rsplit(',', 1)[1])
    return province.code if province else None


def price_distribution(records, subject, unit_price=None, minimum=5):
    """Unit prices (triệu ₫/m²) of public sale listings near the subject, for a chart."""
    subject = subject or {}
    kind = subject.get('type')
    sale = []
    for record in records or []:
        if record.get('status') != 'Bán' or (kind and record.get('type') != kind):
            continue
        price, area = _number(record.get('price')), _number(record.get('area'))
        if not price or not area or price <= 0 or area <= 0:
            continue
        sale.append((record, price / area / 1e6))
    province = _province_key(subject)
    scope = 'Cả nước'
    points = [value for _, value in sale]
    if province:
        local = [value for record, value in sale if _province_key(record) == province]
        if len(local) >= minimum:
            points = local
            scope = subject.get('province') or 'Cùng tỉnh/thành'
    points.sort()
    marker = _number(unit_price)
    marker = marker / 1e6 if marker and marker > 0 else None
    percentile = round(bisect_left(points, marker) / len(points) * 100) if points and marker else None
    return {'points': points, 'scope': scope, 'type': kind, 'count': len(points),
            'subject_unit_million': marker, 'percentile': percentile,
            'enough': len(points) >= minimum}
