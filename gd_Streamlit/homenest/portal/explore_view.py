import streamlit as st
from pydantic import ValidationError

from homenest.data import storage
from homenest.listings.listing_address import province_options, wards_for_province
from homenest.portal import client
from homenest.portal.schemas import SearchFilters
from homenest.portal.services.catalog import matching_listings, listing_payload
from homenest.portal.ui import flash

TYPES = ['Căn hộ', 'Nhà phố', 'Đất nền', 'Biệt thự', 'Khác']
ORDERS = {'newest': 'Mới nhất', 'price_asc': 'Giá tăng dần', 'price_desc': 'Giá giảm dần',
          'area_asc': 'Diện tích nhỏ nhất', 'area_desc': 'Diện tích lớn nhất'}
LEGACY_KEYS = {'query': 'search_query', 'property_type': 'search_type', 'max_price': 'search_budget'}


def clear_ward(prefix):
    st.session_state[prefix + '_ward_code'] = ''


def reset_filters(prefix='cp_search', initial=None):
    defaults = initial or SearchFilters().model_dump()
    for field, value in defaults.items():
        key = LEGACY_KEYS.get(field, prefix + '_' + field) if prefix == 'cp_search' else prefix + '_' + field
        st.session_state[key] = value
    st.session_state.search_page = 1


def filter_controls(prefix='cp_search', initial=None, property_types=()):
    initial = initial or SearchFilters().model_dump()
    def key(field):
        return LEGACY_KEYS.get(field, prefix + '_' + field) if prefix == 'cp_search' else prefix + '_' + field
    for field, value in initial.items():
        st.session_state.setdefault(key(field), value)
    with st.container(border=True):
        with st.container(horizontal=True, vertical_alignment='bottom'):
            query = st.text_input('Từ khóa', max_chars=200, key=key('query'),
                                  placeholder='Ví dụ: căn hộ 2 phòng ngủ, gần trung tâm',
                                  persist_state='session')
            st.button('Xóa bộ lọc', key=prefix + '_reset',
                      icon=':material/filter_alt_off:', on_click=reset_filters,
                      args=(prefix, initial))
        a, b = st.columns(2)
        transaction = a.selectbox('Nhu cầu', ['all', 'sale', 'rent'],
            format_func={'all': 'Tất cả', 'sale': 'Mua', 'rent': 'Thuê'}.get, key=key('transaction'), persist_state='session')
        types = sorted(set(TYPES) | set(property_types) | ({initial['property_type']} if initial.get('property_type') else set()))
        kind = b.selectbox('Loại bất động sản', ['', *types], format_func=lambda v: v or 'Tất cả', key=key('property_type'), persist_state='session')
        provinces = {unit.code: unit.name for unit in province_options()}
        a, b = st.columns(2)
        province = a.selectbox('Tỉnh/thành', ['', *provinces], format_func=lambda v: provinces.get(v, 'Tất cả'),
            key=key('province_code'), on_change=clear_ward, args=(prefix,), persist_state='session')
        wards = {unit.code: unit.name for unit in wards_for_province(province)}
        if st.session_state.get(key('ward_code')) not in ['', *wards]:
            st.session_state[key('ward_code')] = ''
        ward = b.selectbox('Phường/xã', ['', *wards], format_func=lambda v: wards.get(v, 'Tất cả'), key=key('ward_code'), persist_state='session')
        period = 'month'
        with st.expander('Bộ lọc nâng cao', expanded=False):
            st.caption('Giá tính bằng VNĐ. Để trống giới hạn tối đa bằng 0; kỳ thuê chỉ áp dụng khi chọn thuê.')
            if transaction == 'rent':
                period = st.selectbox('Kỳ thuê', ['month', 'day', 'year'],
                    format_func={'month': 'Tháng', 'day': 'Ngày', 'year': 'Năm'}.get,
                    key=key('rental_period'), persist_state='session')
            a, b = st.columns(2)
            min_price = a.number_input('Giá tối thiểu', min_value=0.0, step=1000000.0,
                                       key=key('min_price'), persist_state='session')
            max_price = b.number_input('Giá tối đa', min_value=0.0, step=1000000.0,
                                       key=key('max_price'), persist_state='session')
            a, b = st.columns(2)
            min_area = a.number_input('Diện tích tối thiểu (m²)', min_value=0.0,
                                      key=key('min_area'), persist_state='session')
            max_area = b.number_input('Diện tích tối đa (m²)', min_value=0.0,
                                      key=key('max_area'), persist_state='session')
            a, b = st.columns(2)
            bedrooms = a.number_input('Phòng ngủ tối thiểu', min_value=0,
                                      key=key('bedrooms'), persist_state='session')
            bathrooms = b.number_input('Phòng tắm tối thiểu', min_value=0,
                                       key=key('bathrooms'), persist_state='session')
            order = st.selectbox('Sắp xếp', list(ORDERS), format_func=ORDERS.get,
                                 key=key('order'), persist_state='session')
    return SearchFilters(query=query, transaction=transaction, property_type=kind, province_code=province,
        ward_code=ward, rental_period=period, min_price=min_price, max_price=max_price, min_area=min_area,
        max_area=max_area, bedrooms=bedrooms, bathrooms=bathrooms, order=order)


def apply_filters(filters, ui):
    SearchFilters(**filters)
    st.session_state['_cp_apply_filters'] = filters
    ui.navigate('explore')


def render_explore(records, ui):
    ui.heading('Khám phá bất động sản', 'Tìm tin công khai theo nhu cầu, địa chỉ và thông tin thực tế.', 'travel_explore')
    pending = st.session_state.pop('_cp_apply_filters', None)
    if pending:
        for field, value in SearchFilters(**pending).model_dump().items():
            st.session_state[LEGACY_KEYS.get(field, 'cp_search_' + field)] = value
    try:
        filters = filter_controls(property_types=[row['type'] for row in records if isinstance(row.get('type'), str)])
    except ValidationError as error:
        st.warning('; '.join(item['msg'].removeprefix('Value error, ') for item in error.errors()))
        return
    matches = matching_listings(records, filters)
    with st.expander('Lưu bộ lọc này', icon=':material/bookmark_add:'):
        name = st.text_input('Tên bộ lọc', max_chars=100, key='cp_search_name')
        if st.button('Lưu tìm kiếm', key='cp_search_save'):
            if not name.strip():
                st.warning('Vui lòng nhập tên bộ lọc trước khi lưu.')
            else:
                client.post('/saved-searches', {'name': name.strip(), 'filters': filters.model_dump()})
                flash('Đã lưu bộ lọc. Tin mới phù hợp sẽ xuất hiện trong Thông báo khi cập nhật.')
    st.subheader(f'{len(matches)} bất động sản phù hợp')
    if filters.order.startswith('price') and filters.transaction == 'all':
        st.caption('Giá được sắp xếp riêng trong từng nhóm mua bán và từng kỳ thuê.')
    mode = st.segmented_control('Cách xem', ['Danh sách', 'Bản đồ'], default='Danh sách', key='cp_explore_mode', persist_state='session')
    if not matches:
        st.info('Chưa có kết quả. Chưa có tin phù hợp; thử nới bộ lọc hoặc lưu tìm kiếm để theo dõi tin mới.')
        return
    if mode == 'Bản đồ':
        from homenest.listings.property_map import listing_coordinates
        from homenest.listings.property_map_view import render_map_html
        points = {row['id']: row for row in matches if listing_coordinates(row)}
        st.caption(f'{len(points)}/{len(matches)} tin có tọa độ. Tọa độ do người đăng cung cấp có thể là vị trí gần đúng.')
        if points:
            identifier = st.selectbox('Tin trên bản đồ', list(points), format_func=lambda v: points[v].get('title', str(v)), key='cp_map_listing')
            point = listing_coordinates(points[identifier])
            st.iframe(render_map_html(*point, area=True), height=440)
            ui.render_card(listing_payload(points[identifier]), 'cp_map')
        else:
            st.info('Chưa có tọa độ để hiển thị. HomeNest không suy đoán vị trí chính xác từ tên khu vực.')
        return
    preference = storage.load_users().get(st.session_state.username, {}).get('page_size', 9)
    size = preference if preference in (9, 18, 27) else 9
    count = max(1, (len(matches) + size - 1) // size)
    if st.session_state.get('search_page', 1) > count:
        st.session_state.search_page = 1
    page = st.selectbox('Trang kết quả', range(1, count + 1), key='search_page', persist_state='session')
    ui.render_grid([listing_payload(row) for row in matches[(page-1)*size:page*size]], 'search')
