"""Native administrator cards for nationwide source coverage and review advice."""

from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
import json
import math

import pandas as pd
import streamlit as st

from homenest.integrations.api_client import (ValuationAPIError, save_verified_micro_location_features,
                        post)
from homenest.valuation.micro_location_engine import FEATURE_SPECS
from homenest.valuation.micro_location_view import VALUE_LABELS
from homenest.national_price.national_price_agent import national_coverage
from homenest.auth.session_auth import api_bearer_token, current_identity
from homenest.admin.admin_ui import money


def render_national_coverage(references, policy, *, government=None):
    from homenest.government_land.government_land_view import render_government_admin
    render_government_admin()
    report = national_coverage(references, policy, government=government)
    with st.expander('Nguồn giá trên toàn quốc · theo dõi mức bao phủ', icon=':material/public:'):
        st.caption('Agent tra đúng địa chỉ trong kho nguồn đã nhập. Chưa có dữ liệu toàn quốc đầy đủ; '
                   'một vài dòng giá không đại diện cho cả tỉnh.')
        if report.get('government_snapshot_truncated'):
            st.warning('Bảng thống kê giới hạn 20.000 dòng Nhà nước; tra cứu từng địa chỉ lấy snapshot riêng. Không coi đây là tổng số đầy đủ.')
        columns = st.columns(3)
        columns[0].metric('Tỉnh/thành có nguồn dùng được', f'{report["provinces_with_evidence"]}/{report["province_count"]}')
        columns[1].metric('Dòng giá đất đã xác minh', report['government_rows'])
        columns[2].metric('Mẫu thị trường còn hạn', report['market_rows'])
        st.dataframe(pd.DataFrame([{
            'Mã tỉnh': row['province_code'], 'Tỉnh/thành': row['province'],
            'Bảng giá đất': row['government_rows'], 'Mẫu thị trường': row['market_rows'],
            'Đường có nguồn': row['streets_with_rows'], 'Chưa dùng được': row['unusable_rows'],
            'Phạm vi': 'Có dữ liệu một phần' if row['status'] == 'partial' else 'Chưa có nguồn',
            'Văn bản tìm được': (row.get('source_metadata') or {}).get('document_number') or '',
            'Trạng thái văn bản': {'metadata_verified': 'Đã kiểm tra thông tin văn bản',
                'metadata_conflict': 'Thông tin xung đột', 'missing': 'Cần xác minh'}.get(
                    (row.get('source_metadata') or {}).get('status'), 'Cần xác minh'),
            'Tài liệu gốc': (row.get('source_metadata') or {}).get('url'),
        } for row in report['provinces']]), hide_index=True, width='stretch',
            column_config={'Tài liệu gốc': st.column_config.LinkColumn(display_text='Mở văn bản')})
        discovery = report.get('source_discovery') or {}
        st.caption(f'Danh mục tìm nguồn: {discovery.get("metadata_verified", 0)} địa phương đã kiểm tra thông tin văn bản, '
                   f'{discovery.get("metadata_conflict", 0)} có thông tin xung đột. '
                   'Đây là đầu mối tra cứu; chưa tự nhập dòng giá hay xác nhận hiệu lực hiện tại.')
        if report['unresolved_rows']:
            st.warning(f'{report["unresolved_rows"]} dòng chưa ánh xạ được tỉnh/thành; cần chuẩn hóa trước khi sử dụng.')
        st.download_button('Tải báo cáo nguồn toàn quốc', json.dumps(report, ensure_ascii=False, indent=2),
                           file_name='bao_cao_nguon_gia_toan_quoc.json', mime='application/json',
                           key='national_coverage_download', icon=':material/download:')
        st.markdown('**Văn bản chính thức để bắt đầu đối chiếu**')
        for row in report['provinces']:
            if source := row['official_document']:
                st.link_button(source['title'], source['url'], icon=':material/open_in_new:')
        st.caption('Các liên kết trên chưa phải dữ liệu giá đã nhập. Hãy kiểm tra văn bản sửa đổi, '
                   'phụ lục, đơn vị, ngày hiệu lực và đúng vị trí trước khi xác minh nguồn.')
        st.markdown('**Nạp gói nguồn nhiều tỉnh/thành**')
        st.caption('CSV/JSON UTF-8, tối đa 20 MB và 50.000 dòng/lượt. Kiểm tra toàn bộ gói trước khi ghi; '
                   'giữ nguồn và lịch sử cũ. Dùng cấu trúc CSV mẫu ở phần nguồn tham chiếu.')
        upload = st.file_uploader('Gói bảng giá đất / mẫu thị trường đã chuẩn hóa', type=['csv', 'json'],
                                  max_upload_size=20, key='national_source_upload')
        reviewed = st.checkbox('Tôi đã đối chiếu từng dòng với tài liệu gốc và đúng đơn vị, vị trí, thời hạn',
                                key='national_source_reviewed')
        with st.container(horizontal=True):
            preview = st.button('Kiểm tra gói dữ liệu', disabled=upload is None, key='national_source_preview',
                                icon=':material/fact_check:')
            apply = st.button('Nhập gói nguồn đã kiểm tra', disabled=upload is None or not reviewed,
                              key='national_source_apply', icon=':material/upload:')
        if preview or apply:
            try:
                _admin()
                if upload is None or apply and reviewed is not True:
                    raise ValueError('Chọn gói nguồn và xác nhận đã đối chiếu trước khi nhập.')
                result = post('/api/v1/admin/price-agent/import', {
                    'filename': upload.name, 'content': upload.getvalue().decode('utf-8-sig'),
                    'apply': bool(apply), 'verify_sources': bool(apply and reviewed),
                }, api_bearer_token())
                st.success(f'{"Đã nhập" if apply else "Gói hợp lệ"}: {result["row_count"]} dòng tại '
                           f'{len(result["province_codes"])} tỉnh/thành. '
                           + ('Chạy lại Agent cho những tin cần cập nhật đánh giá.' if apply else 'Chưa ghi vào kho nguồn.'))
            except (ValueError, PermissionError, ValuationAPIError, UnicodeError) as error:
                st.error(str(error))


def render_national_dossier(dossier):
    if not isinstance(dossier, Mapping) or not dossier:
        return
    with st.container(border=True, key='national-agent-dossier'):
        st.subheader('Kết luận đề xuất cho admin', anchor=False)
        action = dossier.get('recommended_action')
        (st.error if action == 'request_changes' else st.success if action == 'consider_approval' else st.warning)(
            str(dossier.get('headline') or 'Cần admin kiểm tra hồ sơ'))
        confidence = {'supported': 'Có căn cứ đối chiếu', 'limited': 'Còn hạn chế',
                      'insufficient': 'Chưa đủ căn cứ'}.get(dossier.get('confidence'), 'Chưa đủ căn cứ')
        st.badge(confidence, icon=':material/fact_check:',
                 color='green' if dossier.get('confidence') == 'supported' else 'orange')
        assessment = dossier.get('price_assessment') or {}
        benchmark = assessment.get('benchmark') or {}
        period = {'month': '/tháng', 'day': '/ngày', 'year': '/năm'}.get(assessment.get('price_period'), '')
        def price(value):
            return (money(value, compact=True)
                    if type(value) in (int, float) and math.isfinite(value) and value > 0 else 'Chưa có')
        columns = st.columns(3)
        columns[0].metric('Giá chào /m²' + period, price(assessment.get('listing_unit_price_vnd_m2')))
        columns[1].metric('Mức đối chiếu /m²' + period, price(benchmark.get('unit_price_vnd_m2')))
        deviation = benchmark.get('deviation_pct')
        columns[2].metric('Chênh lệch', f'{deviation:+.1f}%' if type(deviation) in (int, float)
                          and math.isfinite(deviation) else 'Chưa rõ')
        evidence = dossier.get('evidence') or {}
        st.caption(f'Nguồn đất tại địa chỉ: {evidence.get("government_rows_at_address", 0)} · '
                   f'Mẫu thị trường độc lập: {evidence.get("independent_market_samples", 0)} · '
                   f'Thuộc tính vị trí đã xác minh: {len(evidence.get("verified_micro_fields", []))}')
        for finding in dossier.get('findings', [])[:8]:
            if isinstance(finding, Mapping) and finding.get('text'):
                st.text('• ' + str(finding['text']))
        if dossier.get('next_steps'):
            st.markdown('**Việc cần làm trước khi quyết định**')
            for step in dossier['next_steps'][:3]:
                st.text('• ' + str(step))
            if len(dossier['next_steps']) > 3:
                with st.expander('Xem thêm việc cần kiểm tra', icon=':material/checklist:'):
                    for step in dossier['next_steps'][3:15]:
                        st.text('• ' + str(step))
        features = dossier.get('micro_location') or {}
        with st.expander('Bằng chứng vị trí và mức độ xác minh', icon=':material/location_on:'):
            status_labels = {'verified': 'Đã xác minh', 'declared': 'Người đăng khai báo', 'missing': 'Chưa có dữ liệu'}
            def fact_value(value):
                if value is None:
                    return 'Chưa biết'
                if isinstance(value, bool):
                    return 'Có' if value else 'Không'
                return str(VALUE_LABELS.get(value, value))
            st.dataframe(pd.DataFrame([{
                'Thuộc tính': detail.get('label', key),
                'Giá trị': fact_value(detail.get('value')),
                'Trạng thái': status_labels.get(detail.get('status'), 'Chưa có dữ liệu'),
                'Căn cứ': (detail.get('source') or {}).get('title', ''),
                'Tham chiếu': (detail.get('source') or {}).get('reference', ''),
            } for key, detail in features.items() if isinstance(detail, Mapping)]),
                hide_index=True, width='stretch')
            for limitation in dossier.get('limitations', []):
                st.caption(str(limitation))
        st.caption('Agent lập đề xuất; admin quyết định công khai sau khi kiểm tra hồ sơ và lịch sử tin trùng.')


def _admin():
    identity = current_identity()
    if not isinstance(identity, Mapping) or identity.get('role') != 'Admin':
        raise PermissionError('Chỉ admin đã xác thực mới được xác minh dữ kiện.')


def render_verified_fact_editor(record, fingerprint, *, processing=False):
    """Optional administrator-only evidence entry; the seller form stays simple."""
    with st.expander('Xác minh dữ kiện và chạy lại Agent', icon=':material/verified:'):
        st.caption('Chỉ xác minh điều đã có bằng chứng. Để trống phần chưa biết; '
                   'tọa độ và tên đường không đủ xác nhận hẻm, ngập, tầng hay view.')
        prefix = f'national_fact_{record["id"]}'
        fields = st.multiselect('Thuộc tính có căn cứ để xác minh', list(FEATURE_SPECS),
            format_func=lambda field: FEATURE_SPECS[field]['label'], key=prefix + '_fields')
        with st.form(prefix + '_form'):
            values = {}
            for field in fields:
                spec = FEATURE_SPECS[field]
                key, label = prefix + '_' + field, spec['label']
                if spec['type'] == 'choice':
                    values[field] = st.selectbox(label, [None, *spec['options']],
                        format_func=lambda value: 'Chưa biết' if value is None else VALUE_LABELS.get(value, value), key=key)
                elif spec['type'] == 'boolean':
                    values[field] = st.selectbox(label, [None, True, False],
                        format_func=lambda value: 'Chưa biết' if value is None else 'Có' if value else 'Không', key=key)
                elif spec['type'] in {'number', 'integer'}:
                    integer = spec['type'] == 'integer'
                    values[field] = st.number_input(label, min_value=int(spec['min']) if integer else float(spec['min']),
                        max_value=int(spec['max']) if integer else float(spec['max']), value=None,
                        step=1 if integer else 0.1, key=key)
                else:
                    values[field] = st.text_input(label, max_chars=spec['max_length'], key=key)
            kind_labels = {'field_inspection': 'Khảo sát thực địa', 'public_record': 'Hồ sơ công khai',
                           'listing_document': 'Hồ sơ bất động sản', 'other': 'Nguồn khác đã kiểm tra'}
            source_kind = st.selectbox('Loại căn cứ', list(kind_labels), format_func=kind_labels.get, key=prefix + '_kind')
            source_title = st.text_input('Tên tài liệu / khảo sát', max_chars=200, key=prefix + '_source_title')
            source_reference = st.text_input('Số hồ sơ, trang hoặc mô tả bằng chứng', max_chars=1000, key=prefix + '_reference')
            source_url = st.text_input('URL HTTPS công khai, nếu có', max_chars=2000, key=prefix + '_url')
            local_zone = timezone(timedelta(hours=7))
            moment = datetime.now(local_zone)
            date_column, time_column = st.columns(2)
            observed_date = date_column.date_input('Ngày kiểm tra thực tế', value=moment.date(),
                format='DD/MM/YYYY', key=prefix + '_observed_date')
            observed_time = time_column.time_input('Giờ kiểm tra (giờ Việt Nam)', value=moment.time().replace(microsecond=0),
                key=prefix + '_observed_time')
            observed = datetime.combine(observed_date, observed_time, tzinfo=local_zone).isoformat(timespec='seconds')
            confirmed = st.checkbox('Tôi đã kiểm tra các dữ kiện này theo căn cứ đã ghi', key=prefix + '_confirmed')
            with st.container(horizontal=True):
                save_recheck = st.form_submit_button('Lưu & chạy lại Agent', type='primary',
                    disabled=processing or not fields or not fingerprint,
                    icon=':material/sync:', key=prefix + '_save_recheck')
                save = st.form_submit_button('Lưu bằng chứng xác minh', disabled=processing or not fields,
                                             icon=':material/save:', key=prefix + '_save')
        if save or save_recheck:
            try:
                _admin()
                if confirmed is not True or not values or any(value in (None, '') for value in values.values()):
                    raise ValueError('Cần nhập đầy đủ các dữ kiện đã chọn và xác nhận đã kiểm tra.')
                source = {'kind': source_kind, 'title': source_title,
                          'reference': source_reference, 'observed_at': observed}
                if source_url.strip():
                    source['url'] = source_url.strip()
                save_verified_micro_location_features(record['id'],
                    {'features': values, 'sources': {field: source for field in values}}, api_bearer_token())
                if save_recheck:
                    try:
                        _admin()
                        post(f'/api/v1/admin/listings/{record["id"]}/price-review/recheck',
                             {'expected_fingerprint': fingerprint}, api_bearer_token())
                    except (ValueError, PermissionError, ValuationAPIError) as error:
                        st.warning('Đã lưu bằng chứng nhưng chưa chạy lại được Agent. ' + str(error))
                    else:
                        st.session_state._publication_admin_notice = 'Đã lưu bằng chứng và chuyển tin vào hàng chờ Agent rà soát lại.'
                        st.rerun()
                else:
                    st.success('Đã lưu bằng chứng. Nhấn Chạy lại Agent để nhận đánh giá từ dữ liệu mới.')
            except (ValueError, PermissionError, ValuationAPIError) as error:
                st.error(str(error))
        if st.button('Chạy lại Agent với nguồn mới', key=prefix + '_recheck',
                     disabled=processing or not fingerprint, icon=':material/sync:'):
            try:
                _admin()
                post(f'/api/v1/admin/listings/{record["id"]}/price-review/recheck',
                     {'expected_fingerprint': fingerprint}, api_bearer_token())
                st.session_state._publication_admin_notice = 'Đã chuyển tin vào hàng chờ Agent rà soát lại.'
                st.rerun()
            except (ValueError, PermissionError, ValuationAPIError) as error:
                st.error(str(error))
