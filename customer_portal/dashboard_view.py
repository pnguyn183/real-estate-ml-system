import streamlit as st

from homenest.data import storage
from homenest.recommendations.recommendation_view import render_recommendation_section
from homenest.listings.publication_visibility import is_public_listing
from customer_portal import client
from customer_portal.services.catalog import public_catalog, real_listing, listing_payload
from customer_portal.utils.display import money, STATUS_LABELS


def quick_search(ui):
    st.session_state._cp_apply_filters = {'query': st.session_state.cp_quick_query}
    ui.navigate('explore')


def render_dashboard(records, ui):
    name = st.session_state.get('display_name') or 'bạn'
    ui.heading(f'Chào {name}, đây là không gian của bạn',
        'Tiếp tục tìm tổ ấm, theo dõi tin đăng và những kết quả bạn đã lưu.', 'space_dashboard')
    with st.container(border=True):
        st.subheader('Bất động sản của bạn có giá tham khảo bao nhiêu?', anchor=False)
        st.write('Nhập vị trí, loại tài sản và diện tích để HomeNest phân tích dữ liệu phù hợp. Bạn có thể định giá trước khi quyết định đăng bán.')
        st.button('Định giá bất động sản', type='primary', icon=':material/query_stats:',
                  key='home_price_guide', on_click=ui.navigate, args=('valuation',), width='stretch')
    with st.container(border=True, key='hn-member-home'):
        st.text_input('Tìm nhanh bất động sản', placeholder='Tiêu đề, khu vực hoặc đặc điểm bạn cần', key='cp_quick_query')
        with st.container(horizontal=True):
            st.button('Khám phá bất động sản', type='primary', icon=':material/search:', key='home_explore', on_click=quick_search, args=(ui,))
            st.button('Đăng tin mới', icon=':material/add_home:', key='cp_home_create', on_click=ui.navigate, args=('editor',))
    catalog = public_catalog(records)
    mine = [row for row in records if row.get('user_id') == st.session_state.username and real_listing(row)]
    favorites = set(storage.load_users().get(st.session_state.username, {}).get('favorites', []))
    history_response = client.get('/valuations')
    history = history_response['items']
    client.post('/notifications/refresh')
    notifications = client.get('/notifications')['items']
    with st.container(horizontal=True):
        st.metric('Tin đang chờ duyệt', sum(row.get('publication_status') == 'pending_price_review' for row in mine), border=True)
        st.metric('Tin đã công khai', sum(is_public_listing(row) for row in mine), border=True)
        st.metric('Tin yêu thích còn công khai', sum(row.get('id') in favorites for row in catalog), border=True)
        st.metric('Kết quả định giá đã lưu', history_response['total'], border=True)
    attention = [row for row in mine if row.get('publication_status') in {'changes_requested', 'price_rejected'}]
    unread = [row for row in notifications if not row['is_read']]
    with st.container(border=True):
        st.subheader('Cần chú ý')
        if not attention and not unread:
            st.info('Bạn chưa có thông báo cần xử lý.')
        for row in attention[:3]:
            st.text(f"{STATUS_LABELS[row['publication_status']]} · {row.get('title', '')}")
        if unread:
            st.write(f'{len(unread)} tin mới phù hợp với bộ lọc đã lưu.')
        st.button('Xem thông báo', key='cp_home_notifications', on_click=ui.navigate, args=('notifications',))
    a, b = st.columns(2)
    with a, st.container(border=True):
        st.subheader('Tin đăng của tôi')
        if not mine:
            st.caption('Bạn chưa đăng bất động sản. Tạo tin khi cần bán hoặc cho thuê.')
        for row in mine[:3]:
            st.text(row.get('title') or 'Chưa có tiêu đề')
            st.caption(STATUS_LABELS.get(row.get('publication_status'), 'Tin hiện có'))
        st.button('Quản lý tin đăng', on_click=ui.navigate, args=('mine',), key='cp_home_mine')
    with b, st.container(border=True):
        st.subheader('Định giá gần đây')
        if not history:
            st.caption('Bạn chưa lưu kết quả định giá. Chỉ các kết quả bạn chủ động lưu mới xuất hiện tại đây.')
        for row in history[:3]:
            st.text(row['subject'].get('title') or row['subject'].get('location') or 'Tài sản tự nhập')
            st.caption(money(row['result'].get('price')) + ' · ' + row['created_at'])
        st.button('Mở lịch sử định giá', on_click=ui.navigate, args=('valuation_history',), key='cp_home_history')
    render_recommendation_section(catalog, render_card=ui.render_card, navigate=ui.navigate, limit=3)
    saved = [listing_payload(row) for row in catalog if row.get('id') in favorites][:3]
    st.subheader('Tin yêu thích')
    if saved:
        ui.render_grid(saved, 'cp_home_saved')
    else:
        st.info('Chưa có tin yêu thích đang công khai. Chọn Lưu tin khi tìm thấy bất động sản phù hợp.')
