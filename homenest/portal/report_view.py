from uuid import uuid4
import streamlit as st

from homenest.portal import client
from homenest.portal.schemas import REPORT_REASONS
from homenest.portal.services.catalog import public_catalog
from homenest.portal.ui import flash


def render_report(records, ui):
    ui.heading('Báo cáo tin đăng nghi vấn', 'Phản ánh của bạn là đầu vào để quản trị viên xem xét.', 'flag')
    catalog = {row['id']: row for row in public_catalog(records)}
    pending = st.session_state.pop('_cp_report_listing', None)
    if pending in catalog:
        st.session_state.cp_report_listing = pending
    if catalog:
        if st.session_state.get('cp_report_listing') not in catalog:
            st.session_state.cp_report_listing = next(iter(catalog))
        listing_id = st.selectbox('Tin cần phản ánh', list(catalog), format_func=lambda v: f"#{v} · {catalog[v].get('title', '')}", key='cp_report_listing')
        st.session_state.setdefault('_cp_report_request', str(uuid4()))
        with st.form('cp_report_form'):
            category = st.selectbox('Loại phản ánh', list(REPORT_REASONS), format_func=REPORT_REASONS.get, key='cp_report_category')
            content = st.text_area('Thông tin bạn quan sát được', max_chars=2000, key='cp_report_content')
            submitted = st.form_submit_button('Gửi phản ánh', type='primary', key='cp_report_submit')
        if submitted:
            if len(content.strip()) < 10:
                st.error('Vui lòng mô tả phản ánh bằng ít nhất 10 ký tự.')
                return
            client.post('/reports', {'request_id': st.session_state._cp_report_request, 'listing_id': listing_id,
                                    'category': category, 'content': content})
            st.session_state._cp_report_request = str(uuid4())
            flash('Đã tiếp nhận phản ánh để quản trị viên xem xét. Trạng thái tin đăng không bị thay đổi bởi phản ánh này.')
    else:
        st.info('Chưa có tin công khai để chọn phản ánh.')
    st.subheader('Phản ánh của tôi')
    for row in client.get('/reports')['items']:
        with st.container(border=True):
            st.text(f"Tin #{row['listing_id']} · {REPORT_REASONS.get(row['category'], 'Khác')}")
            st.caption(row['created_at'] + ' · Đã tiếp nhận')
            st.text(row['content'])


def render_admin_report_queue():
    st.subheader('Phản ánh tin đăng từ khách hàng')
    st.caption('Hàng chờ chỉ đọc. Phản ánh không tự kết luận trùng lặp, gian lận hoặc thay đổi quyền công khai.')
    try:
        items = client.get('/admin/reports')['items']
    except (RuntimeError, client.api_client.ValuationAPIError) as error:
        st.error(str(error))
        return
    if not items:
        st.info('Chưa có phản ánh từ khách hàng.')
    for item in items:
        with st.expander(f"Tin #{item['listing_id']} · {REPORT_REASONS.get(item['category'], 'Khác')} · {item['created_at']}"):
            st.text('Người gửi: ' + item['sender'])
            st.text(item['content'])
            st.caption('Trạng thái: Đã tiếp nhận')
