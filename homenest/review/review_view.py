"""Evidence-driven listing review workspace for administrators."""

from datetime import datetime, timezone
import json

import pandas as pd
import streamlit as st

from homenest.paths import PROJECT_ROOT
from homenest.admin.admin_ui import admin_heading, display_time, kpis, money, normalized, select_filter
from homenest.listings.listing_review import REVIEW_VERSION, distance_m
from homenest.listings.property_map import GeocodingError, geocode_address, google_maps_url
from homenest.review.review_service import (StaleReviewError, attach_decisions, decision_history, public_report,
                            save_catalog_decision, scan_listings)
from homenest.review.review_sources import (ReviewSourceError, load_pipeline_listings,
                            parse_market_upload, search_market_sources)
from homenest.data.storage import DataStoreError
from homenest.review.review_explanation import explain_case, case_caption, case_sort_key
from homenest.review.review_case_view import (render_case_brief, render_comparison, render_price_position,
                              render_case_download, render_listing_pair, literal_text)
from homenest.graph.graph_vietnamese import localize_evaluation


DECISION_LABELS = {'needs_verification': 'Cần xác minh',
                   'confirmed_duplicate': 'Xác nhận tin trùng',
                   'different_properties': 'Hai bất động sản khác nhau'}
SOURCE_LABELS = {'catalog': 'Danh mục HomeNest', 'mongo': 'Dữ liệu thu thập',
                 'market': 'Mẫu thị trường'}


@st.cache_data(ttl=120, max_entries=16, show_spinner=False)
def cached_scan(records, references=(), version=REVIEW_VERSION):
    return scan_listings(records, references=references)


def render_review_alert(records, navigate, *, show_alert=True):
    report = cached_scan(records, version=REVIEW_VERSION)
    try:
        report = attach_decisions(report)
    except DataStoreError as error:
        st.warning(str(error))
    pending = [case for case in report['cases'] if not case.get('decision')
               or case['decision']['decision'] == 'needs_verification']
    if pending and show_alert:
        st.warning(f'Trợ lý rà soát: {len(pending)} cặp tin cần quản trị viên kiểm tra. '
                   'Kết quả đã cập nhật theo danh mục hiện tại.', icon=':material/policy:')
        st.button('Mở báo cáo rà soát', key='admin_review_agent_open',
                  on_click=navigate, args=('duplicates',), icon=':material/fact_check:')
    return report


def _source_controls():
    with st.expander('Nguồn dữ liệu đối chiếu', expanded=False):
        st.caption('Danh mục luôn được quét lại khi nội dung thay đổi. Nguồn bổ sung chỉ được nạp khi bạn chọn thao tác bên dưới.')
        module_limit = st.number_input('Số tin gần nhất lấy từ nguồn thu thập', min_value=1, max_value=500,
                                       value=200, step=1, key='review_module_limit')
        with st.container(horizontal=True):
            if st.button('Nạp dữ liệu đã thu thập (MongoDB)', key='review_load_pipeline', icon=':material/database:'):
                try:
                    with st.spinner('Đang đọc nguồn dữ liệu đã thu thập…'):
                        loaded = load_pipeline_listings(limit=module_limit)
                    st.session_state.review_pipeline_records = loaded['records']
                    st.session_state.review_pipeline_info = loaded
                    st.success(f'Đã nạp {len(loaded["records"])} tin từ nguồn thu thập.')
                except ReviewSourceError as error:
                    st.warning(str(error))
            if st.button('Bỏ nguồn bổ sung', key='review_clear_sources', icon=':material/clear_all:'):
                for key in ('review_pipeline_records', 'review_pipeline_info', 'review_market_records'):
                    st.session_state.pop(key, None)
        upload = st.file_uploader('Nạp mẫu thị trường có nguồn (CSV hoặc JSON)', type=['csv', 'json'],
                                  key='review_market_upload', max_upload_size=2,
                                  help='Tối đa 500 dòng; giá VNĐ, diện tích m², loại, nhu cầu, địa chỉ, URL nguồn và ngày quan sát.')
        if st.button('Dùng tệp đối chiếu', key='review_apply_upload', disabled=upload is None):
            try:
                st.session_state.review_market_records = parse_market_upload(upload.getvalue(), upload.name)
                st.success('Đã nạp mẫu thị trường cho phiên rà soát này.')
            except ReviewSourceError as error:
                st.warning(str(error))
        template = 'id,title,type,status,price,area,street,district,province,url,observed_at\n'
        st.download_button('Tải biểu mẫu CSV', template.encode('utf-8-sig'), 'mau_doi_chieu.csv',
                           mime='text/csv', key='review_csv_template')
        st.caption('Điền dữ liệu tin thực tế vào biểu mẫu; giá VNĐ, diện tích m² và ngày ISO 8601. Tệp nạp chỉ dùng trong phiên hiện tại.')
        info = st.session_state.get('review_pipeline_info')
        if info:
            st.caption('Nguồn thu thập · lần nạp ' + display_time(info['fetched_at']))
            if info['truncated']:
                st.warning('Nguồn thu thập có nhiều tin hơn giới hạn đã chọn; báo cáo chỉ sử dụng phần dữ liệu vừa nạp.')
    return (st.session_state.get('review_pipeline_records', [])
            + st.session_state.get('review_market_records', []))


def _listing_rows(pair):
    return [{'Tin': label, 'Mã / nguồn': f'{record["id"]} · {SOURCE_LABELS.get(record["source"], record["source"])}',
             'Tiêu đề': record['title'], 'Địa chỉ': record['address'] or record['location'],
             'Đường': record['street'] or 'Chưa xác định',
             'Nhu cầu': record['status'], 'Giá chào (₫)': record['price'],
             'Diện tích (m²)': record['area'], 'Đơn giá (₫/m²)': record['unit_price'],
             'Ngày dữ liệu': display_time(record['observed_at'])}
            for label, record in (('A', pair['left']), ('B', pair['right']))]


def _market_panel(label, record, assessment):
    with st.container(border=True):
        st.subheader(f'Tin {label} · đối chiếu giá', anchor=False)
        if assessment['status'] != 'available':
            if (assessment['sample_count'] < 3 and record.get('unit_price') and record.get('type')
                    and record.get('status') and (record['status'] != 'Cho thuê' or record.get('rental_period'))):
                st.info(f'Chưa đủ mẫu độc lập ({assessment["sample_count"]}/3 mẫu tối thiểu).')
            else:
                st.info('Chưa thể kết luận về giá từ dữ liệu hiện tại. Xem nguyên nhân bên dưới.')
        else:
            st.metric('Trung vị mẫu tham chiếu / m²', money(assessment['median_unit_price']),
                      delta=('Tin đang xét lệch ' + f'{assessment["deviation_pct"]:+.1f}%'.replace('.', ',')),
                      delta_color='off')
            st.write('Khoảng tham chiếu / m²: '
                     + money(assessment['lower_unit_price']) + ' – ' + money(assessment['upper_unit_price']))
            st.caption(literal_text(f'{assessment["sample_count"]} mẫu độc lập · phạm vi: {assessment["scope"]}'))
        for reason in assessment['reasons']:
            st.caption(literal_text(reason))
        if assessment['comparables']:
            rows = [{'Tin': item['title'], 'Nguồn': SOURCE_LABELS.get(item['source'], item['source']), 'Địa chỉ': item['address'] or item['location'],
                     'Đường': item['street'] or 'Chưa xác định',
                     'Đơn giá (₫/m²)': item.get('benchmark_unit_price', item['unit_price']), 'Khoảng cách (m)': distance_m(record, item),
                     'Ngày dữ liệu': display_time(item['observed_at']), 'URL': item.get('url')}
                    for item in assessment['comparables']]
            st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch',
                         column_config={'URL': st.column_config.LinkColumn('Nguồn tin')})


def _location_and_search(case):
    for label, record in (('A', case['left']), ('B', case['right'])):
        st.link_button(f'Xem vị trí tin {label}', google_maps_url(record['latitude'], record['longitude'],
                                                              record['address'] or record['location']))
    st.caption('Khoảng cách là đường chim bay từ tọa độ đã lưu. Kết quả tìm địa chỉ là gợi ý để quản trị viên xác minh.')
    if st.button('Tra cứu địa chỉ tin A', key='review_geocode'):
        try:
            candidates = geocode_address(case['left']['address'] or case['left']['location'])
            if not candidates:
                st.info('Chưa tìm được địa chỉ phù hợp.')
            for candidate in candidates:
                st.text(candidate.get('label') or candidate.get('name') or 'Gợi ý địa chỉ')
                st.caption(f'Vĩ độ {candidate["latitude"]} · kinh độ {candidate["longitude"]}')
                st.link_button('Mở bản đồ gợi ý', google_maps_url(candidate['latitude'], candidate['longitude']))
        except GeocodingError as error:
            st.warning(str(error))
    if st.button('Tìm nguồn giá ngoài thị trường', key='review_web_search', icon=':material/travel_explore:'):
        try:
            with st.spinner('Đang tìm nguồn tin cùng vị trí…'):
                results = search_market_sources(case['left'])
            st.session_state.review_web_results = {'case_id': case['case_id'], 'fingerprint': case['fingerprint'],
                                                   'fetched_at': datetime.now(timezone.utc).isoformat(), 'results': results}
        except ReviewSourceError as error:
            st.warning(str(error))
    results = st.session_state.get('review_web_results', {})
    if results.get('case_id') == case['case_id'] and results.get('fingerprint') == case['fingerprint']:
        st.caption('Lần tìm nguồn · ' + display_time(results.get('fetched_at')))
        st.caption('Liên kết tìm kiếm để xác minh; nội dung tóm tắt chưa được dùng làm mẫu giá. '
                   'Chỉ mẫu có giá, diện tích, địa chỉ và ngày rõ ràng mới được đưa vào phép so sánh.')
        if not results['results']:
            st.info('Chưa tìm được nguồn phù hợp trong lần tra cứu này.')
        for result in results['results']:
            st.link_button(literal_text(result['title'] or 'Nguồn thị trường'), result['url'])
            st.text(result['content'])


def _reset_queue_filters():
    st.session_state.update(admin_duplicate_search='', review_status_filter='Tất cả',
                            review_priority_filter='Tất cả', review_queue_page=1)


def _refresh_scan(records, references):
    # Invalidate this evidence set only; other administrators retain their cache.
    cached_scan.clear(records, references, version=REVIEW_VERSION)
    st.session_state.pop('review_web_results', None)


def _review_overview(report, cases, references):
    pending = sum(not case.get('decision') or case['decision']['decision'] == 'needs_verification'
                  for case in cases)
    completed = len(cases) - pending
    with st.container(border=True, key='hn-review-overview'):
        with st.container(horizontal=True, vertical_alignment='center'):
            st.badge('Quản trị viên quyết định', color='blue', icon=':material/verified_user:')
            st.caption('Lần quét · ' + display_time(report['generated_at']) + ' · Giờ Việt Nam')
        kpis([('Cặp nghi trùng', report['total_pairs'], 'difference', 'Dấu hiệu cần kiểm tra, chưa phải xác nhận trùng.'),
              ('Cần xác minh', pending, 'policy', 'Trong các cặp có trong báo cáo này.'),
              ('Có dấu hiệu lệch giá', sum(bool(case.get('more_suspicious_key')) for case in cases), 'price_check', ''),
              ('Tin đã quét', report['scanned_count'], 'inventory_2', '')], key='hn-review-kpis')
        if cases:
            st.progress(completed / len(cases), text=f'Đã kết luận {completed}/{len(cases)} trường hợp trong báo cáo')
        st.caption(f'Nguồn đang dùng: danh mục HomeNest · {len(references)} tin bổ sung đã nạp trong phiên.')
    st.html('<div class="hn-review-workflow" aria-label="Quy trình rà soát">'
            '<div><span>01</span><strong>Chọn trường hợp</strong><small>Xem mức ưu tiên và vấn đề chính</small></div>'
            '<div><span>02</span><strong>Đối chiếu bằng chứng</strong><small>Hai tin gốc, giá và vị trí</small></div>'
            '<div><span>03</span><strong>Lưu kết luận</strong><small>Ghi căn cứ và người xác minh</small></div></div>')


def _queue_page(filtered):
    with st.container(horizontal=True, vertical_alignment='bottom', key='hn-review-pagination'):
        st.session_state.setdefault('review_queue_size', 20)
        size = select_filter('Số trường hợp mỗi trang', [10, 20, 50], 'review_queue_size')
        pages = max(1, (len(filtered) + size - 1) // size)
        page = select_filter('Trang hàng đợi', list(range(1, pages + 1)), 'review_queue_page')
        start = (page - 1) * size
        st.caption(f'Hiển thị {start + 1}–{min(start + size, len(filtered))} / {len(filtered)} trường hợp phù hợp')
    return filtered[start:start + size]


def _select_case(identifier):
    st.session_state.review_case_selected = identifier


def _select_queue_case():
    selection = st.session_state.get('review_case_queue', {}).get('selection', {}).get('rows', [])
    identifiers = st.session_state.get('_review_queue_ids', [])
    if selection and 0 <= selection[0] < len(identifiers):
        _select_case(identifiers[selection[0]])


def _decision_draft(case):
    """An unsaved note must not silently carry over to changed evidence."""
    identifier = case['case_id']
    versions = st.session_state.setdefault('review_draft_versions', {})
    if versions.get(identifier) != case['fingerprint']:
        current = case.get('decision') or {}
        st.session_state[f'review_decision_{identifier}'] = current.get('decision', 'needs_verification')
        st.session_state[f'review_note_{identifier}'] = current.get('note', '')
        versions[identifier] = case['fingerprint']
        # Keep this per-session bookkeeping bounded independently of page visits.
        if len(versions) > 100:
            del versions[next(iter(versions))]


def _case_history(case):
    with st.expander('Lịch sử xử lý trường hợp', icon=':material/history:'):
        try:
            entries = [entry for entry in decision_history() if entry.get('case_id') == case['case_id']]
        except DataStoreError as error:
            st.warning(str(error))
            return
        if not entries:
            st.caption('Chưa có quyết định được lưu cho cặp tin này.')
            return
        st.caption(f'{len(entries)} lần ghi nhận · hiển thị tối đa 10 lần gần nhất, mới nhất ở trên.')
        for entry in reversed(entries[-10:]):
            with st.container(border=True):
                current = entry.get('fingerprint') == case['fingerprint']
                st.badge('Bằng chứng hiện tại' if current else 'Bằng chứng phiên bản trước',
                         color='blue' if current else 'gray')
                st.text(DECISION_LABELS.get(entry.get('decision'), 'Quyết định chưa xác định'))
                st.caption(display_time(entry.get('created_at')))
                st.text('Người xử lý: ' + str(entry.get('actor') or 'Chưa có thông tin'))
                if entry.get('note'):
                    st.text(entry['note'])


def render_review_workspace(records, *, open_detail):
    admin_heading('Trợ lý rà soát tin đăng', 'Phát hiện tin tương tự, đối chiếu giá và vị trí, lưu quyết định của quản trị viên.',
                  'CHẤT LƯỢNG NỘI DUNG')
    if st.session_state.get('role') != 'Admin':
        st.error('Chỉ quản trị viên có quyền sử dụng trợ lý rà soát.')
        return
    st.html('<style>' + (PROJECT_ROOT / 'assets/review.css').read_text(encoding='utf-8') + '</style>')
    references = _source_controls()
    with st.container(horizontal=True, vertical_alignment='center', key='hn-review-toolbar'):
        st.badge('Tự động rà soát danh mục', color='green', icon=':material/sync:')
        st.button('Quét lại dữ liệu hiện tại', key='review_refresh_scan', icon=':material/refresh:',
                  on_click=_refresh_scan, args=(records, references),
                  help='Tính lại báo cáo theo danh mục và nguồn đã nạp. Muốn lấy dữ liệu MongoDB mới, chọn nạp lại nguồn.')
        st.caption('Dữ liệu có thay đổi sẽ tự tạo báo cáo mới. Nguồn bổ sung cần được nạp lại khi cập nhật.')
    with st.spinner('Trợ lý đang rà soát bằng chứng…'):
        report = cached_scan(records, references, version=REVIEW_VERSION)
    try:
        report = attach_decisions(report)
    except DataStoreError as error:
        st.warning(str(error))
    cases = sorted(report['cases'], key=case_sort_key)
    explanations = {case['case_id']: explain_case(case) for case in cases}
    _review_overview(report, cases, references)
    st.caption('Giá chào không phải giá giao dịch. Điểm tương tự là điểm quy tắc, không phải xác suất. '
               'Trợ lý đưa ra đề xuất; quản trị viên xác minh trước khi xử lý tin.')
    if report['truncated'] or report['cases_truncated']:
        st.warning('Báo cáo giới hạn 500 tin và 100 cặp ưu tiên. Hãy thu hẹp nguồn dữ liệu để rà soát phần còn lại.')
    if report.get('rejected_count'):
        st.warning(f'Đã loại {report["rejected_count"]} bản ghi không hợp lệ hoặc có mã định danh xung đột. '
                   'Báo cáo chưa bao phủ các bản ghi này; kiểm tra và sửa nguồn dữ liệu trước khi kết luận toàn bộ danh mục.',
                   icon=':material/data_alert:')
    if not cases:
        st.info('Chưa phát hiện cặp có đủ dấu hiệu nghi trùng trong phạm vi đã quét. '
                'Bổ sung địa chỉ đầy đủ, mã căn hoặc tọa độ giúp đối chiếu chính xác hơn.')
        with st.container(border=True, key='hn-review-empty'):
            st.subheader('Tiếp tục nâng chất lượng dữ liệu', anchor=False)
            st.write('Kiểm tra địa chỉ và mã căn của tin mới, hoặc mở Nguồn dữ liệu đối chiếu để nạp thêm mẫu có ngày và nguồn rõ ràng.')
            st.caption('Không có cặp nghi trùng trong lần quét này chưa xác nhận mọi tin đều chính xác.')
        return
    with st.container(border=True, key='hn-review-queue'):
        st.subheader('Hàng đợi cần rà soát', anchor=False)
        st.caption('Ưu tiên các trường hợp có bằng chứng lệch giá rõ hơn. Mỗi dòng cho biết vấn đề chính trước khi mở chi tiết.')
        query = st.text_input('Tìm trường hợp', key='admin_duplicate_search', placeholder='Tìm theo mã tin, tiêu đề, địa chỉ hoặc khu vực',
                              icon=':material/search:')
        with st.container(horizontal=True, vertical_alignment='bottom'):
            status = select_filter('Trạng thái rà soát', ['Tất cả', 'Chưa xử lý', 'Đã xử lý'], 'review_status_filter')
            priority = select_filter('Mức cần chú ý', ['Tất cả', 'Ưu tiên cao', 'Cần kiểm tra', 'Cần bổ sung thông tin'], 'review_priority_filter')
            st.button('Xóa bộ lọc', key='review_reset_filters', icon=':material/filter_alt_off:', on_click=_reset_queue_filters)
    filter_signature = (query, status, priority)
    if st.session_state.get('review_queue_filter_signature') != filter_signature:
        st.session_state.review_queue_page = 1
        st.session_state.review_queue_filter_signature = filter_signature
    filtered = [case for case in cases if normalized(query) in normalized(' '.join(
        str(case[side].get(field) or '') for side in ('left', 'right') for field in ('id', 'title', 'location', 'address'))
        + ' ' + explanations[case['case_id']]['title'])
        and (priority == 'Tất cả' or explanations[case['case_id']]['priority_label'] == priority)
        and (status == 'Tất cả' or (bool(case.get('decision')) and case['decision']['decision'] != 'needs_verification') == (status == 'Đã xử lý'))]
    if not filtered:
        st.info('Không có cặp tin phù hợp bộ lọc. Chọn Xóa bộ lọc để xem lại toàn bộ hàng đợi.')
        return
    page_cases = _queue_page(filtered)
    by_id = {case['case_id']: case for case in page_cases}
    queue_rows = []
    for item in page_cases:
        diagnosis = explanations[item['case_id']]
        side = diagnosis['suspect_side']
        processed = item.get('decision')
        queue_rows.append({'Mức cần chú ý': diagnosis['priority_label'],
                           'Cặp tin': f'{item["left"].get("id") or "A"} ↔ {item["right"].get("id") or "B"}',
                           'Khu vực': item['left'].get('address') or item['left'].get('location') or 'Chưa rõ địa chỉ',
                           'Vấn đề chính': diagnosis['title'],
                           'Ưu tiên xác minh': f'Tin {side}' if side else 'Chưa chọn một tin',
                           'Trạng thái': DECISION_LABELS[processed['decision']] if processed else 'Chưa xử lý'})
    st.session_state._review_queue_ids = list(by_id)
    st.caption('Chọn một dòng để mở ngay hồ sơ bên dưới; có thể dùng ô chọn để tìm nhanh trường hợp.')
    st.dataframe(pd.DataFrame(queue_rows), hide_index=True, width='stretch', key='review_case_queue',
                 on_select=_select_queue_case, selection_mode='single-row',
                 column_config={'Vấn đề chính': st.column_config.TextColumn(width='large'),
                                'Khu vực': st.column_config.TextColumn(width='medium')})
    if st.session_state.get('review_case_selected') not in by_id:
        st.session_state.review_case_selected = next(iter(by_id))
    selected = st.selectbox('Mở chi tiết trường hợp', list(by_id),
                            format_func=lambda identifier: case_caption(by_id[identifier]), key='review_case_selected')
    identifiers = list(by_id)
    position = identifiers.index(selected)
    with st.container(horizontal=True, vertical_alignment='center', key='hn-review-case-navigation'):
        st.button('Trường hợp trước', key='review_case_previous', icon=':material/arrow_back:', disabled=position == 0,
                  on_click=_select_case, args=(identifiers[max(0, position - 1)],))
        st.caption(f'Trường hợp {position + 1}/{len(identifiers)} trên trang này')
        st.button('Trường hợp tiếp theo', key='review_case_next', icon=':material/arrow_forward:',
                  disabled=position == len(identifiers) - 1,
                  on_click=_select_case, args=(identifiers[min(len(identifiers) - 1, position + 1)],))
    case = by_id[selected]
    if case.get('previous_decision'):
        st.warning('Dữ liệu nguồn đã thay đổi sau lần xử lý trước. Cần rà soát lại quyết định.')
    if case.get('decision'):
        previous = case['decision']
        st.success(literal_text(f'{DECISION_LABELS[previous["decision"]]} · {previous["actor"]} · {display_time(previous["created_at"])}'))
        if previous['note']:
            st.text(previous['note'])
    comparison_tab, market_tab = st.tabs(['Hai tin & bằng chứng', 'Giá & nguồn đối chiếu'])
    with comparison_tab:
        render_case_brief(case)
        render_listing_pair(case, open_detail=open_detail)
        render_comparison(case)
        graph_panel = st.expander('Đồ thị bằng chứng của hồ sơ', icon=':material/hub:',
                                  key='review_case_graph_panel', on_change='rerun')
        if graph_panel.open:
            with graph_panel:
                from homenest.graph.graph_view import render_live_case_graph
                render_live_case_graph(case)
    with market_tab:
        st.subheader('Giá của từng tin đang ở đâu?', anchor=False)
        render_price_position(case)
        with st.expander('Mẫu giá và nguồn tham chiếu chi tiết'):
            a, b = st.columns(2)
            with a:
                _market_panel('A', case['left'], case['left_market'])
            with b:
                _market_panel('B', case['right'], case['right_market'])
        with st.expander('Bản đồ và tìm thêm nguồn thị trường'):
            _location_and_search(case)
        with st.container(horizontal=True):
            st.download_button('Tải báo cáo JSON tiếng Việt', json.dumps(localize_evaluation(public_report(report)), ensure_ascii=False, indent=2,
                                                            default=str).encode('utf-8'),
                               'bao_cao_ra_soat.json', mime='application/json', key='review_export')
            render_case_download(case)
    with st.container(border=True, key='hn-review-decision'):
        st.subheader('Kết luận sau khi xác minh', anchor=False)
        st.caption('Ghi rõ thông tin đã đối chiếu và căn cứ cho quyết định. Kết quả của trợ lý là đề xuất để quản trị viên xem xét.')
        _decision_draft(case)
        with st.form('review_decision_form'):
            decision = st.selectbox('Quyết định của quản trị viên', list(DECISION_LABELS), format_func=DECISION_LABELS.get,
                                    key=f'review_decision_{selected}', index=None)
            note = st.text_area('Ghi chú xác minh', max_chars=2000, key=f'review_note_{selected}',
                                placeholder='Ví dụ: đã đối chiếu đúng mã căn; người đăng xác nhận giá cập nhật ngày...; còn cần bổ sung...')
            submitted = st.form_submit_button('Lưu quyết định rà soát', type='primary')
        if submitted:
            try:
                save_catalog_decision(references=references, case_id=case['case_id'], fingerprint=case['fingerprint'],
                                      actor=st.session_state['username'], decision=decision, note=note)
                st.success('Đã lưu quyết định và người xử lý vào lịch sử rà soát.')
                st.rerun()
            except (DataStoreError, StaleReviewError, ValueError) as error:
                st.warning(str(error))
        _case_history(case)
