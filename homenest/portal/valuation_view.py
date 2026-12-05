"""Independent user valuation over HomeNest's existing evidence-based engines."""
from uuid import uuid4

import streamlit as st

from homenest.integrations.api_client import ValuationAPIError
from homenest.portal import client
from homenest.portal.repositories.store import PortalError
from homenest.portal.services.catalog import public_catalog, demo_catalog_enabled
from homenest.portal.services.valuation import normalize_subject, checked_result, INSUFFICIENT_MESSAGE
from homenest.portal.services.valuation_handoff import listing_draft
from homenest.portal.valuation_history_view import render_snapshot
from homenest.portal.ui import flash
from homenest.listings.listing_address import (is_current_address_record, primary_address, province_options,
                             resolve_province, resolve_ward, wards_for_province)
from homenest.valuation.micro_location_engine import FEATURE_SPECS, TYPE_VALUES
from homenest.valuation.micro_location_view import VALUE_LABELS


def _province_changed():
    st.session_state.cp_value_ward_code = None


def _seed_subject():
    seeded = st.session_state.pop('_cp_value_subject', None)
    if seeded is None:
        return
    st.session_state.pop('_cp_valuation_preview', None)
    st.session_state.pop('_cp_valuation_error', None)
    st.session_state.cp_value_listing = seeded.get('listing_id')
    for field in ('location', 'title', 'street', 'house_number', 'apartment_number'):
        st.session_state['cp_value_' + field] = seeded.get(field) or ''
    st.session_state.cp_value_type = seeded.get('type') if seeded.get('type') in TYPE_VALUES else TYPE_VALUES[0]
    st.session_state.cp_value_area = float(seeded.get('area') or 0)
    st.session_state.cp_value_mode = st.session_state.pop('_cp_value_mode', 'micro')
    st.session_state.cp_value_transaction = seeded.get('status') or ('Cho thuê' if seeded.get('transaction') == 'rent' else 'Bán')
    st.session_state.cp_value_period = seeded.get('rental_period') or 'month'
    province = resolve_province(seeded.get('province_code') or seeded.get('province'))
    ward = resolve_ward(province.code, seeded.get('ward_code') or seeded.get('ward')) if province else None
    st.session_state.cp_value_province_code = province.code if province else None
    st.session_state.cp_value_ward_code = ward.code if ward else None
    for field in FEATURE_SPECS:
        st.session_state['cp_value_feature_' + field] = (seeded.get('micro_features') or {}).get(field)
    # Model-only facts, so "Định giá lại" from history keeps what the member entered.
    for field, cast in (('bedrooms', int), ('bathrooms', int), ('floors', int), ('frontage', float),
                        ('road_width', float), ('direction', None), ('legal', None), ('property_subtype', None)):
        value = seeded.get(field)
        if field in {'direction', 'legal', 'property_subtype'}:
            from homenest.valuation.ml.gateway import DIRECTIONS, LEGAL_STATUSES, PROPERTY_SUBTYPES
            choices = {'direction': DIRECTIONS, 'legal': LEGAL_STATUSES, 'property_subtype': PROPERTY_SUBTYPES}[field]
            labels = {label.casefold(): code for code, label in choices.items()}
            value = value if value in choices else labels.get(str(value).casefold()) if value else None
        try:
            st.session_state['cp_value_ml_' + field] = cast(value) if cast and value is not None else value
        except (TypeError, ValueError):
            st.session_state['cp_value_ml_' + field] = None
    st.session_state.cp_value_ml_description = seeded.get('description') or ''


def _features(kind):
    apartment = {'project_id', 'building_id', 'floor', 'orientation', 'view', 'noise_level', 'furnishing', 'internal_amenity_distance_m'}
    land = {'access_type', 'alley_width_m', 'alley_depth_m', 'main_road_distance_m', 'car_access', 'road_surface', 'terrain', 'flood_risk'}
    features = {}
    with st.expander('Đặc điểm vị trí · tùy chọn'):
        st.caption('Chỉ nhập điều bạn biết. Dữ kiện tự khai chỉ được dùng khi có mẫu xác minh hoặc model phù hợp; không áp hệ số tăng/giảm cố định.')
        for field, spec in FEATURE_SPECS.items():
            if field not in (apartment if kind == 'Căn hộ' else land):
                continue
            key = 'cp_value_feature_' + field
            if spec['type'] == 'choice':
                value = st.selectbox(spec['label'], [None, *spec['options']],
                    format_func=lambda v: 'Chưa biết' if v is None else VALUE_LABELS.get(v, v), key=key, persist_state='session')
            elif spec['type'] in {'number', 'integer'}:
                integer = spec['type'] == 'integer'
                cast = int if integer else float
                value = st.number_input(spec['label'], min_value=cast(spec['min']), max_value=cast(spec['max']),
                    value=None, step=1 if integer else 0.5, key=key, persist_state='session')
            elif spec['type'] == 'boolean':
                value = st.selectbox(spec['label'], [None, True, False],
                    format_func=lambda v: 'Chưa biết' if v is None else 'Có' if v else 'Không', key=key, persist_state='session')
            else:
                value = st.text_input(spec['label'], max_chars=spec['max_length'], key=key, persist_state='session') or None
            if value is not None:
                features[field] = value
    return features


METHOD_LABELS = {'ml': 'Model ML xuất ngày 20/11/2026 (tham khảo)',
                 'micro': 'Đối chiếu giá tin rao cùng khu vực (khuyên dùng)',
                 'basic': 'Trung vị tin chào bán cùng khu vực (dữ liệu cũ)'}


def _method():
    # Comparables from real listings come first: on crawled listings they were far closer
    # to asking prices than the exported ML model (see model_report.ml_vs_market).
    modes = ['micro', 'basic'] if demo_catalog_enabled() else ['micro', 'basic', 'ml']
    if st.session_state.get('cp_value_mode') not in (None, *modes):
        st.session_state.cp_value_mode = modes[0]
    return st.selectbox('Phương pháp', modes, format_func=METHOD_LABELS.get,
                        key='cp_value_mode', persist_state='session')


def _ml_status():
    """API / model / latency, like the stat cards above the reference prediction form."""
    import homenest.valuation.ml.client as ml_api
    try:
        status = ml_api.ready()
        api, model = 'Sẵn sàng', ('Có sẵn' if status.get('model_exists') else 'Đang chờ')
    except ml_api.MLPredictionAPIError:
        api, model = 'Ngoại tuyến', 'Đang chờ'
    preview = st.session_state.get('_cp_valuation_preview') or {}
    result = preview.get('result') or {}
    latency = result.get('latency_ms') if result.get('method') == 'export-price-model' else None
    with st.container(horizontal=True, key='hn-ml-status'):
        st.metric('Dịch vụ ML', api, border=True)
        st.metric('Model', model, border=True)
        st.metric('Độ trễ', '—' if not isinstance(latency, (int, float)) else f'{latency:.0f} ms', border=True)


def _ml_form():
    """Model inputs in the order and with the choices of the reference prediction form."""
    from homenest.valuation.ml.gateway import DIRECTIONS, LEGAL_STATUSES, PROPERTY_SUBTYPES, inputs_for_type
    from homenest.valuation.ml.legacy_location import legacy_location
    kinds = [kind for kind in TYPE_VALUES if kind != 'Khác']
    if st.session_state.get('cp_value_type') not in kinds:
        st.session_state.cp_value_type = kinds[0]
    if st.session_state.get('cp_value_transaction') != 'Bán':
        st.session_state.cp_value_transaction = 'Bán'
    kind = st.session_state.cp_value_type
    fields = inputs_for_type(kind)
    provinces = {unit.code: unit.name for unit in province_options()}
    province_code = st.session_state.get('cp_value_province_code')
    wards = {unit.code: unit.name for unit in wards_for_province(province_code)}
    if st.session_state.get('cp_value_ward_code') not in wards:
        st.session_state.cp_value_ward_code = None
    subject = {}

    def number(field, label, integer):
        def render(slot):
            value = slot.number_input(label, min_value=0 if integer else 0.1, max_value=100 if integer else 1000.0,
                value=None, step=1 if integer else 0.5, key='cp_value_ml_' + field, persist_state='session')
            if value is not None:
                subject[field] = value
        return render

    def choice(field, label, choices):
        def render(slot):
            value = slot.selectbox(label, [None, *choices], format_func=lambda v: 'Chưa xác định' if v is None else choices[v],
                key='cp_value_ml_' + field, persist_state='session')
            if value:
                subject[field] = value
        return render

    cells = [lambda slot: slot.number_input('Diện tích (m²) *', min_value=0.0, max_value=1e9, step=1.0,
                key='cp_value_area', persist_state='session',
                help='Diện tích đất hoặc sử dụng/sàn, không cộng hai loại diện tích.')]
    cells += [number(field, label, integer) for field, label, integer in (
        ('bedrooms', 'Phòng ngủ', True), ('bathrooms', 'Phòng tắm', True), ('floors', 'Số tầng', True),
        ('frontage', 'Chiều rộng mặt tiền (m)', False), ('road_width', 'Chiều rộng đường trước nhà (m)', False))
        if field in fields]
    cells.append(lambda slot: slot.selectbox('Loại bất động sản *', kinds, key='cp_value_type', persist_state='session'))
    cells.append(lambda slot: slot.selectbox('Nhu cầu', ['Bán'], key='cp_value_transaction', persist_state='session',
                                             help='Model chỉ được huấn luyện trên giá bán.'))
    if kind == 'Nhà phố':
        cells.append(lambda slot: subject.update(property_subtype=slot.selectbox('Phân loại nhà phố', [None, *PROPERTY_SUBTYPES],
            format_func=lambda v: 'Nhà phố thường' if v is None else PROPERTY_SUBTYPES[v],
            key='cp_value_ml_property_subtype', persist_state='session')))
        cells.append(None)
    cells += [choice('direction', 'Hướng nhà', DIRECTIONS), choice('legal', 'Hồ sơ pháp lý', LEGAL_STATUSES)]
    cells.append(lambda slot: slot.selectbox('Tỉnh/thành phố *', list(provinces), index=None, format_func=provinces.get,
        key='cp_value_province_code', on_change=_province_changed, persist_state='session'))
    cells.append(lambda slot: slot.selectbox('Phường/xã *', list(wards), index=None, format_func=wards.get,
        disabled=not province_code, key='cp_value_ward_code', persist_state='session'))
    for index in range(0, len(cells), 2):
        columns = st.columns(2)
        for slot, cell in zip(columns, cells[index:index + 2]):
            if cell is not None:
                cell(slot)
    if subject.get('property_subtype') is None:
        subject.pop('property_subtype', None)
    ward_code = st.session_state.get('cp_value_ward_code')
    legacy = legacy_location(ward_code) if ward_code else None
    if legacy:
        st.caption(f"Quận/huyện dùng cho model (địa giới cũ): {legacy['legacy_district']}, {legacy['legacy_province']}"
                   + ('' if legacy['model_knows_district'] else ' · model chưa học quận/huyện này'))
    elif ward_code:
        st.caption('Chưa có bảng quy đổi phường/xã này sang quận/huyện cũ; model chỉ phân biệt theo tỉnh/thành.')
    description = st.text_area('Mô tả bổ sung', max_chars=3000, key='cp_value_ml_description', persist_state='session',
                               placeholder='Ví dụ: hẻm xe hơi, nội thất đầy đủ, sổ hồng riêng…')
    if description:
        subject['description'] = description
    if kind == 'Căn hộ':
        st.caption('Căn hộ không dùng mặt tiền và độ rộng đường.')
    elif kind == 'Đất nền':
        st.caption('Đất nền không dùng số phòng và số tầng.')
    with st.expander('Địa chỉ chi tiết · tùy chọn'):
        street = st.text_input('Tên đường hoặc khu vực', max_chars=200, key='cp_value_street', persist_state='session')
        st.text_input('Số nhà / lô / thửa', max_chars=60, key='cp_value_house_number', persist_state='session')
        if kind == 'Căn hộ':
            st.text_input('Số căn / phòng', max_chars=60, key='cp_value_apartment_number', persist_state='session')
        location = st.text_input('Khu vực đối chiếu', max_chars=200, key='cp_value_location', persist_state='session',
            help='Chỉ dùng khi chưa chọn tỉnh/thành và phường/xã.')
        title = st.text_input('Tên tài sản', max_chars=200, key='cp_value_title', persist_state='session')
    st.caption('Trường chưa biết được để trống để model xử lý; không dùng giá chào làm đặc trưng dự đoán.')
    subject.update({'type': kind, 'area': st.session_state.get('cp_value_area'), 'status': 'Bán', 'transaction': 'sale',
                    'location': location, 'title': title, 'province': provinces.get(province_code, ''),
                    'ward': wards.get(ward_code, ''), 'street': street,
                    'house_number': st.session_state.get('cp_value_house_number', '')})
    if province_code:
        subject['province_code'] = province_code
    if ward_code:
        subject['ward_code'] = ward_code
    if kind == 'Căn hộ':
        subject['apartment_number'] = st.session_state.get('cp_value_apartment_number', '')
    return subject


def _inputs():
    mode = _method()
    if mode == 'ml':
        return _ml_form(), mode
    kind = st.selectbox('Loại bất động sản *', TYPE_VALUES, key='cp_value_type', persist_state='session')
    area = st.number_input('Diện tích định giá (m²) *', min_value=0.0, max_value=1e9, step=1.0,
        key='cp_value_area', persist_state='session', help='Dùng cùng cơ sở diện tích với tin so sánh: diện tích đất hoặc sử dụng/sàn. Không cộng hai loại diện tích.')
    provinces = {unit.code: unit.name for unit in province_options()}
    province_code = st.selectbox('Tỉnh/thành phố', list(provinces), index=None, format_func=provinces.get,
        key='cp_value_province_code', on_change=_province_changed, persist_state='session')
    wards = {unit.code: unit.name for unit in wards_for_province(province_code)}
    if st.session_state.get('cp_value_ward_code') not in wards:
        st.session_state.cp_value_ward_code = None
    ward_code = st.selectbox('Phường/xã', list(wards), index=None, format_func=wards.get,
        disabled=not province_code, key='cp_value_ward_code', persist_state='session')
    street = st.text_input('Tên đường hoặc khu vực', max_chars=200, key='cp_value_street', persist_state='session')
    with st.expander('Địa chỉ chi tiết hoặc khu vực đối chiếu khác'):
        st.text_input('Số nhà / lô / thửa · tùy chọn', max_chars=60, key='cp_value_house_number', persist_state='session')
        if kind == 'Căn hộ':
            st.text_input('Số căn / phòng · tùy chọn', max_chars=60, key='cp_value_apartment_number', persist_state='session')
        location = st.text_input('Khu vực đối chiếu', max_chars=200, key='cp_value_location', persist_state='session',
            help='Dùng tên khu vực đầy đủ khớp tin cũ nếu chưa chọn tỉnh/thành và phường/xã. Không đối chiếu chỉ theo tên đường.')
        title = st.text_input('Tên tài sản · tùy chọn', max_chars=200, key='cp_value_title', persist_state='session')
    with st.expander('Tùy chọn giao dịch'):
        transaction = st.selectbox('Nhu cầu tài sản', ['Bán', 'Cho thuê'], key='cp_value_transaction', persist_state='session')
        period = st.selectbox('Kỳ thuê', ['month', 'day', 'year'], format_func={'month': 'Tháng', 'day': 'Ngày', 'year': 'Năm'}.get,
            key='cp_value_period', persist_state='session') if transaction == 'Cho thuê' else None
    subject = {'type': kind, 'area': area, 'status': transaction,
        'transaction': 'rent' if transaction == 'Cho thuê' else 'sale', 'location': location, 'title': title,
        'province': provinces.get(province_code, ''), 'ward': wards.get(ward_code, ''), 'street': street,
        'house_number': st.session_state.get('cp_value_house_number', '')}
    if province_code:
        subject['province_code'] = province_code
    if ward_code:
        subject['ward_code'] = ward_code
    if kind == 'Căn hộ':
        subject['apartment_number'] = st.session_state.get('cp_value_apartment_number', '')
    if period:
        subject['rental_period'] = period
    if mode == 'micro':
        subject['micro_features'] = _features(kind)
    else:
        st.caption('Phương pháp cơ bản chỉ dùng khu vực, loại tài sản và diện tích; chưa kiểm tra độ mới hay điều chỉnh vị trí vi mô.')
    return subject, mode


def start_listing(snapshot, ui):
    st.session_state._cp_listing_draft = listing_draft(snapshot['subject'])
    ui.navigate('editor')


def _request_preview(mode, subject):
    with st.spinner('Đang kiểm tra dữ liệu, phạm vi và các mẫu định giá…'):
        response = client.post('/valuation-previews', {'mode': mode, 'subject': subject})
    preview = response.get('preview')
    if (not isinstance(preview, dict) or not isinstance(preview.get('result'), dict)
            or not isinstance(preview.get('subject'), dict) or not isinstance(preview.get('id'), str)):
        raise ValuationAPIError(INSUFFICIENT_MESSAGE)
    canonical = normalize_subject(preview['subject'])
    checked_result(preview['result'], canonical['area'])
    return preview


def _compare_methods(subject):
    """Same subject through every engine. A failure here never hides the main result."""
    payload = {key: value for key, value in subject.items() if key != 'district_mapping_status'}
    try:
        with st.spinner('Đang đối chiếu với các phương pháp khác…'):
            return client.post('/valuation-methods', {'subject': payload}).get('methods') or {}
    except (ValuationAPIError, PortalError):
        return {}


def _render_comparison_section(records, preview):
    from homenest.valuation.ml.panels import (render_method_comparison, render_ml_detail,
                                                 render_model_quality, render_price_distribution)
    result, subject = preview['result'], preview['subject']
    st.subheader('3. Đối chiếu và độ tin cậy', anchor=False)
    left, right = st.columns([1.15, 0.85], gap='large')
    with left:
        outcomes = st.session_state.get('_cp_method_outcomes') or {}
        if outcomes:
            render_method_comparison(outcomes)
        unit = result.get('unit_price_vnd_m2', result.get('unit_price'))
        if subject.get('transaction') != 'rent' and subject.get('status') != 'Cho thuê':
            render_price_distribution(public_catalog(records), subject, unit)
    with right:
        if result.get('method') == 'export-price-model':
            render_ml_detail(result, subject)
        render_model_quality(compact=result.get('method') != 'export-price-model')


def render_valuation(records, ui):
    ui.heading('Định giá bất động sản', 'Nhập vài thông tin cơ bản để biết căn nhà của bạn đáng giá bao nhiêu. Không cần đăng tin.', 'query_stats')
    if '_cp_value_subject' in st.session_state:
        st.session_state.cp_valuation_tool = 'Định giá và lưu'
    elif st.session_state.get('_open_batch_from_services'):
        st.session_state.cp_valuation_tool = 'Phân tích hiện có'
    tool = st.segmented_control('Công cụ định giá', ['Định giá và lưu', 'Phân tích hiện có', 'Đối chiếu vị trí vi mô'],
        default='Định giá và lưu', key='cp_valuation_tool', persist_state='session')
    if tool == 'Phân tích hiện có':
        from homenest.valuation.valuation import render_valuation as existing_valuation
        existing_valuation([row for row in public_catalog(records) if row.get('status') == 'Bán'])
        return
    if tool == 'Đối chiếu vị trí vi mô':
        from homenest.valuation.micro_location_view import render_micro_location
        render_micro_location(public_catalog(records))
        return
    _seed_subject()
    # Filled after the result panel so the latency card shows the prediction made in this run.
    status_slot = st.container()
    inputs, results = st.columns([1, 1], gap='large')
    with inputs, st.container(border=True):
        st.subheader('1. Thông tin bất động sản', anchor=False)
        st.caption('Nhập diện tích và tỉnh/thành + phường/xã, hoặc khu vực đối chiếu. Các đặc điểm khác là tùy chọn.')
        catalog = {row['id']: row for row in public_catalog(records)}
        if st.session_state.get('cp_value_listing') not in (None, *catalog):
            st.session_state.cp_value_listing = None
        selected = st.selectbox('Tin công khai hoặc tài sản tự nhập', [None, *catalog],
            format_func=lambda v: 'Nhập thông tin tài sản' if v is None else f"#{v} · {catalog[v].get('title', '')}",
            key='cp_value_listing', persist_state='session')
        if selected is None:
            subject, mode = _inputs()
        else:
            current_address = is_current_address_record(catalog[selected])
            st.text(primary_address(catalog[selected]))
            if not current_address:
                st.warning('Tin chưa xác minh địa chỉ hành chính mới. Hãy cập nhật tin trước khi dùng làm tài sản định giá.')
            st.caption('Thông tin lấy từ tin công khai trên server; không dùng chính tin đó làm mẫu giá.')
            modes = ['micro', 'basic'] if demo_catalog_enabled() else ['micro', 'basic', 'ml']
            mode = st.selectbox('Phương pháp cho tin đã chọn', modes,
                format_func={'ml': 'Model ML xuất ngày 20/11/2026 (tham khảo)', 'micro': 'Đối chiếu giá tin rao cùng khu vực (khuyên dùng)',
                             'basic': 'Trung vị tin chào bán'}.get, key='cp_value_selected_mode')
            subject = {'listing_id': selected}
        if st.button('Định giá ngay', type='primary', icon=':material/query_stats:', key='cp_value_estimate',
                     width='stretch', disabled=selected is not None and not is_current_address_record(catalog[selected])):
            for key in ('_cp_valuation_preview', '_cp_valuation_error', '_cp_valuation_notice',
                        '_cp_method_outcomes'):
                st.session_state.pop(key, None)
            try:
                if selected is None:
                    subject = normalize_subject(subject)
                try:
                    preview = _request_preview(mode, subject)
                except (ValuationAPIError, PortalError) as error:
                    rental = subject.get('transaction') == 'rent' or subject.get('status') == 'Cho thuê'
                    if mode != 'ml' or rental:
                        raise
                    # The model service is separate; when it cannot answer, show the
                    # comparable median instead of a blank page, and say so plainly.
                    # Technical cause goes to the server log; members get a plain sentence.
                    import logging
                    logging.getLogger(__name__).warning('ML valuation unavailable: %s', error)
                    st.session_state._cp_valuation_notice = (
                        'Công cụ ước tính tự động đang tạm nghỉ. Kết quả dưới đây được tính từ giá '
                        'các tin rao bán tương tự trong cùng khu vực.')
                    preview = _request_preview('basic', subject)
                st.session_state._cp_valuation_preview = preview
                st.session_state._cp_valuation_request = str(uuid4())
                st.session_state._cp_method_outcomes = _compare_methods(preview['subject'])
            except (ValuationAPIError, PortalError) as error:
                st.session_state._cp_valuation_error = str(error)
    with results, st.container(border=True):
        st.subheader('2. Kết quả định giá', anchor=False)
        if st.session_state.get('_cp_valuation_error'):
            st.error(st.session_state._cp_valuation_error)
        if st.session_state.get('_cp_valuation_notice'):
            st.warning(st.session_state._cp_valuation_notice, icon=':material/cloud_off:')
        preview = st.session_state.get('_cp_valuation_preview')
        if preview:
            st.caption('Kết quả theo thông tin tại lần bấm Định giá gần nhất. Bấm lại nếu bạn đã chỉnh sửa thông tin.')
            render_snapshot(preview, 'cp_value_preview')
            if st.button('Lưu kết quả này vào lịch sử', key='cp_value_save', icon=':material/save:'):
                saved = client.post('/valuations', {'preview_id': preview['id'], 'request_id': st.session_state._cp_valuation_request})
                st.session_state._cp_last_saved_valuation = saved['valuation']['id']
                flash('Đã lưu kết quả định giá vào lịch sử riêng của bạn.')
            if preview['subject'].get('transaction') != 'rent' and preview['subject'].get('status') != 'Cho thuê':
                st.button('Đăng bán bất động sản này', type='primary', key='cp_value_sell', icon=':material/add_home:',
                    on_click=start_listing, args=(preview, ui), width='stretch')
                st.caption('Chuyển thông tin sang biểu mẫu để chỉnh sửa và tự nhập giá chào. Tin chỉ công khai sau khi Admin phê duyệt.')
        else:
            st.info('Nhập thông tin bên cạnh rồi chọn Định giá ngay để xem kết quả từ dữ liệu HomeNest.')
    if st.session_state.get('cp_value_mode') == 'ml' and st.session_state.get('cp_value_listing') is None:
        with status_slot:
            _ml_status()
    preview = st.session_state.get('_cp_valuation_preview')
    if preview:
        _render_comparison_section(records, preview)
    st.button('Xem lịch sử định giá', on_click=ui.navigate, args=('valuation_history',), key='cp_value_history')
