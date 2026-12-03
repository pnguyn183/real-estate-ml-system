"""Strict, shared normalization for a member's private matching preferences."""

import math


PROPERTY_TYPES = ('Căn hộ', 'Nhà phố', 'Đất nền', 'Biệt thự', 'Khác')
TRANSACTIONS = ('auto', 'sale', 'rent', 'all')
MAX_BUDGET_VND = 1_000_000_000_000_000


def default_recommendation_preferences():
    return {'address': '', 'district': '', 'latitude': None, 'longitude': None,
            'radius_km': 10.0, 'property_types': [], 'budget_min': None,
            'budget_max': None, 'transaction': 'auto'}


def _number(value, label, lower, upper, *, nullable=False):
    if value is None and nullable:
        return None
    if type(value) not in (int, float):
        raise ValueError(f'{label} phải là số hợp lệ.')
    try:
        number = float(value)
    except (ValueError, OverflowError) as error:
        raise ValueError(f'{label} phải là số hữu hạn.') from error
    if not math.isfinite(number) or not lower <= number <= upper:
        raise ValueError(f'{label} nằm ngoài phạm vi cho phép.')
    return number


def normalize_recommendation_preferences(value):
    """Return fresh canonical values without retaining unrecognized fields.

    Missing settings use defaults. Coordinates are an explicit paired search
    centre; this function never looks up or guesses a location from an address.
    """
    defaults = default_recommendation_preferences()
    if value is None:
        return defaults
    if not isinstance(value, dict) or any(key not in defaults for key in value):
        raise ValueError('Tùy chọn gợi ý có trường dữ liệu không hợp lệ.')
    result = {**defaults, **value}
    for field, limit, label in (('address', 300, 'Địa chỉ'), ('district', 120, 'Quận/huyện')):
        text = result[field]
        if not isinstance(text, str) or len(text) > limit or '\x00' in text:
            raise ValueError(f'{label} phải là văn bản không quá {limit} ký tự.')
        result[field] = ' '.join(text.split())
    result['latitude'] = _number(result['latitude'], 'Vĩ độ', -90, 90, nullable=True)
    result['longitude'] = _number(result['longitude'], 'Kinh độ', -180, 180, nullable=True)
    if (result['latitude'] is None) != (result['longitude'] is None):
        raise ValueError('Vui lòng cung cấp cả vĩ độ và kinh độ hoặc để trống cả hai.')
    result['radius_km'] = _number(result['radius_km'], 'Bán kính tìm kiếm', 1, 100)
    kinds = result['property_types']
    if (not isinstance(kinds, list) or len(kinds) > len(PROPERTY_TYPES)
            or any(not isinstance(kind, str) or kind not in PROPERTY_TYPES for kind in kinds)):
        raise ValueError('Loại bất động sản cần chọn từ các loại được hỗ trợ, tối đa 5 mục.')
    result['property_types'] = list(dict.fromkeys(kinds))
    for field, label in (('budget_min', 'Ngân sách tối thiểu'), ('budget_max', 'Ngân sách tối đa')):
        result[field] = _number(result[field], label, 0, MAX_BUDGET_VND, nullable=True)
    if (result['budget_min'] is not None and result['budget_max'] is not None
            and result['budget_min'] > result['budget_max']):
        raise ValueError('Ngân sách tối thiểu không được lớn hơn ngân sách tối đa.')
    if not isinstance(result['transaction'], str) or result['transaction'] not in TRANSACTIONS:
        raise ValueError('Nhu cầu tìm kiếm chưa hợp lệ.')
    return result
