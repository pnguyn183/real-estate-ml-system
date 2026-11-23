"""Optional, validated user declarations for the existing publication editor."""
import math
import streamlit as st

from homenest.listings.publication_price_view import AREA_BASES, ACCESS_TYPES, LAND_USES, DISADVANTAGES, PRICE_SCOPES
from homenest.government_land.government_land_import import LAND_TYPES

CUSTOMER_LAND_USES = {**LAND_USES, **LAND_TYPES}


def validate_context(values):
    for field, options in (('area_basis', AREA_BASES), ('access_type', ACCESS_TYPES),
                           ('land_use', CUSTOMER_LAND_USES), ('price_scope', PRICE_SCOPES)):
        value = values.get(field)
        if not isinstance(value, (str, type(None))) or value not in options:
            raise ValueError('Thông tin bối cảnh tài sản không hợp lệ.')
    for field in ('land_area_m2', 'alley_width_m', 'alley_depth_m'):
        value = values.get(field)
        if value is not None and (type(value) not in (float, int) or not math.isfinite(value) or not 0 <= value <= 1e9):
            raise ValueError('Diện tích đất hoặc kích thước lối vào cần là số không âm hợp lệ.')
    risks = values.get('disadvantages')
    if risks is not None and (not isinstance(risks, list) or any(not isinstance(item, str) or item not in DISADVANTAGES for item in risks)):
        raise ValueError('Điều kiện bất lợi chưa hợp lệ.')
    result = {key: values.get(key) for key in ('area_basis', 'access_type', 'land_use', 'price_scope',
        'land_area_m2', 'alley_width_m', 'alley_depth_m', 'disadvantages')}
    if 'government_context' in values:
        from homenest.government_land.government_land_price import validate_government_context
        result['government_context'] = validate_government_context(values['government_context'])
        for field in ('segment_from','segment_to'):
            text = values.get(field,'')
            if not isinstance(text,str) or len(text)>200 or any(ord(c)<32 for c in text):
                raise ValueError('Mốc đoạn đường chưa hợp lệ.')
            result[field] = text.strip()
    return result


def render_context(defaults, prefix):
    values = {}
    with st.expander('Bổ sung thông tin diện tích và lối tiếp cận'):
        st.caption('Thông tin do bạn tự khai để hỗ trợ kiểm duyệt. Không được tự xem là đã xác minh.')
        for field, label, options in (
            ('area_basis', 'Diện tích đã nhập là diện tích nào?', AREA_BASES),
            ('price_scope', 'Giá chào áp dụng cho', PRICE_SCOPES),
            ('access_type', 'Lối tiếp cận tài sản', ACCESS_TYPES),
            ('land_use', 'Mục đích sử dụng đất theo hồ sơ nếu biết', CUSTOMER_LAND_USES),
        ):
            current = defaults.get(field)
            current = current if isinstance(current, (str, type(None))) and current in options else None
            values[field] = st.selectbox(label, list(options), index=list(options).index(current),
                format_func=options.get, key=f'{prefix}_context_{field}')
        for field, label in (('land_area_m2', 'Diện tích đất nếu có (m²)'), ('alley_width_m', 'Bề rộng nhỏ nhất của hẻm (m)'),
                             ('alley_depth_m', 'Độ sâu hẻm theo đường đi thực tế (m)')):
            value = defaults.get(field)
            value = float(value) if type(value) in (int, float) and math.isfinite(value) and value >= 0 else None
            values[field] = st.number_input(label, min_value=0.0, value=value, key=f'{prefix}_context_{field}')
        defaults_risks = defaults.get('disadvantages')
        risks = defaults_risks if isinstance(defaults_risks, list) else []
        values['disadvantages'] = st.multiselect('Các điều kiện bất lợi bạn biết', list(DISADVANTAGES),
            default=[value for value in risks if value in DISADVANTAGES], format_func=DISADVANTAGES.get, key=f'{prefix}_context_risks') or None
        st.caption('Để trống khi chưa biết. Không chọn bất lợi không có nghĩa là xác nhận tài sản không có rủi ro.')
    from homenest.government_land.government_land_view import render_declared_government_fields
    values.update(render_declared_government_fields(defaults,prefix))
    return values
