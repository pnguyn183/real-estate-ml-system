"""Listing evidence graphs, with an isolated development sandbox."""

from copy import deepcopy
from collections.abc import Mapping
import json
import math

import altair as alt
import pandas as pd
import streamlit as st

from homenest.admin.admin_ui import display_time, money, positive
from homenest.graph.graph_demo_data import build_demo_graph, evaluate_demo_graph
from homenest.graph.graph_highlighting import build_review_emphasis
from homenest.graph.graph_vietnamese import (LABELS, RELATIONSHIPS, human_node_name, localize_evaluation,
                              localize_graph_export, rental_period_label)
from homenest.graph.graph_store import (GraphStoreError, graph_settings_configured,
                         load_demo_graph, seed_demo_graph)
from homenest.review.review_service import public_report
from homenest.review.review_case_view import render_case_brief, render_comparison, render_price_position, render_case_download
from homenest.review.review_case_view import render_listing_pair
from homenest.listings.listing_review import normalize_listing
from homenest.review.review_explanation import explain_case


def _replace_graph(graph, origin):
    st.session_state.graph_demo_dataset = graph
    st.session_state.graph_demo_origin = origin
    st.session_state.pop('graph_demo_evaluation', None)
    st.session_state.pop('graph_demo_evaluation_error', None)
    st.session_state.graph_demo_revision = st.session_state.get('graph_demo_revision', 0) + 1


def _show_graph(graph, scenario, evaluation=None, *, key_prefix='review_graph', details=False):
    live = graph.get('is_display_graph') is True
    parent_label = 'Bất động sản cần xác minh' if live else 'Bất động sản cha'
    emphasis = build_review_emphasis(graph, evaluation)
    price_priorities, issue_summaries = set(), {}
    for case in (evaluation or {}).get('report', {}).get('cases', []):
        explanation = explain_case(case)
        for side in ('left', 'right'):
            record = case.get(side, {})
            if explanation['can_rank_price'] and record.get('key') == case.get('more_suspicious_key'):
                price_priorities.add(record.get('id'))
            issue_summaries[record.get('id')] = explanation['summary']
    listing_ids = {item['id'] for item in graph['listings']
                   if item.get('scenario_id') == scenario['id'] or item['id'] in scenario['listing_ids']}
    node_index = {node['id']: node for node in graph['nodes']}
    selected = {node['id'] for node in graph['nodes']
                if 'Listing' in node['labels'] and node['properties'].get('id') in listing_ids}
    for _ in range(2):
        selected |= {edge['end'] for edge in graph['relationships'] if edge['start'] in selected}
    selected_nodes = [node_index[identifier] for identifier in sorted(selected) if identifier in node_index][:70]
    visible = {node['id'] for node in selected_nodes}
    coords, points = {}, []
    groups = {}
    for node in selected_nodes:
        groups.setdefault(node['labels'][0], []).append(node)
    for group_index, (kind, nodes) in enumerate(sorted(groups.items())):
        for index, node in enumerate(nodes):
            x, y = group_index, index - (len(nodes) - 1) / 2
            coords[node['id']] = (x, y)
            props = node['properties']
            title = node.get('display_name') or props.get('display_name') or human_node_name(node)
            role = emphasis['node_roles'].get(node['id'], 'context')
            price_priority = role == 'duplicate' and (props.get('id') in price_priorities
                or graph.get('is_display_graph') is True and props.get('is_price_priority') is True)
            state = 'Cần xác minh giá' if price_priority else {'duplicate': 'Tin nghi trùng', 'parent': parent_label}.get(role, 'Đối tượng liên quan')
            identifier = props.get('display_identifier') or props.get('original_identifier') or props.get('id')
            side_label = f'Tin {props["side"]} · mã {identifier}' if props.get('side') else f'Tin {identifier}'
            points.append({'Loại đối tượng': LABELS.get(kind, kind), 'Nội dung': title[:130],
                           'Mã đối tượng': node['id'],
                           'x': x, 'y': y, 'Giá (₫)': props.get('price'), 'Trạng thái': state,
                           'Vấn đề': props.get('problem_summary') or issue_summaries.get(props.get('id')) or 'Thông tin liên quan để đối chiếu.',
                           'Kích thước': 820 if price_priority else 680 if role == 'duplicate' else 300 if role == 'parent' else 80,
                           'Độ nổi bật': 1.0 if role == 'duplicate' else .9 if role == 'parent' else .38 if evaluation else .75,
                           'Màu viền': '#8f2425' if price_priority else '#87370d' if role == 'duplicate' else '#244a64' if role == 'parent' else '#ffffff',
                           'Độ dày viền': 4 if price_priority else 3.2 if role == 'duplicate' else 1.7 if role == 'parent' else .7,
                           'Chú thích': side_label[:60] + (' · Xác minh giá' if price_priority else ' · Nghi trùng') if role == 'duplicate' else ''})
    edges = []
    for edge in graph['relationships']:
        if edge['start'] in visible and edge['end'] in visible:
            start, end = coords[edge['start']], coords[edge['end']]
            edges.append({'x': start[0], 'y': start[1], 'x2': end[0], 'y2': end[1],
                          'Quan hệ': RELATIONSHIPS.get(edge['type'], edge['type']),
                          'Từ': node_index[edge['start']].get('display_name') or human_node_name(node_index[edge['start']]),
                          'Đến': node_index[edge['end']].get('display_name') or human_node_name(node_index[edge['end']]),
                          'Màu đường nối': '#d46a20' if emphasis['edge_roles'].get(edge['id']) == 'duplicate' else '#a9b6bf',
                          'Độ dày': 3.5 if emphasis['edge_roles'].get(edge['id']) == 'duplicate' else .8,
                          'Độ rõ': .95 if emphasis['edge_roles'].get(edge['id']) == 'duplicate' else .2 if evaluation else .45})
    if points and edges:
        lines = alt.Chart(pd.DataFrame(edges)).mark_rule().encode(
            x=alt.X('x:Q', axis=None), y=alt.Y('y:Q', axis=None), x2='x2:Q', y2='y2:Q',
            color=alt.Color('Màu đường nối:N', scale=None, legend=None),
            strokeWidth=alt.StrokeWidth('Độ dày:Q', scale=None, legend=None),
            opacity=alt.Opacity('Độ rõ:Q', scale=None, legend=None),
            tooltip=['Quan hệ:N', 'Từ:N', 'Đến:N'])
        source = alt.Chart(pd.DataFrame(points))
        dots = source.mark_circle().encode(
            x=alt.X('x:Q', axis=None), y=alt.Y('y:Q', axis=None),
            color=alt.Color('Trạng thái:N', scale=alt.Scale(
                domain=['Cần xác minh giá', 'Tin nghi trùng', parent_label, 'Đối tượng liên quan'],
                range=['#cb4932', '#f07825', '#396d92', '#a8b7c3']), legend=alt.Legend(title='Kết quả rà soát')),
            size=alt.Size('Kích thước:Q', scale=None, legend=None),
            opacity=alt.Opacity('Độ nổi bật:Q', scale=None, legend=None),
            stroke=alt.Stroke('Màu viền:N', scale=None, legend=None),
            strokeWidth=alt.StrokeWidth('Độ dày viền:Q', scale=None, legend=None),
            tooltip=['Trạng thái:N', 'Loại đối tượng:N', 'Nội dung:N', 'Giá (₫):Q', 'Vấn đề:N'])
        if details:
            dots = dots.add_params(alt.selection_point(name='chon_doi_tuong', fields=['Mã đối tượng'], on='click', empty=False))
        labels = source.transform_filter(alt.FieldOneOfPredicate(field='Trạng thái', oneOf=['Tin nghi trùng', 'Cần xác minh giá'])).mark_text(
            align='left', dx=16, dy=-15, fontWeight='bold', fontSize=13, color='#87370d').encode(
                x='x:Q', y='y:Q', text='Chú thích:N')
        chart = (lines + dots + labels).properties(height=420).resolve_scale(color='independent').interactive()
        if details:
            event = st.altair_chart(chart, width='stretch', on_select='rerun', selection_mode=['chon_doi_tuong'],
                                   key=f'{key_prefix}_{scenario["id"]}_chart')
        else:
            event = None
            st.altair_chart(chart, width='stretch')
        if evaluation:
            count = sum(point['Trạng thái'] in {'Tin nghi trùng', 'Cần xác minh giá'} for point in points)
            if count:
                st.caption(f'{count} tin nghi trùng được phóng lớn và viền đậm; màu đỏ chỉ tin cần ưu tiên xác minh giá, màu cam chỉ nghi trùng. '
                           + parent_label + ' được tô xanh; các đối tượng liên quan khác được làm dịu màu.')
            else:
                st.caption('Kịch bản này chưa có tin được trợ lý xác định là nghi trùng.')
        else:
            st.caption('Chạy trợ lý để làm nổi bật các tin nghi trùng. Các tin cùng bất động sản cha chưa được tự coi là trùng.')
        st.caption('Rê chuột lên đối tượng hoặc đường nối để xem chi tiết; cuộn để phóng to. '
                   + ('Biểu đồ dùng bằng chứng của hồ sơ hiện tại.' if live else 'Biểu đồ hiển thị tối đa 70 đối tượng quanh kịch bản đang chọn.'))
        if details:
            _show_graph_details(selected_nodes, emphasis, event, scenario['id'], key_prefix)
    with st.expander('Bảng quan hệ của hồ sơ' if live else 'Bảng quan hệ của kịch bản'):
        st.dataframe(pd.DataFrame([{'Mối quan hệ': RELATIONSHIPS.get(edge['type'], edge['type']),
                                   'Từ đối tượng': human_node_name(node_index[edge['start']]),
                                   'Đến đối tượng': human_node_name(node_index[edge['end']])}
                                   for edge in graph['relationships']
                                   if edge['start'] in visible and edge['end'] in visible]),
                     hide_index=True, width='stretch')


def render_live_case_graph(case):
    """Present current listing evidence without loading synthetic datasets."""
    if st.session_state.get('role') != 'Admin':
        st.error('Chỉ quản trị viên có quyền xem đồ thị bằng chứng.')
        return
    from homenest.review.review_case_graph import build_case_graph
    graph, scenario, evaluation = build_case_graph(case)
    st.caption('Hai tin đang xét và các mẫu tham chiếu được nối theo bằng chứng hiện có. '
               'Đối tượng chung cần xác minh; đường nối chưa xác nhận hai tin cùng một tài sản.')
    _show_graph(graph, scenario, evaluation, key_prefix='live_case_graph', details=False)
    st.caption(f'Đang hiển thị {graph["shown_reference_count"]}/{graph["available_reference_count"]} mẫu tham chiếu độc lập của hồ sơ.')


def _show_graph_details(nodes, emphasis, event, scenario_id, prefix):
    """Bấm điểm trên đồ thị hoặc dùng danh sách để đọc đối tượng bằng tiếng Việt."""
    by_id = {node['id']: node for node in nodes}
    ordered = sorted(by_id, key=lambda identifier: (
        {'duplicate': 0, 'parent': 1, 'context': 2}[emphasis['node_roles'].get(identifier, 'context')], identifier))
    if not ordered:
        return
    selected_from_chart = None
    if isinstance(event, Mapping):
        values = event.get('selection', {}).get('chon_doi_tuong', [])
        if isinstance(values, list) and values and isinstance(values[0], Mapping):
            selected_from_chart = values[0].get('Mã đối tượng')
        elif isinstance(values, Mapping):
            identifiers = values.get('Mã đối tượng', [])
            if isinstance(identifiers, list) and identifiers:
                selected_from_chart = identifiers[0]
    key = f'{prefix}_{scenario_id}_node'
    previous_click_key = key + '_last_click'
    if isinstance(event, Mapping) and selected_from_chart is None:
        st.session_state.pop(previous_click_key, None)
    if selected_from_chart in by_id and st.session_state.get(previous_click_key) != selected_from_chart:
        st.session_state[key] = selected_from_chart
        st.session_state[previous_click_key] = selected_from_chart
    if st.session_state.get(key) not in by_id:
        st.session_state[key] = ordered[0]
    def name(identifier):
        node = by_id[identifier]
        return node.get('display_name') or node['properties'].get('display_name') or human_node_name(node)
    picked = st.selectbox('Đọc chi tiết đối tượng trên đồ thị', ordered, format_func=name, key=key)
    node = by_id[picked]
    props = node['properties']
    with st.container(border=True):
        st.markdown('**' + LABELS.get(node['labels'][0], node['labels'][0]) + ' · ' + name(picked) + '**')
        if props.get('problem_summary'):
            st.write(props['problem_summary'])
        price = positive(props.get('price')) or positive(props.get('price_vnd'))
        area = positive(props.get('area')) or positive(props.get('area_m2'))
        fields = [('Mã tin gốc', props.get('display_identifier') or props.get('original_identifier') or props.get('id')),
                  ('Địa chỉ', props.get('address') or props.get('location')),
                  ('Giá chào', money(price) if price is not None else None),
                  ('Diện tích', f'{area:g}'.replace('.', ',') + ' m²' if area is not None else None),
                  ('Ngày dữ liệu', display_time(props.get('observed_at')) if props.get('observed_at') else None)]
        for label, value in fields:
            if value is not None and value != '':
                st.write(f'{label}: {value}')
        if props.get('is_candidate_context'):
            st.caption('Đây là đối tượng đối chiếu cần xác minh, chưa phải kết luận hai tin cùng một căn.')


def render_graph_sandbox():
    if st.session_state.get('role') != 'Admin':
        st.error('Chỉ quản trị viên có quyền thử trợ lý với dữ liệu đồ thị.')
        return
    st.warning('DỮ LIỆU GIẢ LẬP — Giá, người đăng và tọa độ chỉ phục vụ kiểm thử; '
               'kết quả không được dùng làm giá thị trường.', icon=':material/science:')
    if 'graph_demo_dataset' not in st.session_state:
        _replace_graph(build_demo_graph(), 'Bộ dữ liệu đồ thị mẫu trong phiên')
    with st.container(horizontal=True):
        if st.button('Tạo lại đồ thị mẫu', key='graph_demo_regenerate', icon=':material/restart_alt:'):
            _replace_graph(build_demo_graph(), 'Bộ dữ liệu đồ thị mẫu trong phiên')
        if st.button('Đọc từ Neo4j', key='graph_demo_load_neo4j',
                     disabled=not graph_settings_configured(), icon=':material/database:'):
            try:
                with st.spinner('Đang đọc đồ thị thử nghiệm…'):
                    _replace_graph(load_demo_graph(), 'Neo4j · bản dữ liệu vừa đọc')
            except GraphStoreError as error:
                st.warning(str(error))
    graph = st.session_state.graph_demo_dataset
    st.caption(st.session_state.get('graph_demo_origin', 'Đồ thị thử nghiệm')
               + ' · phiên bản ' + display_time(graph['generated_at']))
    with st.container(horizontal=True):
        st.metric('Tin thử nghiệm', len(graph['listings']), border=True)
        st.metric('Kịch bản', len(graph['scenarios']), border=True)
    if not graph_settings_configured():
        st.info('Bạn có thể thử ngay với đồ thị mẫu. Để lưu vào Neo4j, làm theo mục Đồ thị thử nghiệm trong README.')
    scenarios = {scenario['id']: scenario for scenario in graph['scenarios']}
    if st.session_state.get('graph_demo_scenario') not in scenarios:
        st.session_state.graph_demo_scenario = next(iter(scenarios))
    selected = st.selectbox('Kịch bản thử trợ lý', list(scenarios), format_func=lambda value: scenarios[value]['title'],
                            key='graph_demo_scenario')
    scenario = scenarios[selected]
    st.write(scenario['description'])
    subjects = [item for item in graph['listings'] if item['id'] in scenario['listing_ids']]
    chosen_ids = list(scenario['listing_ids'][:2])
    if len(subjects) > 2:
        by_id = {item['id']: item for item in subjects}
        a, b = st.columns(2)
        with a:
            chosen_ids[0] = st.selectbox('Chọn bài đăng A', list(by_id),
                format_func=lambda identifier: f'{identifier} · {by_id[identifier]["status"]} '
                + rental_period_label(by_id[identifier].get('rental_period', '')),
                key=f'graph_demo_compare_A_{selected}')
        with b:
            chosen_ids[1] = st.selectbox('Chọn bài đăng B', [identifier for identifier in by_id if identifier != chosen_ids[0]],
                format_func=lambda identifier: f'{identifier} · {by_id[identifier]["status"]} '
                + rental_period_label(by_id[identifier].get('rental_period', '')),
                key=f'graph_demo_compare_B_{selected}')
    if st.button('Chạy trợ lý và kiểm tra các kịch bản', key='graph_demo_evaluate',
                 type='primary', icon=':material/play_arrow:'):
        try:
            with st.spinner('Đang chạy trợ lý trên bản sao đồ thị giả lập…'):
                st.session_state.graph_demo_evaluation = evaluate_demo_graph(graph)
        except ValueError:
            st.warning('Đồ thị thử nghiệm đã thay đổi cấu trúc không hợp lệ. Hãy tạo lại hoặc nạp lại bộ mẫu.')
    evaluation = st.session_state.get('graph_demo_evaluation')
    pairs = []
    if evaluation:
        pairs = [case for case in evaluation['report']['cases']
                 if {case['left']['id'], case['right']['id']} == set(chosen_ids)]
    if pairs:
        render_listing_pair(pairs[0], prefix=f'graph_pair_{selected}', synthetic=True)
    else:
        selected_posts = {item['id']: item for item in subjects}
        preview = {'left': normalize_listing(selected_posts[chosen_ids[0]]),
                   'right': normalize_listing(selected_posts[chosen_ids[1]])}
        render_listing_pair(preview, prefix=f'graph_pair_{selected}', synthetic=True)
    if evaluation:
        if pairs:
            for number, pair in enumerate(pairs):
                prefix = f'graph_case_{selected}_{number}'
                render_case_brief(pair, prefix=prefix, synthetic=True)
                render_comparison(pair, prefix=prefix)
                render_price_position(pair, prefix=prefix, synthetic=True)
                render_case_download(pair, prefix=prefix, synthetic=True)
        else:
            st.info('Chưa phát hiện cặp nghi trùng giữa hai bài đăng đang chọn. '
                    'Đối chiếu mã căn, nhu cầu, kỳ thuê và vị trí trên hai bài đăng để kiểm tra.')
    if evaluation:
        passed_count = sum(check['passed'] for check in evaluation['checks'])
        if evaluation['passed']:
            st.success(f'Đạt {passed_count}/{len(evaluation["checks"])} kịch bản với trợ lý hiện tại.')
        else:
            st.warning(f'Đạt {passed_count}/{len(evaluation["checks"])} kịch bản. '
                       'Xem các khác biệt sau khi thay dữ liệu thử.')
        def summary(value):
            pairs = value.get('duplicate_pairs', [])
            pair_text = ', '.join(' ↔ '.join(map(str, pair)) for pair in pairs) or 'Không có'
            suspicious = value.get('suspicious_ids', [value['suspicious_id']] if value.get('suspicious_id') is not None else [])
            return 'Cặp nghi trùng: ' + pair_text + '; Tin cần ưu tiên: ' + (', '.join(map(str, suspicious)) or 'Chưa ưu tiên tin nào')
        with st.expander('Đối chiếu kết quả của toàn bộ kịch bản mẫu'):
            st.dataframe(pd.DataFrame([{'Kịch bản': check['title'], 'Đạt': check['passed'],
                                       'Kỳ vọng': summary(check['expected']),
                                       'Kết quả': summary(check['actual'])}
                                      for check in evaluation['checks']]), hide_index=True, width='stretch')
        st.download_button('Tải kết quả thử trợ lý', json.dumps(localize_evaluation(public_report(evaluation)), ensure_ascii=False,
                                                             indent=2, allow_nan=False).encode('utf-8'),
                           'ket_qua_do_thi_gia_lap.json', mime='application/json', key='graph_demo_export_report')
    with st.expander('Đổi giá thử trong phiên'):
        listing_id = st.selectbox('Tin cần đổi giá thử', [item['id'] for item in subjects],
                                  key=f'graph_demo_edit_listing_{selected}')
        selected_subject = next(item for item in subjects if item['id'] == listing_id)
        price_key = f'graph_demo_edit_price_{selected}_{listing_id}_{st.session_state.get("graph_demo_revision", 0)}'
        default_price = positive(selected_subject.get('price'))
        if default_price is not None and default_price > 500e9:
            default_price = None
        if default_price is None:
            st.caption('Giá hiện tại chưa hợp lệ trong khoảng cho phép. Nhập giá thử mới để tiếp tục.')
        with st.form('graph_demo_price_form'):
            price = st.number_input('Tổng giá giả lập mới (VNĐ)', min_value=1.0, max_value=500_000_000_000.0,
                                     value=default_price, step=1_000_000.0, key=price_key)
            changed = st.form_submit_button('Áp dụng giá thử trong phiên')
        if changed:
            if listing_id not in scenario['listing_ids'] or positive(price) is None or price > 500e9:
                st.warning('Thông tin giá thử chưa hợp lệ.')
            else:
                modified = deepcopy(graph)
                for item in modified['listings']:
                    if item['id'] == listing_id:
                        item['price'] = price
                for node in modified['nodes']:
                    if 'Listing' in node['labels'] and node['properties'].get('id') == listing_id:
                        node['properties']['price'] = price
                    if 'PriceObservation' in node['labels'] and node['id'] == f'price:{listing_id}':
                        node['properties']['price_vnd'] = price
                        valid_area = positive(node['properties'].get('area_m2'))
                        node['properties']['unit_price_vnd'] = price / valid_area if valid_area is not None else None
                _replace_graph(modified, 'Đồ thị đã đổi giá trong phiên; chưa ghi Neo4j')
                st.rerun()
        st.caption('Chạy lại trợ lý để xem tác động. Thao tác này chỉ đổi bản sao trong phiên; '
                   'không ghi danh mục, Neo4j hoặc lịch sử quyết định thật.')
    with st.expander('Quản lý bộ dữ liệu thử nghiệm'):
        st.caption('Dữ liệu thử nghiệm được lưu trong vùng riêng của Neo4j. Nạp lại mẫu có thể thay các giá thử đã sửa trong vùng này.')
        if st.button('Nạp đồ thị hiện tại vào Neo4j', key='graph_demo_seed_neo4j',
                     disabled=not graph_settings_configured()):
            try:
                result = seed_demo_graph(graph)
                st.success(f'Đã lưu đồ thị thử nghiệm: {result["node_count"]} đối tượng, {result["relationship_count"]} mối quan hệ.')
            except GraphStoreError as error:
                st.warning(str(error))
        st.download_button('Tải đồ thị JSON bằng tiếng Việt', json.dumps(localize_graph_export(graph), ensure_ascii=False, indent=2,
                                                                      allow_nan=False).encode('utf-8'),
                           'do_thi_thu_nghiem_tieng_viet.json', mime='application/json', key='graph_demo_export_graph')
