"""View routing, role-based view access and the shareable URL state."""
import streamlit as st

from homenest.auth import browser_auth
from homenest.ui.data import load_properties


ADMIN_VIEWS = {"overview", "listings", "editor", "detail", "accounts", "duplicates", "integrity", "reports", "settings", "messages", "account", "feedback", "price_review", "graph_analysis",
               "model_status"}


MEMBER_VIEWS = {"overview", "valuation", "micro_valuation", "explore", "market", "services", "design", "forum", "contact",
                "detail", "mine", "editor", "favorites", "messages", "profile", "account", "recommendations",
                "comparison", "valuation_history", "saved_searches", "notifications", "report_listing"}


def allowed_view(view):
    return view in (ADMIN_VIEWS if st.session_state.get("role") == "Admin" else MEMBER_VIEWS)


def navigate(view, selected=None):
    if st.session_state.get('role') == 'Admin' and view == 'duplicates':
        view = 'integrity'
    if not allowed_view(view):
        st.session_state.flash_error = "Bạn không có quyền truy cập mục này."
        return
    st.session_state.view = view
    st.session_state.selected_id = selected
    st.session_state.pop("contact_mode", None)
    st.session_state.pop("pending_delete", None)
    if view == "editor":
        st.session_state.editor_revision += 1
    write_route_url()


def open_detail(property_id, contact=False):
    st.session_state.return_view = st.session_state.view
    navigate("detail", property_id)
    st.session_state.contact_mode = contact


def open_managed_listing(property_id):
    st.session_state.properties = load_properties()
    open_detail(property_id)


def logout():
    oidc_session = st.session_state.get("auth_mode") == "oidc"
    cookie_session = browser_auth.enabled()
    if cookie_session:
        browser_auth.revoke_current_session()
    for key in list(st.session_state):
        del st.session_state[key]
    clear_route_url()
    if cookie_session:
        browser_auth.queue_cookie_clear()
    if oidc_session:
        st.logout()
    else:
        from homenest.auth.google_login_view import queue_google_logout
        queue_google_logout()


def clear_route_url():
    for key in ("view", "id", "back", "topic", "review_source"):
        st.query_params.pop(key, None)


def write_route_url():
    values = {key: value for key, value in st.query_params.to_dict().items()
              if key not in {"view", "id", "back", "topic", "review_source"}}
    if st.session_state.get("logged_in"):
        view = st.session_state.get("view", "overview")
        if not allowed_view(view):
            return
        values["view"] = view
        if st.session_state.get('role') == 'Admin' and view == 'integrity':
            source = st.session_state.get('integrity_source', 'catalog')
            if source in {'pipeline', 'combined', 'sample'}:
                values['review_source'] = source
        if view in {"detail", "editor"} and st.session_state.get("selected_id") is not None:
            values["id"] = str(st.session_state.selected_id)
        if view == "detail":
            back = st.session_state.get("return_view", "overview")
            values["back"] = back if allowed_view(back) and back != "detail" else "overview"
        if view == "forum" and st.session_state.get("forum_selected_id"):
            values["topic"] = st.session_state.forum_selected_id
    elif st.session_state.get("public_page") == "auth":
        values["view"] = st.session_state.get("auth_screen", "login")
    if st.query_params.to_dict() != values:
        st.query_params.from_dict(values)


def restore_route_url():
    if st.session_state.get("_route_initialized"):
        return
    st.session_state._route_initialized = True
    requested = st.query_params.get("view")
    if st.session_state.get('role') == 'Admin' and requested == 'duplicates':
        requested = 'integrity'
    if not st.session_state.logged_in:
        if requested in {"login", "register", "recovery"}:
            st.session_state.public_page = "auth"
            st.session_state.auth_screen = requested
        return
    if requested and allowed_view(requested):
        st.session_state.view = requested
        if st.session_state.get('role') == 'Admin' and requested == 'integrity':
            source = st.query_params.get('review_source', 'catalog')
            if source in {'catalog', 'pipeline', 'combined', 'sample'}:
                st.session_state.integrity_source = source
        if requested in {"detail", "editor"}:
            try:
                selected = int(st.query_params.get("id", ""))
            except (TypeError, ValueError):
                selected = None
            st.session_state.selected_id = selected if selected is not None and selected > 0 else None
        if requested == "detail":
            back = st.query_params.get("back", "overview")
            st.session_state.return_view = back if allowed_view(back) and back != "detail" else "overview"
        if requested == "forum":
            topic = st.query_params.get("topic", "")
            if len(topic) <= 128 and topic:
                st.session_state.forum_selected_id = topic


def refresh_properties():
    st.session_state.properties = load_properties()
    st.session_state.flash = "Dữ liệu đã được cập nhật."
