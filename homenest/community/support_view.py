"""Member support form and the inbox for members and administrators."""

import streamlit as st

from homenest.admin import admin_dashboard
from homenest.ui.components import heading
from homenest.ui.data import load_messages
from homenest.ui.theme import icon


def render_messages():
    is_admin = st.session_state.role == "Admin"
    if is_admin:
        admin_dashboard.render_support(load_messages())
        from customer_portal.report_view import render_admin_report_queue
        render_admin_report_queue()
        return
    heading("Hộp thư hỗ trợ" if is_admin else "Hộp thư",
            "Yêu cầu hỗ trợ và tin nhắn nhận được." if is_admin
            else "Các tin nhắn gửi đến tài khoản của bạn.", "inbox")
    messages = [
        message for message in load_messages()
        if message.get("to") == st.session_state.username
        or (is_admin and message.get("to") == "support")
    ]
    if not messages:
        st.info("Chưa có tin nhắn mới.", icon=icon("mail"))
    for msg in sorted(messages, key=lambda m: m.get("created_at", ""), reverse=True)[:20]:
        with st.container(border=True):
            sender = msg.get("from", "Ẩn danh")
            subject = msg.get("subject")
            st.markdown(f"**{icon('account_circle')} {sender}**")
            if subject:
                st.subheader(subject)
            st.caption(msg.get("created_at", ""))
            st.write(msg.get("content", ""))
