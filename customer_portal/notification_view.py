import streamlit as st

from customer_portal import client
from customer_portal.ui import flash


def render_notifications(records, ui):
    ui.heading('Thông báo', 'Tin công khai mới phù hợp với những bộ lọc bạn đã lưu.', 'notifications')
    # Bounded request-time matching only; no daemon or outbound email task.
    client.post('/notifications/refresh')
    items = client.get('/notifications')['items']
    st.button('Cập nhật thông báo', icon=':material/refresh:', key='cp_notifications_refresh')
    st.caption('Thông báo trong ứng dụng. Hiện chưa bật gửi email cho tìm kiếm đã lưu.')
    if not items:
        st.info('Chưa có tin mới phù hợp kể từ khi bạn lưu bộ lọc. Tin chưa được duyệt không tạo thông báo.')
    for item in items:
        key = item['search_id'] + '_' + item['listing_key']
        with st.container(border=True):
            st.badge('Đã đọc' if item['is_read'] else 'Chưa đọc', color='gray' if item['is_read'] else 'green')
            st.subheader(item['title'] or 'Tin mới phù hợp')
            st.caption(item['search_name'] + ' · ' + item['created_at'])
            with st.container(horizontal=True):
                st.button('Xem tin đăng', on_click=ui.open_detail, args=(item['listing_id'],), key='cp_notification_open_' + key)
                if not item['is_read'] and st.button('Đánh dấu đã đọc', key='cp_notification_read_' + key):
                    client.post(f"/notifications/{item['search_id']}/{item['listing_key']}/read")
                    flash('Đã đánh dấu thông báo là đã đọc.')
