"""Administrator workspace for evidence-based duplicate and integrity review.

All mutations use authenticated API calls. Source records are displayed as
literal text; this screen never deletes, merges or rewrites original listings.
"""

from collections.abc import Mapping
from hashlib import sha256
import json
import math
from urllib.parse import urlsplit
from uuid import uuid4

import pandas as pd
import streamlit as st

from homenest.paths import PROJECT_ROOT

from homenest.admin.admin_ui import admin_heading, display_time, money
from homenest.integrations.api_client import (ValuationAPIError, integrity_summary, integrity_groups,
                        integrity_group, integrity_scan, integrity_job,
                        integrity_review, integrity_audit, integrity_revert,
                        integrity_export)
from homenest.review.review_case_view import literal_text
from homenest.auth.session_auth import api_bearer_token, current_identity
from homenest.review.unified_review_view import (render_legacy_history, render_pair_evidence,
                                 render_pair_market, render_sample_scenarios,
                                 select_group_pair, set_review_source)


PREFIX = 'integrity_'
STATUSES = {'all': 'Tất cả trạng thái', 'pending': 'Chờ quyết định',
            'verification_requested': 'Đang yêu cầu xác minh', 'manual_review': 'Kiểm tra thủ công',
            'resolved': 'Đã xử lý', 'excluded': 'Đã loại khỏi huấn luyện', 'not_duplicate': 'Đã xác nhận khác tài sản'}
CONFIDENCE = {'all': 'Mọi mức tương tự', 'high': 'Tương tự cao', 'medium': 'Tương tự vừa',
              'low': 'Tương tự thấp', 'manual': 'Chưa đủ căn cứ'}
ACTIONS = {'KEEP_CANONICAL': 'Giữ tin đại diện được chọn',
           'LINK_AS_DUPLICATE': 'Liên kết nhóm vào tin đại diện',
           'REQUEST_VERIFICATION': 'Yêu cầu xác minh nhóm',
           'EXCLUDE_FROM_TRAINING': 'Loại nhóm khỏi dữ liệu huấn luyện',
           'MARK_AS_NOT_DUPLICATE': 'Đánh dấu nhóm gồm các tài sản khác nhau',
           'NEEDS_MANUAL_REVIEW': 'Chuyển kiểm tra thủ công'}
CONFLICTS = {'all': 'Mọi loại mâu thuẫn', 'price': 'Giá / đơn giá', 'area': 'Diện tích',
             'location': 'Địa chỉ / tọa độ', 'property': 'Thuộc tính bất động sản',
             'publisher': 'Nguồn đăng / liên hệ', 'image': 'Ảnh / mô tả',
             'temporal': 'Thông tin thay đổi theo thời gian'}
SOURCES = {'catalog': 'Toàn hệ thống HomeNest (khuyên dùng)', 'pipeline': 'Dữ liệu thô trong MongoDB',
           'combined': 'HomeNest + module dữ liệu', 'sample': 'Bộ tình huống kiểm thử'}
SORTS = {'priority': 'Cần chú ý trước', 'newest': 'Mới phát hiện', 'confidence': 'Mức tương tự', 'members': 'Nhiều tin nhất'}


def _mapping(value):
    return value if isinstance(value, Mapping) else {}


def _list(value):
    return value if isinstance(value, list) else []


def _text(value, maximum=1000):
    return value[:maximum] if isinstance(value, str) else str(value)[:maximum] if type(value) in (int, float) else ''


def _number(value):
    return value if type(value) in (int, float) and math.isfinite(value) else None


def _count(value):
    return max(0, int(value)) if _number(value) is not None else 0


def _amount(value):
    return money(value, compact=True) if _number(value) is not None and value > 0 else 'Chưa có'


def _safe_url(value):
    if not isinstance(value, str) or any(ord(char) <= 32 or char == '\\' for char in value):
        return None
    try:
        parts = urlsplit(value)
        if parts.scheme != 'https' or not parts.hostname or parts.username is not None or parts.password is not None:
            return None
        if parts.port not in (None, 443):
            return None
    except ValueError:
        return None
    return value


def _admin_token():
    identity = current_identity()
    if not isinstance(identity, Mapping) or identity.get('role') != 'Admin':
        raise PermissionError('Chỉ quản trị viên đã xác thực được mở hồ sơ và ghi quyết định.')
    return api_bearer_token()


def _idempotency(payload):
    digest = sha256(json.dumps(payload, ensure_ascii=True, sort_keys=True).encode()).hexdigest()
    tokens = st.session_state.setdefault('_integrity_idempotency', {})
    if len(tokens) > 50:
        tokens.clear()
    return tokens.setdefault(digest, uuid4().hex)


def _load_style():
    st.html('<style>' + (PROJECT_ROOT / 'assets/listing_integrity.css').read_text(encoding='utf-8') + '</style>')


def _overview(report):
    summary = _mapping(report.get('summary'))
    metrics = [('Tin đã phân tích', 'analyzed_count'), ('Tin nghi trùng', 'suspected_listing_count'),
               ('Nhóm cần đối chiếu', 'group_count'), ('Nhóm có mâu thuẫn', 'conflict_group_count'),
               ('Nhóm cần admin duyệt', 'pending_group_count'), ('Nhóm đã xử lý', 'resolved_group_count')]
    with st.container(horizontal=True, key='integrity_kpis'):
        for label, field in metrics:
            aliases = {'pending_group_count': 'groups_pending', 'resolved_group_count': 'groups_resolved'}
            st.metric(label, _count(summary.get(field, summary.get(aliases.get(field)))), border=True)
    if report.get('stale'):
        st.warning('Nguồn đã thay đổi. Quyết định sẽ mở lại khi hệ thống cập nhật xong bằng chứng mới.',
                   icon=':material/update:')
    if report.get('generated_at'):
        st.caption('Lần phân tích: ' + display_time(report['generated_at']) + ' · Tin gốc và nguồn được giữ nguyên.')


def _ensure_scan(token, summary, source):
    """Start missing or stale evidence without adding a manual setup step."""
    if st.session_state.get('_integrity_job_source') != source:
        st.session_state.pop('_integrity_job_id', None)
        st.session_state.pop('_integrity_job_status', None)
        st.session_state.pop('_integrity_export', None)
        st.session_state._integrity_job_source = source
    latest = _mapping(summary.get('latest_job'))
    if latest.get('status') in {'queued', 'running', 'reviewing'} and latest.get('job_id'):
        st.session_state._integrity_job_id = latest['job_id']
        st.session_state._integrity_job_status = latest['status']
        return
    requested = st.session_state.setdefault('_integrity_auto_requested', {})
    if summary.get('generated_at') and not summary.get('stale'):
        requested.pop(source, None)
        return
    signature = (summary.get('snapshot_id'), summary.get('generated_at'), bool(summary.get('stale')))
    if requested.get(source) == signature:
        return
    requested[source] = signature
    try:
        result = integrity_scan({'source': source, 'force': False}, _admin_token())
        if result.get('job_id'):
            st.session_state._integrity_job_id = result['job_id']
            st.session_state._integrity_job_status = result.get('status', 'queued')
            st.session_state._integrity_job_source = source
    except (ValuationAPIError, RuntimeError, PermissionError) as error:
        st.warning('Chưa thể cập nhật báo cáo tự động. ' + str(error))


def _summary_signature(report, source):
    """Only changes to visible evidence warrant interrupting the whole page."""
    summary = _mapping(report.get('summary'))
    return (source, report.get('snapshot_id') or report.get('latest_snapshot_id'),
            report.get('generated_at'), bool(report.get('stale')),
            _count(summary.get('groups_pending', summary.get('pending_group_count'))),
            _count(summary.get('groups_resolved', summary.get('resolved_group_count'))))


def _render_job_status(job):
    status = job.get('status')
    st.session_state._integrity_job_status = status
    labels = {'queued': 'Đang chờ xử lý', 'running': 'Hệ thống đang phân tích',
              'reviewing': 'Hệ thống đang phân tích', 'completed': 'Đã cập nhật kết quả', 'failed': 'Cần chạy lại'}
    st.badge(labels.get(status, 'Đang kiểm tra trạng thái'),
             color='green' if status == 'completed' else 'red' if status == 'failed' else 'blue',
             icon=':material/task_alt:' if status == 'completed' else ':material/schedule:')
    if status == 'failed':
        st.error(_text(job.get('error') or 'Hệ thống chưa hoàn tất lượt phân tích. Hãy chọn Quét lại ngay.'))
    elif status in {'queued', 'running', 'reviewing'}:
        st.caption('Tiến độ và kết quả tự cập nhật. Bạn có thể tiếp tục kiểm tra các hồ sơ hiện có.')


@st.fragment(run_every=3)
def _watch_integrity(source):
    # A timer can outlive an auth change or a switch to another source. Never
    # reuse the bearer token captured when the page was first rendered.
    if source not in SOURCES:
        return
    try:
        token = _admin_token()
    except (PermissionError, RuntimeError):
        st.rerun()
        return
    if (st.session_state.get('view', 'integrity') != 'integrity'
            or st.session_state.get(PREFIX + 'source', 'catalog') != source):
        return
    try:
        report = integrity_summary(token, source=source)
        signature = _summary_signature(report, source)
        previous = st.session_state.get('_integrity_watch_signature')
        st.session_state._integrity_watch_signature = signature
        if previous is not None and previous != signature:
            st.session_state.pop('_integrity_export', None)
            st.session_state._integrity_notice = 'Dữ liệu rà soát đã thay đổi. Hồ sơ đã được cập nhật theo phiên bản mới nhất.'
            st.rerun()
            return
        job = _mapping(report.get('latest_job'))
        if job.get('job_id'):
            st.session_state._integrity_job_id = job['job_id']
            st.session_state._integrity_job_source = source
        elif st.session_state.get('_integrity_job_source') == source and st.session_state.get('_integrity_job_id'):
            # Support a just-queued request before it appears in the summary.
            job = integrity_job(st.session_state['_integrity_job_id'], _admin_token())
        if job:
            _render_job_status(job)
        else:
            st.caption('Đang theo dõi danh mục. Hồ sơ mới và tiến độ hệ thống tự cập nhật.')
    except PermissionError:
        st.rerun()
    except (ValuationAPIError, RuntimeError):
        st.warning('Chưa cập nhật được tiến độ. Hệ thống sẽ tự kết nối lại.')


def _scan_controls(token, summary):
    with st.container(border=True, key='integrity_scan_panel'):
        st.subheader('Rà soát tự động', anchor=False)
        st.caption('Danh mục thật luôn được theo dõi tự động. Bộ kiểm thử được phân tích trong nguồn riêng.'
                   if st.session_state.get(PREFIX + 'source') == 'sample' else
                   'Danh mục được theo dõi tự động. Chọn nguồn bổ sung khi cần đối chiếu dữ liệu thu thập.')
        source = st.selectbox('Nguồn cần phân tích', list(SOURCES), format_func=SOURCES.get, key=PREFIX + 'source',
                              help='"Tin trong HomeNest" đã gồm cả tin thành viên đăng và tin thu thập từ web.')
        with st.container(horizontal=True):
            scan = st.button('Quét lại ngay', icon=':material/manage_search:', key=PREFIX + 'scan')
            refresh = st.button('Cập nhật kết quả', icon=':material/refresh:', key=PREFIX + 'refresh')
        if refresh:
            st.rerun()
        if scan:
            try:
                result = integrity_scan({'source': source, 'force': True}, _admin_token())
                if result.get('job_id'):
                    st.session_state._integrity_job_id = result['job_id']
                    st.session_state._integrity_job_status = result.get('status', 'queued')
                    st.session_state._integrity_job_source = source
                st.session_state._integrity_notice = ('Đang dùng kết quả/lượt quét hiện có.' if result.get('reused') else
                    'Hệ thống đã nhận yêu cầu. Bạn có thể tiếp tục sử dụng ứng dụng trong khi phân tích.')
                st.rerun()
            except (ValuationAPIError, RuntimeError, PermissionError) as error:
                st.error(str(error))
    if source == 'sample':
        render_sample_scenarios(summary)
    else:
        _reference_controls(source)
    with st.expander('Xuất báo cáo chất lượng dữ liệu', icon=':material/download:'):
        st.caption('Báo cáo JSON gồm bằng chứng, điểm chất lượng và trạng thái huấn luyện; không xuất dữ liệu liên hệ thô.')
        if st.button('Chuẩn bị báo cáo JSON', key=PREFIX + 'prepare_export', icon=':material/file_download:'):
            try:
                st.session_state._integrity_export = integrity_export(
                    _admin_token(), source=st.session_state.get(PREFIX + 'source', 'catalog'))
            except (ValuationAPIError, RuntimeError, PermissionError) as error:
                st.error(str(error))
        report = st.session_state.get('_integrity_export')
        if isinstance(report, Mapping):
            if report.get('stale'):
                st.warning('Báo cáo xuất đang có nguồn thay đổi; không dùng để mở lại dữ liệu huấn luyện.')
            st.download_button('Tải báo cáo chất lượng JSON', json.dumps(report, ensure_ascii=False, indent=2),
                file_name='bao_cao_chat_luong_tin.json', mime='application/json', key=PREFIX + 'export_download')


def _reference_controls(source):
    panel = st.expander('Nguồn giá bổ sung · CSV / JSON', icon=':material/database:',
                        key='integrity_reference_panel', on_change='rerun')
    if not panel.open:
        return
    with panel:
        if source == 'sample':
            st.caption('Bộ kiểm thử đã có mẫu giá và nguồn đối chiếu riêng theo từng tình huống. '
                       'Nguồn nhập của danh mục vận hành được giữ tách biệt.')
            return
        from homenest.integrations.api_client import (integrity_references, integrity_import_references,
                                integrity_clear_references)
        try:
            metadata = integrity_references(_admin_token(), source=source)
        except (ValuationAPIError, RuntimeError, PermissionError) as error:
            st.warning(str(error))
            return
        revision = metadata.get('revision', 0)
        st.caption(f'{_count(metadata.get("count"))} mẫu bổ sung · Phiên bản {revision}')
        st.caption('Nguồn được lưu theo phiên bản và chụp cùng lượt quét. Thay đổi nguồn sẽ cập nhật bằng chứng '
                   'trước khi admin ghi kết luận; không lấy giá từ tóm tắt tìm kiếm.')
        st.download_button('Tải mẫu cột CSV',
            'id,title,property_type,transaction_type,price_vnd,area_m2,address,street,district,province,observed_at,source_url\n',
            file_name='nguon_gia_doi_chieu.csv', mime='text/csv', key='integrity_reference_template')
        upload = st.file_uploader('Tệp dữ liệu nguồn giá', type=['csv', 'json'], key='integrity_reference_upload',
                                  help='Tối đa 2 MB; mỗi mẫu cần giá, diện tích, vị trí, ngày và URL nguồn rõ ràng.')
        with st.container(horizontal=True):
            apply = st.button('Lưu nguồn & kiểm tra lại', key='integrity_reference_apply',
                              icon=':material/published_with_changes:', disabled=upload is None)
            clear = st.button('Bỏ nguồn bổ sung', key='integrity_reference_clear',
                              icon=':material/clear_all:', disabled=_count(metadata.get('count')) == 0)
        if apply or clear:
            try:
                token = _admin_token()
                if clear:
                    result = integrity_clear_references(revision, token, source=source)
                else:
                    data = upload.getvalue()
                    if len(data) > 2 * 1024 * 1024:
                        raise ValueError('Tệp nguồn giá vượt quá giới hạn 2 MB.')
                    result = integrity_import_references(
                        {'filename': upload.name, 'content': data.decode('utf-8-sig'), 'expected_revision': revision},
                        token, source=source)
                job = _mapping(result.get('latest_job'))
                if job.get('job_id'):
                    st.session_state._integrity_job_id = job['job_id']
                    st.session_state._integrity_job_source = source
                st.session_state.pop('_integrity_export', None)
                st.session_state._integrity_notice = 'Đã cập nhật nguồn giá. Hệ thống đang lập bằng chứng mới cho cùng hàng đợi.'
                st.rerun()
            except (ValuationAPIError, RuntimeError, PermissionError, ValueError, UnicodeError) as error:
                st.warning(str(error))


def _filters(source):
    if st.session_state.get('_integrity_filter_source') != source:
        st.session_state._integrity_filter_source = source
        st.session_state.integrity_page = 1
    with st.form(PREFIX + 'filters_form'):
        query = st.text_input('Tìm theo mã nhóm, mã tin, tiêu đề hoặc địa chỉ', max_chars=200, key=PREFIX + 'query')
        first, second, third = st.columns(3)
        status = first.selectbox('Trạng thái hồ sơ', list(STATUSES), format_func=STATUSES.get, key=PREFIX + 'status')
        confidence = second.selectbox('Mức tương tự', list(CONFIDENCE), format_func=CONFIDENCE.get, key=PREFIX + 'confidence')
        conflict = third.selectbox('Nhóm mâu thuẫn', list(CONFLICTS), format_func=CONFLICTS.get, key=PREFIX + 'conflict')
        left, right = st.columns(2)
        sort = left.selectbox('Thứ tự', list(SORTS), format_func=SORTS.get, key=PREFIX + 'sort')
        page_size = right.selectbox('Số nhóm mỗi trang', [10, 20, 50], key=PREFIX + 'page_size')
        submitted = st.form_submit_button('Áp dụng bộ lọc', icon=':material/filter_alt:', key=PREFIX + 'apply_filters')
    if submitted:
        st.session_state.integrity_page = 1
    return {'source': source, 'query': query.strip(), 'status': status, 'confidence': confidence, 'conflict': conflict,
            'sort': sort, 'page_size': page_size, 'page': st.session_state.get('integrity_page', 1)}


def _select_group_row():
    rows = st.session_state.get('integrity_group_queue', {}).get('selection', {}).get('rows', [])
    identifiers = st.session_state.get('_integrity_queue_ids', [])
    if rows and 0 <= rows[0] < len(identifiers):
        st.session_state.integrity_selected_group = identifiers[rows[0]]


def _reset_integrity_filters():
    st.session_state.update(integrity_query='', integrity_status='all', integrity_confidence='all',
                            integrity_conflict='all', integrity_sort='priority', integrity_page=1)


def _queue(response):
    groups = [_mapping(item) for item in _list(response.get('items'))]
    total = _count(response.get('total'))
    st.caption(f'{total} nhóm trong bộ lọc hiện tại. Mức tương tự là điểm quy tắc, không phải xác suất cùng tài sản.')
    if not groups:
        if total and _count(response.get('page', 1)) > 1:
            st.session_state.integrity_page = 1
            st.rerun()
        st.info('Chưa có nhóm phù hợp. Kết quả tự cập nhật khi hệ thống hoàn tất; đổi bộ lọc để xem các hồ sơ khác.',
                icon=':material/fact_check:')
        st.button('Xóa bộ lọc', key='integrity_reset_filters', icon=':material/filter_alt_off:',
                  on_click=_reset_integrity_filters)
        return None
    rows = []
    for group in groups:
        confidence = _mapping(group.get('duplicate_confidence'))
        recommendation = _mapping(group.get('recommendation'))
        state = _mapping(group.get('review_state'))
        rows.append({'Nhóm': group.get('group_id'), 'Số tin': len(_list(group.get('member_keys'))),
            'Tương tự': CONFIDENCE.get(confidence.get('level'), 'Cần kiểm tra'),
            'Mâu thuẫn': len(_list(group.get('conflicts'))),
            'Tin đề xuất giữ': recommendation.get('canonical_key') or 'Chưa đủ căn cứ',
            'Trạng thái': STATUSES.get(state.get('status', 'pending'), 'Chờ quyết định')})
    st.session_state._integrity_queue_ids = [group.get('group_id') for group in groups]
    st.caption('Chọn một dòng để mở ngay hồ sơ đối chiếu bên dưới.')
    st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch', key='integrity_group_queue',
                 on_select=_select_group_row, selection_mode='single-row')
    maximum = max(1, math.ceil(total / max(1, _count(response.get('page_size', 10)))))
    requested = st.session_state.get('integrity_page', 1)
    if type(requested) is not int or requested < 1 or requested > maximum:
        st.session_state.integrity_page = 1
    page = st.number_input('Trang danh sách nhóm', min_value=1, max_value=maximum, step=1, key='integrity_page')
    if page != response.get('page', 1):
        st.rerun()
    identifiers = [group.get('group_id') for group in groups if isinstance(group.get('group_id'), str)]
    if not identifiers:
        st.error('Báo cáo nhóm chưa đúng cấu trúc. Hãy kiểm tra lại.')
        return None
    if st.session_state.get('integrity_selected_group') not in identifiers:
        st.session_state.integrity_selected_group = identifiers[0]
    by_id = {group['group_id']: group for group in groups}
    return st.selectbox('Mở hồ sơ nhóm', identifiers, key='integrity_selected_group',
        format_func=lambda identifier: identifier + ' · ' + str(len(_list(by_id[identifier].get('member_keys')))) + ' tin')


def _member_label(member):
    return _text(member.get('key') or member.get('id'), 120)


def _comparison(group):
    members = [_mapping(item) for item in _list(group.get('members'))]
    conflicts = [_mapping(item) for item in _list(group.get('conflicts'))]
    conflict_fields = {item.get('field') for item in conflicts}
    fields = [('price', 'Giá chào'), ('unit_price', 'Đơn giá/m²'), ('area', 'Diện tích (m²)'),
              ('area_basis', 'Cơ sở diện tích'), ('type', 'Loại hình'), ('status', 'Nhu cầu'),
              ('address', 'Địa chỉ'), ('publisher_key', 'Định danh nguồn đăng'),
              ('source', 'Nguồn dữ liệu'), ('observed_at', 'Ngày dữ liệu')]
    rows = []
    for field, label in fields:
        row = {'Thuộc tính': label + (' · cần đối chiếu' if field in conflict_fields else '')}
        for member in members:
            value = member.get(field)
            row[_member_label(member)] = (_amount(value) if field in {'price', 'unit_price'} else
                display_time(value) if field == 'observed_at' else _text(value) or 'Chưa có')
        rows.append(row)
    frame = pd.DataFrame(rows)
    def highlight(row):
        return ['background-color: #e2eaf8; color: #7a4106' if 'cần đối chiếu' in str(row.iloc[0]) else '' for _ in row]
    st.dataframe(frame.style.apply(highlight, axis=1), hide_index=True, width='stretch')
    for offset in range(0, len(members), 3):
        columns = st.columns(min(3, len(members) - offset))
        for column, member in zip(columns, members[offset:offset + 3]):
            with column, st.container(border=True):
                st.badge(_member_label(member), icon=':material/article:', color='blue')
                st.text(_text(member.get('title'), 300) or 'Chưa có tiêu đề')
                st.text(_amount(member.get('price')) + ' · ' + (_text(member.get('area')) or '?') + ' m²')
                st.caption(literal_text(_text(member.get('address') or member.get('location'), 400) or 'Chưa có địa chỉ'))
                st.caption('Dữ liệu: ' + display_time(member.get('observed_at')))
                if url := _safe_url(member.get('url')):
                    st.link_button('Mở nguồn gốc', url, icon=':material/open_in_new:')
    st.subheader('Mâu thuẫn cần giải quyết', anchor=False)
    if not conflicts:
        st.info('Chưa phát hiện mâu thuẫn theo các trường hiện có. Điều này chưa xác minh nội dung tin là đúng.')
    for conflict in conflicts:
        with st.container(border=True):
            st.badge({'high': 'Cần chú ý', 'medium': 'Cần đối chiếu', 'info': 'Thông tin bối cảnh'}.get(
                conflict.get('severity'), 'Cần kiểm tra'), color='red' if conflict.get('severity') == 'high' else 'orange')
            st.text(_text(conflict.get('message') or conflict.get('code'), 1500))
            if conflict.get('resolution'):
                st.caption(literal_text(_text(conflict['resolution'], 1500)))
            if conflict.get('training_critical'):
                st.caption('Mâu thuẫn này ảnh hưởng điều kiện dùng dữ liệu huấn luyện.')
    with st.expander('Bằng chứng tương đồng từng cặp', icon=':material/link:'):
        for item in _list(group.get('evidence')):
            if not isinstance(item, Mapping):
                continue
            st.text(_text(item.get('left_key')) + ' ↔ ' + _text(item.get('right_key')))
            for reason in _list(item.get('reasons'))[:10]:
                st.text('• ' + _text(reason))
        st.caption('A giống B và B giống C không đủ kết luận A giống C. Những liên kết chưa nhất quán cần admin xác minh.')


def _quality(group):
    quality = _mapping(group.get('listing_quality'))
    recommendation = _mapping(group.get('recommendation'))
    canonical = recommendation.get('canonical_key')
    with st.container(border=True, key='integrity_recommendation'):
        st.subheader('Đề xuất của hệ thống', anchor=False)
        if canonical:
            st.success('Tin đại diện tạm thời được đề xuất: ' + _text(canonical), icon=':material/bookmark:')
        else:
            st.warning('Chưa đủ căn cứ chọn tin đại diện. Cần admin kiểm tra thêm.', icon=':material/search:')
        for reason in _list(recommendation.get('reasons'))[:8]:
            st.text('• ' + _text(reason))
        if recommendation.get('exclude_from_training'):
            st.warning('Đề nghị giữ nhóm ngoài dữ liệu huấn luyện khi mâu thuẫn quan trọng chưa được giải quyết.')
        for step in _list(recommendation.get('next_steps'))[:8]:
            st.text('• ' + _text(step))
        st.caption('Tin đại diện phục vụ tổ chức dữ liệu; không xác nhận quyền sở hữu, giá đúng hay người đăng gian lận.')
    rows = []
    for member in _list(group.get('members')):
        if not isinstance(member, Mapping):
            continue
        key = member.get('key')
        item = _mapping(quality.get(key))
        components = _mapping(item.get('components'))
        rows.append({'Tin': key, 'Điểm chất lượng': item.get('score'),
            'Đầy đủ': components.get('completeness'), 'Nhất quán': components.get('consistency'),
            'Cập nhật': components.get('freshness'), 'Bằng chứng ảnh': components.get('image_evidence'),
            'Xác minh': 'Chưa đủ dữ liệu xác minh' if item.get('verification_status') == 'insufficient_evidence' else _text(item.get('verification_status'))})
    st.subheader('Chất lượng từng tin', anchor=False)
    st.caption('Điểm 0–100 được tính theo công thức, không phải xác suất tin đúng. Nội dung đầy đủ hoặc tài khoản lâu năm không chứng minh quyền sở hữu.')
    st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch',
        column_config={'Điểm chất lượng': st.column_config.ProgressColumn(min_value=0, max_value=100, format='%.1f')})
    with st.expander('Công thức và lý do chấm điểm', icon=':material/functions:'):
        for key, raw in quality.items():
            item = _mapping(raw)
            st.text(_text(key))
            st.text(_text(item.get('formula'), 2000))
            for reason in _list(item.get('reasons'))[:10]:
                st.text('• ' + _text(reason))


def _decision(group, token, stale, source):
    state = _mapping(group.get('review_state'))
    group_id, fingerprint = group.get('group_id'), group.get('fingerprint')
    version = _count(state.get('review_version'))
    context = (source, group_id, fingerprint, version)
    if st.session_state.get('_integrity_decision_context') != context:
        st.session_state._integrity_decision_context = context
        for key in ('integrity_action', 'integrity_canonical', 'integrity_note', 'integrity_confirmed',
                    'integrity_resolved_conflicts', 'integrity_revert_note', 'integrity_revert_confirmed'):
            st.session_state.pop(key, None)
    members = {member['key']: member for member in _list(group.get('members')) if isinstance(member, Mapping) and isinstance(member.get('key'), str)}
    recommendation = _mapping(group.get('recommendation'))
    suggested = recommendation.get('canonical_key')
    if 'integrity_action' not in st.session_state:
        st.session_state.integrity_action = 'NEEDS_MANUAL_REVIEW'
    if 'integrity_canonical' not in st.session_state:
        st.session_state.integrity_canonical = suggested if suggested in members else None
    action = st.selectbox('Quyết định cho nhóm', list(ACTIONS), format_func=ACTIONS.get, key='integrity_action')
    needs_canonical = action in {'KEEP_CANONICAL', 'LINK_AS_DUPLICATE'}
    with st.form('integrity_review_form'):
        canonical = st.selectbox('Tin được chọn làm đại diện', [None, *members], key='integrity_canonical',
            format_func=lambda key: 'Chọn tin sau khi kiểm tra' if key is None else _text(key) + ' · ' + _text(members[key].get('title'), 100),
            disabled=not needs_canonical)
        if action == 'LINK_AS_DUPLICATE':
            st.caption('Liên kết các tin trong nhóm vào tin đã chọn; giữ nguyên tất cả bản ghi gốc.')
        elif action == 'EXCLUDE_FROM_TRAINING':
            st.caption('Thay đổi lớp dữ liệu huấn luyện cho cả nhóm; bài đăng gốc vẫn được giữ nguyên.')
        critical_conflicts = {
            item.get('code'): item.get('message', item.get('code'))
            for item in _list(group.get('conflicts'))
            if isinstance(item, Mapping) and item.get('training_critical') is True
            and isinstance(item.get('code'), str)
        }
        resolved_conflicts = st.multiselect(
            'Mâu thuẫn trọng yếu đã được đối chiếu bằng bằng chứng',
            list(critical_conflicts),
            format_func=lambda code: _text(critical_conflicts[code], 180),
            disabled=action != 'LINK_AS_DUPLICATE',
            key='integrity_resolved_conflicts',
            help='Chỉ đánh dấu sau khi đã kiểm tra. Tin đại diện vẫn bị loại khỏi huấn luyện nếu còn mâu thuẫn trọng yếu.',
        )
        note = st.text_area('Lý do quyết định và bằng chứng đã kiểm tra', max_chars=2000, key='integrity_note')
        confirmed = st.checkbox('Tôi đã kiểm tra bằng chứng và phạm vi tác động của quyết định này', key='integrity_confirmed')
        saved = st.form_submit_button('Lưu kết luận chung cho nhóm', icon=':material/save:', type='primary',
            disabled=bool(stale), key='integrity_review_save')
    if saved:
        try:
            token = _admin_token()
            if stale:
                raise ValueError('Nguồn đã thay đổi. Hãy kiểm tra lại trước khi ghi quyết định.')
            if not confirmed or not isinstance(note, str) or not 10 <= len(note.strip()) <= 2000:
                raise ValueError('Cần xác nhận đã kiểm tra và nhập lý do từ 10 đến 2.000 ký tự.')
            if needs_canonical and canonical not in members:
                raise ValueError('Chọn một tin trong nhóm để làm đại diện.')
            if action == 'LINK_AS_DUPLICATE' and set(critical_conflicts) - set(resolved_conflicts):
                raise ValueError('Đối chiếu và xác nhận từng mâu thuẫn trọng yếu trước khi cho bản đại diện vào huấn luyện.')
            payload = {'action': action, 'note': note.strip(), 'expected_fingerprint': fingerprint,
                       'expected_review_version': version, 'canonical_key': canonical if needs_canonical else None,
                       'resolved_conflict_codes': resolved_conflicts if action == 'LINK_AS_DUPLICATE' else []}
            payload['idempotency_key'] = _idempotency({'group_id': group_id, **payload})
            integrity_review(group_id, payload, token, source=source)
            st.session_state._integrity_notice = 'Đã ghi quyết định và audit log. Các bản ghi gốc được giữ nguyên.'
            st.session_state.integrity_detail_open = False
            st.rerun()
        except (ValueError, ValuationAPIError, RuntimeError, PermissionError) as error:
            st.error(str(error))
    st.subheader('Lịch sử xử lý', anchor=False)
    try:
        history = integrity_audit(
            {'group_id': group_id, 'page': 1, 'page_size': 20, 'source': source}, token)
    except (ValuationAPIError, RuntimeError) as error:
        st.warning(str(error))
        return
    items = [_mapping(item) for item in _list(history.get('items'))]
    if not items:
        st.info('Nhóm này chưa có quyết định của admin.')
    for item in items:
        with st.container(border=True):
            st.text(ACTIONS.get(item.get('action'), _text(item.get('action')) or 'Cập nhật trạng thái'))
            st.caption(display_time(item.get('created_at')) + ' · ' + _text(item.get('actor'), 320))
            st.text(_text(item.get('note'), 2000))
    last_action = state.get('last_action_id')
    if last_action:
        with st.expander('Sửa quyết định gần nhất bằng hoàn tác', icon=':material/undo:'):
            st.caption('Hoàn tác trạng thái/liên kết gần nhất bằng một audit mới. Lịch sử cũ và dữ liệu gốc vẫn giữ nguyên.')
            with st.form('integrity_revert_form'):
                note = st.text_area('Lý do hoàn tác', max_chars=2000, key='integrity_revert_note')
                confirmed = st.checkbox('Tôi đã kiểm tra và muốn hoàn tác quyết định gần nhất', key='integrity_revert_confirmed')
                revert = st.form_submit_button('Hoàn tác quyết định gần nhất', icon=':material/undo:',
                                              disabled=bool(stale), key='integrity_revert_save')
            if revert:
                try:
                    token = _admin_token()
                    if stale or not confirmed or not 10 <= len(note.strip()) <= 2000:
                        raise ValueError('Cần nguồn hiện tại, xác nhận hoàn tác và lý do từ 10 đến 2.000 ký tự.')
                    payload = {'note': note.strip(), 'expected_review_version': version}
                    payload['idempotency_key'] = _idempotency({'action_id': last_action, **payload})
                    integrity_revert(last_action, payload, token, source=source)
                    st.session_state._integrity_notice = 'Đã hoàn tác trạng thái bằng audit mới. Bạn có thể kiểm tra và ghi quyết định khác.'
                    st.session_state.integrity_detail_open = False
                    st.rerun()
                except (ValueError, ValuationAPIError, RuntimeError, PermissionError) as error:
                    st.error(str(error))


# ---------------------------------------------------------------------------
# Simple workspace: one queue for the whole system, plain words, three choices.
# The detailed evidence and every technical control stay available below,
# folded away, so nothing an expert needs was removed.
# ---------------------------------------------------------------------------

VIEWS = {'open': 'Cần xem', 'all': 'Tất cả'}
ORIGINS = {'all': 'Mọi loại tin', 'member': 'Có tin thành viên đăng', 'market': 'Chỉ tin thu thập từ web'}
SIMPLE_STATUS = {'pending': 'Cần xem', 'verification_requested': 'Đang chờ xác minh', 'manual_review': 'Cần xem kỹ',
                 'resolved': 'Đã xử lý', 'excluded': 'Đã xử lý', 'not_duplicate': 'Đã xử lý · khác căn'}
CHOICES = {'same': 'Cùng một căn nhà', 'different': 'Không phải cùng một căn', 'unsure': 'Chưa chắc, cần xác minh thêm'}
SIMPLE_PAGE_SIZE = 8
MEMBER_SOURCES = {'', 'catalog', 'homenest', 'member', 'user'}


def _origin(member):
    source = member.get('source')
    return 'member' if not isinstance(source, str) or source.strip().lower() in MEMBER_SOURCES else 'market'


def _origin_label(member):
    if _origin(member) == 'member':
        return 'Tin thành viên đăng'
    source = _text(member.get('source'), 40).lower()
    name = 'Alonhadat' if 'alonhadat' in source else 'Homedy' if 'homedy' in source else 'web'
    return 'Tin thu thập từ ' + name


def _range(values, formatter):
    values = sorted(value for value in values if _number(value) is not None and value > 0)
    if not values:
        return None
    low, high = formatter(values[0]), formatter(values[-1])
    return low if low == high else low + ' – ' + high


def _area(value):
    return f'{value:,.0f}'.replace(',', '.') + ' m²'


def _reset_page():
    st.session_state.integrity_page = 1


def _queue_total(token, source, status):
    response = integrity_groups({'source': source, 'status': status, 'origin': 'all', 'query': '',
                                 'confidence': 'all', 'conflict': 'all', 'sort': 'priority',
                                 'page_size': 1, 'page': 1}, token)
    return _count(_mapping(response).get('total'))


def _simple_overview(summary, source, token):
    data = _mapping(summary.get('summary'))
    try:
        # Counted from the live review state, so a saved decision moves the
        # numbers at once instead of waiting for the next background scan.
        pending = _queue_total(token, source, 'open')
        resolved = max(0, _queue_total(token, source, 'all') - pending)
    except (ValuationAPIError, RuntimeError):
        pending = _count(data.get('pending_group_count', data.get('groups_pending')))
        resolved = _count(data.get('resolved_group_count', data.get('groups_resolved')))
    with st.container(horizontal=True, key='integrity_simple_kpis'):
        st.metric('Nhóm cần xem', pending, border=True)
        st.metric('Nhóm đã xử lý', resolved, border=True)
        st.metric('Tin đã kiểm tra', _count(data.get('analyzed_count')), border=True)
    if summary.get('stale'):
        st.info('Danh sách tin vừa thay đổi, hệ thống đang kiểm tra lại. Bạn đợi giây lát rồi lưu kết luận.',
                icon=':material/update:')
    _watch_integrity(source)


def _simple_filters():
    st.session_state.setdefault('integrity_view', 'open')
    st.session_state.setdefault('integrity_origin', 'all')
    with st.container(horizontal=True, vertical_alignment='bottom', key='integrity_simple_filters'):
        view = st.segmented_control('Hiển thị', list(VIEWS), format_func=VIEWS.get, key='integrity_view',
                                    on_change=_reset_page)
        origin = st.segmented_control('Loại tin', list(ORIGINS), format_func=ORIGINS.get, key='integrity_origin',
                                      on_change=_reset_page)
        query = st.text_input('Tìm tin', placeholder='Nhập tên đường, phường hoặc tiêu đề', max_chars=200,
                              key='integrity_query', on_change=_reset_page)
    return {'status': view or 'open', 'origin': origin or 'all', 'query': (query or '').strip()}


def _open_group(identifier):
    st.session_state.integrity_selected_group = identifier
    st.session_state.integrity_detail_open = True


def _close_group():
    st.session_state.integrity_detail_open = False


def _go_page(page):
    st.session_state.integrity_page = page


def _simple_queue(response):
    groups = [_mapping(item) for item in _list(response.get('items'))]
    total = _count(response.get('total'))
    if not groups:
        if total and _count(response.get('page', 1)) > 1:
            st.session_state.integrity_page = 1
            st.rerun()
        nothing_left = st.session_state.get('integrity_view', 'open') == 'open' and not st.session_state.get('integrity_query')
        st.success('Không còn nhóm tin trùng nào cần xem.' if nothing_left else 'Chưa có nhóm phù hợp.',
                   icon=':material/task_alt:')
        return None
    identifiers = [group.get('group_id') for group in groups if isinstance(group.get('group_id'), str)]
    if not identifiers:
        st.error('Danh sách nhóm chưa đúng cấu trúc. Hãy tải lại trang.')
        return None
    if st.session_state.get('integrity_selected_group') not in identifiers:
        st.session_state.integrity_selected_group = identifiers[0]
    selected = st.session_state.integrity_selected_group
    st.caption(f'{total} nhóm. Chọn Chi tiết để so sánh các tin trong nhóm và ra kết luận.')
    for index, group in enumerate(groups):
        identifier = group.get('group_id')
        if not isinstance(identifier, str):
            continue
        members = [_mapping(item) for item in _list(group.get('members'))]
        first = members[0] if members else {}
        state = _mapping(group.get('review_state')).get('status', 'pending')
        has_member = any(_origin(member) == 'member' for member in members)
        facts = [part for part in (
            _text(first.get('type'), 40),
            _range([member.get('price') for member in members], lambda value: money(value, compact=True)),
            _range([member.get('area') for member in members], _area)) if part]
        with st.container(border=True, horizontal=True, vertical_alignment='center', key=f'integrity_card_{index}'):
            with st.container(gap='small'):
                st.markdown(f'**{len(members)} tin giống nhau**' + (' · ' + ' · '.join(facts) if facts else ''))
                st.text(_text(first.get('address') or first.get('location') or first.get('title'), 140) or 'Chưa có địa chỉ')
                st.caption(SIMPLE_STATUS.get(state, 'Cần xem') + ' · '
                           + ('Có tin thành viên đăng' if has_member else 'Chỉ tin thu thập từ web'))
            st.button('Chi tiết', key=f'integrity_open_{index}', icon=':material/open_in_new:', width=130,
                      on_click=_open_group, args=(identifier,))
    pages = max(1, math.ceil(total / SIMPLE_PAGE_SIZE))
    if pages > 1:
        page = min(max(1, _count(response.get('page', 1))), pages)
        with st.container(horizontal=True, vertical_alignment='center', key='integrity_pager'):
            st.button('Trang trước', key='integrity_prev', icon=':material/chevron_left:', disabled=page <= 1,
                      on_click=_go_page, args=(page - 1,))
            st.caption(f'Trang {page}/{pages}')
            st.button('Trang sau', key='integrity_next', icon=':material/chevron_right:', disabled=page >= pages,
                      on_click=_go_page, args=(page + 1,))
    return selected


def _member_names(group):
    """Short, stable names ('Tin 1', 'Tin 2') instead of long technical keys."""
    members = [item for item in _list(group.get('members')) if isinstance(item, Mapping) and isinstance(item.get('key'), str)]
    return {member['key']: f'Tin {position}' for position, member in enumerate(members, 1)}


def _distinct(members, field, formatter=str):
    values = []
    for member in members:
        value = member.get(field)
        if value in (None, '') or (field in {'price', 'area'} and (_number(value) is None or value <= 0)):
            continue
        text = formatter(value)
        if text not in values:
            values.append(text)
    return ', '.join(values[:4])


def _plain_differences(group):
    """Turn rule codes into one short sentence per kind of difference."""
    members = [_mapping(item) for item in _list(group.get('members'))]
    lines = []
    for conflict in (_mapping(item) for item in _list(group.get('conflicts'))):
        field = conflict.get('field')
        if field == 'price':
            line = 'Giá khác nhau: ' + _distinct(members, 'price', lambda value: money(value, compact=True))
        elif field in {'area', 'area_basis', 'unit_price'}:
            line = 'Diện tích khác nhau: ' + _distinct(members, 'area', _area) if field != 'unit_price' else None
        elif field == 'type':
            line = 'Loại nhà khác nhau: ' + _distinct(members, 'type', lambda value: _text(value, 40))
        elif field == 'rental_period':
            line = 'Một tin để bán, tin khác cho thuê (hoặc khác kỳ thuê)'
        elif field in {'bedrooms', 'bathrooms', 'floors', 'floor_count', 'bedroom_count', 'bathroom_count'}:
            line = 'Số phòng hoặc số tầng ghi khác nhau'
        elif field == 'publisher_key':
            line = 'Do nhiều người khác nhau đăng'
        elif field == 'contact':
            line = 'Số điện thoại liên hệ khác nhau'
        elif field in {'address', 'location'}:
            line = 'Địa chỉ ghi không khớp hoàn toàn'
        elif field == 'images':
            line = 'Ảnh của các tin khác nhau'
        else:
            line = _text(conflict.get('message') or conflict.get('code'), 200)
        if line and not line.endswith(': ') and line not in lines:
            lines.append(line)
    return lines


def _simple_compare(group):
    members = [_mapping(item) for item in _list(group.get('members'))]
    names = _member_names(group)
    suggested = _mapping(group.get('recommendation')).get('canonical_key')
    differences = _plain_differences(group)
    st.subheader(f'So sánh {len(members)} tin', anchor=False)
    if differences:
        with st.container(border=True, key='integrity_differences'):
            st.markdown('**Điểm khác nhau**')
            for line in differences[:5]:
                st.text('• ' + line)
    else:
        st.success('Các thông tin chính giống nhau.', icon=':material/check_circle:')
    for offset in range(0, len(members), 2):
        columns = st.columns(2)
        for column, member in zip(columns, members[offset:offset + 2]):
            with column, st.container(border=True):
                with st.container(horizontal=True, gap='small'):
                    st.badge(names.get(member.get('key'), 'Tin'), color='gray')
                    st.badge(_origin_label(member), color='blue' if _origin(member) == 'member' else 'violet')
                    if member.get('key') == suggested:
                        st.badge('Gợi ý giữ', color='green', icon=':material/star:')
                st.text(_text(member.get('title'), 200) or 'Chưa có tiêu đề')
                area = _number(member.get('area'))
                st.markdown('**' + _amount(member.get('price')) + '**' + (' · ' + _area(area) if area else ''))
                st.caption(literal_text(_text(member.get('address') or member.get('location'), 300) or 'Chưa có địa chỉ'))
                if url := _safe_url(member.get('url')):
                    st.link_button('Mở tin gốc', url, icon=':material/open_in_new:')


def _simple_decision(group, stale, source):
    state = _mapping(group.get('review_state'))
    group_id, fingerprint = group.get('group_id'), group.get('fingerprint')
    version = _count(state.get('review_version'))
    context = (source, group_id, fingerprint, version)
    if st.session_state.get('_integrity_simple_context') != context:
        st.session_state._integrity_simple_context = context
        for key in ('integrity_choice', 'integrity_keep', 'integrity_simple_note'):
            st.session_state.pop(key, None)
    names = _member_names(group)
    members = {member['key']: member for member in _list(group.get('members'))
               if isinstance(member, Mapping) and member.get('key') in names}
    suggested = _mapping(group.get('recommendation')).get('canonical_key')
    critical = [item for item in _list(group.get('conflicts'))
                if isinstance(item, Mapping) and item.get('training_critical') is True]
    with st.container(border=True, key='integrity_simple_decision'):
        st.subheader('Kết luận của bạn', anchor=False)
        status = state.get('status', 'pending')
        if status != 'pending':
            kept = names.get(state.get('canonical_key'))
            st.caption('Kết luận hiện tại: ' + SIMPLE_STATUS.get(status, 'Đã xử lý') + (' · giữ ' + kept if kept else ''))
        choice = st.radio('Các tin này là', list(CHOICES), format_func=CHOICES.get, index=None,
                          key='integrity_choice')
        keep = None
        if choice == 'same':
            options = list(members)
            if st.session_state.get('integrity_keep') not in options:
                st.session_state.integrity_keep = suggested if suggested in options else (options[0] if options else None)
            keep = st.radio('Giữ lại tin nào?', options, key='integrity_keep',
                            format_func=lambda key: names[key] + ' · ' + _amount(members[key].get('price')) + ' · '
                            + _text(members[key].get('title'), 60) + (' (gợi ý)' if key == suggested else ''))
            st.caption('Các tin còn lại được đánh dấu là tin trùng. Không tin nào bị xóa.')
            if critical:
                st.caption('Vì các tin còn khác nhau ở điểm quan trọng, nhóm này tạm chưa dùng để huấn luyện mô hình giá.')
        elif choice == 'unsure':
            st.caption('Nhóm được chuyển sang "Đang chờ xác minh" để kiểm tra lại sau.')
        extra = st.text_input('Ghi chú thêm (không bắt buộc)', max_chars=500, key='integrity_simple_note')
        save = st.button('Lưu kết luận', type='primary', icon=':material/check:', key='integrity_simple_save',
                         disabled=bool(stale) or choice is None)
    if save:
        try:
            token = _admin_token()
            if stale:
                raise ValueError('Danh sách tin vừa thay đổi. Đợi hệ thống cập nhật rồi lưu lại.')
            if choice == 'same':
                if keep not in members:
                    raise ValueError('Chọn tin muốn giữ lại.')
                # Linking also clears the duplicates for training; with an open
                # critical difference the kept listing is recorded without that claim.
                action = 'KEEP_CANONICAL' if critical else 'LINK_AS_DUPLICATE'
                note = f'Admin xác nhận các tin là cùng một căn nhà; giữ {names[keep]} ({keep}).'
            elif choice == 'different':
                action, note = 'MARK_AS_NOT_DUPLICATE', 'Admin xác nhận các tin là những căn nhà khác nhau.'
            else:
                action, note = 'REQUEST_VERIFICATION', 'Admin chưa chắc chắn; cần xác minh thêm thông tin của nhóm.'
            if isinstance(extra, str) and extra.strip():
                note += ' Ghi chú: ' + extra.strip()
            payload = {'action': action, 'note': note[:2000], 'expected_fingerprint': fingerprint,
                       'expected_review_version': version,
                       'canonical_key': keep if action in {'KEEP_CANONICAL', 'LINK_AS_DUPLICATE'} else None,
                       'resolved_conflict_codes': []}
            payload['idempotency_key'] = _idempotency({'group_id': group_id, **payload})
            result = _mapping(integrity_review(group_id, payload, token, source=source))
            saved_state = _mapping(result.get('review_state'))
            st.session_state._integrity_last_decision = {
                'group_id': group_id, 'source': source, 'label': CHOICES[choice],
                'action_id': result.get('action_id') or saved_state.get('last_action_id'),
                'version': _count(result.get('review_version', saved_state.get('review_version', version + 1)))}
            st.session_state.integrity_detail_open = False
            st.rerun()
        except (ValueError, ValuationAPIError, RuntimeError, PermissionError) as error:
            st.error(str(error))
    last_action = state.get('last_action_id')
    recent = _mapping(st.session_state.get('_integrity_last_decision'))
    if (last_action and state.get('status', 'pending') != 'pending' and recent.get('group_id') != group_id
            and st.button('Hoàn tác kết luận này', icon=':material/undo:', key='integrity_undo_current',
                                 disabled=bool(stale))):
        try:
            token = _admin_token()
            payload = {'note': 'Admin hoàn tác kết luận gần nhất để xem lại nhóm tin.', 'expected_review_version': version}
            payload['idempotency_key'] = _idempotency({'action_id': last_action, **payload})
            integrity_revert(last_action, payload, token, source=source)
            st.session_state._integrity_notice = 'Đã hoàn tác. Nhóm tin trở lại trạng thái trước đó.'
            st.session_state.integrity_detail_open = False
            st.rerun()
        except (ValueError, ValuationAPIError, RuntimeError, PermissionError) as error:
            st.error(str(error))


def _last_decision_banner(source):
    """The decided group usually leaves the 'Cần xem' list, so its undo lives here."""
    recent = _mapping(st.session_state.get('_integrity_last_decision'))
    if not recent or recent.get('source') != source:
        return
    with st.container(border=True, horizontal=True, vertical_alignment='center', key='integrity_last_decision'):
        st.markdown(':green[:material/check_circle:] Đã lưu kết luận: **' + _text(recent.get('label'), 80) + '**.')
        undo = st.button('Hoàn tác', icon=':material/undo:', key='integrity_undo',
                         disabled=not recent.get('action_id'))
        st.button('Đóng', key='integrity_last_close',
                  on_click=lambda: st.session_state.pop('_integrity_last_decision', None))
    if undo:
        try:
            token = _admin_token()
            payload = {'note': 'Admin hoàn tác kết luận gần nhất để xem lại nhóm tin.',
                       'expected_review_version': _count(recent.get('version'))}
            payload['idempotency_key'] = _idempotency({'action_id': recent['action_id'], **payload})
            integrity_revert(recent['action_id'], payload, token, source=source)
            st.session_state.pop('_integrity_last_decision', None)
            st.session_state.integrity_selected_group = recent.get('group_id')
            st.session_state.integrity_view = 'all'
            st.session_state._integrity_notice = 'Đã hoàn tác. Nhóm tin trở lại trạng thái trước đó.'
            st.rerun()
        except (ValueError, ValuationAPIError, RuntimeError, PermissionError) as error:
            st.error(str(error))


def _technical_detail(group, open_detail, token, stale, source):
    with st.expander('Xem bằng chứng chi tiết', icon=':material/troubleshoot:', key='integrity_detail_panel'):
        pair = select_group_pair(group)
        if pair is not None:
            labels = ['Hai tin & bằng chứng', 'Giá & nguồn so sánh', 'Mâu thuẫn của nhóm', 'Chất lượng & đề xuất']
            renderers = [lambda: render_pair_evidence(pair, open_detail=open_detail), lambda: render_pair_market(pair),
                         lambda: _comparison(group), lambda: _quality(group)]
        else:
            labels = ['So sánh & mâu thuẫn', 'Chất lượng & đề xuất']
            renderers = [lambda: _comparison(group), lambda: _quality(group)]
        if st.session_state.get('integrity_detail_tabs') not in labels:
            st.session_state.integrity_detail_tabs = labels[0]
        tabs = st.tabs(labels, on_change='rerun', key='integrity_detail_tabs')
        for tab, renderer in zip(tabs, renderers):
            if tab.open:
                with tab:
                    renderer()
        render_legacy_history(group)
    with st.expander('Quyết định nâng cao và lịch sử', icon=':material/history:', key='integrity_advanced_panel'):
        st.caption('Dành cho trường hợp đặc biệt: loại khỏi dữ liệu huấn luyện, xác nhận từng mâu thuẫn, ghi lý do chi tiết.')
        _decision(group, token, stale, source)


@st.dialog('So sánh tin trùng', width='large', on_dismiss=_close_group)
def _group_dialog(group_id, open_detail, token, stale, source):
    """Comparison and decision for one group, shown in a pop-up over the group list."""
    st.button('Đóng, quay lại danh sách', key='integrity_close_detail', icon=':material/close:',
              on_click=_close_group)
    try:
        group = integrity_group(group_id, token, source=source)
    except (ValuationAPIError, RuntimeError) as error:
        st.error(str(error))
        return
    stale = bool(stale or group.get('stale'))
    _simple_compare(group)
    _simple_decision(group, stale, source)
    _technical_detail(group, open_detail, token, stale, source)


def render_listing_integrity(*, open_detail=None):
    """Entry point used only by the administrator route in app.py."""
    try:
        token = _admin_token()
    except (PermissionError, RuntimeError) as error:
        st.error(str(error))
        return
    _load_style()
    admin_heading('Tin trùng cần xem',
                  'Hệ thống tự tìm các tin có thể là cùng một căn nhà. Bạn chỉ cần so sánh và chọn kết luận.',
                  'KIỂM DUYỆT')
    if notice := st.session_state.pop('_integrity_notice', None):
        st.success(_text(notice))
    # The source picker sits in the folded tools at the bottom of the page. A
    # save reruns the page before that widget is drawn, which would otherwise
    # drop its value and silently switch the admin back to the default source.
    if PREFIX + 'source' not in st.session_state and st.session_state.get('_integrity_source_kept') in SOURCES:
        st.session_state[PREFIX + 'source'] = st.session_state._integrity_source_kept
    source = st.session_state.get(PREFIX + 'source', 'catalog')
    if source not in SOURCES:
        source = 'catalog'
    st.session_state._integrity_source_kept = source
    _last_decision_banner(source)
    if source == 'sample':
        st.info('Đang xem bộ dữ liệu kiểm thử. Kết luận ở đây không ảnh hưởng tin thật.', icon=':material/science:')
        st.button('Quay về danh sách thật', key='integrity_open_catalog', icon=':material/inventory_2:',
                  on_click=set_review_source, args=('catalog',))
    summary, group, stale, watched = {}, None, False, False
    try:
        summary = integrity_summary(token, source=source)
        st.session_state._integrity_watch_signature = _summary_signature(summary, source)
        _ensure_scan(token, summary, source)
        _simple_overview(summary, source, token)
        watched = True
        filters = _simple_filters()
        if st.session_state.get('_integrity_filter_source') != source:
            st.session_state._integrity_filter_source = source
            st.session_state.integrity_page = 1
        page = st.session_state.get('integrity_page', 1)
        page = page if type(page) is int and page >= 1 else 1
        response = integrity_groups({'source': source, **filters, 'confidence': 'all', 'conflict': 'all',
                                     'sort': 'priority', 'page_size': SIMPLE_PAGE_SIZE, 'page': page}, token)
        selected = _simple_queue(response)
        if selected is not None and st.session_state.get('integrity_detail_open'):
            group = selected
            stale = bool(summary.get('stale') or response.get('stale'))
    except (ValuationAPIError, RuntimeError) as error:
        st.error(str(error))
        if not watched:
            st.session_state._integrity_watch_signature = (source, 'unavailable')
            _watch_integrity(source)
    if group is not None:
        _group_dialog(group, open_detail, token, stale, source)
    with st.expander('Công cụ nâng cao', icon=':material/tune:', key='integrity_tools_panel'):
        if source != 'sample':
            st.button('Mở bộ dữ liệu kiểm thử', key='integrity_open_samples', icon=':material/science:',
                      on_click=set_review_source, args=('sample',))
        _scan_controls(token, summary)
