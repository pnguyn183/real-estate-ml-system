"""Explainable, location-aware listing suggestions and private member preferences."""

from collections.abc import Mapping
from hashlib import sha256
import json
import math

import streamlit as st

from homenest.paths import PROJECT_ROOT
from homenest.integrations.api_client import ValuationAPIError
from homenest.listings.property_map import GeocodingError, geocode_address, validate_coordinates
from homenest.recommendations.recommendation_engine import recommend_properties
from homenest.recommendations.recommendation_preferences import (MAX_BUDGET_VND, PROPERTY_TYPES,
                                        default_recommendation_preferences,
                                        normalize_recommendation_preferences)
from homenest.review.review_case_view import literal_text
from homenest.data.storage import DataStoreError, load_users


TRANSACTION_LABELS = {'auto': 'Theo nhu cầu trong hồ sơ', 'sale': 'Tin bán',
                      'rent': 'Tin cho thuê', 'all': 'Cả bán và cho thuê'}
MISSING_LABELS = {'location': 'khu vực quan tâm', 'purpose': 'nhu cầu sử dụng',
                  'transaction': 'nhu cầu bán hoặc thuê', 'recommendation_preferences': 'tùy chọn gợi ý hợp lệ'}


def _style():
    st.html('<style>' + (PROJECT_ROOT / 'assets/recommendations.css').read_text(encoding='utf-8') + '</style>')


def _member():
    return bool(st.session_state.get('logged_in')) and st.session_state.get('role') in {'User', 'Manager'}


def _own_profile():
    try:
        profile = load_users().get(st.session_state.get('username'), {})
        return dict(profile) if isinstance(profile, Mapping) else {}
    except DataStoreError as error:
        st.warning(literal_text(str(error)))
        return None


def _context(report):
    context = report.get('context') or {}
    with st.container(border=True, key='hn-recommendations-context'):
        with st.container(horizontal=True, vertical_alignment='center'):
            st.badge(literal_text(context.get('transaction_label') or 'Cần cập nhật nhu cầu'),
                     color='blue', icon=':material/tune:')
            basis = context.get('location_basis')
            if basis == 'exact':
                radius = context.get('radius_km')
                label = f'Bán kính {radius:g} km' if isinstance(radius, (int, float)) else 'Theo vị trí đã chọn'
            else:
                label = {'district': 'Theo quận/huyện', 'city': 'Theo tỉnh/thành phố'}.get(basis, 'Chưa có khu vực')
            st.badge(label, color='green' if basis == 'exact' else 'gray', icon=':material/near_me:')
        if context.get('location_label'):
            st.text('Khu vực gợi ý: ' + str(context['location_label']))
        for note in context.get('notes', [])[:3]:
            st.caption(literal_text(note))
        if basis in {'city', 'district'}:
            st.caption('Tin được đối chiếu theo thông tin khu vực. Chỉ hiện số km khi có tọa độ của cả vị trí bạn chọn và tin đăng.')
        elif basis == 'exact' and ((report.get('insights') or {}).get('area_only_count', 0)
                                   or any(item.get('location_basis') != 'exact' for item in report.get('items', []))):
            st.caption('Tin chỉ khớp theo khu vực được ghi nhãn riêng và chưa xác định khoảng cách. '
                       'Bán kính chỉ áp dụng cho những tin có đủ tọa độ.')
        missing = context.get('missing_fields') or []
        if missing:
            st.caption('Cần bổ sung: ' + literal_text(', '.join(MISSING_LABELS.get(str(field), str(field)) for field in missing)))


def _cards(items, *, render_card, prefix):
    for start in range(0, len(items), 3):
        columns = st.columns(3, gap='medium')
        for column, item in zip(columns, items[start:start + 3]):
            prop = item['property']
            with column, st.container(key=f'hn-recommendation-item-{prefix}-{prop["id"]}', height='stretch'):
                distance = item.get('distance_km')
                if (item.get('location_basis') == 'exact' and isinstance(distance, (int, float))
                        and not isinstance(distance, bool) and math.isfinite(distance) and distance >= 0):
                    label = ('Dưới 0,1 km' if distance < .1 else f'Cách {distance:.1f} km'.replace('.', ','))
                    st.badge(label, color='green', icon=':material/distance:')
                else:
                    st.badge('Cùng quận/huyện' if item.get('location_basis') == 'district' else 'Cùng tỉnh/thành phố',
                             color='gray', icon=':material/location_on:')
                render_card(prop, prefix)
                reasons = item.get('reasons', [])
                if reasons:
                    st.text(str(reasons[0]))
                if len(reasons) > 1:
                    with st.expander('Vì sao gợi ý tin này?', icon=':material/info:'):
                        for reason in reasons[1:5]:
                            st.text(str(reason))


def _open_preferences(navigate):
    st.session_state.account_tabs = 'Tùy chọn'
    navigate('account')


def _save_inline_preferences(preferences):
    from homenest.auth.account_settings import save_recommendation_preferences
    save_recommendation_preferences(preferences)


def _show_more_recommendations():
    st.session_state.personal_recommendations_limit = min(
        100, st.session_state.get('personal_recommendations_limit', 9) + 9)


def _profile_guidance(profile, transaction):
    purpose = profile.get('purpose')
    if purpose == 'research':
        return ('Thông tin cho nhu cầu tìm hiểu thị trường',
                'So sánh các nhóm tin trong khu vực bạn quan tâm. Giá bán và giá thuê được trình bày riêng.')
    if transaction == 'sale':
        if purpose == 'sell':
            return ('Tham khảo trước khi đăng bán',
                    'Xem giá chào và diện tích của những tin bán phù hợp trong khu vực để chuẩn bị tin đăng của bạn.')
        if purpose == 'invest':
            return ('Thông tin cho nhu cầu đầu tư',
                    'Đối chiếu các tin bán theo vị trí, ngân sách và loại hình đã chọn để chủ động so sánh.')
        return ('Thông tin cho nhu cầu mua nhà',
                'So sánh tổng giá chào, diện tích và vị trí của các tin phù hợp trước khi chọn tin để liên hệ.')
    if transaction == 'rent':
        if purpose == 'lease':
            return ('Tham khảo trước khi đăng cho thuê',
                    'Xem giá chào thuê theo tháng và diện tích của những tin phù hợp trong khu vực bạn quan tâm.')
        return ('Thông tin cho nhu cầu tìm nơi thuê',
                'So sánh giá thuê theo tháng, diện tích và vị trí của các tin phù hợp với ngân sách của bạn.')
    return ('Thông tin theo khu vực của bạn',
            'Chọn nhu cầu mua hoặc thuê và ngân sách để thu hẹp những thông tin phù hợp với bạn.')


def _amount_label(value, *, area=False):
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        return 'Chưa có'
    if area:
        return (f'{value:.2e}' if value >= 1_000_000 else f'{value:g}').replace('.', ',') + ' m²'
    if value < 1:
        return f'{value:.2g}'.replace('.', ',') + ' ₫'
    if value >= 1e15:
        return f'{value:.2e}'.replace('.', ',') + ' ₫'
    for divisor, unit in ((1e9, 'tỷ ₫'), (1e6, 'triệu ₫')):
        if value >= divisor:
            return f'{value / divisor:.2f}'.rstrip('0').rstrip('.').replace('.', ',') + ' ' + unit
    return f'{value:,.0f}'.replace(',', '.') + ' ₫'


def _personalized_information(report, profile, *, prefix, dedicated):
    insights = report.get('insights') or {}
    count = insights.get('listing_count', 0)
    if not count:
        return
    title, description = _profile_guidance(profile, (report.get('context') or {}).get('transaction'))
    with st.container(border=True, key=prefix + '_information'):
        st.subheader('Thông tin phù hợp với bạn', anchor=False)
        st.caption(title)
        st.write(description)
        with st.container(horizontal=True, vertical_alignment='center'):
            st.badge(f'{count} tin phù hợp tiêu chí', color='blue', icon=':material/real_estate_agent:')
            exact = insights.get('exact_location_count', 0)
            area_only = insights.get('area_only_count', 0)
            if exact:
                st.badge(f'{exact} tin có khoảng cách trong bán kính', color='green', icon=':material/distance:')
            if area_only:
                st.badge(f'{area_only} tin khớp khu vực, chưa rõ khoảng cách', color='gray', icon=':material/location_on:')
        for group in insights.get('transactions', []):
            renting = group['transaction'] == 'rent'
            name = 'Tin cho thuê' if renting else 'Tin bán'
            suffix = '/tháng' if renting else ''
            median = _amount_label(group['price_median_vnd']) + suffix
            st.text(f'{name}: {group["listing_count"]} tin · Giá chào trung vị {median}')
            unverified = group.get('unverified_rent_period_count', 0)
            if renting and unverified:
                st.caption(f'{unverified} tin thuê chưa ghi kỳ giá được tạm đối chiếu theo tháng; '
                           'cần xác nhận kỳ giá với người đăng.')
        with st.expander('Xem khoảng giá và loại hình phù hợp', expanded=dedicated, icon=':material/analytics:'):
            for group in insights.get('transactions', []):
                renting = group['transaction'] == 'rent'
                st.caption(('TIN CHO THUÊ · GIÁ THEO THÁNG' if renting else 'TIN BÁN · TỔNG GIÁ CHÀO')
                           + f' · {group["listing_count"]} tin')
                columns = st.columns(3, gap='small')
                for column, label, field in zip(columns, ('Thấp nhất', 'Trung vị', 'Cao nhất'),
                                                ('price_min_vnd', 'price_median_vnd', 'price_max_vnd')):
                    column.metric(label, _amount_label(group[field]), border=True)
                st.caption('Diện tích trung vị: ' + _amount_label(group['area_median_m2'], area=True))
            if insights.get('property_types'):
                st.caption('LOẠI HÌNH TRONG CÁC TIN PHÙ HỢP')
                with st.container(horizontal=True):
                    for item in insights['property_types']:
                        st.badge(f'{item["label"]}: {item["count"]} tin', color='gray')
            st.caption('Số liệu tính trên tất cả tin khớp tiêu chí trong phần danh mục được quét, kể cả tin chưa hiển thị bên dưới. '
                       'Đây là giá chào của mẫu tin đã lọc, không phải giá giao dịch hay thống kê toàn thị trường.')
            if report.get('truncated'):
                st.caption('Danh mục vượt giới hạn quét; số liệu chỉ phản ánh phần dữ liệu đã được xử lý.')


def _render_recommendations(records, *, render_card, navigate, limit, dedicated):
    if not _member():
        if dedicated:
            st.error('Gợi ý theo hồ sơ dành cho thành viên đang đăng nhập.')
        return
    profile = _own_profile()
    if profile is None:
        return
    _style()
    prefix = 'personal_recommendations' if dedicated else 'home_recommendations'
    if dedicated:
        limit = st.session_state.get('personal_recommendations_limit', limit)
    report = recommend_properties(records, profile, viewer_id=st.session_state.get('username'), limit=limit)
    with st.container(key='hn-recommendations-page' if dedicated else 'hn-recommendations-home'):
        st.caption('HOMENEST / GỢI Ý THEO HỒ SƠ')
        if dedicated:
            st.title('Bất động sản phù hợp với bạn')
        else:
            st.subheader('Gợi ý dành riêng cho bạn', anchor=False)
        st.write('Đối chiếu khu vực quan tâm, nhu cầu và ngân sách đã lưu để tìm những tin đáng xem trong danh mục hiện tại.')
        _context(report)
        with st.container(horizontal=True, vertical_alignment='center'):
            st.button('Cập nhật hồ sơ và khu vực' if dedicated else 'Cập nhật khu vực và nhu cầu',
                      key=prefix + '_preferences', icon=':material/manage_accounts:',
                      on_click=_open_preferences, args=(navigate,))
            if not dedicated:
                st.button('Xem thêm gợi ý', key='home_recommendations_more', icon=':material/arrow_forward:',
                          on_click=navigate, args=('recommendations',))
            else:
                st.caption('Mở Điều chỉnh gợi ý ngay tại đây để đổi ngân sách, loại hình và bán kính mà không rời trang.')
        if dedicated:
            with st.expander('Điều chỉnh gợi ý ngay tại đây', icon=':material/tune:', expanded=False):
                render_recommendation_preferences(profile, _save_inline_preferences)
        _personalized_information(report, profile, prefix=prefix, dedicated=dedicated)
        items = report.get('items') or []
        if not items:
            with st.container(border=True, key=prefix + '_empty'):
                st.info('Chưa có tin phù hợp với thông tin và tiêu chí hiện tại.', icon=':material/travel_explore:')
                for reason in report.get('empty_reasons', [])[:4]:
                    st.text(str(reason))
                st.caption('Bổ sung khu vực hoặc điều chỉnh loại hình, ngân sách và bán kính để xem gợi ý phù hợp hơn.')
        else:
            st.caption(f'Đang hiển thị {len(items)} / {report.get("eligible_count", len(items))} tin phù hợp.')
            _cards(items, render_card=render_card, prefix=prefix)
            if dedicated and report.get('eligible_count', len(items)) > len(items):
                if len(items) < 100:
                    st.button('Hiển thị thêm tin phù hợp', key='personal_recommendations_more',
                              icon=':material/expand_more:', on_click=_show_more_recommendations,
                              width='stretch')
                else:
                    st.caption('Đang hiển thị 100 tin đầu tiên. Thu hẹp tiêu chí hoặc mở Khám phá để tìm thêm trong danh mục.')
                    st.button('Mở danh mục bất động sản', key='personal_recommendations_explore',
                              icon=':material/travel_explore:', on_click=navigate, args=('explore',))
        st.caption('Thứ tự dựa trên các quy tắc đối chiếu hồ sơ; không phải xác suất hay xác nhận chất lượng tin. '
                   'Khoảng cách, khi có, là đường chim bay.')


def render_recommendation_section(records, *, render_card, navigate, limit=3):
    _render_recommendations(records, render_card=render_card, navigate=navigate, limit=limit, dedicated=False)


def render_recommendations_page(records, *, render_card, navigate):
    _render_recommendations(records, render_card=render_card, navigate=navigate, limit=9, dedicated=True)


def _location_identity(address, district, city):
    return tuple(' '.join(str(value or '').split()).casefold() for value in (address, district, city))


def _draft_location():
    return _location_identity(st.session_state.get('rec_pref_address'), st.session_state.get('rec_pref_district'),
                              st.session_state.get('_rec_pref_city'))


def _remove_point():
    st.session_state._rec_pref_point = None
    _clear_candidates()


def _clear_candidates():
    st.session_state._rec_pref_candidates = []
    st.session_state.pop('_rec_pref_candidate_query', None)
    st.session_state.rec_pref_candidate = None


def _location_changed():
    _remove_point()


def _initialize_preferences(profile):
    raw = profile.get('recommendation_preferences')
    try:
        prefs = normalize_recommendation_preferences(raw)
        error = None
    except ValueError as failure:
        prefs, error = default_recommendation_preferences(), str(failure)
    city = profile.get('city') if isinstance(profile.get('city'), str) else ''
    signature = sha256(json.dumps([st.session_state.get('username'), prefs, city, bool(error)],
                                  sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    required = ('rec_pref_address', 'rec_pref_district', 'rec_pref_transaction', 'rec_pref_types',
                'rec_pref_budget_min', 'rec_pref_budget_max', 'rec_pref_radius')
    if st.session_state.get('_rec_pref_context') != signature or any(key not in st.session_state for key in required):
        st.session_state.update(
            _rec_pref_context=signature, _rec_pref_city=city,
            rec_pref_address=prefs['address'], rec_pref_district=prefs['district'],
            rec_pref_transaction=prefs['transaction'], rec_pref_types=prefs['property_types'],
            rec_pref_budget_min=prefs['budget_min'] or 0.0, rec_pref_budget_max=prefs['budget_max'] or 0.0,
            rec_pref_radius=prefs['radius_km'])
        _remove_point()
        st.session_state._rec_pref_point = validate_coordinates(prefs['latitude'], prefs['longitude'])
    return city, error


def _lookup_candidates(address, district, city):
    if not address.strip():
        st.warning('Nhập địa chỉ cụ thể trước khi tra cứu. Nếu chỉ có khu vực, bạn vẫn có thể lưu gợi ý theo quận hoặc tỉnh/thành phố.')
        return
    query = ', '.join(value.strip() for value in (address, district, city) if value.strip())
    if len(query) > 300:
        st.warning('Địa chỉ tra cứu quá dài. Hãy rút gọn và giữ lại số nhà, đường, quận/huyện và tỉnh/thành phố.')
        return
    try:
        with st.spinner('Đang tìm vị trí theo địa chỉ bạn nhập…'):
            candidates = geocode_address(query)
        # Geographic area centres must not become a precise search origin.
        precise = [candidate for candidate in candidates if candidate.get('kind') == 'address'
                   and validate_coordinates(candidate.get('latitude'), candidate.get('longitude')) is not None]
        st.session_state._rec_pref_candidates = precise
        st.session_state._rec_pref_candidate_query = _location_identity(address, district, city)
        st.session_state.rec_pref_candidate = None
        if not precise:
            st.info('Chưa tìm thấy vị trí cụ thể để chọn. Kết quả cấp đường hoặc khu vực không được dùng để tính khoảng cách. '
                    'Bạn có thể kiểm tra lại địa chỉ hoặc lưu gợi ý theo khu vực.')
    except GeocodingError as error:
        _clear_candidates()
        st.warning(literal_text(str(error)))


def _confirm_candidate():
    index = st.session_state.get('rec_pref_candidate')
    candidates = st.session_state.get('_rec_pref_candidates', [])
    if (st.session_state.get('_rec_pref_candidate_query') != _draft_location()
            or type(index) is not int or not 0 <= index < len(candidates)):
        _remove_point()
        return
    candidate = candidates[index]
    if candidate.get('kind') == 'address':
        st.session_state._rec_pref_point = validate_coordinates(candidate.get('latitude'), candidate.get('longitude'))


def render_recommendation_preferences(profile, save):
    """Render member criteria; save receives only canonical preferences."""
    if not _member():
        return
    _style()
    city, invalid = _initialize_preferences(profile)
    with st.container(border=True, key='hn-recommendation-preferences'):
        st.subheader('Khu vực và nhu cầu gợi ý', anchor=False)
        st.caption('Lưu tiêu chí để HomeNest gợi ý tin trên trang chủ và trang dành riêng cho bạn.')
        if st.session_state.pop('_rec_pref_saved', False):
            st.success('Đã lưu khu vực và nhu cầu gợi ý.', icon=':material/check_circle:')
        if invalid:
            st.warning('Tùy chọn đã lưu chưa hợp lệ. Kiểm tra và lưu lại các tiêu chí bên dưới.')
        st.text('Tỉnh/thành phố trong hồ sơ: ' + (city or 'Chưa cập nhật'))
        st.caption('Cập nhật tỉnh/thành phố hoặc nhu cầu sử dụng tại tab Hồ sơ.')
        address = st.text_input('Địa chỉ hoặc đường quan tâm', key='rec_pref_address', max_chars=300,
                                placeholder='Ví dụ: số nhà, tên đường, phường/xã', on_change=_location_changed)
        district = st.text_input('Quận/huyện quan tâm', key='rec_pref_district', max_chars=120,
                                 placeholder='Ví dụ: Quận 7', on_change=_location_changed)
        st.caption('Chỉ khi chọn Tra cứu vị trí, địa chỉ, quận/huyện và tỉnh/thành phố được gửi tới dịch vụ bản đồ Photon. '
                   'Kết quả là gợi ý để bạn tự chọn; hệ thống không lấy vị trí thiết bị.')
        with st.container(horizontal=True):
            if st.button('Tra cứu vị trí theo địa chỉ', key='rec_pref_search', icon=':material/search:'):
                _lookup_candidates(address, district, city)
            st.button('Chỉ dùng khu vực, bỏ vị trí cụ thể', key='rec_pref_remove_point', icon=':material/location_off:',
                      on_click=_remove_point, disabled=st.session_state.get('_rec_pref_point') is None)
        candidates = st.session_state.get('_rec_pref_candidates', [])
        if candidates and st.session_state.get('_rec_pref_candidate_query') == _draft_location():
            st.selectbox('Chọn một vị trí gợi ý', list(range(len(candidates))), index=None, key='rec_pref_candidate',
                         format_func=lambda index: literal_text(candidates[index].get('label') or 'Vị trí gợi ý'))
            st.button('Dùng vị trí đã chọn', key='rec_pref_confirm_point', icon=':material/where_to_vote:',
                      on_click=_confirm_candidate, disabled=st.session_state.get('rec_pref_candidate') is None)
        point = st.session_state.get('_rec_pref_point')
        if point is not None:
            st.success('Đã chọn vị trí để tính khoảng cách. Nhấn Lưu nhu cầu gợi ý để áp dụng.', icon=':material/location_on:')
            st.caption(f'Vĩ độ {point[0]:.5f} · Kinh độ {point[1]:.5f} · Chỉ lưu trong hồ sơ của bạn.')
        else:
            st.caption('Chưa chọn vị trí cụ thể. Gợi ý vẫn có thể dựa trên quận/huyện hoặc tỉnh/thành phố; sẽ không hiển thị số km.')
        st.selectbox('Nhóm tin muốn xem', list(TRANSACTION_LABELS), key='rec_pref_transaction', format_func=TRANSACTION_LABELS.get)
        st.multiselect('Loại bất động sản quan tâm', PROPERTY_TYPES, key='rec_pref_types',
                        placeholder='Để trống để xem tất cả loại')
        minimum, maximum = st.columns(2)
        minimum.number_input('Ngân sách tối thiểu (VNĐ)', min_value=0.0, max_value=float(MAX_BUDGET_VND),
                              step=1_000_000.0, key='rec_pref_budget_min', help='Nhập 0 để không đặt giới hạn tối thiểu.')
        maximum.number_input('Ngân sách tối đa (VNĐ)', min_value=0.0, max_value=float(MAX_BUDGET_VND),
                              step=1_000_000.0, key='rec_pref_budget_max', help='Nhập 0 để không đặt giới hạn tối đa.')
        st.caption('Ngân sách đối chiếu với giá chào của tin. Giá thuê cần được xem theo đúng kỳ tính giá của từng tin.')
        st.number_input('Bán kính quanh vị trí đã chọn (km)', min_value=1.0, max_value=100.0,
                         step=1.0, key='rec_pref_radius', help='Chỉ áp dụng khoảng cách khi bạn đã chọn một vị trí cụ thể.')
        if st.button('Lưu nhu cầu gợi ý', key='rec_pref_save', type='primary', icon=':material/save:'):
            try:
                point = st.session_state.get('_rec_pref_point')
                prefs = normalize_recommendation_preferences({
                    'address': address, 'district': district,
                    'latitude': point[0] if point else None, 'longitude': point[1] if point else None,
                    'transaction': st.session_state.rec_pref_transaction,
                    'property_types': st.session_state.rec_pref_types,
                    'budget_min': st.session_state.rec_pref_budget_min or None,
                    'budget_max': st.session_state.rec_pref_budget_max or None,
                    'radius_km': st.session_state.rec_pref_radius})
                save(prefs)
                st.session_state._rec_pref_saved = True
                st.rerun()
            except (ValuationAPIError, OSError, RuntimeError, ValueError) as error:
                st.error(literal_text(str(error)))
