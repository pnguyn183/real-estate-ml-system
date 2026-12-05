"""Streamlit interface for the separately authenticated ML prediction API."""

from collections.abc import Mapping
from datetime import datetime, timezone
import math

import streamlit as st

import homenest.valuation.ml.client as ml_api
from homenest.valuation.ml.gateway import DIRECTIONS as MODEL_DIRECTIONS, LEGAL_STATUSES as MODEL_LEGAL, explanation_vi


PROPERTY_TYPES = {
    'apartment': 'Căn hộ',
    'house': 'Nhà phố',
    'land': 'Đất nền',
    'villa_townhouse': 'Biệt thự / nhà liền kề',
    'shophouse': 'Nhà phố thương mại',
}
# The exported model was fitted on sale listings only; the serving API rejects "rent".
TRANSACTIONS = {'sell': 'Mua bán'}
DIRECTIONS = {
    'north': 'Bắc', 'south': 'Nam', 'east': 'Đông', 'west': 'Tây',
    'northeast': 'Đông Bắc', 'northwest': 'Tây Bắc',
    'southeast': 'Đông Nam', 'southwest': 'Tây Nam',
}
LEGAL_STATUSES = {
    'redbook': 'Sổ đỏ', 'pinkbook': 'Sổ hồng',
    'contract': 'Hợp đồng mua bán', 'waiting': 'Đang chờ sổ',
}
PROVINCES = {
    'ha-noi': ('Hà Nội', {
        'ba-dinh': 'Ba Đình', 'cau-giay': 'Cầu Giấy', 'dong-da': 'Đống Đa',
        'ha-dong': 'Hà Đông', 'hai-ba-trung': 'Hai Bà Trưng',
        'hoan-kiem': 'Hoàn Kiếm', 'hoang-mai': 'Hoàng Mai',
        'long-bien': 'Long Biên', 'nam-tu-liem': 'Nam Từ Liêm',
        'tay-ho': 'Tây Hồ', 'thanh-xuan': 'Thanh Xuân',
    }),
    'ho-chi-minh': ('TP. Hồ Chí Minh', {
        'quan-1': 'Quận 1', 'quan-3': 'Quận 3', 'quan-7': 'Quận 7',
        'binh-thanh': 'Bình Thạnh', 'binh-tan': 'Bình Tân', 'go-vap': 'Gò Vấp',
        'phu-nhuan': 'Phú Nhuận', 'tan-binh': 'Tân Bình',
        'tan-phu': 'Tân Phú', 'thu-duc': 'Thủ Đức',
    }),
    'da-nang': ('Đà Nẵng', {
        'cam-le': 'Cẩm Lệ', 'hai-chau': 'Hải Châu', 'lien-chieu': 'Liên Chiểu',
        'ngu-hanh-son': 'Ngũ Hành Sơn', 'son-tra': 'Sơn Trà', 'thanh-khe': 'Thanh Khê',
    }),
    'binh-duong': ('Bình Dương', {
        'ben-cat': 'Bến Cát', 'di-an': 'Dĩ An', 'tan-uyen': 'Tân Uyên',
        'thu-dau-mot': 'Thủ Dầu Một', 'thuan-an': 'Thuận An',
    }),
    'dong-nai': ('Đồng Nai', {
        'bien-hoa': 'Biên Hòa', 'long-thanh': 'Long Thành',
        'nhon-trach': 'Nhơn Trạch', 'trang-bom': 'Trảng Bom',
    }),
    'khanh-hoa': ('Khánh Hòa', {
        'cam-ranh': 'Cam Ranh', 'dien-khanh': 'Diên Khánh', 'nha-trang': 'Nha Trang',
    }),
    'ba-ria-vung-tau': ('Bà Rịa - Vũng Tàu', {
        'ba-ria': 'Bà Rịa', 'long-dien': 'Long Điền',
        'phu-my': 'Phú Mỹ', 'vung-tau': 'Vũng Tàu',
    }),
}
ROLES = ('user', 'manager', 'admin')
ROLE_LABELS = {'user': 'Người dùng', 'manager': 'Quản lý', 'admin': 'Quản trị viên'}


def _money(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return 'Chưa xác định'
    return f'{value:,.0f}'.replace(',', '.') + ' ₫'


def _date(value):
    if not isinstance(value, str):
        return 'Chưa xác định'
    try:
        moment = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return value
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone().strftime('%d/%m/%Y · %H:%M')


def _render_health():
    try:
        status = ml_api.health()
    except ml_api.MLPredictionAPIError as error:
        st.warning(str(error), icon=':material/cloud_off:')
        return None
    api_state = ('Đã kết nối' if status.get('status') in {'ready', 'initializing'}
                 else 'Cần kiểm tra')
    model_state = ('Sẵn sàng' if status.get('status') == 'ready' else
                   'Chưa có artifact' if status.get('model_exists') is not True else
                   'Lỗi tải mô hình')
    columns = st.columns(2)
    columns[0].metric('Dịch vụ ML', api_state)
    columns[1].metric('Mô hình', model_state)
    if status.get('model_exists') is not True:
        st.info('API đang chạy nhưng chưa có artifact mô hình hợp lệ. Dự đoán sẽ khả dụng sau khi huấn luyện.')
    elif status.get('status') != 'ready':
        st.error('API chưa tải được mô hình. Hãy kiểm tra log dịch vụ ML trước khi dự đoán.')
    return status


def _render_auth_form():
    st.info('Đăng nhập bằng tài khoản của dịch vụ ML. Tài khoản và quyền này tách biệt với HomeNest.')
    mode = st.radio('Tài khoản mô hình', ['Đăng nhập', 'Tạo tài khoản'],
                    horizontal=True, key='ml_prediction_auth_mode')
    with st.form('ml_prediction_auth_form'):
        full_name = ''
        if mode == 'Tạo tài khoản':
            full_name = st.text_input('Họ và tên', max_chars=120, key='ml_prediction_full_name')
        email = st.text_input('Email tài khoản ML', max_chars=254, key='ml_prediction_email')
        password = st.text_input('Mật khẩu', type='password', max_chars=128,
                                 key='ml_prediction_password')
        submitted = st.form_submit_button('Tạo tài khoản' if mode == 'Tạo tài khoản' else 'Đăng nhập',
                                          type='primary', width='stretch')
    if not submitted:
        return None, None
    try:
        auth = (ml_api.register_account(email, password, full_name) if mode == 'Tạo tài khoản'
                else ml_api.login_account(email, password))
    except ml_api.MLPredictionAPIError as error:
        st.error(str(error), icon=':material/error:')
        return None, None
    token, user = auth.get('access_token'), auth.get('user')
    if not isinstance(token, str) or not token or not isinstance(user, Mapping):
        st.error('Dịch vụ ML không trả về phiên đăng nhập hợp lệ.')
        return None, None
    st.session_state.ml_prediction_token = token
    st.session_state.ml_prediction_result = None
    st.success('Đã đăng nhập vào dịch vụ ML.')
    return token, user


def _render_model_info(token, user):
    if user.get('role') not in {'manager', 'admin'}:
        return
    with st.expander('Thông tin mô hình ML', icon=':material/model_training:'):
        try:
            info = ml_api.model_info(token)
        except ml_api.MLPredictionAPIError as error:
            st.warning(str(error))
            return
        st.caption('Thông tin mô hình được đọc từ API ML; đường dẫn artifact nội bộ không hiển thị.')
        if info.get('version'):
            st.text('Phiên bản: ' + str(info['version']))
        if info.get('training_sample_count') is not None:
            st.metric('Mẫu huấn luyện', info['training_sample_count'])
        if info.get('last_update'):
            st.caption('Cập nhật: ' + _date(info['last_update']))
        metrics = info.get('model_metrics')
        if isinstance(metrics, Mapping):
            metric_labels = (
                ('r2', 'R²'), ('mae_vnd', 'MAE'), ('rmse_vnd', 'RMSE'),
                ('median_absolute_percentage_error', 'MdAPE'),
            )
            values = [(label, metrics[key]) for key, label in metric_labels
                      if isinstance(metrics.get(key), (int, float))
                      and not isinstance(metrics.get(key), bool)
                      and math.isfinite(metrics[key])]
            for label, value in values:
                formatted = f'{value:.3f}' if label == 'R²' else (
                    f'{value * 100:.1f}%' if label == 'MdAPE' else _money(value))
                st.text(f'{label}: {formatted}')


def _render_prediction_form(token):
    province_options = list(PROVINCES)
    province = st.session_state.get('ml_prediction_province', 'ha-noi')
    if province not in PROVINCES:
        province = 'ha-noi'
        st.session_state.ml_prediction_province = province
    districts = PROVINCES[province][1]
    if st.session_state.get('ml_prediction_district') not in districts:
        st.session_state.ml_prediction_district = next(iter(districts))

    with st.form('ml_prediction_form'):
        st.caption('Kết quả là dự đoán của mô hình đã huấn luyện, khác với giá tham khảo từ tin so sánh HomeNest.')
        left, right = st.columns(2)
        area = left.number_input('Diện tích (m²)', min_value=0.1, value=90.0, step=1.0,
                                 key='ml_prediction_area')
        bedrooms = right.number_input('Phòng ngủ', min_value=0, value=2, step=1,
                                      key='ml_prediction_bedrooms')
        left, right = st.columns(2)
        bathrooms = left.number_input('Phòng tắm', min_value=0, value=2, step=1,
                                      key='ml_prediction_bathrooms')
        floors = right.number_input('Số tầng', min_value=0, value=1, step=1,
                                    key='ml_prediction_floors')
        left, right = st.columns(2)
        frontage = left.number_input('Chiều rộng mặt tiền (m)', min_value=0.0, value=None, step=0.1,
                                     key='ml_prediction_frontage')
        road_width = right.number_input('Chiều rộng đường (m)', min_value=0.0, value=None, step=0.1,
                                        key='ml_prediction_road_width')
        left, right = st.columns(2)
        property_type = left.selectbox('Loại bất động sản', list(PROPERTY_TYPES),
            format_func=PROPERTY_TYPES.get, key='ml_prediction_property_type')
        listing_type = right.selectbox('Nhu cầu', list(TRANSACTIONS),
            format_func=TRANSACTIONS.get, key='ml_prediction_listing_type')
        left, right = st.columns(2)
        direction = left.selectbox('Hướng nhà', ['', *DIRECTIONS],
            format_func=lambda value: DIRECTIONS.get(value, 'Chưa xác định'),
            key='ml_prediction_direction')
        legal = right.selectbox('Hồ sơ pháp lý', ['', *LEGAL_STATUSES],
            format_func=lambda value: LEGAL_STATUSES.get(value, 'Chưa xác định'),
            key='ml_prediction_legal')
        left, right = st.columns(2)
        province = left.selectbox('Tỉnh / thành phố', province_options,
            format_func=lambda value: PROVINCES[value][0], key='ml_prediction_province')
        districts = PROVINCES[province][1]
        district_key = st.session_state.get('ml_prediction_district')
        if district_key not in districts:
            district_key = next(iter(districts))
            st.session_state.ml_prediction_district = district_key
        district = right.selectbox('Quận / huyện', list(districts),
            format_func=districts.get, key='ml_prediction_district')
        description = st.text_area('Mô tả bổ sung', max_chars=2000,
                                   key='ml_prediction_description')
        st.caption('Model chỉ được huấn luyện trên giá bán; chưa hỗ trợ ước tính giá thuê.')
        submitted = st.form_submit_button('Phân tích bằng mô hình ML',
                                          type='primary', width='stretch')
    if submitted:
        features = {
            'area_m2': area, 'bedroom_count': bedrooms, 'bathroom_count': bathrooms,
            'floor_count': floors, 'front_width_m': frontage, 'road_width_m': road_width,
            'property_type': property_type, 'listing_type': listing_type,
            # Sent in the Vietnamese labels the model was trained on.
            'direction': MODEL_DIRECTIONS.get(direction), 'legal': MODEL_LEGAL.get(legal),
            'province_slug': province, 'district_slug': district,
            'description': description or None,
        }
        st.session_state.pop('ml_prediction_result', None)
        try:
            st.session_state.ml_prediction_result = ml_api.predict_price(features, token)
        except ml_api.MLPredictionAPIError as error:
            st.error(str(error), icon=':material/error:')
    result = st.session_state.get('ml_prediction_result')
    if isinstance(result, Mapping):
        _render_prediction_result(result)


def _render_prediction_result(result):
    price = result.get('predicted_price_vnd')
    if isinstance(price, (int, float)) and not isinstance(price, bool) and math.isfinite(price):
        st.metric('Giá dự đoán bằng mô hình ML', _money(price))
    columns = st.columns(4)
    columns[0].metric('Đơn giá / m²', _money(result.get('price_per_m2_vnd')))
    confidence = result.get('confidence_score')
    confidence_label = (f'{confidence:.0%}' if isinstance(confidence, (int, float))
                        and not isinstance(confidence, bool) and math.isfinite(confidence)
                        else 'Chưa xác định')
    columns[1].metric('Điểm tham khảo mô hình', confidence_label)
    quality = result.get('feature_quality_score')
    quality_label = (f'{quality:.0%}' if isinstance(quality, (int, float))
                     and not isinstance(quality, bool) and math.isfinite(quality)
                     else 'Chưa xác định')
    columns[2].metric('Độ đầy đủ dữ liệu đầu vào', quality_label)
    latency = result.get('latency_ms')
    columns[3].metric('Thời gian xử lý',
        f'{latency:.1f} ms' if isinstance(latency, (int, float))
        and not isinstance(latency, bool) and math.isfinite(latency) else 'Chưa xác định')
    low, high = result.get('confidence_low_vnd'), result.get('confidence_high_vnd')
    if all(isinstance(value, (int, float)) and not isinstance(value, bool)
           and math.isfinite(value) for value in (low, high)):
        st.info(f'Khoảng giá tham khảo: {_money(low)} – {_money(high)}')
    explanations = result.get('explanations')
    if isinstance(explanations, list) and explanations:
        with st.expander('Căn cứ phân tích'):
            for explanation in explanations:
                if text := explanation_vi(explanation):
                    st.write(text)
    if result.get('prediction_date'):
        st.caption('Dự đoán lúc: ' + _date(result['prediction_date']))
    if result.get('model_version'):
        st.caption('Phiên bản model: ' + str(result['model_version']))
    st.caption('Điểm mô hình không phải xác suất đúng; dải residual chưa được hiệu chỉnh thành khoảng tin cậy.')
    st.caption('Kết quả phụ thuộc dữ liệu và artifact mô hình; không phải chứng thư thẩm định.')


def _render_admin_users(token, current_user):
    if current_user.get('role') != 'admin':
        return
    with st.expander('Quản lý tài khoản ML', icon=':material/manage_accounts:'):
        refresh = st.button('Làm mới danh sách', key='ml_prediction_users_refresh')
        if refresh or 'ml_prediction_users' not in st.session_state:
            try:
                st.session_state.ml_prediction_users = ml_api.list_users(token)
            except ml_api.MLPredictionAPIError as error:
                st.error(str(error))
                return
        users = st.session_state.get('ml_prediction_users', [])
        if not users:
            st.info('Chưa có tài khoản ML.')
            return
        for user in users:
            if not isinstance(user, Mapping) or not isinstance(user.get('id'), str):
                continue
            user_id = user['id']
            self_account = user_id == current_user.get('id')
            st.markdown(f"**{user.get('full_name') or user.get('email', 'Tài khoản')}**")
            st.caption(f"{user.get('email', '')} · "
                       f"{'Đang hoạt động' if user.get('is_active') else 'Đã vô hiệu hóa'}")
            role_key = f'ml_prediction_role_{user_id}'
            active_key = f'ml_prediction_active_{user_id}'
            if st.session_state.get(role_key) not in ROLES:
                st.session_state[role_key] = user.get('role') if user.get('role') in ROLES else 'user'
            if type(st.session_state.get(active_key)) is not bool:
                st.session_state[active_key] = bool(user.get('is_active'))
            with st.form(f'ml_prediction_user_form_{user_id}'):
                left, right = st.columns(2)
                role = left.selectbox('Vai trò ML', ROLES, format_func=ROLE_LABELS.get,
                                      key=role_key, disabled=self_account)
                active = right.checkbox('Đang hoạt động', key=active_key, disabled=self_account)
                submitted = st.form_submit_button('Lưu thay đổi', disabled=self_account)
            if submitted:
                errors = []
                changed = False
                if role != user.get('role'):
                    try:
                        ml_api.update_user_role(user_id, role, token)
                        changed = True
                    except ml_api.MLPredictionAPIError as error:
                        errors.append(str(error))
                if active != bool(user.get('is_active')):
                    try:
                        ml_api.update_user_status(user_id, active, token)
                        changed = True
                    except ml_api.MLPredictionAPIError as error:
                        errors.append(str(error))
                try:
                    st.session_state.ml_prediction_users = ml_api.list_users(token)
                except ml_api.MLPredictionAPIError as error:
                    errors.append(str(error))
                if errors:
                    st.error('Không hoàn tất đầy đủ thay đổi: ' + ' '.join(errors))
                elif changed:
                    st.success('Đã cập nhật tài khoản ML.')
                else:
                    st.info('Không có thay đổi.')
                st.rerun()


def render_ml_prediction():
    """Render the ML predictor inside HomeNest's existing valuation page."""
    st.subheader('Dự đoán bằng mô hình ML', anchor=False)
    st.caption('Dùng mô hình đã huấn luyện trên dữ liệu pipeline. Đây không phải giá tham khảo '
               'từ tin chào bán HomeNest.')
    status = _render_health()
    token = st.session_state.get('ml_prediction_token')
    user = None
    if isinstance(token, str) and token:
        try:
            user = ml_api.current_user(token)
        except ml_api.MLPredictionAPIError as error:
            st.session_state.pop('ml_prediction_token', None)
            st.session_state.pop('ml_prediction_result', None)
            token = None
            if error.status_code in {401, 403}:
                st.warning('Phiên ML không còn hiệu lực. Vui lòng đăng nhập lại.')
            else:
                st.error(str(error))
                return
    if not isinstance(user, Mapping):
        token, user = _render_auth_form()
    if not isinstance(user, Mapping) or not token:
        return

    st.caption(f"Đang dùng tài khoản ML · {user.get('email', '')} · "
               f"{ROLE_LABELS.get(user.get('role'), 'Vai trò chưa xác định')}")
    if st.button('Đăng xuất khỏi tài khoản ML', key='ml_prediction_logout',
                 icon=':material/logout:'):
        st.session_state.pop('ml_prediction_token', None)
        st.session_state.pop('ml_prediction_result', None)
        st.session_state.pop('ml_prediction_users', None)
        st.rerun()

    if status is not None and status.get('status') == 'ready':
        _render_prediction_form(token)
    _render_model_info(token, user)
    _render_admin_users(token, user)
