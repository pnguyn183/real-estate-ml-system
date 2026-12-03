"""Public sign-in, registration and recovery screens."""
import streamlit as st

from homenest.auth import browser_auth
from homenest.auth.google_login_view import render_google_button
from homenest.auth.password_reset_view import clear_password_reset_state, render_password_reset
from homenest.auth.registration_verification_view import (clear_registration_state,
                                                          render_registration)
from homenest.auth.session_auth import (google_auth_enabled, oidc_auth_configured,
                                         oidc_id_token_exposed)
from homenest.integrations.api_client import login_account, ValuationAPIError
from homenest.ui.data import load_users
from homenest.ui.navigation import allowed_view, clear_route_url, write_route_url
from homenest.ui.theme import icon, LOGIN_PHOTO, PROPERTY_ASSETS


def establish_internal_session(account):
    clear_password_reset_state()
    clear_registration_state()
    username = account["email"]
    st.session_state.update(
        logged_in=True,
        _clear_auth_form=True,
        auth_mode="internal",
        auth_token=account["access_token"],
        auth_expires_at=account["expires_at"],
        username=username,
        display_name=account["full_name"],
        role=account["role"],
        view="overview",
        auth_screen="login",
        favorites=load_users().get(username, {}).get("favorites", []),
        selected_id=None,
        editor_revision=0,
    )
    destination = st.session_state.pop("_post_auth_view", None)
    if destination:
        if allowed_view(destination):
            st.session_state.view = destination
        else:
            st.session_state.flash_error = "Mục này không khả dụng với vai trò tài khoản của bạn."
    browser_auth.remember_login(account)
    write_route_url()
    st.rerun()


def render_user_registration():
    render_registration(on_registered=establish_internal_session)


def render_internal_login():
    with st.form("account_login_form", border=False):
        email = st.text_input("Email", max_chars=254, key="login_email")
        password = st.text_input(
            "Mật khẩu", type="password", max_chars=128, key="login_password")
        submitted = st.form_submit_button(
            "Đăng nhập", icon=icon("login"), type="primary",
            width="stretch", key="account_login_submit")
    if not submitted:
        return
    missing = [label for label, value in (("email", email.strip()), ("mật khẩu", password)) if not value]
    if missing:
        st.error("Vui lòng nhập " + " và ".join(missing) + ".", icon=icon("error_outline"))
        return
    try:
        with st.spinner("Đang xác thực tài khoản…"):
            account = login_account(email.strip(), password)
    except ValuationAPIError as error:
        st.error(str(error), icon=icon("error_outline"))
        return
    establish_internal_session(account)


def set_auth_screen(screen, destination_view=None):
    if screen != 'recovery':
        clear_password_reset_state()
    if screen != 'register':
        clear_registration_state()
    st.session_state.public_page = "auth"
    st.session_state.auth_screen = screen
    if destination_view:
        st.session_state._post_auth_view = destination_view
    else:
        st.session_state.pop("_post_auth_view", None)
    write_route_url()


def show_landing():
    clear_password_reset_state()
    clear_registration_state()
    st.session_state.public_page = "landing"
    st.session_state.auth_screen = "login"
    st.session_state.pop("_post_auth_view", None)
    clear_route_url()
    for key in ("login_password", "register_password", "register_password_confirm"):
        st.session_state.pop(key, None)


def render_login(properties):
    if notice := st.session_state.pop("auth_notice", None):
        st.warning(notice)
    is_register = st.session_state.get("auth_screen", "login") == "register"
    is_recovery = st.session_state.get("auth_screen") == "recovery"
    with st.container(key="hn-auth-shell"):
        with st.container(horizontal=True, vertical_alignment="center",
                          horizontal_alignment="distribute", key="hn-auth-topbar"):
            st.html('<div class="hn-brand-lockup"><span class="hn-brand-icon">H</span>'
                    '<span><strong>HomeNest</strong><small>KHÔNG GIAN BẤT ĐỘNG SẢN</small></span></div>')
            st.button("Về trang giới thiệu", icon=icon("arrow_back"),
                      key="back_to_landing", on_click=show_landing)
        with st.container(key="hn-auth-workspace-label"):
            st.caption("HOMENEST / KHÔNG GIAN THÀNH VIÊN")
            st.markdown(
                f"## {'Khôi phục tài khoản' if is_recovery else 'Tạo tài khoản và bắt đầu hành trình' if is_register else 'Chào mừng bạn trở lại'}"
            )
            st.caption(
                "Xác minh email đăng ký bằng mã xác nhận để đặt lại mật khẩu và đăng nhập."
                if is_recovery else
                "Điền hồ sơ và xác thực email bằng mã 6 chữ số để tạo tài khoản User miễn phí."
                if is_register else
                "Đăng nhập để tiếp tục khám phá bất động sản, tin đã lưu và các công cụ HomeNest."
            )
        left, right = st.columns([1.2, 0.88], gap="large", vertical_alignment="top")
        with left, st.container(key="hn-auth-showcase"):
            st.image(str(LOGIN_PHOTO), width="stretch")
            st.caption("TỔNG QUAN HOMENEST · KHÁM PHÁ VÀ KẾT NỐI")
            st.markdown("### Không gian sống phù hợp, bắt đầu từ lựa chọn đúng.")
            st.write(
                "Tìm kiếm tin đăng, tham khảo giá từ danh mục hiện có và quản lý những "
                "lựa chọn bạn quan tâm trong một không gian thống nhất."
            )
            with st.container(horizontal=True, key="hn-auth-gallery"):
                st.image(str(PROPERTY_ASSETS / "modern-home.jpg"),
                         caption="Kiến trúc hiện đại", width="stretch")
                st.image(str(PROPERTY_ASSETS / "garden-home.jpg"),
                         caption="Sống gần thiên nhiên", width="stretch")
            with st.container(horizontal=True, key="hn-auth-highlights"):
                st.badge(f"{len(properties)} tin trong danh mục", icon=icon("domain"), color="orange")
                st.badge("Tham khảo giá theo dữ liệu", icon=icon("query_stats"), color="gray")
        with right, st.container(border=True, key="hn-auth-card"):
            st.caption("CỔNG THÀNH VIÊN HOMENEST")
            st.subheader("Quên tài khoản" if is_recovery else "Tạo tài khoản" if is_register else "Đăng nhập")
            st.caption("Nhập email đã dùng để đăng ký HomeNest." if is_recovery else "Hoàn tất hồ sơ và xác thực email chính chủ." if is_register
                       else "Đăng nhập để tiếp tục khám phá và quản lý bất động sản.")
            if is_recovery:
                render_password_reset(on_login=lambda: set_auth_screen('login'))
            elif is_register:
                st.button("Quay lại đăng nhập", icon=icon("arrow_back"),
                          on_click=set_auth_screen, args=("login",),
                          key="back_to_login")
                if google_auth_enabled():
                    render_google_button(register=True)
                st.caption("Mật khẩu cần dài ít nhất 12 ký tự.")
                render_user_registration()
            else:
                render_internal_login()
                st.button("Quên tài khoản", icon=icon("lock_reset"), key="forgot_account",
                          type="tertiary", on_click=set_auth_screen, args=("recovery",))
                if google_auth_enabled():
                    render_google_button()
                with st.container(horizontal=True, key="hn-register-prompt"):
                    st.caption("Chưa có tài khoản?")
                    st.button("Tạo tài khoản", icon=icon("person_add"),
                              on_click=set_auth_screen, args=("register",),
                              key="show_register")

        if oidc_auth_configured() and not google_auth_enabled() and not is_recovery:
            with right:
                st.divider()
                st.caption("Dành cho nhân viên và quản trị viên được cấp quyền.")
                if not oidc_id_token_exposed():
                    st.error("Cấu hình OIDC cần expose_tokens = [\"id\"] để gửi bearer token tới API.")
                elif st.button("Đăng nhập nhân viên / quản trị viên",
                               icon=icon("admin_panel_settings"), key="oidc_login"):
                    st.login()
