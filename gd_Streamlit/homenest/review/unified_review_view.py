"""Pair evidence inside a group dossier; all decisions belong to the group."""

from collections.abc import Mapping
from datetime import datetime, timezone
import json
from urllib.parse import urlsplit

import pandas as pd
import streamlit as st

from homenest.admin.admin_ui import display_time, money
from homenest.listings.listing_review import distance_m, normalize_listing
from homenest.listings.property_map import GeocodingError, geocode_address, google_maps_url
from homenest.review.review_case_view import (literal_text, render_case_brief, render_case_download,
                              render_comparison, render_listing_pair,
                              render_price_position)
from homenest.review.review_sources import ReviewSourceError, search_market_sources


def _safe_url(value):
    if not isinstance(value, str) or any(char.isspace() or char == '\\' for char in value):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
            return None
        parsed.port
    except ValueError:
        return None
    return value


def _select_pair(identifier):
    st.session_state.integrity_pair_selected = identifier


def set_review_source(source):
    """Open a source with its own queue, evidence and decision draft."""
    st.session_state.update(integrity_source=source, integrity_query='', integrity_status='all',
                            integrity_confidence='all', integrity_conflict='all',
                            integrity_sort='priority', integrity_page=1, integrity_view='open', integrity_origin='all')
    for key in ('integrity_selected_group', 'integrity_detail_open', 'integrity_sample_scenario', '_integrity_export'):
        st.session_state.pop(key, None)


def _select_sample_scenario():
    identifier = st.session_state.get('integrity_sample_scenario')
    manifest = st.session_state.get('_integrity_sample_manifest') or {}
    scenario = manifest.get(identifier) or {}
    identifiers = scenario.get('listing_ids') or []
    # Numbered IDs are the same search terms an admin can enter manually.
    # The API still scopes results to the selected sample source.
    search_id = scenario.get('search_listing_id')
    query = str(search_id if search_id is not None else identifiers[0]) if identifiers else ''
    st.session_state.update(integrity_query=query, integrity_status='all', integrity_confidence='all',
                            integrity_conflict='all', integrity_sort='priority', integrity_page=1,
                            integrity_view='all', integrity_origin='all')
    st.session_state.pop('integrity_selected_group', None)


SAMPLE_ACTION_LABELS = {
    'KEEP_CANONICAL': 'Chọn tin đại diện sau khi kiểm tra',
    'LINK_AS_DUPLICATE': 'Liên kết các bản đăng của cùng tài sản',
    'REQUEST_VERIFICATION': 'Yêu cầu bổ sung bằng chứng xác minh',
    'EXCLUDE_FROM_TRAINING': 'Loại dữ liệu chưa phù hợp khỏi huấn luyện',
    'MARK_AS_NOT_DUPLICATE': 'Xác nhận các tin nói về tài sản khác nhau',
    'NEEDS_MANUAL_REVIEW': 'Giữ để kiểm tra thủ công',
}
SAMPLE_CONFLICT_LABELS = {
    'price_difference': 'Giá chào khác nhau', 'unit_price_difference': 'Đơn giá khác nhau',
    'area_difference': 'Diện tích chưa thống nhất', 'area_basis_difference': 'Khác cơ sở diện tích đất / sàn',
    'transaction_or_period_difference': 'Khác nhu cầu giao dịch hoặc chu kỳ thuê',
    'future_observation': 'Ngày dữ liệu trong tương lai', 'description_price_mismatch': 'Giá trong mô tả khác giá khai báo',
    'coordinate_difference': 'Tọa độ vị trí không thống nhất', 'precise_coordinate_conflict': 'Vị trí chính xác mâu thuẫn',
}


def _sample_record_preview(scenario, records):
    identifiers = {str(identifier) for identifier in scenario.get('listing_ids', [])}
    selected = [record for record in records if isinstance(record, Mapping) and str(record.get('id')) in identifiers]
    if not selected:
        st.caption('Bản chụp tin của tình huống sẽ xuất hiện sau khi hệ thống đọc xong bộ mẫu.')
        return
    st.subheader('Tin gốc trong tình huống · chỉ đọc', anchor=False)
    st.caption('Các tin dưới đây vẫn xem được khi hệ thống không tạo nhóm trùng. '
               'Chỉ hồ sơ nhóm thực sự được phát hiện mới có form lưu kết luận.')
    for offset in range(0, len(selected), 2):
        columns = st.columns(min(2, len(selected) - offset), gap='medium')
        for column, record in zip(columns, selected[offset:offset + 2]):
            display = record.get('display_fields') or {}
            with column, st.container(border=True, key=f'integrity_sample_record_{record.get("id")}'):
                st.badge('Tin ' + str(record.get('id')), color='gray', icon=':material/article:')
                st.text(str(record.get('title') or 'Chưa có tiêu đề'))
                st.caption(literal_text(str(record.get('address') or record.get('location') or 'Chưa có địa chỉ')))
                price = record.get('price')
                st.metric('Giá chào mô phỏng', money(price) if type(price) in (int, float) and price > 0 else 'Chưa khai báo')
                period = {'month': 'tháng', 'day': 'ngày', 'year': 'năm'}.get(record.get('rental_period'))
                st.caption(str(record.get('status') or 'Chưa rõ nhu cầu') + (f' · Kỳ thuê: {period}' if period else ''))
                area = record.get('area')
                st.text('Diện tích: ' + (str(area) + ' m²' if type(area) in (int, float) and area > 0 else 'Chưa khai báo'))
                if display.get('unit_number'):
                    st.text('Mã căn: ' + str(display['unit_number']))
                st.caption('Ngày dữ liệu: ' + display_time(record.get('observed_at')))
                if display.get('listing_excerpt'):
                    with st.expander('Nội dung bản đăng'):
                        st.text(str(display['listing_excerpt']))


def render_sample_scenarios(report):
    """Explain the test oracle without using it to prefill admin decisions."""
    metadata = report.get('sample_dataset') or {}
    scenarios = [item for item in report.get('sample_scenarios', [])
                 if isinstance(item, Mapping) and isinstance(item.get('id'), str)]
    evaluation = report.get('sample_evaluation') or {}
    with st.container(border=True, key='integrity_sample_workspace'):
        st.badge('Bộ dữ liệu kiểm thử riêng', color='orange', icon=':material/science:')
        st.caption('Tài sản, người đăng và giá được tạo hư cấu theo tình huống thực tế. '
                   'Kết luận lưu tại đây tách khỏi danh mục thật; dữ liệu mẫu luôn bị loại khỏi huấn luyện.')
        if not scenarios:
            st.info('Đang đọc kịch bản của bộ dữ liệu mẫu. Hàng đợi sẽ tự cập nhật khi lượt quét hoàn tất.')
            return
        by_id = {item['id']: item for item in scenarios}
        st.session_state._integrity_sample_manifest = by_id
        st.caption(f'{metadata.get("record_count", "—")} bản ghi · {len(scenarios)} tình huống · '
                   'Có cả trường hợp cần phát hiện và trường hợp không được ghép trùng.')
        if st.session_state.get('integrity_sample_scenario') not in (None, *by_id):
            st.session_state.integrity_sample_scenario = None
        selected = st.selectbox('Tình huống cần kiểm thử', [None, *by_id],
            key='integrity_sample_scenario', on_change=_select_sample_scenario,
            format_func=lambda identifier: 'Xem toàn bộ tình huống' if identifier is None else
                literal_text(f'{identifier} · {by_id[identifier].get("title", "")}'))
        if selected:
            scenario = by_id[selected]
            st.text(str(scenario.get('description') or ''))
            st.caption('Các mã tin: ' + ', '.join(str(value) for value in scenario.get('listing_ids', [])))
            if scenario.get('expected_group'):
                st.write('Kỳ vọng: phát hiện nhóm cần rà soát bằng chứng.')
            else:
                st.write('Kỳ vọng: không ghép các tin trong tình huống thành cùng một nhóm trùng.')
            expected = scenario.get('expected_conflict_codes') or []
            if expected:
                st.caption('Dấu hiệu cần nhận ra: ' + '; '.join(SAMPLE_CONFLICT_LABELS.get(code, code) for code in expected))
            suggested = SAMPLE_ACTION_LABELS.get(scenario.get('suggested_admin_action'))
            if suggested:
                st.caption('Thao tác gợi ý sau khi đối chiếu: ' + suggested + '.')
            for step in scenario.get('verification_steps', [])[:8]:
                st.text('• ' + str(step))
            if scenario.get('caution'):
                st.warning(literal_text(str(scenario['caution'])))
            observed = next((item for item in evaluation.get('scenarios', [])
                             if isinstance(item, Mapping) and item.get('scenario_id') == selected), None)
            if observed:
                matched = observed.get('matches_expectation') is True
                current = evaluation.get('basis') == 'current_snapshot'
                label = 'Lượt quét hiện tại' if current else 'Đối chiếu lúc tạo mẫu'
                st.badge(label + (': khớp kỳ vọng' if matched else ': có khác biệt cần kiểm tra'),
                         color='green' if matched else 'orange', icon=':material/fact_check:')
                st.caption(('Lượt quét: ' if current else 'Lần lập bộ mẫu: ')
                           + display_time(evaluation.get('generated_at'))
                           + '. Kỳ vọng giúp đối chiếu; quyết định của admin vẫn do bạn kiểm tra và ghi riêng.')
                if not observed.get('observed_group_ids'):
                    st.info(('Kết quả của hệ thống hiện tại' if current else 'Kết quả lúc tạo mẫu')
                            + ': không có nhóm trùng cho tình huống này.', icon=':material/fact_check:')
            if not scenario.get('expected_group') or observed and not observed.get('observed_group_ids'):
                _sample_record_preview(scenario, report.get('sample_records') or [])
            elif len(scenario.get('listing_ids') or []) > 2:
                with st.expander('Xem toàn bộ tin của tình huống', icon=':material/view_list:'):
                    _sample_record_preview(scenario, report.get('sample_records') or [])
        with st.expander('Danh sách kịch bản và kết quả kỳ vọng', icon=':material/checklist:'):
            st.dataframe(pd.DataFrame([{'Mã': item['id'], 'Tình huống': item.get('title'),
                'Số tin': len(item.get('listing_ids') or []),
                'Kỳ vọng có nhóm': 'Có' if item.get('expected_group') else 'Không ghép trùng',
                'Bước gợi ý': SAMPLE_ACTION_LABELS.get(item.get('suggested_admin_action'), 'Đối chiếu bằng chứng')}
                for item in scenarios]), hide_index=True, width='stretch', key='integrity_sample_manifest')
            st.download_button('Tải kịch bản & kết quả kỳ vọng JSON',
                json.dumps({'metadata': metadata, 'scenarios': scenarios, 'evaluation': evaluation},
                           ensure_ascii=False, indent=2), file_name='kich_ban_kiem_duyet.json',
                mime='application/json', key='integrity_sample_manifest_download')


def select_group_pair(group):
    """Choose evidence within this group without creating another work queue."""
    cases = [case for case in group.get('pair_cases', []) if isinstance(case, Mapping)
             and isinstance(case.get('case_id'), str)
             and all(isinstance(case.get(field), Mapping)
                     for field in ('left', 'right', 'left_market', 'right_market'))]
    if not cases:
        return None
    context = (group.get('source'), group.get('group_id'), group.get('fingerprint'))
    if st.session_state.get('_integrity_pair_context') != context:
        st.session_state._integrity_pair_context = context
        st.session_state.pop('integrity_pair_selected', None)
        st.session_state.pop('_integrity_pair_web_results', None)
    by_id = {case['case_id']: case for case in cases}
    identifiers = list(by_id)
    if st.session_state.get('integrity_pair_selected') not in by_id:
        st.session_state.integrity_pair_selected = identifiers[0]
    metadata = group.get('pair_analysis') or {}
    if len(cases) > 1:
        st.selectbox('Cặp tin trong nhóm', identifiers, key='integrity_pair_selected',
                     format_func=lambda identifier: literal_text(
                         f"{by_id[identifier]['left'].get('id')} ↔ {by_id[identifier]['right'].get('id')} · "
                         f"{by_id[identifier]['left'].get('title') or 'Tin A'} / "
                         f"{by_id[identifier]['right'].get('title') or 'Tin B'}"))
        selected = st.session_state.integrity_pair_selected
        position = identifiers.index(selected)
        with st.container(horizontal=True, vertical_alignment='center', key='integrity_pair_navigation'):
            st.button('Cặp trước', key='integrity_pair_previous', icon=':material/arrow_back:',
                      disabled=position == 0, on_click=_select_pair,
                      args=(identifiers[max(0, position - 1)],))
            st.caption(f'Cặp {position + 1}/{len(identifiers)} trong cùng hồ sơ')
            st.button('Cặp tiếp theo', key='integrity_pair_next', icon=':material/arrow_forward:',
                      disabled=position == len(identifiers) - 1, on_click=_select_pair,
                      args=(identifiers[min(len(identifiers) - 1, position + 1)],))
    else:
        st.caption('Hai tin trong cùng một hồ sơ · Quyết định của admin áp dụng cho toàn nhóm bên dưới.')
    if metadata.get('truncated'):
        st.warning('Hồ sơ có nhiều cặp hơn giới hạn hiển thị. Kiểm tra toàn bộ thành viên trước khi kết luận cho nhóm.')
    for limitation in metadata.get('limitations', [])[:5]:
        st.caption(literal_text(str(limitation)))
    return by_id[st.session_state.integrity_pair_selected]


def _display_case(case):
    """Render only captured API evidence, including its redacted description."""
    result = dict(case)
    for side in ('left', 'right'):
        record = dict(case[side])
        source = record.get('source')
        source = source if source in {'catalog', 'mongo', 'market'} else 'catalog'
        record.pop('_review_normalized', None)
        record.pop('raw', None)
        display = record.pop('display_fields', {})
        if isinstance(display, Mapping):
            for field in ('unit_number', 'bedrooms', 'bathrooms'):
                if display.get(field) is not None:
                    record[field] = display[field]
            if isinstance(display.get('listing_excerpt'), str):
                record['description'] = display['listing_excerpt']
            if isinstance(display.get('poster_label'), str):
                record['author_name'] = display['poster_label']
            if isinstance(display.get('image_files'), list):
                record['images'] = display['image_files'][:5]
        normalized = normalize_listing(record, source=source)
        normalized['area_basis'] = record.get('area_basis')
        result[side] = normalized
    return result


def render_pair_evidence(case, *, open_detail=None):
    case = _display_case(case)
    sample = case.get('sample_mode') is True
    if sample:
        st.badge('Tình huống kiểm thử', color='orange', icon=':material/science:')
    render_case_brief(case, prefix='integrity_pair', synthetic=sample)
    render_listing_pair(case, prefix='integrity_pair', synthetic=sample,
                        open_detail=None if sample else open_detail)
    render_comparison(case, prefix='integrity_pair')
    panel = st.expander('Đồ thị bằng chứng của cặp tin', icon=':material/hub:',
                        key='integrity_pair_graph', on_change='rerun')
    if panel.open:
        with panel:
            from homenest.graph.graph_view import render_live_case_graph
            render_live_case_graph(case)


def _market_panel(label, record, market):
    with st.container(border=True):
        st.subheader(f'Tin {label} · nguồn so sánh', anchor=False)
        st.caption('Cơ sở diện tích: ' + {'land': 'diện tích đất', 'floor': 'diện tích sàn'}.get(
            record.get('area_basis'), 'chưa được xác định rõ'))
        if market.get('status') == 'available':
            st.metric('Trung vị đơn giá tham chiếu', money(market.get('median_unit_price')),
                      help='Trung vị giá chào của các tin độc lập đủ điều kiện.')
            st.caption('Dải tham chiếu: ' + money(market.get('lower_unit_price')) + ' – '
                       + money(market.get('upper_unit_price')) + '/m²')
        else:
            st.info(f'Chưa đủ bằng chứng giá độc lập · {market.get("sample_count", 0)} mẫu đủ điều kiện.')
        for reason in market.get('reasons', [])[:8]:
            st.caption(literal_text(str(reason)))
        comparables = market.get('comparables') or []
        if comparables:
            rows = [{'Tin': item.get('title') or item.get('id'),
                     'Địa chỉ': item.get('address') or item.get('location'),
                     'Đơn giá (₫/m²)': item.get('benchmark_unit_price', item.get('unit_price')),
                     'Khoảng cách (m)': distance_m(record, item),
                     'Ngày dữ liệu': display_time(item.get('observed_at')),
                     'Nguồn': _safe_url(item.get('url'))} for item in comparables]
            st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch',
                         column_config={'Nguồn': st.column_config.LinkColumn('Nguồn tin')})


def _location_sources(case):
    sample = case.get('sample_mode') is True
    with st.container(horizontal=True):
        for label, record in (('A', case['left']), ('B', case['right'])):
            st.link_button(f'Xem vị trí tin {label}', google_maps_url(record.get('latitude'), record.get('longitude'),
                           record.get('address') or record.get('location') or ''), icon=':material/location_on:')
    st.caption('Bản đồ mở theo địa chỉ hoặc tọa độ đã lưu; chưa xác minh vị trí hoặc đặc điểm pháp lý.')
    if sample:
        st.caption('Nguồn và giá của tình huống kiểm thử chỉ dùng để kiểm tra quy trình. Tra cứu ngoài được tách khỏi bộ dữ liệu này.')
        return
    with st.container(horizontal=True):
        geocode = st.button('Tra cứu địa chỉ tin A', key='integrity_pair_geocode', icon=':material/pin_drop:')
        search = st.button('Tìm nguồn thị trường', key='integrity_pair_web_search', icon=':material/travel_explore:')
    if geocode:
        try:
            candidates = geocode_address(case['left'].get('address') or case['left'].get('location') or '')
            if not candidates:
                st.info('Chưa tìm được địa chỉ phù hợp.')
            for candidate in candidates[:5]:
                st.text(candidate.get('label') or candidate.get('name') or 'Gợi ý địa chỉ')
                st.link_button('Mở bản đồ gợi ý', google_maps_url(candidate.get('latitude'), candidate.get('longitude')))
        except GeocodingError as error:
            st.warning(str(error))
    if search:
        try:
            with st.spinner('Đang tìm nguồn tin cùng vị trí…'):
                results = search_market_sources(case['left'])
            st.session_state._integrity_pair_web_results = {
                'case_id': case['case_id'], 'fingerprint': case['fingerprint'],
                'fetched_at': datetime.now(timezone.utc).isoformat(), 'items': results}
        except ReviewSourceError as error:
            st.warning(str(error))
    results = st.session_state.get('_integrity_pair_web_results') or {}
    if results.get('case_id') == case['case_id'] and results.get('fingerprint') == case['fingerprint']:
        st.caption('Lần tìm nguồn: ' + display_time(results.get('fetched_at')))
        st.caption('Liên kết để admin xác minh. Tóm tắt tìm kiếm không được tự biến thành mẫu giá hay thay đổi kết luận.')
        for result in results.get('items', [])[:5]:
            if url := _safe_url(result.get('url')):
                st.link_button(literal_text(result.get('title') or 'Nguồn thị trường'), url)
                st.text(str(result.get('content') or ''))
        if not results.get('items'):
            st.info('Chưa tìm được nguồn phù hợp trong lần tra cứu này.')


def render_pair_market(case):
    case = _display_case(case)
    sample = case.get('sample_mode') is True
    st.subheader('Giá của hai tin so với nguồn độc lập', anchor=False)
    left_basis, right_basis = case['left'].get('area_basis'), case['right'].get('area_basis')
    if left_basis in {'land', 'floor'} and right_basis in {'land', 'floor'} and left_basis != right_basis:
        st.info('Hai tin dùng cơ sở diện tích đất / sàn khác nhau. Không đặt hai đơn giá trên cùng biểu đồ '
                'hoặc coi chênh lệch này là dấu hiệu giá sai; cần đối chiếu đúng cơ sở trước.')
    else:
        render_price_position(case, prefix='integrity_pair', synthetic=sample)
    with st.expander('Mẫu giá và nguồn tham chiếu chi tiết'):
        columns = st.columns(2, gap='medium')
        for column, label, side in zip(columns, ('A', 'B'), ('left', 'right')):
            with column:
                _market_panel(label, case[side], case[side + '_market'])
    panel = st.expander('Bản đồ và tra cứu nguồn thị trường', key='integrity_pair_sources', on_change='rerun')
    if panel.open:
        with panel:
            _location_sources(case)
    with st.container(horizontal=True):
        render_case_download(case, prefix='integrity_pair', synthetic=sample)
        # The API pair representation has already removed raw contact payloads.
        st.download_button('Tải bằng chứng cặp tin JSON',
                           json.dumps({key: value for key, value in case.items() if key not in {'left', 'right'}}
                                      | {side: {key: value for key, value in case[side].items()
                                                if key not in {'raw', '_review_normalized'}}
                                         for side in ('left', 'right')}, ensure_ascii=False, indent=2),
                           file_name='bang_chung_cap_tin.json', mime='application/json', key='integrity_pair_json')


def render_legacy_history(group):
    history = group.get('legacy_history') or {}
    items = history.get('items') or []
    limitations = history.get('limitations') or []
    if not items and not limitations:
        return
    with st.expander('Kết luận được lưu trước khi hợp nhất', icon=':material/history:'):
        st.caption('Thông tin lịch sử để đối chiếu. Quyết định đang có hiệu lực nằm trong hồ sơ nhóm; không tự áp dụng kết luận cũ cho dữ liệu mới.')
        for item in items[:20]:
            with st.container(border=True):
                st.text(str(item.get('decision_label') or item.get('decision') or 'Kết luận cũ'))
                st.caption(display_time(item.get('created_at')) + ' · ' + literal_text(item.get('actor') or 'Chưa rõ người xử lý'))
                st.text(str(item.get('note') or 'Chưa có ghi chú.'))
        for limitation in limitations[:5]:
            st.caption(literal_text(str(limitation)))
