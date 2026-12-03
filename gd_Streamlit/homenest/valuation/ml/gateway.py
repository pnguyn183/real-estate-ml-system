"""Schema adapter and shared inference client for HomeNest and its agents."""
from __future__ import annotations

import math
import os
import re
import unicodedata

import homenest.valuation.ml.client as client
from homenest.valuation.ml.export_runtime import MODEL_SHA256, VERSION


class ModelInputError(ValueError):
    pass


def _slug(value):
    text = unicodedata.normalize('NFKD', str(value)).replace('đ', 'd').replace('Đ', 'D')
    text = ''.join(c for c in text if not unicodedata.combining(c)).lower()
    return re.sub(r'[^a-z0-9]+', '-', text).strip('-')


def model_features(record, details=None):
    """Only factual inputs; missing values stay absent and prices never enter X.

    ``details`` (a dict, optional) receives ``location``: how the current ward was converted
    to the old province/district the model was trained on.
    """
    from homenest.portal.services.catalog import real_listing
    if not real_listing(record):
        raise ModelInputError('Dữ liệu demo/synthetic không được gửi vào luồng định giá thực.')
    payload = {}
    aliases = {'area_m2': 'area', 'bedroom_count': 'bedrooms', 'bathroom_count': 'bathrooms',
               'floor_count': 'floors', 'front_width_m': 'frontage', 'road_width_m': 'road_width',
               'latitude': 'latitude', 'longitude': 'longitude'}
    for field, alias in aliases.items():
        value = record.get(field, record.get(alias))
        if value in (None, ''):
            continue
        try:
            number = float(value)
            if isinstance(value, bool) or not math.isfinite(number):
                raise ValueError
            if field in {'area_m2', 'front_width_m', 'road_width_m'} and number <= 0:
                raise ValueError
            if field.endswith('_count') and (number < 0 or not number.is_integer()):
                raise ValueError
            if field in {'latitude', 'longitude'} and abs(number) > (90 if field == 'latitude' else 180):
                raise ValueError
        except (TypeError, ValueError, OverflowError) as error:
            raise ModelInputError('Trường đầu vào không hợp lệ: ' + field) from error
        payload[field] = int(number) if field.endswith('_count') else number
    if ('latitude' in payload) != ('longitude' in payload):
        raise ModelInputError('Cần cung cấp đầy đủ cặp vĩ độ/kinh độ hoặc để trống cả hai.')
    # Coordinates are validated but not sent: every training row lacked them, so any value
    # pushes the model far outside its data (about 77 million for a 90 m² HCM house).
    payload.pop('latitude', None)
    payload.pop('longitude', None)
    if 'area_m2' not in payload:
        raise ModelInputError('Diện tích là trường bắt buộc để dự đoán ML.')
    kinds = {'Căn hộ': 'apartment', 'Nhà phố': 'house', 'Đất nền': 'land', 'Biệt thự': 'villa_townhouse',
             'apartment': 'apartment', 'house': 'house', 'land': 'land', 'villa_townhouse': 'villa_townhouse'}
    kind = kinds.get(record.get('property_type', record.get('type')))
    if not kind:
        raise ModelInputError('Loại bất động sản chưa được model hỗ trợ.')
    transactions = {'Bán': 'sell', 'sale': 'sell', 'sell': 'sell', 'Cho thuê': 'rent', 'rent': 'rent'}
    seen = [transactions.get(record[k]) for k in ('listing_type', 'transaction', 'status') if record.get(k)]
    if not seen or any(v != 'sell' for v in seen):
        raise ModelInputError('Model export chỉ được dùng cho giá bán; chưa xác minh phạm vi giá thuê.')
    payload.update(property_type=kind, listing_type='sell')
    from homenest.listings.listing_address import resolve_province, resolve_ward
    province = resolve_province(record.get('province_code') or record.get('province'))
    province_slug = record.get('province_slug')
    if province is None and isinstance(province_slug, str):
        province = resolve_province(province_slug.replace('-', ' '))
    if province is None:
        raise ModelInputError('Cần tỉnh/thành đã xác minh trong danh mục địa chỉ hiện tại.')
    ward = resolve_ward(province.code, record.get('ward_code') or record.get('ward'))
    if ward is None and isinstance(record.get('ward_slug'), str):
        ward = resolve_ward(province.code, record['ward_slug'].replace('-', ' '))
        if ward is None:
            raise ModelInputError('ward_slug chưa khớp danh mục phường/xã của tỉnh/thành.')
    if province:
        name = re.sub(r'^(Tỉnh|Thành phố)\s+', '', province.name)
        canonical = _slug(name)
        if province_slug and province_slug != canonical:
            raise ModelInputError('Tên tỉnh/thành và province_slug mâu thuẫn.')
        province_slug = canonical
    if not isinstance(province_slug, str) or not province_slug.strip():
        raise ModelInputError('Cần tỉnh/thành đã xác định hoặc province_slug từ nguồn xác minh.')
    payload['province_slug'] = province_slug.strip()
    from homenest.valuation.ml.legacy_location import legacy_location, mapping_summary
    legacy = None
    # Never map a current ward to a historical district by name similarity: only a verified
    # record or the official merger resolution's crosswalk (legacy_location) is used.
    if record.get('district_mapping_status') == 'verified' and record.get('district_slug'):
        payload['district_slug'] = record['district_slug']
        if ward:
            payload['ward_slug'] = _slug(re.sub(r'^(Phường|Xã|Đặc khu)\s+', '', ward.name))
        summary = {'status': 'verified_record', 'recognized': True,
                   'note': 'Quận/huyện cũ lấy từ dữ liệu tin đã được xác minh.'}
    else:
        legacy = legacy_location(ward.code) if ward else None
        if legacy:
            # The model learned old units: send the old province + district, not the new ward,
            # whose name may collide with an unrelated old ward elsewhere.
            payload['province_slug'] = legacy['legacy_province_slug']
            if legacy['model_knows_district']:
                payload['district_slug'] = legacy['legacy_district_slug']
        elif ward:
            payload['ward_slug'] = _slug(re.sub(r'^(Phường|Xã|Đặc khu)\s+', '', ward.name))
        summary = mapping_summary(legacy, ward.name if ward else None)
    if isinstance(details, dict):
        details['location'] = summary
    for field in ('direction', 'legal', 'project_hint', 'title', 'description'):
        if record.get(field) is not None:
            if not isinstance(record[field], str):
                raise ModelInputError('Trường văn bản không hợp lệ: ' + field)
            text = record[field]
            # Descriptions may repeat the seller's raw numeric price.
            for key in ('price', 'price_vnd'):
                value = record.get(key)
                if type(value) in (int, float) and math.isfinite(value) and value > 0:
                    for separator in (',', '.', ' '):
                        text = text.replace(format(int(value), ',').replace(',', separator), '[PRICE_REDACTED]')
                    text = text.replace(str(int(value)), '[PRICE_REDACTED]')
            payload[field] = text
    return payload


def predict_valuation(record):
    details = {}
    features = model_features(record, details)
    token = os.environ.get('HOMENEST_ML_SERVICE_TOKEN', '')
    if len(token.encode('utf-8')) < 32:
        raise client.MLPredictionAPIError('Chưa cấu hình khóa kết nối ML cho máy chủ HomeNest.', 503)
    # HomeNest account bearer tokens are never passed to this service.
    response = client.predict_price(features, token)
    price = response.get('predicted_price_vnd')
    if (type(price) not in (int, float) or not math.isfinite(price) or price <= 0
            or response.get('model_version') != VERSION or response.get('artifact_sha256') != MODEL_SHA256):
        raise client.MLPredictionAPIError('Kết quả ML không khớp model export đã xác minh.', 503)
    unit = price / features['area_m2']
    returned_unit = response.get('price_per_m2_vnd')
    if (type(returned_unit) not in (int, float) or not math.isfinite(returned_unit)
            or not math.isclose(unit, returned_unit, rel_tol=1e-6)):
        raise client.MLPredictionAPIError('Đơn giá ML không khớp diện tích tài sản.', 503)
    quality = response.get('feature_quality_score')
    if quality is not None and (type(quality) not in (int, float) or not math.isfinite(quality) or not 0 <= quality <= 1):
        raise client.MLPredictionAPIError('Điểm chất lượng đầu vào ML không hợp lệ.', 503)
    low, high = response.get('confidence_low_vnd'), response.get('confidence_high_vnd')
    interval = None
    if low is not None or high is not None:
        if (not all(type(v) in (int, float) and math.isfinite(v) for v in (low, high))
                or not 0 <= low <= price <= high):
            raise client.MLPredictionAPIError('Dải sai số ML không hợp lệ.', 503)
        interval = {'confidence_low_vnd': low, 'confidence_high_vnd': high,
                    'interval_method': response.get('interval_method')}
    return {'status': 'ml_prediction', 'method': 'export-price-model', 'price': price,
            'unit_price': unit, 'unit_price_vnd_m2': unit, 'low': None, 'high': None,
            'generated_at': response.get('prediction_date'), 'source': 'HomeNest ML export ' + VERSION,
            'samples': [], 'sample_count': 0, 'features_used': list(features),
            'model': {'used': True, 'available': True, 'model_version': VERSION},
            'artifact_sha256': MODEL_SHA256, 'feature_quality_score': response.get('feature_quality_score'),
            'prediction_range': interval, 'location_mapping': details.get('location'),
            'limitations': ['Giá dự đoán ML, không phải giá chào hay giá giao dịch.',
                'Dải sai số từ residual kiểm thử, chưa phải khoảng tin cậy được hiệu chỉnh.',
                'Model học theo địa giới cũ; phường/xã mới chỉ được quy đổi sang quận/huyện cũ theo nghị quyết sắp xếp chính thức.'],
            'explanations': [], 'data_mode': 'real', 'transaction': 'sale', 'price_period': 'total'}
