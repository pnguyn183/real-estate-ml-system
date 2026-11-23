"""A dependent province/ward picker with an explicitly requested map lookup."""

from collections.abc import Mapping

import streamlit as st

from homenest.listings.listing_address import (compose_address, geocode_query, is_apartment,
                             legacy_address_value,
                             province_options, resolve_province, resolve_ward,
                             wards_for_province)
from homenest.listings.property_map import (GeocodingError, geocode_address, google_maps_url,
                          listing_coordinates, validate_coordinates)
from homenest.listings.property_map_view import render_map_html


def _key(prefix, name):
    return f'{prefix}_{name}'


def _clear_map(prefix):
    for name in ('_address_map_point', '_address_map_source', '_address_map_error',
                 '_address_map_searched', '_address_map_candidates'):
        st.session_state.pop(_key(prefix, name), None)
    st.session_state[_key(prefix, 'map_candidate')] = None


def _province_changed(prefix):
    st.session_state[_key(prefix, 'ward')] = None
    _clear_map(prefix)


def _values(prefix, property_type=None):
    province = resolve_province(st.session_state.get(_key(prefix, 'province')))
    ward = resolve_ward(province.code, st.session_state.get(_key(prefix, 'ward'))) if province else None
    point = st.session_state.get(_key(prefix, '_address_map_point'))
    point = validate_coordinates(*(point if isinstance(point, (list, tuple)) and len(point) == 2 else (None, None)))
    result = {'province_code': province.code if province else None, 'province': province.name if province else '',
              'ward_code': ward.code if ward else None, 'ward': ward.name if ward else '',
              'street': st.session_state.get(_key(prefix, 'street'), ''),
              'house_number': st.session_state.get(_key(prefix, 'house_number'), ''),
              'apartment_number': st.session_state.get(_key(prefix, 'apartment_number'), '') if is_apartment(property_type) else '',
              'latitude': point[0] if point else None, 'longitude': point[1] if point else None,
              'map_location_source': st.session_state.get(_key(prefix, '_address_map_source')) if point else None,
              'map_location_approximate': True if point else None}
    result['location'] = result['address'] = compose_address(result)
    return result


def _search(prefix):
    _clear_map(prefix)
    query = geocode_query(_values(prefix))
    try:
        candidates = geocode_address(query)
        st.session_state[_key(prefix, '_address_map_candidates')] = candidates
        st.session_state[_key(prefix, '_address_map_searched')] = True
    except GeocodingError as error:
        st.session_state[_key(prefix, '_address_map_error')] = str(error)


def _candidate_changed(prefix):
    index = st.session_state.get(_key(prefix, 'map_candidate'))
    candidates = st.session_state.get(_key(prefix, '_address_map_candidates'), [])
    st.session_state.pop(_key(prefix, '_address_map_point'), None)
    st.session_state.pop(_key(prefix, '_address_map_source'), None)
    if type(index) is int and isinstance(candidates, list) and 0 <= index < len(candidates):
        candidate = candidates[index]
        point = validate_coordinates(candidate.get('latitude'), candidate.get('longitude'))
        if point is not None:
            st.session_state[_key(prefix, '_address_map_point')] = point
            st.session_state[_key(prefix, '_address_map_source')] = 'area' if candidate.get('kind') == 'area' else 'geocode'


def _initialize(defaults, prefix):
    marker = _key(prefix, '_address_initialized')
    if st.session_state.get(marker):
        return
    province = resolve_province(defaults.get('province_code') or defaults.get('province') or defaults.get('city'))
    ward = resolve_ward(province.code, defaults.get('ward_code') or defaults.get('ward')) if province else None
    st.session_state[_key(prefix, 'province')] = province.code if province else None
    st.session_state[_key(prefix, 'ward')] = ward.code if ward else None
    for name in ('street', 'house_number', 'apartment_number'):
        value = defaults.get(name)
        if name == 'apartment_number' and not isinstance(value, str):
            value = defaults.get('unit_number')
            if not isinstance(value, str):
                value = defaults.get('room_number')
        st.session_state.setdefault(_key(prefix, name), value if isinstance(value, str) else '')
    if point := listing_coordinates(defaults):
        st.session_state[_key(prefix, '_address_map_point')] = point
        st.session_state[_key(prefix, '_address_map_source')] = 'record'
    st.session_state[marker] = True


def render_listing_address(defaults, prefix, property_type):
    """Render OUTSIDE a form so the ward list updates when the city changes."""
    defaults = defaults if isinstance(defaults, Mapping) else {}
    _initialize(defaults, prefix)
    provinces = {unit.code: unit.name for unit in province_options()}
    current_province = st.session_state.get(_key(prefix, 'province'))
    if current_province not in provinces:
        st.session_state[_key(prefix, 'province')] = None
    wards = {unit.code: unit.name for unit in wards_for_province(current_province)}
    if st.session_state.get(_key(prefix, 'ward')) not in wards:
        st.session_state[_key(prefix, 'ward')] = None
    with st.container(border=True, key=_key(prefix, 'listing_address')):
        st.subheader('Địa chỉ bất động sản', anchor=False)
        left, right = st.columns(2)
        left.selectbox('Tỉnh / thành phố', options=list(provinces), index=None,
                       format_func=lambda value: provinces.get(value, str(value)),
                       placeholder='Chọn tỉnh / thành phố', key=_key(prefix, 'province'),
                       on_change=_province_changed, args=(prefix,), persist_state='session')
        right.selectbox('Phường / xã', options=list(wards), index=None,
                        format_func=lambda value: wards.get(value, str(value)),
                        placeholder='Chọn phường / xã', key=_key(prefix, 'ward'),
                        disabled=not bool(current_province), on_change=_clear_map,
                        args=(prefix,), persist_state='session')
        left, right = st.columns([1, 2])
        left.text_input('Số nhà / lô / thửa', key=_key(prefix, 'house_number'), max_chars=60,
                        placeholder='Ví dụ: 12/3A', on_change=_clear_map, args=(prefix,), persist_state='session')
        right.text_input('Tên đường', key=_key(prefix, 'street'), max_chars=200,
                         placeholder='Ví dụ: Nguyễn Trãi', on_change=_clear_map, args=(prefix,), persist_state='session')
        if is_apartment(property_type):
            st.text_input('Số căn / phòng', key=_key(prefix, 'apartment_number'), max_chars=60,
                          placeholder='Ví dụ: A1203', persist_state='session')
        values = _values(prefix, property_type)
        if values['location']:
            st.text(values['location'])
        if (defaults.get('location') or defaults.get('legacy_address')) and not (
                values['province_code'] and values['ward_code']):
            st.info('Địa chỉ hành chính cũ chưa được xác minh. Chọn đúng tỉnh/thành và phường/xã hiện hành; '
                    'khi gửi tin, địa chỉ gốc sẽ được giữ trong legacy_address.')
            # Imported addresses are source text, not Markdown instructions.
            st.text('Địa chỉ gốc: ' + str(legacy_address_value(defaults))[:500])
        st.caption('Danh sách tỉnh/thành và phường/xã đã được nạp sẵn, không cần kết nối mạng để lựa chọn.')
        complete = all(values.get(name) for name in ('province_code', 'ward_code', 'street', 'house_number'))
        st.button('Tìm địa chỉ trên bản đồ', icon=':material/search:', key=_key(prefix, 'map_search'),
                  on_click=_search, args=(prefix,), disabled=not complete, width='stretch')
        if error := st.session_state.get(_key(prefix, '_address_map_error')):
            st.warning(error)
        candidates = st.session_state.get(_key(prefix, '_address_map_candidates'), [])
        if candidates:
            st.selectbox('Chọn vị trí gợi ý', options=list(range(len(candidates))), index=None,
                         format_func=lambda index: candidates[index]['label'],
                         key=_key(prefix, 'map_candidate'), placeholder='Chọn kết quả đúng với địa chỉ của bạn',
                         on_change=_candidate_changed, args=(prefix,), persist_state='session')
        elif st.session_state.get(_key(prefix, '_address_map_searched')):
            st.info('Chưa tìm được địa chỉ này trên bản đồ. Bạn vẫn có thể gửi tin với địa chỉ đã nhập để admin kiểm tra.')
        values = _values(prefix, property_type)
        point = validate_coordinates(values['latitude'], values['longitude'])
        if point is not None:
            st.caption('Vị trí tham khảo từ địa chỉ · chưa xác minh đúng căn nhà hoặc thửa đất.')
        else:
            st.caption('Bản đồ tổng quan · nhấn tìm và chọn kết quả để thêm vị trí tham khảo.')
        st.iframe(render_map_html(*(point or (None, None)), area=values['map_location_source'] == 'area'),
                  height=320, width='stretch', tab_index=0)
        with st.container(horizontal=True):
            st.link_button('Mở Google Maps', google_maps_url(*(point or (None, None)), query=geocode_query(values)),
                           icon=':material/open_in_new:')
            if point is not None:
                st.button('Xóa vị trí bản đồ', icon=':material/location_off:', key=_key(prefix, 'map_clear'),
                          on_click=_clear_map, args=(prefix,))
        st.caption('Tra cứu [Photon](https://photon.komoot.io/) · Nền [OpenTopoMap](https://opentopomap.org/about) / '
                   '[Top-O-Map](https://top-o-map.com/) · © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), SRTM')
    return values
