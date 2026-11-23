import streamlit as st

from homenest.portal import client
from homenest.portal.utils.display import STATUS_LABELS, money


def render_my_listings(records, ui):
    ui.heading('Tin đăng của tôi', 'Theo dõi trạng thái và chỉnh sửa để gửi duyệt lại.', 'inventory_2')
    items = client.get('/my-listings')['items']
    st.button('Thêm tin đăng', type='primary', key='cp_mine_create', on_click=ui.navigate, args=('editor',))
    with st.container(horizontal=True):
        for state, label in (('pending_price_review', 'Chờ duyệt'), ('published', 'Đã công khai'),
                             ('changes_requested', 'Cần bổ sung'), ('price_rejected', 'Bị từ chối')):
            st.metric(label, sum(row['publication_status'] == state or state == 'published' and row['publication_status'] == 'legacy_public' for row in items), border=True)
    query = st.text_input('Tìm trong danh sách', key='manage_search', max_chars=200)
    status = st.selectbox('Trạng thái duyệt', ['', *STATUS_LABELS], format_func=lambda v: STATUS_LABELS.get(v, 'Tất cả'), key='cp_mine_status')
    items = [row for row in items if query.casefold() in (str(row.get('title', '')) + ' ' + str(row.get('location', ''))).casefold()
             and (not status or row['publication_status'] == status)]
    if not items:
        st.info('Chưa có tin phù hợp. Tin mới sẽ chờ quản trị viên phê duyệt trước khi công khai.')
        return
    with st.expander('Danh sách tóm tắt và thao tác nhanh'):
        st.dataframe([{'ID': row['id'], 'Tin đăng': row.get('title'), 'Khu vực': row.get('location'),
            'Giá chào (₫)': row.get('price'), 'Diện tích (m²)': row.get('area'),
            'Trạng thái': STATUS_LABELS.get(row['publication_status'], 'Đang xử lý')} for row in items],
            hide_index=True, width='stretch')
        selected = st.selectbox('Chọn tin', [row['id'] for row in items],
            format_func=lambda v: next(f"#{v} · {row.get('title', '')}" for row in items if row['id']==v), key='manage_selected')
        with st.container(horizontal=True):
            st.button('Xem chi tiết', on_click=ui.open_detail, args=(selected,), key='manage_detail')
            st.button('Chỉnh sửa', on_click=ui.navigate, args=('editor', selected), key='manage_edit')
            st.button('Xóa tin', on_click=ui.request_delete, args=(selected,), key='manage_delete')
    for item in items:
        with st.container(border=True):
            st.subheader(item.get('title') or 'Chưa có tiêu đề')
            st.badge(STATUS_LABELS.get(item['publication_status'], 'Đang xử lý'))
            st.text(str(item.get('location') or 'Chưa có địa chỉ'))
            st.caption('Giá chào: ' + money(item.get('price')))
            if item.get('owner_message'):
                st.text('Nhận xét dành cho bạn: ' + item['owner_message'])
            with st.container(horizontal=True):
                st.button('Xem chi tiết', on_click=ui.open_detail, args=(item['id'],), key=f"cp_mine_detail_{item['id']}")
                st.button('Chỉnh sửa và gửi duyệt', on_click=ui.navigate, args=('editor', item['id']), key=f"cp_mine_edit_{item['id']}")
                st.button('Xóa tin', on_click=ui.request_delete, args=(item['id'],), key=f"cp_mine_delete_{item['id']}")
            with st.expander('Lịch sử thay đổi trạng thái'):
                if not item.get('status_history'):
                    st.caption('Chưa có lịch sử quyết định của quản trị viên.')
                for event in item.get('status_history', []):
                    st.text(f"{event.get('reviewed_at') or 'Chưa rõ thời điểm'} · {event.get('decision') or ''}")
                    st.text(event.get('reason') or 'Chưa có nhận xét')
