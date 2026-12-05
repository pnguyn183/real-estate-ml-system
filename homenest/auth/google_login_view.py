"""Web half of "Tiếp tục với Google".

``st.login()`` sends the member to Google; Streamlit keeps Google's ID token in its own
signed cookie. On the first run after the redirect the token is exchanged once for an
ordinary HomeNest session (``POST /api/v1/auth/google``), which is then remembered with
the same HttpOnly browser cookie as a password login. Signing out clears the HomeNest
cookie first and only then Streamlit's Google cookie, so a reload never signs back in.
"""
import time

import streamlit as st

from homenest.auth import browser_auth
from homenest.auth.session_auth import google_auth_enabled, oidc_id_token_exposed
from homenest.integrations.api_client import ValuationAPIError, login_with_google

PENDING_LOGOUT = "_google_logout_pending"
FAILED_MARKER = "_google_exchange_failed"


def _google_user():
    try:
        if not st.user.is_logged_in:
            return None
        claims = st.user.to_dict()
        token = st.user.tokens.get("id") if hasattr(st.user.tokens, "get") else st.user.tokens["id"]
    except (AttributeError, KeyError, TypeError):
        return None
    return claims, token


def complete_google_login(on_signed_in):
    """Exchange a fresh Google sign-in for a HomeNest session (no-op otherwise)."""
    if (st.session_state.get("auth_mode") == "internal" or st.session_state.get(PENDING_LOGOUT)
            or not google_auth_enabled()):
        return
    signed_in = _google_user()
    if signed_in is None:
        return
    claims, token = signed_in
    try:
        expires_at = float(claims.get("exp", 0))
    except (TypeError, ValueError):
        expires_at = 0
    marker = f"{claims.get('sub', '')}:{expires_at}"
    # Google ID tokens live one hour; an old one just leaves the member on the sign-in screen.
    if not token or expires_at <= time.time() + 15 or st.session_state.get(FAILED_MARKER) == marker:
        return
    try:
        with st.spinner("Đang đăng nhập bằng Google…"):
            account = login_with_google(token)
    except ValuationAPIError as error:
        st.session_state.update({FAILED_MARKER: marker, "auth_notice": str(error),
                                 "public_page": "auth", "auth_screen": "login"})
        return
    st.session_state.pop(FAILED_MARKER, None)
    if account.get("created"):
        st.session_state["flash"] = "Đã tạo tài khoản HomeNest từ Google. Chào mừng bạn!"
    on_signed_in(account)


def queue_google_logout():
    """Called by logout after session state is cleared: finish with st.logout() on the next run."""
    if google_auth_enabled() and _google_user() is not None:
        st.session_state[PENDING_LOGOUT] = True


def finish_google_logout():
    """Clear Streamlit's Google cookie once the HomeNest cookie clear has been answered."""
    if st.session_state.get(PENDING_LOGOUT) and not st.session_state.get("_browser_cookie_operation"):
        st.session_state.pop(PENDING_LOGOUT, None)
        st.logout()


def render_google_button(*, register=False):
    if not register:
        st.html('<div class="hn-auth-or"><span>hoặc</span></div>')
    if not oidc_id_token_exposed():
        st.error('Cấu hình Google cần expose_tokens = ["id"] trong .streamlit/secrets.toml.')
        return
    label = "Đăng ký bằng Google" if register else "Tiếp tục với Google"
    # The Google "G" mark is drawn by CSS (assets/style.css), since st.button icons are emoji/Material only.
    if st.button(label, key="google_register" if register else "google_login", width="stretch"):
        st.session_state.pop(FAILED_MARKER, None)
        st.login()
    st.caption("Dùng email Google đã xác minh. Lần đầu đăng nhập, HomeNest tự tạo tài khoản thành viên "
               "cho email đó; nếu email đã có tài khoản thì đăng nhập vào đúng tài khoản ấy.")
    if register:
        st.html('<div class="hn-auth-or"><span>hoặc điền hồ sơ</span></div>')
