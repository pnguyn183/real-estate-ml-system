"""Administrator workbench for agent assessments and publication decisions."""

from collections.abc import Mapping
import math
import sqlite3
from urllib.parse import urlsplit
from uuid import uuid4

import pandas as pd
import streamlit as st

from homenest.paths import PROJECT_ROOT
from homenest.admin.admin_ui import display_listing_time, display_time, money
from homenest.review.review_case_view import literal_text
from homenest.auth.session_auth import current_identity
from homenest.publication.moderation_view import (duplicate_report, needs_duplicate_review,
                                         render_duplicate_comparison, render_publication_history)


LAND_USES = {None: 'Chưa xác định', 'residential': 'Đất ở', 'agricultural': 'Đất nông nghiệp',
             'commercial': 'Thương mại, dịch vụ', 'industrial': 'Sản xuất, công nghiệp', 'other': 'Khác'}
ACCESS_TYPES = {None: 'Chưa xác định', 'frontage': 'Mặt tiền đường', 'alley': 'Trong hẻm / ngõ'}
TERRAINS = {None: 'Chưa xác định', 'flat': 'Tương đối bằng phẳng', 'slope': 'Có độ dốc',
            'low_lying': 'Khu vực trũng, thấp'}
SURFACES = {None: 'Chưa xác định', 'paved': 'Đã trải nhựa / bê tông', 'unpaved': 'Chưa trải nhựa / bê tông'}
DISADVANTAGES = {'flood_risk': 'Nguy cơ ngập', 'landslide_risk': 'Nguy cơ sạt lở',
                 'noise': 'Tiếng ồn', 'limited_access': 'Hạn chế lối tiếp cận',
                 'unpaved_access': 'Lối vào chưa trải nhựa / bê tông', 'other': 'Bất lợi khác'}
AREA_BASES = {None: 'Chưa xác định', 'land': 'Diện tích đất', 'floor': 'Diện tích sàn / sử dụng'}
PRICE_SCOPES = {None: 'Chưa xác định', 'whole_property': 'Toàn bộ bất động sản / tiền thuê',
                'land_only': 'Chỉ quyền sử dụng đất, không gồm công trình'}


def _text(value):
    return value if isinstance(value, str) else ''


def _optional_number(value, *, integer=False):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        return None
    if integer:
        return int(value) if float(value).is_integer() else None
    return float(value)


def _choice(label, options, value, key):
    values = list(options)
    current = value if isinstance(value, (str, type(None))) and value in options else None
    return st.selectbox(label, values, index=values.index(current), format_func=options.get, key=key)


def render_publication_fields(defaults, prefix):
    """Render inside the caller's existing form; unknown facts remain unknown."""
    defaults = defaults if isinstance(defaults, Mapping) else {}
    values = {}
    with st.expander('Đơn giá và điều kiện vị trí để rà soát', icon=':material/fact_check:'):
        st.caption('Thông tin dưới đây do người đăng tự khai. Hệ thống đối chiếu nguồn tham chiếu; '
                   'không tự xác nhận địa hình, nguy cơ hoặc độ sâu hẻm khi chưa có bằng chứng.')
        values['ward'] = st.text_input('Phường / xã', value=_text(defaults.get('ward')),
                                       max_chars=120, key=f'{prefix}_pub_ward')
        left, right = st.columns(2)
        values['segment_from'] = left.text_input('Đoạn đường bắt đầu từ', value=_text(defaults.get('segment_from')),
                                                 max_chars=200, key=f'{prefix}_pub_segment_from',
                                                 help='Dùng tên mốc trong bảng giá; nhập Trọn đường khi áp dụng toàn tuyến.')
        values['segment_to'] = right.text_input('Đoạn đường kết thúc tại', value=_text(defaults.get('segment_to')),
                                                max_chars=200, key=f'{prefix}_pub_segment_to')
        values['land_use'] = _choice('Mục đích sử dụng đất theo hồ sơ', LAND_USES, defaults.get('land_use'),
                                     f'{prefix}_pub_land_use')
        values['price_scope'] = _choice('Phạm vi giá chào', PRICE_SCOPES, defaults.get('price_scope'),
                                       f'{prefix}_pub_price_scope')
        values['area_basis'] = _choice('Diện tích ở phần cơ bản là loại diện tích nào?', AREA_BASES,
                                      defaults.get('area_basis'), f'{prefix}_pub_area_basis')
        values['land_area_m2'] = st.number_input('Diện tích đất theo hồ sơ (m²), nếu có', min_value=0.0,
            value=_optional_number(defaults.get('land_area_m2')), step=1.0, key=f'{prefix}_pub_land_area_m2')
        st.caption('Bảng giá đất chỉ đối chiếu đúng phần đất và đúng đơn vị. Giá căn hộ, nhà có công trình '
                   'hoặc giá thuê cần nguồn so sánh phù hợp; bảng giá đất không phải giá trần giao dịch.')
        values['access_type'] = _choice('Vị trí tiếp cận', ACCESS_TYPES, defaults.get('access_type'),
                                        f'{prefix}_pub_access_type')
        left, right = st.columns(2)
        values['alley_width_m'] = left.number_input('Bề rộng nhỏ nhất của lối vào / hẻm (m)', min_value=0.0,
            value=_optional_number(defaults.get('alley_width_m')), step=.1, key=f'{prefix}_pub_alley_width_m')
        values['alley_depth_m'] = right.number_input('Chiều dài đường đi từ đường chính vào nhà (m)', min_value=0.0,
            value=_optional_number(defaults.get('alley_depth_m')), step=1.0, key=f'{prefix}_pub_alley_depth_m',
            help='Khoảng cách đi theo lối vào thực tế, không phải đường chim bay.')
        values['alley_turns'] = st.number_input('Số lần rẽ / cấp hẻm', min_value=0,
            value=_optional_number(defaults.get('alley_turns'), integer=True), step=1, key=f'{prefix}_pub_alley_turns')
        values['terrain'] = _choice('Địa hình đã biết', TERRAINS, defaults.get('terrain'), f'{prefix}_pub_terrain')
        values['road_surface'] = _choice('Bề mặt đường / lối vào', SURFACES, defaults.get('road_surface'),
                                        f'{prefix}_pub_road_surface')
        supplied = defaults.get('disadvantages', [])
        known = [item for item in supplied if isinstance(item, str) and item in DISADVANTAGES] if isinstance(supplied, list) else []
        values['disadvantages'] = st.multiselect('Bất lợi mà bạn biết hoặc đã được thông báo', list(DISADVANTAGES),
            default=known, format_func=DISADVANTAGES.get, key=f'{prefix}_pub_disadvantages',
            placeholder='Chọn các yếu tố đã biết')
        risk_declared = st.checkbox('Tôi đã cung cấp các yếu tố bất lợi mình biết; danh sách trống nghĩa là tôi chưa biết bất lợi cụ thể',
            value=isinstance(defaults.get('disadvantages'), list), key=f'{prefix}_pub_disadvantages_declared')
        if risk_declared is not True and not values['disadvantages']:
            values['disadvantages'] = None
        st.caption('Chưa xác nhận nghĩa là chưa cung cấp thông tin và cần admin kiểm tra, không phải xác nhận không có rủi ro. '
                   'Cùng tên đường chưa đủ để coi hai bất động sản có cùng đơn giá.')
    return values


def render_government_evidence(land):
    """Official land price for the listing's street, in plain words, with the source pages."""
    from homenest.listings.price_input import format_vnd
    low, high = land.get('low_vnd_m2'), land.get('high_vnd_m2')
    street = (land.get('rows') or [{}])[0].get('street') or 'đường này'
    price_text = (f'{format_vnd(low)}/m²' if low == high else f'{format_vnd(low)} – {format_vnd(high)}/m²')
    comparison = land.get('comparison') or {}
    asking = comparison.get('asking_unit_vnd_m2')
    sentence = (f'Theo bảng giá đất Nhà nước ({land.get("legal_document")}), đất ở mặt tiền đường '
                f'**{street.title()}** trong phường/xã này là **{price_text}**.')
    if asking:
        ratios = comparison.get('ratio_range') or []
        times = (f'{ratios[1]:.1f}'.replace('.', ',') if len(ratios) == 2 and math.isclose(ratios[0], ratios[1])
                 else ' – '.join(f'{value:.1f}'.replace('.', ',') for value in sorted(ratios)))
        sentence += f' Đơn giá chào {format_vnd(asking)}/m² bằng **{times} lần** mức này.'
    st.markdown(sentence)
    with st.expander('Xem dòng giá trong văn bản gốc', icon=':material/gavel:'):
        st.caption('Giá hành chính dùng để tham chiếu, không phải giá thị trường. Giá nhà thường cao hơn vì gồm cả công trình; '
                   'nhà trong hẻm áp dụng 50%, 40% hoặc 32% giá mặt tiền tùy độ rộng hẻm.')
        table = [{'Đoạn từ': row.get('segment_from'), 'Đến': row.get('segment_to'),
                  'Đất ở (VT1)': f"{format_vnd(row.get('price_vnd_per_m2'))}/m²",
                  'Trang văn bản': row.get('source_pdf_page') or row.get('source_page')}
                 for row in land.get('rows') or []]
        st.dataframe(pd.DataFrame(table), hide_index=True, width='stretch')
        if land.get('source_url'):
            st.link_button('Mở văn bản chính thức', land['source_url'], icon=':material/open_in_new:')
        if land.get('document_sha256'):
            st.caption(f'Mã kiểm tra tệp gốc (SHA-256): {land["document_sha256"][:16]}…')


def _money(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        return 'Chưa xác định'
    return f'{value:.2e} ₫' if value >= 1e15 else money(value, compact=True)


def _unit_money(value, unit):
    label = _money(value)
    return label if label == 'Chưa xác định' else label + unit


def _safe_source_url(value):
    if not isinstance(value, str) or any(ord(char) <= 32 or ord(char) == 127 for char in value):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
            return None
        if parsed.port not in (None, 443):
            return None
        return value
    except ValueError:
        return None


def _load_style():
    st.html('<style>' + (PROJECT_ROOT / 'assets/publication.css').read_text(encoding='utf-8') + '</style>')


def _strings(value, limit=15):
    return [item for item in value if isinstance(item, str) and item.strip()][:limit] if isinstance(value, list) else []


def _mapping(value):
    return value if isinstance(value, Mapping) else {}


def _job_status(record):
    job = _mapping(record.get('publication_review_job'))
    if not job:
        # Older pending records already contain a synchronous assessment.
        return 'completed' if _mapping(record.get('pricing_review')).get('fingerprint') else 'queued'
    return job.get('status') if job.get('status') in {'queued', 'reviewing', 'completed', 'failed'} else 'queued'


def _stamp(value):
    return display_time(value)


def _render_source(source, index):
    with st.container(border=True):
        title = source.get('document_number') or source.get('reference_id') or f'Nguồn {index}'
        st.text(str(title))
        amount = source.get('price_vnd_per_m2', source.get('unit_price_vnd_m2'))
        if type(amount) in (int, float) and math.isfinite(amount) and amount > 0:
            st.text('Giá trong bảng: ' + _money(amount) + '/m²')
        for field, label in (('province', 'Tỉnh/thành'), ('ward', 'Phường/xã'), ('street', 'Đường'),
                             ('segment_from', 'Đoạn từ'), ('segment_to', 'Đến'),
                             ('position_code', 'Nhóm vị trí'),
                             ('source_clause', 'Điều khoản'), ('reference_id', 'Mã tham chiếu'),
                             ('effective_from', 'Hiệu lực từ'), ('effective_to', 'Hiệu lực đến')):
            if source.get(field):
                st.text(label + ': ' + str(source[field]))
        if isinstance(source.get('access_type'), (str, type(None))) and source.get('access_type') in ACCESS_TYPES:
            st.text('Vị trí áp dụng: ' + ACCESS_TYPES[source.get('access_type')])
        for field, label in (('alley_width_min_m', 'Hẻm rộng tối thiểu (m)'),
                             ('alley_width_max_m', 'Hẻm rộng tối đa (m)'),
                             ('road_distance_min_m', 'Độ sâu tối thiểu (m)'),
                             ('road_distance_max_m', 'Độ sâu tối đa (m)'),
                             ('alley_turns_min', 'Số lần rẽ tối thiểu'),
                             ('alley_turns_max', 'Số lần rẽ tối đa')):
            if type(source.get(field)) in (int, float):
                st.text(label + ': ' + str(source[field]))
        if url := _safe_source_url(source.get('source_url')):
            st.link_button(f'Mở tài liệu nguồn {index}', url, icon=':material/open_in_new:')


def render_price_review(report):
    """Display evidence and advice for the admin; never decide publication here."""
    _load_style()
    report = _mapping(report)
    if isinstance(report.get('government_price'), dict):
        from homenest.government_land.government_land_view import render_government_result
        render_government_result(report['government_price'], key='government_admin_price_analysis')
    decision = report.get('decision')
    recommendation = report.get('recommendation') or {
        'passed': 'suitable', 'rejected': 'needs_attention', 'needs_review': 'insufficient_data',
    }.get(decision, 'insufficient_data')
    with st.container(border=True, key='hn-publication-price-report'):
        st.subheader('Nhận xét tự động', anchor=False)
        gate = _mapping(report.get('publication_gate'))
        if gate.get('status') == 'blocked':
            st.error(str(gate.get('reason') or 'Giá chưa hợp lý theo nguồn đối chiếu. Cần sửa giá trước khi đăng.'),
                     icon=':material/price_change:')
        elif recommendation == 'suitable':
            st.success('Đơn giá nằm trong ngưỡng tham chiếu. Admin xem hồ sơ trước khi phê duyệt.',
                       icon=':material/check_circle:')
        elif recommendation == 'needs_attention':
            st.warning('Có điểm cần kiểm tra trước khi phê duyệt bài đăng.', icon=':material/policy:')
        else:
            st.warning('Chưa đủ dữ kiện để kết luận. Admin cần xác minh trước khi công khai.',
                       icon=':material/find_in_page:')
        if report.get('summary'):
            st.text(str(report['summary']))
        st.caption('Bảng giá đất Nhà nước chỉ để tham khảo, không phải giá trần giao dịch.')
        basis = _mapping(report.get('price_basis'))
        period = basis.get('price_period')
        unit = {'month': '/m²/tháng', 'day': '/m²/ngày', 'year': '/m²/năm'}.get(period, '/m²')
        columns = st.columns(3)
        columns[0].metric('Đơn giá bài đăng', _unit_money(report.get('unit_price_vnd_m2'), unit))
        benchmark = _mapping(report.get('benchmark'))
        columns[1].metric('Mức tham chiếu', _unit_money(benchmark.get('unit_price_vnd_m2'), unit))
        deviation = benchmark.get('deviation_pct')
        columns[2].metric('Chênh lệch', f'{deviation:+.1f}%' if type(deviation) in (int, float)
                          and math.isfinite(deviation) else 'Chưa xác định')
        if basis.get('area_basis') in AREA_BASES:
            st.caption('Cơ sở diện tích: ' + AREA_BASES[basis.get('area_basis')])
        bounds = _mapping(report.get('government_price_range'))
        if all(type(bounds.get(key)) in (int, float) and math.isfinite(bounds[key]) and bounds[key] > 0
               for key in ('min', 'max')):
            st.text('Dải giá đất trong các nhóm vị trí: ' + _money(bounds['min'])
                    + ' – ' + _money(bounds['max']) + '/m² đất')
            st.caption('Dải này gồm các điều kiện vị trí khác nhau; admin cần xác định đúng dòng áp dụng. '
                       'Giá đất không được dùng thay đơn giá căn hộ hoặc tiền thuê.')
        if reasons := _strings(report.get('reasons')):
            st.markdown('**Điểm đáng chú ý**')
            for reason in reasons:
                st.text('• ' + reason)
        if required := _strings(report.get('verification_needed')):
            st.markdown('**Nên kiểm tra thêm**')
            for item in required:
                st.text('• ' + item)
        for warning in _strings(report.get('warnings')):
            st.caption(literal_text(warning))
        checks = report.get('checks')
        if isinstance(checks, list) and checks:
            with st.expander('Các bước kiểm tra', icon=':material/checklist:'):
                for check in checks[:25]:
                    if isinstance(check, Mapping):
                        st.text(str(check.get('message') or check.get('code') or ''))
        government = _mapping(report.get('government_reference'))
        candidates = report.get('government_candidates')
        candidates = [item for item in candidates if isinstance(item, Mapping)][:20] if isinstance(candidates, list) else []
        if not candidates and government.get('status') == 'matched':
            candidates = [government]
        if candidates:
            with st.expander(f'Nguồn bảng giá Nhà nước · {len(candidates)} dòng đối chiếu',
                             icon=':material/account_balance:'):
                st.caption('Các dòng ứng viên là dữ liệu tham khảo theo địa chỉ. Chỉ đối chiếu trực tiếp khi '
                           'đúng đoạn đường, nhóm vị trí, mục đích sử dụng và cơ sở diện tích.')
                for index, item in enumerate(candidates, 1):
                    _render_source(item, index)
        else:
            st.caption('Chưa có dòng bảng giá Nhà nước phù hợp và đã xác minh cho địa chỉ này.')
        if government.get('status') == 'ambiguous':
            st.caption('Có nhiều dòng bảng giá cùng khớp; cần xác định đúng dòng và nhóm vị trí trước khi so giá.')
        market = _mapping(report.get('market_reference'))
        if market:
            st.caption(literal_text(f'Nguồn thị trường: {market.get("sample_count", 0)} mẫu so sánh độc lập được chấp nhận.'))
            samples = market.get('comparables')
            if isinstance(samples, list) and samples:
                with st.expander('Xem các mẫu giá thị trường', icon=':material/source:'):
                    for index, sample in enumerate(samples[:20], 1):
                        if not isinstance(sample, Mapping):
                            continue
                        st.text(f'Mẫu {index} · {_money(sample.get("price_vnd_per_m2"))}{unit}')
                        if sample.get('observed_at'):
                            st.text('Thời điểm ghi nhận: ' + str(sample['observed_at']))
                        if url := _safe_source_url(sample.get('source_url')):
                            st.link_button(f'Mở nguồn mẫu {index}', url, icon=':material/open_in_new:')


def _store():
    from homenest.publication.reference_store import PublicationReferenceStore
    return PublicationReferenceStore()


def _parse_upload(upload):
    from homenest.publication.reference_store import parse_reference_upload
    return parse_reference_upload(upload.getvalue(), upload.name)


def _reference_template():
    from homenest.publication.reference_store import template_reference_csv
    return template_reference_csv()


def _admin_actor():
    identity = current_identity()
    if (not isinstance(identity, Mapping) or identity.get('role') != 'Admin'
            or not isinstance(identity.get('username'), str) or not identity['username']):
        raise PermissionError('Phiên quản trị không còn hợp lệ. Vui lòng đăng nhập lại.')
    return identity['username']


def _mutation_error(error):
    if isinstance(error, (ValueError, PermissionError, RuntimeError)):
        st.error(literal_text(str(error)))
    else:
        st.error('Chưa lưu được dữ liệu rà soát. Vui lòng thử lại sau.')


def _render_listing_context(record):
    with st.container(border=True, key='hn-publication-listing-context'):
        st.subheader(literal_text(str(record.get('title') or 'Bài đăng chưa có tiêu đề')), anchor=False)
        st.caption('Mã tin #' + str(record.get('id')) + ' · Gửi duyệt lúc '
                   + display_listing_time(record, 'submitted'))
        st.text(str(record.get('location') or ', '.join(str(record.get(field) or '')
                for field in ('house_number', 'street', 'ward', 'province')).strip(', ')))
        columns = st.columns(3)
        columns[0].metric('Giá chào', _money(record.get('price', record.get('price_vnd'))))
        area = record.get('area', record.get('area_m2'))
        area_label = f'{area:g} m²' if type(area) in (int, float) and math.isfinite(area) and area > 0 else 'Chưa xác định'
        columns[1].metric('Diện tích', area_label)
        columns[2].metric('Giao dịch', str(record.get('status') or record.get('transaction') or 'Chưa xác định'))
        details = []
        for field, label in (('type', 'Loại hình'), ('apartment_number', 'Số căn/phòng'),
                             ('user_id', 'Người đăng'), ('contact', 'Liên hệ')):
            if record.get(field):
                details.append(label + ': ' + str(record[field]))
        for detail in details:
            st.text(detail)
        with st.expander('Nội dung bài đăng và vị trí', icon=':material/home_pin:'):
            st.text(str(record.get('description') or 'Người đăng chưa có mô tả bổ sung.'))
            st.caption('Tạo: ' + display_listing_time(record, 'created')
                       + ' · Cập nhật: ' + display_listing_time(record, 'updated')
                       + ' · Duyệt gần nhất: ' + display_listing_time(record, 'reviewed'))
            from homenest.listings.property_map import listing_coordinates
            point = listing_coordinates(record)
            if point is not None:
                from homenest.listings.property_map_view import render_map_html
                st.iframe(render_map_html(*point), height=300)
                st.caption('Ghim theo vị trí đã lưu. Cần kiểm tra đúng căn và lối tiếp cận; bản đồ không xác minh pháp lý hoặc rủi ro.')
            else:
                st.caption('Chưa có tọa độ xác định cho bài đăng này.')


def _render_job(record):
    status = _job_status(record)
    job = _mapping(record.get('publication_review_job'))
    label, color, icon = {
        'queued': ('Đang chờ kiểm tra tự động', 'blue', ':material/schedule:'),
        'reviewing': ('Đang kiểm tra tự động', 'blue', ':material/manage_search:'),
        'completed': ('Đã kiểm tra xong', 'green', ':material/task_alt:'),
        'failed': ('Cần bạn xem thủ công', 'orange', ':material/warning:'),
    }[status]
    with st.container(border=True, key='hn-publication-job'):
        st.badge(label, color=color, icon=icon)
        if status in {'queued', 'reviewing'}:
            timeout = job.get('timeout_seconds', 30)
            timeout = timeout if type(timeout) in (int, float) and 0 < timeout <= 300 else 30
            st.caption(f'Thường xong trong {timeout:g} giây. Tin vẫn ẩn cho tới khi bạn duyệt.')
        elif status == 'failed':
            st.caption('Kiểm tra tự động chưa chạy xong. Bạn vẫn có thể xem tin và tự quyết định.')
            if job.get('error'):
                st.text(str(job['error']))


def _valid_core(record, report):
    if report.get('invalid_core_fields'):
        return False
    for key, alias in (('price', 'price_vnd'), ('area', 'area_m2')):
        value = record.get(key, record.get(alias))
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            return False
    return True


def _queue_revision(records):
    return tuple(sorted((str(record.get('id')), record.get('publication_status'),
                         _job_status(record), str(_mapping(record.get('pricing_review')).get('fingerprint') or ''))
                        for record in records if isinstance(record, Mapping)
                        and record.get('publication_status') == 'pending_price_review'))


@st.fragment(run_every=3)
def _watch_publication_queue(expected_revision, render_id):
    """Refresh after a worker changes a dossier, without interrupting unchanged drafts."""
    # The initial full-page render already loaded this data. Only timed fragment
    # runs need another read, and must recheck authorization independently.
    if st.session_state.get('_publication_poll_render') != render_id:
        st.session_state._publication_poll_render = render_id
        st.caption('Danh sách tự cập nhật khi kiểm tra xong.')
        return
    try:
        _admin_actor()
    except (PermissionError, RuntimeError):
        st.rerun()
        return
    from homenest.data.storage import DataStoreError, load_properties
    try:
        current = load_properties()
    except (OSError, DataStoreError):
        st.caption('Chưa tải được trạng thái mới. Hệ thống sẽ tự kiểm tra lại.')
        return
    if _queue_revision(current) != expected_revision:
        st.session_state.properties = current
        st.rerun()
    st.caption('Danh sách tự cập nhật khi kiểm tra xong.')


def _select_pending(identifier):
    st.session_state.publication_pending_id = identifier


def _open_pending(identifier):
    st.session_state.publication_pending_id = identifier
    st.session_state.publication_detail_open = True


def _close_pending():
    st.session_state.publication_detail_open = False


def _render_pending_list(pending):
    """Queue overview: one row per listing; the review form opens only from Chi tiết."""
    st.caption(f'{len(pending)} tin chờ duyệt. Chọn Chi tiết để xem đầy đủ thông tin và ra quyết định.')
    status_labels = {'queued': ('Đang chờ kiểm tra', 'blue'), 'reviewing': ('Đang kiểm tra', 'blue'),
                     'completed': ('Đã kiểm tra xong', 'green'), 'failed': ('Cần xem thủ công', 'orange')}
    for record in pending:
        identifier = record['id']
        with st.container(border=True, key=f'hn-publication-row-{identifier}'):
            info, action = st.columns([5, 1], vertical_alignment='center')
            with info:
                st.markdown('**' + literal_text(str(record.get('title') or 'Tin chưa có tiêu đề')) + '**')
                area = record.get('area', record.get('area_m2'))
                area_label = (f'{area:g} m²' if type(area) in (int, float) and math.isfinite(area) and area > 0
                              else 'Chưa rõ diện tích')
                location = str(record.get('location') or ', '.join(
                    str(record.get(field) or '') for field in ('ward', 'province') if record.get(field)))
                st.caption(' · '.join(part for part in (
                    f'#{identifier}', _money(record.get('price', record.get('price_vnd'))), area_label,
                    literal_text(location) if location else '',
                    'Gửi duyệt ' + display_listing_time(record, 'submitted')) if part))
                with st.container(horizontal=True, gap='small'):
                    label, color = status_labels[_job_status(record)]
                    st.badge(label, color=color)
                    if _unusual_price(record):
                        st.badge('Giá bất thường', color='red')
                    if needs_duplicate_review(record):
                        st.badge('Nghi đăng lại', color='orange')
            with action:
                st.button('Chi tiết', key=f'publication_open_{identifier}', icon=':material/open_in_new:',
                          width='stretch', on_click=_open_pending, args=(identifier,))


def _render_publication_mode(store, policy):
    """Let the administrator choose: every listing waits, or clear listings go live automatically."""
    from homenest.publication.reference_store import PUBLICATION_MODES
    current = policy.get('publication_mode', 'manual')
    with st.container(border=True):
        st.markdown('**Chế độ đăng tin**')
        with st.form('publication_mode_form', border=False):
            mode = st.radio('Khi thành viên gửi tin', list(PUBLICATION_MODES), format_func=PUBLICATION_MODES.get,
                            index=list(PUBLICATION_MODES).index(current), key='publication_mode_choice',
                            label_visibility='collapsed')
            st.caption('Ở chế độ tự đăng, tin chỉ được hiển thị ngay khi hệ thống không thấy vấn đề: dữ liệu hợp lệ, giá không '
                       'khác thường so với thị trường và bảng giá đất Nhà nước, không nghi đăng lại. Tin có dấu hiệu bất '
                       'thường vẫn chờ bạn duyệt. Bạn có thể sửa hoặc xóa tin đã tự đăng ở trang Tin đăng.')
            st.caption('Ở chế độ hệ thống tự quyết, hệ thống chỉ tự đăng khi có dữ liệu đối chiếu (tin cùng khu vực hoặc bảng giá '
                       'đất) và giá hợp lý; chỉ tự trả lại tin khi giá lệch gấp 10 lần trung vị phường/xã, hoặc khi cả tin '
                       'cùng khu vực lẫn bảng giá đất đều cho thấy lệch từ 4 lần. Tin nghi đăng lại hoặc chưa đủ căn cứ '
                       'vẫn chờ bạn duyệt.')
            if st.form_submit_button('Lưu chế độ', key='publication_mode_save', disabled=False):
                if mode != current:
                    try:
                        store.save_policy({'publication_mode': mode}, actor=_admin_actor())
                        st.session_state._publication_admin_notice = 'Đã đổi chế độ đăng tin: ' + PUBLICATION_MODES[mode] + '.'
                        st.rerun()
                    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
                        _mutation_error(error)


def render_publication_admin(records, on_decision):
    try:
        _admin_actor()
    except (PermissionError, RuntimeError) as error:
        _mutation_error(error)
        return
    _load_style()
    st.subheader('Duyệt tin mới', anchor=False)
    st.caption('HomeNest đã tự kiểm tra giá và tin trùng. Bạn xem lại rồi chọn Duyệt, Yêu cầu sửa hoặc Từ chối.')
    if st.button('Cập nhật hàng chờ', key='publication_queue_refresh', icon=':material/refresh:'):
        st.rerun()
    try:
        store = _store()
        snapshot = store.snapshot()
        references = store.list_references(include_inactive=True)
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        _mutation_error(error)
        return
    if message := st.session_state.pop('_publication_admin_notice', None):
        st.success(literal_text(message))
    _render_publication_mode(store, snapshot['policy'])
    if any(isinstance(record, Mapping) and record.get('publication_status') == 'pending_price_review'
           and _job_status(record) in {'queued', 'reviewing'} for record in records):
        _watch_publication_queue(_queue_revision(records), uuid4().hex)
    _render_publication_queue(records, on_decision, snapshot)
    render_publication_history(records)
    policy = snapshot['policy']
    st.divider()
    # Rarely used settings stay out of sight until the administrator asks for them.
    if not st.toggle('Hiện cài đặt nâng cao (ngưỡng giá, nguồn giá tham chiếu)',
                     key='publication_show_advanced'):
        return
    from homenest.national_price.national_price_view import render_national_coverage
    render_national_coverage(references, policy, government=snapshot.get('government_land'))
    with st.expander('Ngưỡng chênh lệch và nguồn tham chiếu', icon=':material/tune:', expanded=True):
        st.caption('Ngưỡng dùng để hệ thống phát hiện điểm cần kiểm tra, không phải giá trần do pháp luật quy định. '
                   'Mọi bài đăng đều chờ quyết định phê duyệt của admin.')
        with st.form('publication_policy_form'):
            tolerance = st.number_input('Chênh lệch tối đa được chấp nhận (%)', min_value=0.0, max_value=100.0,
                value=float(policy.get('tolerance_pct', 20)), step=1.0, key='publication_tolerance')
            save_policy = st.form_submit_button('Lưu ngưỡng rà soát', key='publication_policy_save')
        if save_policy:
            try:
                actor = _admin_actor()
                store.save_policy({'tolerance_pct': tolerance}, actor=actor)
                st.session_state._publication_admin_notice = 'Đã lưu ngưỡng rà soát đơn giá.'
                st.rerun()
            except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
                _mutation_error(error)
        st.download_button('Tải CSV mẫu tham chiếu', _reference_template(), 'mau_tham_chieu_don_gia.csv',
                           mime='text/csv', key='publication_reference_template', icon=':material/download:')
        upload = st.file_uploader('Nhập bảng tham chiếu CSV hoặc JSON', type=['csv', 'json'],
                                 max_upload_size=2, key='publication_reference_upload')
        verified = st.checkbox('Tôi đã đối chiếu từng nguồn, đơn vị giá, vị trí và thời hạn trong tệp',
                               key='publication_reference_verified')
        if st.button('Nhập dữ liệu tham chiếu', key='publication_reference_import', disabled=upload is None,
                     icon=':material/upload:'):
            try:
                actor = _admin_actor()
                if upload is None:
                    raise ValueError('Chọn tệp dữ liệu tham chiếu trước khi nhập.')
                rows = _parse_upload(upload)
                result = store.import_rows(rows, actor=actor, verify_sources=verified is True)
                st.session_state._publication_admin_notice = (
                    f'Đã nhập {result["imported"]} dòng tham chiếu.' +
                    (' Nguồn đã được xác minh để sử dụng khi còn hiệu lực.' if verified else
                     ' Các dòng chưa xác minh chưa được dùng để quyết định đăng tin.'))
                st.rerun()
            except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
                _mutation_error(error)
        if references:
            columns = {'reference_id': 'Mã', 'source_kind': 'Loại nguồn', 'province': 'Tỉnh/thành',
                       'ward': 'Phường/xã', 'street': 'Đường', 'segment_from': 'Từ', 'segment_to': 'Đến',
                       'price_vnd_per_m2': 'VNĐ/m²', 'area_basis': 'Cơ sở diện tích',
                       'access_type': 'Tiếp cận', 'effective_from': 'Hiệu lực từ',
                       'effective_to': 'Hiệu lực đến', 'source_verified': 'Đã xác minh',
                       'active': 'Đang bật', 'document_number': 'Văn bản', 'source_url': 'Nguồn',
                       'verified_by': 'Người xác minh'}
            st.dataframe(pd.DataFrame([{label: row.get(field) for field, label in columns.items()}
                                       for row in references]), hide_index=True, width='stretch')
            active = [row for row in references if row.get('active') is True]
            if active:
                by_id = {row['reference_id']: row for row in active}
                if st.session_state.get('publication_reference_disable_id') not in (None, *by_id):
                    st.session_state.publication_reference_disable_id = None
                selected = st.selectbox('Nguồn cần ngừng sử dụng', [None, *by_id],
                    format_func=lambda value: 'Chọn nguồn' if value is None else literal_text(
                        f'{value} · {by_id[value].get("street", "")}'), key='publication_reference_disable_id')
                if st.button('Ngừng sử dụng nguồn đã chọn', key='publication_reference_disable', disabled=selected is None):
                    try:
                        actor = _admin_actor()
                        if selected not in by_id:
                            raise ValueError('Nguồn tham chiếu không còn khả dụng. Vui lòng tải lại danh sách.')
                        store.deactivate_reference(selected, actor=actor)
                        st.session_state._publication_admin_notice = 'Đã ngừng sử dụng nguồn tham chiếu.'
                        st.rerun()
                    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
                        _mutation_error(error)
        else:
            st.info('Chưa có bảng giá tham chiếu. Không tự tạo giá Nhà nước hoặc hệ số hẻm khi thiếu nguồn.')


def _unusual_price(record):
    report = _mapping(record.get('pricing_review'))
    return (_mapping(report.get('publication_gate')).get('status') == 'blocked'
            or report.get('price_flag') == 'unusual')


def _render_publication_queue(records, on_decision, snapshot):
    pending = [record for record in records if isinstance(record, Mapping) and record.get('id') is not None
               and record.get('publication_status') == 'pending_price_review']
    with st.container(horizontal=True, key='hn-publication-kpis'):
        st.metric('Tin chờ duyệt', len(pending), border=True)
        st.metric('Giá bất thường', sum(_unusual_price(record) for record in pending), border=True,
                  help='Giá chênh nhiều so với các tin cùng khu vực hoặc giá ước tính của model.')
        st.metric('Nghi đăng lại', sum(needs_duplicate_review(record) for record in pending), border=True,
                  help='Tin giống một tin đã từng đăng hoặc bị từ chối.')
    if not pending:
        st.info('Chưa có bài đăng chờ duyệt.', icon=':material/task_alt:')
        return
    search, status = st.columns([2, 1], vertical_alignment='bottom')
    query = search.text_input('Tìm bài đăng', placeholder='Tiêu đề, mã tin, địa chỉ hoặc người đăng',
                             key='publication_queue_search').strip().casefold()
    pending = [record for record in pending if not query or query in ' '.join(str(record.get(field) or '')
                for field in ('id', 'title', 'location', 'user_id')).casefold()]
    filters = {'all': 'Tất cả tin chờ duyệt', 'duplicates': 'Nghi đăng lại',
               'blocked': 'Giá bất thường', 'ready': 'Đã kiểm tra xong',
               'processing': 'Đang kiểm tra tự động', 'failed': 'Cần xem thủ công'}
    selected_filter = status.selectbox('Lọc', list(filters), format_func=filters.get,
                                      key='publication_queue_filter')
    if selected_filter == 'duplicates':
        pending = [record for record in pending if needs_duplicate_review(record)]
    elif selected_filter == 'blocked':
        pending = [record for record in pending if _unusual_price(record)]
    elif selected_filter != 'all':
        allowed = {'ready': {'completed'}, 'processing': {'queued', 'reviewing'}, 'failed': {'failed'}}[selected_filter]
        pending = [record for record in pending if _job_status(record) in allowed]
    if not pending:
        st.info('Không có bài đăng thuộc trạng thái này.')
        return
    from homenest.admin.admin_dashboard import listing_sort_options, sort_listings
    sort_options = [option for option in listing_sort_options(pending)
                    if option not in {'Giá tăng dần', 'Giá giảm dần', 'Diện tích lớn nhất'}]
    if not sort_options:
        sort_options = ['Mã tin tăng dần']
    preferred_sort = ('Đã gửi duyệt lâu nhất' if 'Đã gửi duyệt lâu nhất' in sort_options
                      else 'Mới tạo nhất' if 'Mới tạo nhất' in sort_options else sort_options[0])
    if st.session_state.get('publication_queue_sort') not in sort_options:
        st.session_state.publication_queue_sort = preferred_sort
    with st.expander('Thứ tự hiển thị', icon=':material/sort:'):
        queue_sort = st.selectbox('Sắp xếp', sort_options,
                                  key='publication_queue_sort', persist_state='session')
    if queue_sort == 'Mã tin tăng dần':
        pending.sort(key=lambda record: str(record.get('id', '')))
    else:
        pending = sort_listings(pending, queue_sort)
    by_id = {record['id']: record for record in pending}
    _render_pending_list(pending)
    if st.session_state.get('publication_detail_open'):
        _review_dialog(by_id, on_decision)


@st.dialog('Duyệt tin', width='large', on_dismiss=_close_pending)
def _review_dialog(by_id, on_decision):
    """The full review form, shown in a pop-up window over the queue."""
    st.button('Đóng, quay lại danh sách', key='publication_back_to_list',
              icon=':material/close:', on_click=_close_pending)
    if st.session_state.get('publication_pending_id') not in by_id:
        st.session_state.publication_pending_id = next(iter(by_id))
    selected = st.selectbox('Tin đang xem', list(by_id), key='publication_pending_id',
        format_func=lambda identifier: literal_text(f'#{identifier} · {by_id[identifier].get("title", "Tin chưa có tiêu đề")}'))
    if selected not in by_id:
        st.error('Tin không còn trong hàng chờ. Vui lòng tải lại danh sách.')
        return
    identifiers = list(by_id)
    position = identifiers.index(selected)
    with st.container(horizontal=True, vertical_alignment='center', key='hn-publication-queue-navigation'):
        st.button('Tin trước', key='publication_previous', icon=':material/chevron_left:',
                  disabled=position == 0, on_click=_select_pending,
                  args=(identifiers[max(0, position - 1)],))
        st.button('Tin tiếp theo', key='publication_next', icon=':material/chevron_right:',
                  disabled=position == len(identifiers) - 1, on_click=_select_pending,
                  args=(identifiers[min(len(identifiers) - 1, position + 1)],))
        st.caption(f'Tin {position + 1} / {len(identifiers)}')
    record = by_id[selected]
    report = _mapping(record.get('pricing_review'))
    duplicate = duplicate_report(record)
    duplicate_case = needs_duplicate_review(record)
    blocked = _mapping(report.get('publication_gate')).get('status') == 'blocked'
    fingerprint = report.get('fingerprint', '')
    job_status = _job_status(record)
    processing = job_status in {'queued', 'reviewing'}
    context = (selected, fingerprint, job_status, duplicate.get('fingerprint'))
    if st.session_state.get('_publication_decision_context') != context:
        st.session_state._publication_decision_context = context
        st.session_state.publication_decision_reason = ''
        st.session_state.publication_decision_confirmed = False
        st.session_state.publication_duplicate_confirmed = False
    _render_listing_context(record)
    _render_job(record)
    if st.button('Xem giá ước tính của HomeNest', key='publication_ml_price_check', icon=':material/query_stats:'):
        from homenest.integrations.api_client import post, ValuationAPIError
        from homenest.auth.session_auth import api_bearer_token
        try:
            dossier = post(f'/api/v1/admin/listings/{selected}/ml-review', {}, api_bearer_token())
            prediction = dossier['ml_prediction']
            st.metric('Giá ước tính · tham khảo', _money(prediction.get('price')))
            st.caption(dossier['message'])
        except ValuationAPIError as error:
            st.warning(str(error))
    render_duplicate_comparison(record)
    if not processing:
        from homenest.national_price.national_price_view import render_national_dossier
        render_national_dossier(report.get('national_assessment'))
        if report.get('national_assessment'):
            with st.expander('Đơn giá và toàn bộ nguồn đối chiếu', icon=':material/receipt_long:'):
                render_price_review(report)
        else:
            render_price_review(report)
    else:
        st.info('Chờ kiểm tra tự động hoàn tất. Kết quả tự cập nhật; bạn vẫn có thể xem tin.',
                icon=':material/manage_search:')
    from homenest.national_price.national_price_view import render_verified_fact_editor
    render_verified_fact_editor(record, fingerprint, processing=processing)
    st.subheader('Quyết định', anchor=False)
    held = _mapping(record.get('auto_publication'))
    if held.get('status') == 'held' and held.get('reasons'):
        st.info('Hệ thống chưa tự quyết được tin này, cần bạn duyệt vì: ' + ' '.join(map(str, held['reasons'])),
                icon=':material/pause_circle:')
    check = _mapping(report.get('market_check'))
    comparisons = []
    deviation = _mapping(report.get('benchmark')).get('deviation_pct')
    if type(deviation) in (int, float) and math.isfinite(deviation):
        comparisons.append((deviation, 'mức tham chiếu đã xác minh'))
    elif type(_mapping(check.get('catalog')).get('deviation_pct')) in (int, float):
        bench = check['catalog']
        comparisons.append((bench['deviation_pct'], f"{bench['sample_count']} tin cùng loại trong {bench['scope']}"))
    if type(_mapping(check.get('model')).get('deviation_pct')) in (int, float):
        label = 'giá ước tính của model'
        if check['model'].get('agrees_with_listings') is False:
            label += ' (ở khu vực này model lệch nhiều so với các tin rao, chỉ để tham khảo)'
        elif check['model'].get('role') == 'reference':
            label += ' (tham khảo)'
        comparisons.append((check['model']['deviation_pct'], label))
    for value, against in comparisons:
        if not math.isfinite(value):
            continue
        direction = 'cao hơn' if value > 0 else 'thấp hơn'
        st.markdown(f'Giá chào **{direction} {abs(value):.0f}%** so với {against}.'
                    if abs(value) >= 1 else f'Giá chào **gần bằng** {against}.')
    land = _mapping(report.get('government_evidence'))
    if land.get('status') == 'matched':
        render_government_evidence(land)
    if report.get('price_flag') == 'unusual':
        st.warning('Giá khác thường. Nên yêu cầu người đăng kiểm tra lại giá trước khi duyệt.',
                   icon=':material/price_change:')
    if not comparisons and land.get('status') != 'matched' and not processing:
        st.caption('Chưa có giá tham chiếu cho khu vực này; hãy tự đánh giá giá chào.')
    if not processing and not _valid_core(record, report):
        st.error('Giá hoặc diện tích của bài đăng không hợp lệ. Yêu cầu người đăng chỉnh sửa trước khi phê duyệt.')
    if blocked:
        st.error('Bài đang bị chặn do giá chưa phù hợp. Người đăng cần chỉnh giá hoặc admin cập nhật căn cứ đối chiếu trước khi duyệt.')
    confirmed = st.checkbox('Tôi đã xem kỹ tin này', key='publication_decision_confirmed')
    reason = st.text_area('Ghi chú cho người đăng (bắt buộc khi Yêu cầu sửa hoặc Từ chối)', max_chars=2000,
                          key='publication_decision_reason', height=80)
    note_ok = len(reason.strip()) >= 10
    duplicate_confirmed = False
    if duplicate_case:
        duplicate_confirmed = st.checkbox('Tôi đã đối chiếu bài gốc và xác nhận lần đăng lại này có lý do hợp lệ',
                                          key='publication_duplicate_confirmed')
    if not processing and fingerprint and reason.strip() and not note_ok:
        st.caption('Ghi chú cần ít nhất 10 ký tự để người đăng hiểu cần sửa gì.')
    with st.container(horizontal=True):
        approve = st.button('Duyệt và hiển thị', key='publication_approve', type='primary',
                            disabled=processing or blocked or not fingerprint or not _valid_core(record, report)
                                     or not confirmed or (duplicate_case and not duplicate_confirmed),
                            icon=':material/verified:')
        request_changes = st.button('Yêu cầu sửa', key='publication_request_changes',
                                    disabled=processing or not fingerprint or not note_ok,
                                    icon=':material/edit_note:')
        reject = st.button('Từ chối', key='publication_reject',
                           disabled=processing or not fingerprint or not note_ok, icon=':material/block:')
    if approve or reject or request_changes:
        try:
            _admin_actor()
            if processing or not fingerprint:
                raise ValueError('Chờ kết quả rà soát và cập nhật hàng chờ trước khi quyết định.')
            if approve and len(reason.strip()) < 10:
                reason = 'Quản trị viên đã xem và phê duyệt tin.'
            if not isinstance(reason, str) or not 10 <= len(reason.strip()) <= 2000:
                raise ValueError('Ghi chú cần từ 10 đến 2.000 ký tự.')
            if approve and confirmed is not True:
                raise ValueError('Cần xác nhận đã kiểm tra trước khi cho phép công khai.')
            if approve and blocked:
                raise ValueError('Giá đang bị chặn. Cần sửa thông tin và rà soát lại trước khi phê duyệt.')
            if approve and duplicate_case and duplicate_confirmed is not True:
                raise ValueError('Cần đối chiếu và xác nhận lý do cho phép đăng lại bài trùng.')
            extra = {'duplicate_confirmed': duplicate_confirmed is True} if duplicate_case else {}
            on_decision(selected, decision='approve' if approve else 'reject' if reject else 'request_changes',
                        reason=reason.strip(), expected_fingerprint=fingerprint, **extra)
            st.session_state._publication_admin_notice = 'Đã ghi nhận quyết định duyệt tin.'
            st.session_state.publication_detail_open = False
            st.rerun()
        except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
            _mutation_error(error)
