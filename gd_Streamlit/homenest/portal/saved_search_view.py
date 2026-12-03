import streamlit as st
from pydantic import ValidationError

from homenest.portal import client
from homenest.portal.explore_view import filter_controls, apply_filters
from homenest.portal.ui import flash


def render_saved_searches(records, ui):
    ui.heading('Tìm kiếm đã lưu', 'Mở lại điều kiện tìm kiếm và theo dõi tin mới phù hợp.', 'saved_search')
    items = client.get('/saved-searches')['items']
    st.button('Tạo bộ lọc mới', on_click=ui.navigate, args=('explore',), key='cp_saved_new')
    if not items:
        st.info('Bạn chưa lưu tìm kiếm nào. Lọc bất động sản rồi chọn Lưu bộ lọc này.')
    for item in items:
        identifier = item['id']
        with st.container(border=True):
            st.subheader(item['name'])
            st.caption('Lưu lúc ' + item['created_at'])
            with st.container(horizontal=True):
                st.button('Chạy lại tìm kiếm', on_click=apply_filters, args=(item['filters'], ui), key='cp_run_' + identifier)
                st.button('Xem tin mới phù hợp', on_click=ui.navigate, args=('notifications',), key='cp_saved_notifications_' + identifier)
            with st.expander('Chỉnh sửa bộ lọc'):
                name = st.text_input('Tên tìm kiếm', value=item['name'], max_chars=100, key='cp_saved_name_' + identifier)
                try:
                    filters = filter_controls('cp_edit_' + identifier, item['filters'])
                except ValidationError as error:
                    st.warning('; '.join(row['msg'].removeprefix('Value error, ') for row in error.errors()))
                    filters = None
                if st.button('Lưu thay đổi', key='cp_saved_update_' + identifier, disabled=filters is None):
                    if not name.strip():
                        st.warning('Vui lòng nhập tên tìm kiếm trước khi lưu.')
                    else:
                        client.post('/saved-searches/' + identifier, {'name': name.strip(), 'filters': filters.model_dump()})
                        flash('Đã cập nhật tìm kiếm. Các tin hiện có được dùng làm mốc theo dõi mới khi đổi điều kiện.')
            confirmed = st.checkbox('Tôi muốn xóa bộ lọc này và thông báo liên quan', key='cp_saved_confirm_' + identifier)
            if st.button('Xóa bộ lọc', key='cp_saved_delete_' + identifier, disabled=not confirmed):
                client.delete('/saved-searches/' + identifier)
                flash('Đã xóa bộ lọc và thông báo liên quan.')
