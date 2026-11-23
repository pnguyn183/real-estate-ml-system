"""Native, evidence-aware Streamlit workspace for micro-location valuation.

These optional fields belong to valuation, not to the seller publication form.
Only the API may mark a fact as verified. Map searches suggest coordinates and
never establish alley geometry, flood exposure, parcel boundaries or legal facts.
"""

from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from urllib.parse import urlsplit

import streamlit as st

from homenest.paths import PROJECT_ROOT
from homenest.integrations.api_client import ValuationAPIError, compare_micro_locations, micro_location_valuation
from customer_portal.services.valuation import DEMO_DISCLAIMER
from homenest.listings.property_map import (GeocodingError, geocode_address, google_maps_url,
                          listing_coordinates, validate_coordinates)
from homenest.listings.property_map_view import render_map_html
from homenest.auth.session_auth import api_bearer_token


PREFIX = 'micro_'
TYPES = ['Căn hộ', 'Nhà phố', 'Đất nền', 'Biệt thự', 'Khác']
FEATURE_LABELS = {
    'access_type': 'Loại lối tiếp cận', 'main_road_distance_m': 'Khoảng cách theo đường tới đường chính (m)',
    'alley_width_m': 'Bề rộng hẻm (m)', 'alley_depth_m': 'Độ sâu hẻm theo đường đi (m)',
    'car_access': 'Ô tô tiếp cận', 'flood_risk': 'Nguy cơ ngập', 'elevation_m': 'Cao độ (m)',
    'amenity_distance_m': 'Khoảng cách theo đường tới tiện ích (m)', 'terrain': 'Địa hình',
    'road_surface': 'Mặt đường', 'project_id': 'Mã dự án', 'building_id': 'Mã tòa nhà',
    'floor': 'Tầng', 'orientation': 'Hướng căn hộ', 'view': 'Tầm nhìn', 'noise_level': 'Độ ồn',
    'furnishing': 'Nội thất', 'internal_amenity_distance_m': 'Khoảng cách tới tiện ích nội khu (m)',
}
VALUE_LABELS = {
    'frontage': 'Mặt tiền', 'alley': 'Trong hẻm', 'internal_road': 'Đường nội bộ',
    'low': 'Thấp', 'medium': 'Trung bình', 'high': 'Cao', 'flat': 'Bằng phẳng',
    'slope': 'Có dốc', 'low_lying': 'Trũng thấp', 'paved': 'Đã trải mặt', 'unpaved': 'Chưa trải mặt',
    'n': 'Bắc', 'ne': 'Đông Bắc', 'e': 'Đông', 'se': 'Đông Nam', 's': 'Nam',
    'sw': 'Tây Nam', 'w': 'Tây', 'nw': 'Tây Bắc', 'river': 'Sông', 'park': 'Công viên',
    'internal': 'Nội khu', 'city': 'Thành phố', 'other': 'Khác', 'quiet': 'Yên tĩnh',
    'moderate': 'Trung bình', 'noisy': 'Ồn', 'none': 'Không nội thất', 'basic': 'Cơ bản', 'full': 'Đầy đủ',
}
STATUS_LABELS = {'verified': 'Đã xác minh', 'declared': 'Người dùng khai báo', 'missing': 'Chưa có dữ liệu'}


def _finite(value, *, positive=False):
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
        return number if math.isfinite(number) and (not positive or number > 0) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _money(value, *, positive=False):
    number = _finite(value, positive=positive)
    return f'{number:,.0f}'.replace(',', '.') + ' ₫' if number is not None else 'Chưa đủ dữ liệu'


def _value(value):
    if value is None or value == '':
        return 'Chưa có dữ liệu'
    if isinstance(value, bool):
        return 'Có' if value else 'Không'
    if isinstance(value, Mapping):
        return str(value.get('label') or value.get('title') or value.get('name') or value.get('url') or '')
    return VALUE_LABELS.get(str(value), str(value))


def _records(properties):
    # The caller supplies only its public, visible catalog. No account or draft reads.
    result = {}
    for item in properties or []:
        if not isinstance(item, Mapping) or isinstance(item.get('id'), bool):
            continue
        try:
            identifier = int(item['id'])
        except (TypeError, ValueError, KeyError, OverflowError):
            continue
        if identifier > 0:
            result[identifier] = item
    return result


def _reset_subject(records):
    record = records.get(st.session_state.get('micro_listing'), {})
    for key in list(st.session_state):
        if isinstance(key, str) and (key.startswith('micro_input_') or key.startswith('_micro_map')):
            del st.session_state[key]
    point = listing_coordinates(record)
    defaults = {
        'location': str(record.get('location') or ''),
        'type': record.get('type') if record.get('type') in TYPES else TYPES[0],
        'area': _finite(record.get('area'), positive=True),
        'transaction': 'rent' if 'thuê' in str(record.get('status') or '').casefold() else 'sale',
        'rental_period': record.get('rental_period') if record.get('rental_period') in {'month', 'day', 'year'} else 'month',
        'province': str(record.get('province') or ''), 'ward': str(record.get('ward') or ''),
        'street': str(record.get('street') or ''), 'house_number': str(record.get('house_number') or ''),
        'latitude': point[0] if point else None, 'longitude': point[1] if point else None,
    }
    for field, value in defaults.items():
        st.session_state['micro_input_' + field] = value


def _changed_address():
    # A new address must never silently retain the previous address's map point.
    st.session_state['micro_input_latitude'] = None
    st.session_state['micro_input_longitude'] = None
    for key in ('_micro_map_candidates', '_micro_map_query', '_micro_map_error', 'micro_map_candidate'):
        st.session_state.pop(key, None)


def _select_point():
    index = st.session_state.get('micro_map_candidate')
    candidates = st.session_state.get('_micro_map_candidates', [])
    if isinstance(index, int) and 0 <= index < len(candidates):
        candidate = candidates[index]
        point = validate_coordinates(candidate.get('latitude'), candidate.get('longitude'))
        if point:
            st.session_state['micro_input_latitude'], st.session_state['micro_input_longitude'] = point


def _text(field, label, *, address=False, max_chars=200):
    return st.text_input(label, key='micro_input_' + field, max_chars=max_chars,
                         on_change=_changed_address if address else None,
                         persist_state='session').strip()


def _optional_choice(field, values):
    return st.selectbox(FEATURE_LABELS[field], [None, *values], index=None,
                        format_func=lambda value: 'Chưa biết' if value is None else _value(value),
                        placeholder='Chưa biết / không khai báo', key='micro_input_' + field,
                        persist_state='session')


def _optional_number(field, *, min_value=0.0, max_value=100000.0, integer=False):
    return st.number_input(FEATURE_LABELS[field], min_value=int(min_value) if integer else float(min_value),
                           max_value=int(max_value) if integer else float(max_value), value=None,
                           step=1 if integer else 0.5, key='micro_input_' + field,
                           placeholder='Chưa biết', persist_state='session')


def _render_map(subject):
    with st.expander('Bản đồ & tọa độ — tùy chọn', expanded=False):
        st.caption('Tra cứu chỉ gợi ý vị trí. Tọa độ không xác minh mặt tiền, chiều sâu hẻm, ngập hoặc pháp lý.')
        query = ', '.join(str(subject.get(key) or '').strip() for key in
                          ('house_number', 'street', 'ward', 'province') if subject.get(key))
        query = query or subject.get('location', '')
        if st.button('Tra cứu địa chỉ trên bản đồ', key='micro_map_lookup', disabled=not query.strip()):
            st.session_state['_micro_map_candidates'] = []
            st.session_state.pop('micro_map_candidate', None)
            st.session_state.pop('_micro_map_error', None)
            try:
                with st.spinner('Đang tìm gợi ý địa chỉ…'):
                    st.session_state['_micro_map_candidates'] = geocode_address(query)
                st.session_state['_micro_map_query'] = query
            except GeocodingError as error:
                st.session_state['_micro_map_error'] = str(error)
        if st.session_state.get('_micro_map_error'):
            st.warning(st.session_state['_micro_map_error'])
        candidates = st.session_state.get('_micro_map_candidates', [])
        if candidates and st.session_state.get('_micro_map_query') == query:
            st.selectbox('Chọn vị trí gợi ý', list(range(len(candidates))), index=None,
                         format_func=lambda index: candidates[index]['label'],
                         key='micro_map_candidate', on_change=_select_point,
                         placeholder='Chọn để điền tọa độ', persist_state='session')
            st.caption('Gợi ý khu vực có thể chỉ là tâm khu vực; kiểm tra lại trước khi định giá.')
        elif st.session_state.get('_micro_map_query') == query:
            st.info('Không tìm thấy gợi ý. Bạn có thể nhập tọa độ hoặc mở Google Maps.')
        columns = st.columns(2)
        with columns[0]:
            latitude = st.number_input('Vĩ độ', min_value=-90.0, max_value=90.0, value=None,
                                       format='%.6f', key='micro_input_latitude', persist_state='session')
        with columns[1]:
            longitude = st.number_input('Kinh độ', min_value=-180.0, max_value=180.0, value=None,
                                        format='%.6f', key='micro_input_longitude', persist_state='session')
        point = validate_coordinates(latitude, longitude)
        if (latitude is None) != (longitude is None):
            st.warning('Nhập đủ cả vĩ độ và kinh độ, hoặc để trống cả hai.')
        st.iframe(render_map_html(*(point or (None, None))), height=310, width='stretch', tab_index=0)
        st.link_button('Mở Google Maps', google_maps_url(*(point or (None, None)), query=query),
                       width='content')
    return {'latitude': st.session_state.get('micro_input_latitude'),
            'longitude': st.session_state.get('micro_input_longitude')}


def _subject_inputs(records):
    choices = [None, *records]
    if st.session_state.get('micro_listing') not in choices:
        st.session_state['micro_listing'] = None
        _reset_subject(records)
    if 'micro_input_type' not in st.session_state:
        _reset_subject(records)
    st.selectbox('Bất động sản cần định giá', choices, index=None, key='micro_listing',
                 format_func=lambda identifier: 'Nhập một bất động sản khác' if identifier is None
                 else f"#{identifier} · {records[identifier].get('title') or 'Tin đăng'}",
                 on_change=_reset_subject, args=(records,), persist_state='session')
    st.caption('Thông tin bổ sung chỉ dùng cho lần định giá này. Để trống nếu chưa biết; hệ thống giữ dữ kiện đã lưu của tin được chọn.')
    subject = {}
    columns = st.columns(3)
    with columns[0]:
        subject['type'] = st.selectbox('Loại bất động sản', TYPES, key='micro_input_type', persist_state='session')
    with columns[1]:
        subject['area'] = st.number_input('Diện tích (m²)', min_value=0.1, max_value=1000000.0, value=None,
                                          step=1.0, key='micro_input_area', persist_state='session')
    with columns[2]:
        subject['transaction'] = st.selectbox('Nhu cầu', ['sale', 'rent'], key='micro_input_transaction',
                                              format_func=lambda value: 'Mua bán' if value == 'sale' else 'Cho thuê',
                                              persist_state='session')
    if subject['transaction'] == 'rent':
        subject['rental_period'] = st.selectbox('Chu kỳ giá thuê', ['month', 'day', 'year'],
                                               format_func=lambda value: {'month': 'Theo tháng', 'day': 'Theo ngày', 'year': 'Theo năm'}[value],
                                               key='micro_input_rental_period', persist_state='session')
    subject['location'] = _text('location', 'Khu vực / địa chỉ', address=True, max_chars=300)
    with st.expander('Bổ sung địa chỉ để đối chiếu chính xác hơn', expanded=False):
        columns = st.columns(2)
        with columns[0]:
            subject['province'] = _text('province', 'Tỉnh / thành phố', address=True)
            subject['street'] = _text('street', 'Đường', address=True)
        with columns[1]:
            subject['ward'] = _text('ward', 'Phường / xã', address=True)
            subject['house_number'] = _text('house_number', 'Số nhà', address=True, max_chars=100)
    features = {}
    with st.expander('Lối tiếp cận, hẻm & môi trường — không bắt buộc', expanded=False):
        st.caption('Tất cả thông tin bạn nhập được ghi nhận là người dùng khai báo. Không tự suy ra ngập, địa hình hoặc chiều dài đường đi từ khoảng cách thẳng.')
        columns = st.columns(3)
        with columns[0]:
            features['access_type'] = _optional_choice('access_type', ['frontage', 'alley', 'internal_road'])
            features['alley_width_m'] = _optional_number('alley_width_m', max_value=1000)
            features['car_access'] = _optional_choice('car_access', [True, False])
            features['terrain'] = _optional_choice('terrain', ['flat', 'slope', 'low_lying'])
        with columns[1]:
            features['main_road_distance_m'] = _optional_number('main_road_distance_m')
            features['alley_depth_m'] = _optional_number('alley_depth_m')
            features['flood_risk'] = _optional_choice('flood_risk', ['low', 'medium', 'high'])
            features['elevation_m'] = _optional_number('elevation_m', min_value=-500, max_value=10000)
        with columns[2]:
            features['road_surface'] = _optional_choice('road_surface', ['paved', 'unpaved'])
            features['amenity_distance_m'] = _optional_number('amenity_distance_m')
        st.caption('Khoảng cách theo đường đi cần có tuyến đường hoặc đo đạc làm căn cứ. Nguy cơ ngập cần nguồn quan sát hoặc tài liệu; không có thông tin không đồng nghĩa an toàn.')
    if subject['type'] == 'Căn hộ':
        with st.expander('Dự án & đặc điểm căn hộ — không bắt buộc', expanded=False):
            st.caption('Dùng mã dự án / tòa nhà thống nhất với dữ liệu của hệ thống để tránh ghép nhầm chung cư.')
            columns = st.columns(3)
            with columns[0]:
                features['project_id'] = _text('project_id', FEATURE_LABELS['project_id'], max_chars=120)
                features['building_id'] = _text('building_id', FEATURE_LABELS['building_id'], max_chars=120)
                features['floor'] = _optional_number('floor', min_value=-10, max_value=200, integer=True)
            with columns[1]:
                features['orientation'] = _optional_choice('orientation', ['n', 'ne', 'e', 'se', 's', 'sw', 'w', 'nw'])
                features['view'] = _optional_choice('view', ['river', 'park', 'internal', 'city', 'other'])
                features['noise_level'] = _optional_choice('noise_level', ['quiet', 'moderate', 'noisy'])
            with columns[2]:
                features['furnishing'] = _optional_choice('furnishing', ['none', 'basic', 'full'])
                features['internal_amenity_distance_m'] = _optional_number('internal_amenity_distance_m')
    subject.update(_render_map(subject))
    subject['micro_features'] = {field: value for field, value in features.items() if value is not None and value != ''}
    if st.session_state.get('micro_listing') is not None:
        subject['listing_id'] = st.session_state['micro_listing']
    return {field: value for field, value in subject.items() if value is not None and value != ''}


def _signature(payload, token, records):
    material = json.dumps([payload, records, token], sort_keys=True, ensure_ascii=True, default=str)
    return hashlib.sha256(material.encode('utf-8')).hexdigest()


def _valid_subject(subject):
    if not _finite(subject.get('area'), positive=True):
        st.warning('Nhập diện tích lớn hơn 0 để định giá.')
        return False
    if not (subject.get('location') or (subject.get('province') and subject.get('ward'))):
        st.warning('Nhập khu vực / địa chỉ hoặc đủ tỉnh thành và phường xã.')
        return False
    if ('latitude' in subject) != ('longitude' in subject):
        st.warning('Cần đủ cặp tọa độ hoặc để trống cả hai.')
        return False
    return True


def _safe_link(source):
    if not isinstance(source, Mapping):
        return None
    url = str(source.get('url') or '').strip()
    try:
        parsed = urlsplit(url)
        return url if parsed.scheme in {'http', 'https'} and parsed.hostname and not parsed.username and not parsed.password else None
    except ValueError:
        return None


def _source_description(source):
    if not isinstance(source, Mapping):
        return _value(source)
    parts = [
        str(source.get(field)).strip()
        for field in ('title', 'reference', 'observed_at', 'verified_by', 'verified_at')
        if source.get(field)
    ]
    return ' · '.join(parts) or _value(source)


def _render_evidence(result, *, prefix):
    with st.expander('Dữ kiện, nguồn & giới hạn', expanded=False):
        features = result.get('features')
        if isinstance(features, Mapping) and features:
            rows = []
            used = result.get('features_used') or []
            for field, item in features.items():
                if not isinstance(item, Mapping):
                    continue
                status = str(item.get('status') or 'missing')
                rows.append({'Dữ kiện': FEATURE_LABELS.get(field, field), 'Giá trị': _value(item.get('value')),
                             'Nguồn gốc': STATUS_LABELS.get(status, 'Chưa xác minh'),
                             'Nguồn / căn cứ': _source_description(item.get('source')),
                             'Đã dùng trong đối chiếu': 'Có' if field in used else 'Không'})
            st.dataframe(rows, hide_index=True, width='stretch', key=prefix + '_facts')
        unused = result.get('unsupported_features') or []
        if unused:
            st.info('Chưa đủ căn cứ để sử dụng: ' + ', '.join(FEATURE_LABELS.get(str(field), str(field)) for field in unused))
        sources = result.get('sources') or []
        if sources:
            st.write('Nguồn tham chiếu')
            for index, source in enumerate(sources):
                text = _value(source)
                if isinstance(source, Mapping):
                    parts = [str(source.get(field)) for field in ('title', 'name', 'publisher', 'effective_from', 'retrieved_at') if source.get(field)]
                    if source.get('listing_id') is not None:
                        parts.append('Giá chào của tin #' + str(source['listing_id']))
                    if source.get('observed_at'):
                        parts.append('Ghi nhận: ' + str(source['observed_at']))
                    if source.get('micro_features_verified') is True:
                        parts.append('Có dữ kiện vị trí được xác minh')
                    text = ' · '.join(parts) or text
                if text:
                    st.text(text)
                url = _safe_link(source)
                if url:
                    st.link_button('Mở nguồn ' + str(index + 1), url)
        else:
            st.caption('Chưa có nguồn tham chiếu được xác định cho kết quả này.')
        for text in result.get('limitations') or []:
            st.caption(str(text))
        model = result.get('model')
        if isinstance(model, Mapping) and model.get('reason'):
            st.caption('Mô hình: ' + str(model['reason']))
        samples = result.get('samples')
        if isinstance(samples, list) and samples:
            st.write('Mẫu đối chiếu được hệ thống công khai')
            st.dataframe(samples, hide_index=True, width='stretch', key=prefix + '_samples')


def _render_result(result, *, prefix, transaction='sale', rental_period='month'):
    if not isinstance(result, Mapping):
        st.error('API trả về kết quả chưa hợp lệ. Vui lòng thử lại.')
        return
    if result.get('data_mode') == 'demo' or result.get('demo'):
        st.warning(result.get('disclaimer') or DEMO_DISCLAIMER, icon=':material/science:')
    status = result.get('status')
    if status == 'baseline_fallback':
        st.info('Đang dùng định giá cơ sở. Dữ liệu chưa đủ để điều chỉnh theo vị trí vi mô.')
    elif status == 'insufficient_data':
        st.warning('Chưa đủ dữ liệu đáng tin cậy để đưa ra mức giá. Hãy bổ sung thông tin hoặc nguồn đối chiếu đã xác minh.')
    elif status == 'micro_comparables':
        st.success('Đã tìm được dữ liệu đối chiếu phù hợp với đặc điểm vị trí.')
    elif status == 'validated_model':
        st.success('Định giá bằng mô hình đã qua đánh giá trên dữ liệu kiểm định.')
    suffix = '' if transaction != 'rent' else ' / ' + {'month': 'tháng', 'day': 'ngày', 'year': 'năm'}.get(rental_period, 'chu kỳ')
    with st.container(horizontal=True, key=prefix + '_metrics'):
        st.metric(('Giá thuê tham khảo' if transaction == 'rent' else 'Giá bán tham khảo') + suffix,
                  _money(result.get('price'), positive=True))
        st.metric(('Đơn giá thuê tham khảo / m²' if transaction == 'rent' else 'Đơn giá bán tham khảo / m²') + suffix,
                  _money(result.get('unit_price_vnd_m2'), positive=True))
    if result.get('data_mode') == 'demo':
        st.caption(f"Số mẫu đầu vào · {result.get('input_count', '—')} · sau lọc · "
                   f"{result.get('candidate_count', '—')} · được dùng · {result.get('sample_count', '—')}")
        excluded = result.get('excluded') or {}
        exclusion_labels = {'self_listing': 'tin đang định giá', 'type_mismatch': 'khác loại tài sản',
                            'transaction_mismatch': 'khác giao dịch', 'rental_period_mismatch': 'khác kỳ thuê',
                            'location_mismatch': 'khác khu vực', 'invalid_or_stale': 'giá/diện tích/độ mới không hợp lệ',
                            'duplicates': 'trùng tin hoặc tài sản', 'demo_or_synthetic': 'ngoài dataset demo được phép',
                            'non_public': 'không công khai'}
        reasons = [f'{exclusion_labels[key]}: {count}' for key, count in excluded.items()
                   if key in exclusion_labels and type(count) is int and count > 0]
        if reasons:
            st.caption('Mẫu bị loại · ' + ' · '.join(reasons))
    low, high = _finite(result.get('low'), positive=True), _finite(result.get('high'), positive=True)
    if low is not None and high is not None and high >= low:
        st.caption('Khoảng tham chiếu: ' + _money(low) + ' – ' + _money(high) + suffix)
    confidence = result.get('confidence')
    if isinstance(confidence, Mapping):
        quality = {'high': 'Cao', 'medium': 'Trung bình', 'low': 'Thấp',
                   'conditional': 'Có điều kiện', 'validated_model': 'Đã đánh giá',
                   'insufficient': 'Chưa đủ', 'unavailable': 'Chưa có dữ liệu',
                   'unknown': 'Chưa xác định'}
        level = str(confidence.get('level') or 'unknown')
        st.write('Chất lượng dữ liệu: ' + quality.get(level, level))
        if confidence.get('reason'):
            st.caption(str(confidence['reason']))
        if confidence.get('sample_count') is not None:
            st.caption(
                f"Mẫu hợp lệ · {confidence['sample_count']} · "
                f"mẫu vi mô đã xác minh · {confidence.get('verified_micro_sample_count', 0)}"
            )
    if result.get('method'):
        methods = {'comparable-median-v1': 'Trung vị đơn giá cùng khu vực và loại hình',
                   'micro-cohort-median-v1': 'Trung vị nhóm có đặc điểm vị trí tương thích',
                   'validated-micro-model': 'Mô hình vị trí vi mô đã kiểm định',
                   'demo-building-median-v1': 'Trung vị mẫu demo cùng dự án và tòa nhà',
                   'demo-project-median-v1': 'Trung vị mẫu demo cùng dự án',
                   'demo-area-median-v1': 'Trung vị mẫu demo cùng khu vực'}
        st.caption('Phương pháp: ' + methods.get(str(result['method']), str(result['method'])))
    if result.get('comparison_scope'):
        st.caption('Phạm vi so sánh: ' + str(result['comparison_scope']))
    for text in result.get('explanations') or []:
        st.text(str(text))
    _render_evidence(result, prefix=prefix)


def _estimate_panel(records, token):
    with st.container(border=True, key='micro_subject_card'):
        st.subheader('Thông tin tài sản', anchor=False)
        subject = _subject_inputs(records)
        payload = {'subject': subject}
        signature = _signature(payload, token, records)
        if st.button('Phân tích & định giá', type='primary', key='micro_estimate', width='stretch'):
            st.session_state.pop('_micro_valuation_result', None)
            if _valid_subject(subject):
                try:
                    with st.spinner('Đang kiểm tra dữ kiện và tìm mẫu đối chiếu…'):
                        result = micro_location_valuation(payload, access_token=token)
                    st.session_state['_micro_valuation_result'] = {'signature': signature, 'data': result,
                        'time': datetime.now(timezone(timedelta(hours=7))).strftime('%d/%m/%Y · %H:%M')}
                except ValuationAPIError as error:
                    st.error(str(error))
    stored = st.session_state.get('_micro_valuation_result', {})
    if stored.get('signature') == signature:
        with st.container(border=True, key='micro_result_card'):
            st.subheader('Kết quả phân tích', anchor=False)
            st.caption('Thực hiện lúc ' + stored['time'])
            _render_result(stored['data'], prefix='micro_estimate_result', transaction=subject['transaction'],
                           rental_period=subject.get('rental_period', 'month'))
            st.download_button('Tải báo cáo định giá', json.dumps({
                'subject': subject, 'result': stored['data'], 'generated_at': stored['time'],
            }, ensure_ascii=False, indent=2, default=str), file_name='bao_cao_dinh_gia_vi_tri.json',
                mime='application/json', key='micro_valuation_export', icon=':material/download:')
    elif stored:
        st.caption('Thông tin đã thay đổi. Bấm “Phân tích & định giá” để cập nhật kết quả.')


def _compare_panel(records, token):
    st.subheader('Hai tài sản, cùng một cách kiểm chứng', anchor=False)
    st.caption('Chọn hai tin đang công khai. Hệ thống đối chiếu dữ kiện và giá ước tính; không tự gán một tỷ lệ giảm giá cho từng bất lợi.')
    if len(records) < 2:
        st.info('Cần ít nhất hai tin công khai để so sánh. Bạn vẫn có thể định giá tài sản tự nhập ở tab bên cạnh.')
        return
    choices = list(records)
    for key, default in (('micro_compare_left', choices[0]), ('micro_compare_right', choices[1])):
        if st.session_state.get(key) not in choices:
            st.session_state[key] = default
    columns = st.columns(2)
    selected = []
    for column, side, label in zip(columns, ('left', 'right'), ('Tài sản A', 'Tài sản B')):
        with column:
            identifier = st.selectbox(label, choices, key='micro_compare_' + side,
                                      format_func=lambda value: f"#{value} · {records[value].get('title') or 'Tin đăng'}",
                                      persist_state='session')
            selected.append(identifier)
            record = records[identifier]
            st.caption(str(record.get('type') or '') + ' · ' + str(record.get('location') or 'Chưa có địa chỉ'))
            st.write('Giá chào: ' + _money(record.get('price'), positive=True))
    payload = {'left': {'listing_id': selected[0]}, 'right': {'listing_id': selected[1]}}
    signature = _signature(payload, token, records)
    if selected[0] == selected[1]:
        st.warning('Chọn hai tin khác nhau để so sánh.')
    if st.button('So sánh hai tài sản', key='micro_compare', type='primary',
                 disabled=selected[0] == selected[1], width='stretch'):
        st.session_state.pop('_micro_comparison_result', None)
        try:
            with st.spinner('Đang đối chiếu vị trí và dữ liệu của hai tài sản…'):
                result = compare_micro_locations(payload, access_token=token)
            st.session_state['_micro_comparison_result'] = {'signature': signature, 'data': result}
        except ValuationAPIError as error:
            st.error(str(error))
    stored = st.session_state.get('_micro_comparison_result', {})
    if stored.get('signature') != signature:
        if stored:
            st.caption('Lựa chọn đã thay đổi. Bấm so sánh để cập nhật kết quả.')
        return
    result = stored.get('data')
    if not isinstance(result, Mapping):
        st.error('API trả về kết quả so sánh chưa hợp lệ.')
        return
    columns = st.columns(2)
    for column, side, label, identifier in zip(columns, ('left', 'right'), ('Tài sản A', 'Tài sản B'), selected):
        with column, st.container(border=True):
            st.subheader(label, anchor=False)
            record = records[identifier]
            _render_result(result.get(side), prefix='micro_compare_result_' + side,
                           transaction='rent' if 'thuê' in str(record.get('status') or '').casefold() else 'sale',
                           rental_period=record.get('rental_period') or 'month')
    comparison = result.get('comparison')
    if isinstance(comparison, Mapping):
        difference = _finite(comparison.get('unit_price_difference_vnd_m2'))
        if difference is not None:
            st.metric('Chênh lệch đơn giá ước tính (B − A)', _money(difference))
        st.caption('Chênh lệch thể hiện kết quả quan sát / ước tính. Không chứng minh riêng một yếu tố gây ra mức chênh lệch này.')
        rows = []
        for item in comparison.get('feature_differences') or []:
            if isinstance(item, Mapping):
                field = str(item.get('feature') or '')
                rows.append({'Dữ kiện': item.get('label') or FEATURE_LABELS.get(field, field),
                             'Tài sản A': _value(item.get('left')), 'Nguồn A': STATUS_LABELS.get(str(item.get('left_status') or ''), 'Chưa xác minh'),
                             'Tài sản B': _value(item.get('right')), 'Nguồn B': STATUS_LABELS.get(str(item.get('right_status') or ''), 'Chưa xác minh')})
        if rows:
            st.dataframe(rows, hide_index=True, width='stretch', key='micro_comparison_features')
        for text in comparison.get('explanations') or []:
            st.text(str(text))
        st.download_button('Tải báo cáo so sánh', json.dumps({
            'listings': selected, 'result': result,
        }, ensure_ascii=False, indent=2, default=str), file_name='bao_cao_so_sanh_tai_san.json',
            mime='application/json', key='micro_comparison_export', icon=':material/download:')


def render_micro_location(properties):
    """Render a standalone valuation page with a public catalog supplied by app.py."""
    css = PROJECT_ROOT / 'assets' / 'micro_location.css'
    st.html('<style>' + css.read_text(encoding='utf-8') + '</style>')
    with st.container(key='hn-micro-location'):
        st.caption('HOMENEST / PHÂN TÍCH VỊ TRÍ')
        st.title('Định giá theo vị trí vi mô', anchor=False)
        st.write('Hiểu khác biệt giữa mặt tiền, hẻm và từng căn hộ qua dữ kiện có nguồn gốc rõ ràng.')
        st.caption('Chọn tin có sẵn hoặc nhập diện tích và địa chỉ để phân tích ngay. '
                   'Bổ sung đặc điểm vị trí khi đã biết để đối chiếu chính xác hơn. Kết quả là mức giá tham khảo.')
        records = _records(properties)
        token = api_bearer_token()
        estimate, compare = st.tabs(['Định giá chi tiết', 'So sánh hai tài sản'])
        with estimate:
            _estimate_panel(records, token)
        with compare:
            _compare_panel(records, token)
