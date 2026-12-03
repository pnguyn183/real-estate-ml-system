"""Native Streamlit/Altair graph exploration for authorized administrators."""
import json
from urllib.parse import urlencode

import altair as alt
import pandas as pd
import streamlit as st

from homenest.integrations.api_client import ValuationAPIError, get
from homenest.auth.session_auth import current_identity, api_bearer_token

NODE_NAMES = {'USER':'Người đăng (ẩn danh)','LISTING':'Tin đăng','PROPERTY':'Tài sản tự khai',
              'LOCATION':'Vị trí','PROPERTY_TYPE':'Loại tài sản','PRICE_REFERENCE':'Nguồn giá'}
EDGE_NAMES = {'POSTED_BY':'Được đăng bởi','DESCRIBES':'Mô tả tài sản','LOCATED_IN':'Khai báo tại',
    'IN_LOCATION':'Thuộc khu vực','OF_TYPE':'Thuộc loại','SIMILAR_TO':'Ứng viên tương đồng',
    'POSSIBLE_DUPLICATE':'Nghi trùng','EVIDENCE_REUSE':'Dùng chung bằng chứng',
    'SIMILAR_MICRO_FEATURES':'Giống dữ kiện tự khai','NEARBY':'Gần theo tọa độ khai báo',
    'HAS_REFERENCE_CANDIDATE':'Nguồn cần đối chiếu','SUPPORTED_BY_REFERENCE':'Mẫu thị trường đủ điều kiện',
    'ADMINISTRATIVE_REFERENCE':'Tham chiếu hành chính riêng'}
STATUS_NAMES = {'declared':'Tự khai','recorded':'Có định danh người đăng trong bản ghi',
    'candidate':'Ứng viên, chưa xác minh','declared_match':'Dữ kiện tự khai tương đồng',
    'declared_coordinates':'Tọa độ tự khai, đường chim bay','source_metadata':'Thông tin nguồn',
    'demo_candidate':'Nguồn giả lập chưa xác minh','eligible_reference':'Đủ điều kiện đối chiếu, chưa xác minh tài sản',
    'administrative_only':'Chỉ tham chiếu hành chính'}


def _open_integrity(navigate, source, listing_id):
    st.session_state.integrity_source = 'sample' if source == 'demo' else source
    st.session_state.integrity_query = str(listing_id)
    st.session_state.integrity_view = 'all'
    st.session_state.integrity_page = 1
    navigate('integrity')


def _visual(payload, focus, hops):
    from homenest.graph.relationship_graph import networkx_module
    nx = networkx_module()
    graph = nx.Graph()
    graph.add_nodes_from(row['id'] for row in payload['nodes'])
    graph.add_edges_from((row['start'],row['end']) for row in payload['relationships'])
    selected = list(nx.single_source_shortest_path_length(graph, focus, cutoff=hops))[:80]
    view = graph.subgraph(selected)
    positions = nx.spring_layout(view, seed=7, iterations=40)
    node_index = {row['id']:row for row in payload['nodes']}
    nodes = [{'x':float(point[0]),'y':float(point[1]),'Tên':node_index[node]['label'],
              'Loại':NODE_NAMES[node_index[node]['kind']],'Mã':node}
             for node,point in positions.items()]
    edges = [{'x':float(positions[row['start']][0]),'y':float(positions[row['start']][1]),
              'x2':float(positions[row['end']][0]),'y2':float(positions[row['end']][1]),
              'Quan hệ':EDGE_NAMES.get(row['kind'],row['kind']),
              'Căn cứ':', '.join(row.get('basis') or []),
              'Trạng thái':STATUS_NAMES.get(row['status'],row['status'])}
             for row in payload['relationships'] if row['start'] in positions and row['end'] in positions]
    if not nodes:
        st.info('Chưa có node trong vùng quan hệ này.')
        return
    lines = alt.Chart(pd.DataFrame(edges, columns=['x','y','x2','y2','Quan hệ','Căn cứ','Trạng thái'])).mark_rule(color='#A7B7BF',opacity=.55).encode(
        x=alt.X('x:Q',axis=None),y=alt.Y('y:Q',axis=None),x2='x2:Q',y2='y2:Q',
        tooltip=['Quan hệ:N','Căn cứ:N','Trạng thái:N'])
    dots = alt.Chart(pd.DataFrame(nodes)).mark_circle(size=130).encode(x=alt.X('x:Q',axis=None),
        y=alt.Y('y:Q',axis=None),color=alt.Color('Loại:N',legend=alt.Legend(orient='bottom')),
        tooltip=['Tên:N','Loại:N','Mã:N'])
    labels = alt.Chart(pd.DataFrame(nodes)).mark_text(dy=-12,fontSize=10,limit=130).encode(x='x:Q',y='y:Q',text='Tên:N')
    st.altair_chart(alt.layer(lines,dots,labels).properties(height=450).interactive(), width='stretch',key='relationship_graph_chart')
    st.caption(f'Hiển thị {len(nodes)} node quanh đối tượng đã chọn, tối đa 80. Đường nối thể hiện quan hệ; xem bảng dưới để biết hướng và căn cứ.')


def render_relationship_graph(*, navigate, open_detail):
    identity = current_identity()
    if not identity or identity.get('role') != 'Admin':
        st.error('Chỉ Admin được truy cập Graph phân tích quan hệ.')
        return
    st.title('Graph quan hệ bất động sản')
    st.caption('Liên kết tin đăng, tài sản tự khai, vị trí, loại hình, người đăng ẩn danh và nguồn giá. Graph hỗ trợ rà soát; không xác minh mức giá hoặc tự gộp tài sản.')
    source = st.selectbox('Nguồn Graph', ['demo','catalog','pipeline'], key='relationship_graph_source',
        format_func={'demo':'Bộ Graph demo (synthetic, trong bộ nhớ)','catalog':'Danh mục HomeNest (chỉ đọc)',
                     'pipeline':'MongoDB pipeline (chỉ đọc, cần cấu hình)'}.get, persist_state='session')
    owner = identity['username']
    cached = st.session_state.get('_relationship_graph_snapshot')
    refresh = st.button('Dựng lại Graph từ nguồn', key='relationship_graph_refresh',icon=':material/refresh:')
    if refresh or not cached or cached['source'] != source or cached['owner'] != owner:
        st.session_state.pop('_relationship_graph_snapshot',None)
        st.session_state.pop('relationship_graph_focus',None)
        try:
            with st.spinner('Đang dựng snapshot quan hệ và đối chiếu bằng chứng…'):
                result = get('/api/v1/admin/graph/snapshot?'+urlencode({'source':source}),api_bearer_token())
            cached = {'source':source,'owner':owner,'data':result}
            st.session_state._relationship_graph_snapshot = cached
        except ValuationAPIError as error:
            st.error(str(error))
            return
    payload = cached['data']
    if payload['synthetic']:
        st.warning('DỮ LIỆU DEMO / SYNTHETIC. Giá và nguồn đều giả lập, không được dùng định giá thật hoặc huấn luyện.')
    with st.container(horizontal=True):
        for label,key in [('Tin đăng','listings'),('Node','nodes'),('Quan hệ','relationships'),('Nhóm cần rà soát','duplicate_groups')]:
            st.metric(label,payload['summary'][key],border=True)
    if payload['analysis_partial'] or payload['view_truncated']:
        st.warning('Graph đã giới hạn dữ liệu hoặc vùng hiển thị. Không xem đây là báo cáo đầy đủ của toàn bộ danh mục.')
    st.caption('Thời điểm snapshot: '+payload['generated_at']+' · Kho nguồn giá: '+payload.get('reference_status','unknown'))
    nodes = {row['id']:row for row in payload['nodes']}
    anchors = [key for key,row in nodes.items() if row['kind'] in {'LISTING','PROPERTY'}]
    if not anchors:
        st.info('Nguồn chưa có tin đủ điều kiện dựng Graph. Chọn bộ demo để thử, không cần nạp vào database.')
    else:
        focus = st.selectbox('Chọn tin hoặc tài sản để xem quan hệ',anchors,
            format_func=lambda key:nodes[key]['label'],key='relationship_graph_focus',persist_state='session')
        hops = st.slider('Số bước quan hệ',min_value=1,max_value=3,value=2,key='relationship_graph_hops',persist_state='session')
        _visual(payload,focus,hops)
        related = [row for row in payload['relationships'] if focus in (row['start'],row['end'])]
        with st.expander('Quan hệ, căn cứ và trạng thái của đối tượng',expanded=True):
            st.dataframe([{'Từ':nodes[row['start']]['label'],'Quan hệ':EDGE_NAMES.get(row['kind'],row['kind']),
                'Đến':nodes[row['end']]['label'],'Trạng thái':STATUS_NAMES.get(row['status'],row['status']),
                'Căn cứ':', '.join(row.get('basis') or [])} for row in related],hide_index=True,width='stretch')
        record = nodes[focus]
        if record['kind']=='LISTING' and record.get('listing_id') and source in {'catalog','demo'}:
            with st.container(horizontal=True):
                st.button('Mở kiểm duyệt tin liên quan',key='relationship_graph_integrity',on_click=_open_integrity,
                          args=(navigate,source,record['listing_id']))
                if source=='catalog':
                    st.button('Mở tin gốc',key='relationship_graph_detail',on_click=open_detail,args=(record['listing_id'],))
    st.subheader('Nhóm nghi trùng và mâu thuẫn')
    st.caption('Nhóm liên thông chỉ là vùng cần rà soát. A giống B và B giống C không tự xác nhận A giống C hoặc cùng một tài sản.')
    if not payload['groups']:
        st.info('Chưa có nhóm nghi trùng từ bằng chứng hiện tại.')
    for group in payload['groups'][:30]:
        with st.expander(group['id']+' · '+str(len(group['members']))+' tin · cần Admin xem xét'):
            st.text(', '.join(nodes[key]['label'] if key in nodes else key for key in group['members']))
            for conflict in group['conflicts']:
                st.text(conflict.get('message') or conflict['code'])
            if not group['conflicts']:
                st.caption('Chưa phát hiện mâu thuẫn đủ căn cứ; quan hệ vẫn chưa xác minh.')
    with st.expander('Nguồn giá và giới hạn'):
        refs = [row for row in payload['nodes'] if row['kind']=='PRICE_REFERENCE']
        st.dataframe([{'Nguồn':row['label'],'Loại':row['source_kind'],
            'Nguồn đủ điều kiện':row['source_verified'],'Đơn giá nguồn (VNĐ/m²)':row['price_per_m2']}
            for row in refs],hide_index=True,width='stretch')
        for limitation in payload['limitations']:
            st.caption(limitation)
    st.download_button('Tải snapshot Graph JSON (Admin)',json.dumps(payload,ensure_ascii=False,allow_nan=False,indent=2),
        file_name=f'homenest-relationship-graph-{source}.json',mime='application/json',key='relationship_graph_download')
