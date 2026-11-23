from uuid import uuid4
import streamlit as st

from customer_portal import client
from customer_portal.services.catalog import public_catalog
from customer_portal.ui import flash


def render_contact(records, ui):
    if st.session_state.pop('_clear_support_form', False):
        st.session_state.support_subject = ''
        st.session_state.support_content = ''
    ui.heading('Liên hệ / Hỗ trợ', 'Gửi yêu cầu vào hộp thư HomeNest hoặc tài khoản người đăng.', 'contact_support')
    catalog = {row['id']: row for row in public_catalog(records) if row.get('user_id') != st.session_state.username}
    pending = st.session_state.pop('_cp_contact_listing', None)
    if pending in catalog:
        st.session_state.cp_contact_listing = pending
    if st.session_state.get('cp_contact_listing') not in (None, *catalog):
        st.session_state.cp_contact_listing = None
    recipient = st.selectbox('Nơi nhận', [None, *catalog], format_func=lambda v: 'Hỗ trợ HomeNest' if v is None else f"Người đăng · {catalog[v].get('title', '')}",
        key='cp_contact_listing')
    st.caption('Yêu cầu được lưu vào hộp thư nội bộ. Hiện chưa có quy trình trạng thái xử lý hoặc chat trực tiếp.')
    st.session_state.setdefault('_cp_contact_request', str(uuid4()))
    receipt = st.empty()
    if st.session_state.get('support_request_sent'):
        receipt.success('Đã gửi yêu cầu thành công. Yêu cầu đã được lưu vào hộp thư người nhận.')
    with st.form('cp_contact_form'):
        topic = st.selectbox('Chủ đề', ['Hỗ trợ tài khoản', 'Tin đăng bất động sản', 'Kết quả định giá', 'Góp ý khác'], key='support_topic')
        subject = st.text_input('Tiêu đề', max_chars=90, key='support_subject')
        content = st.text_area('Nội dung yêu cầu', max_chars=2000, key='support_content')
        sent = st.form_submit_button('Gửi yêu cầu', type='primary', key='support_submit')
    if sent:
        st.session_state.pop('support_request_sent', None)
        receipt.empty()
        if not subject.strip() or not content.strip():
            st.error('Vui lòng nhập tiêu đề và nội dung yêu cầu.')
            return
        if len(subject.strip()) < 3 or len(content.strip()) < 10:
            st.error('Tiêu đề cần ít nhất 3 ký tự; nội dung cần ít nhất 10 ký tự.')
            return
        try:
            client.post('/contacts', {'request_id': st.session_state._cp_contact_request, 'listing_id': recipient,
                                     'subject': topic + ' · ' + subject, 'content': content})
        except client.api_client.ValuationAPIError as error:
            st.error('Chưa gửi được yêu cầu: ' + str(error))
            return
        st.session_state._cp_contact_request = str(uuid4())
        st.session_state.support_request_sent = True
        st.session_state._clear_support_form = True
        st.rerun()
    st.subheader('Lịch sử yêu cầu và hộp thư của bạn')
    items = client.get('/contacts')['items']
    if not items:
        st.info('Bạn chưa có yêu cầu liên hệ hoặc tin nhắn được lưu.')
    for item in items:
        with st.expander(('Đã gửi · ' if item['direction'] == 'sent' else 'Đã nhận · ') + (item.get('subject') or 'Yêu cầu liên hệ')):
            st.caption(str(item.get('created_at') or '') + ' · ' + item['status'])
            from homenest.review.review_case_view import literal_text
            st.markdown(literal_text(item.get('content') or 'Chưa có nội dung'))
