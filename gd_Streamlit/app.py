"""HomeNest Streamlit shell: page setup, session bootstrap and view dispatch."""
from contextlib import nullcontext

import streamlit as st

from homenest.portal.router import render_customer_page
from homenest.portal.services.catalog import public_catalog
from homenest.portal.ui import PortalUI
from homenest.admin.admin_accounts import render_accounts
from homenest.admin.admin_pages import (render_admin_overview, render_duplicates, render_reports,
                                        render_settings)
from homenest.auth import browser_auth
from homenest.auth.google_login_view import complete_google_login, finish_google_logout
from homenest.auth.login_view import establish_internal_session, render_login, set_auth_screen
from homenest.auth.session_auth import current_identity
from homenest.community.feedback_view import render_admin_feedback, render_feedback_invitation
from homenest.community.forum_page import render_forum
from homenest.community.support_view import render_messages
from homenest.listings.listing_detail_view import confirm_delete, render_detail, request_delete
from homenest.listings.listing_editor_view import (decide_publication, render_editor,
                                                   render_listing_management)
from homenest.integrity.view import render_listing_integrity
from homenest.publication.price_view import render_publication_admin
from homenest.pages.landing import render_landing
from homenest.pages.member_pages import (render_design_catalog, render_market_overview,
                                         render_profile, render_services)
from homenest.recommendations.recommendation_view import render_recommendations_page
from homenest.ui.chrome import render_brandbar, render_primary_nav, render_sidebar
from homenest.ui.components import (heading, image_path, property_photo, render_card, render_grid,
                                    toggle_favorite)
from homenest.ui.data import load_properties, load_users
from homenest.ui.navigation import (allowed_view, navigate, open_detail, open_managed_listing,
                                    restore_route_url, write_route_url)
from homenest.ui.theme import icon, stylesheet
from homenest.valuation.micro_location_view import render_micro_location

st.set_page_config(page_title="HomeNest | Phân tích bất động sản",
                   page_icon=":material/real_estate_agent:", layout="wide")
st.html(stylesheet("style.css"))
if st.session_state.pop("_clear_auth_form", False):
    for key in ("login_password", "register_password", "register_password_confirm"):
        st.session_state.pop(key, None)
browser_auth.restore_login()
complete_google_login(establish_internal_session)
identity = current_identity()
if identity is None and st.session_state.get("auth_notice") and browser_auth.enabled():
    browser_auth.queue_cookie_clear()
if identity:
    if st.session_state.get("auth_mode") == "internal":
        st.session_state.update(logged_in=True, username=identity["username"],
                                display_name=identity["display_name"], role=identity["role"])
        st.session_state.setdefault("logged_in", True)
        st.session_state.setdefault("view", "overview")
        st.session_state.setdefault("favorites", load_users().get(identity["username"], {}).get("favorites", []))
        st.session_state.setdefault("selected_id", None)
        st.session_state.setdefault("editor_revision", 0)
    elif st.session_state.get("oidc_subject") != identity["subject"]:
        destination = st.session_state.get("_post_auth_view")
        for key in list(st.session_state):
            del st.session_state[key]
        st.session_state.update(
            logged_in=True, auth_mode="oidc", oidc_subject=identity["subject"],
            username=identity["username"], display_name=identity["display_name"],
            role=identity["role"], view="overview",
            favorites=load_users().get(identity["username"], {}).get("favorites", []),
            selected_id=None, editor_revision=0)
        if destination:
            if allowed_view(destination):
                st.session_state.view = destination
            else:
                st.session_state.flash_error = "Mục này không khả dụng với vai trò tài khoản của bạn."
    else:
        st.session_state.update(
            logged_in=True, auth_mode="oidc", username=identity["username"],
            display_name=identity["display_name"], role=identity["role"])
else:
    if st.session_state.get("auth_mode") in {"oidc", "demo"}:
        for key in list(st.session_state):
            del st.session_state[key]
    for name, value in {
        "logged_in": False,
        "view": "overview",
        "favorites": [],
        "selected_id": None,
        "editor_revision": 0,
        "auth_screen": "login",
        "public_page": "landing",
    }.items():
        st.session_state.setdefault(name, value)
st.session_state.properties = load_properties()
properties = st.session_state.properties
public_properties = public_catalog(properties)
restore_route_url()
if st.session_state.get('role') == 'Admin' and st.session_state.get('view') == 'duplicates':
    st.session_state.view = 'integrity'
if st.session_state.logged_in and st.session_state.role != 'Admin' and st.session_state.view == 'feedback':
    # Older bookmarks return to the app; satisfaction is now an automatic prompt.
    navigate('overview')
browser_auth.sync_cookie()
finish_google_logout()
if not st.session_state.logged_in:
    if st.session_state.public_page == "auth":
        render_login(public_properties)
    else:
        render_landing(public_properties, on_login=set_auth_screen)
else:
    with st.container(key="hn-header", gap=None):
        render_brandbar()
        render_primary_nav()
    render_sidebar()
    if flash := st.session_state.pop("flash", None):
        st.success(flash, icon=icon("check_circle"))
    if flash := st.session_state.pop("flash_error", None):
        st.error(flash, icon=icon("error_outline"))
    is_admin_workspace = st.session_state.role == 'Admin'
    if is_admin_workspace:
        st.html(stylesheet('admin.css'))
    with st.container(key='hn-admin') if is_admin_workspace else nullcontext():
        view = st.session_state.view
        if not allowed_view(view):
            st.error("Bạn không có quyền truy cập mục này.")
        elif not is_admin_workspace and render_customer_page(view, properties, PortalUI(
                heading=heading, navigate=navigate, open_detail=open_detail, render_grid=render_grid,
                render_card=render_card, request_delete=request_delete, image_path=image_path,
                property_photo=property_photo, toggle_favorite=toggle_favorite)):
            pass
        # Member views that the customer portal does not own, then admin views.
        elif view == "overview":
            render_admin_overview(properties)
        elif view == "accounts":
            render_accounts(on_open_listing=open_managed_listing)
        elif view == "feedback":
            render_admin_feedback()
        elif view == "model_status":
            from homenest.admin.model_status_view import render_model_status
            render_model_status(heading)
        elif view == "micro_valuation":
            render_micro_location(public_properties)
        elif view == "recommendations":
            render_recommendations_page(public_properties, render_card=render_card, navigate=navigate)
        elif view == "market":
            render_market_overview(public_properties)
        elif view == "services":
            render_services()
        elif view == "design":
            render_design_catalog(public_properties)
        elif view == "forum":
            render_forum()
        elif view == "detail":
            with st.container(key='hn-admin-detail') if st.session_state.role == 'Admin' else nullcontext():
                render_detail(properties)
        elif view in {"listings", "mine"}:
            render_listing_management(properties, mine=view == "mine")
        elif view == "editor":
            with st.container(key='hn-admin-editor') if st.session_state.role == 'Admin' else nullcontext():
                render_editor(properties)
        elif view == "messages":
            render_messages()
        elif view in {"profile", "account"}:
            render_profile()
        elif view == "duplicates":
            render_duplicates(properties)
        elif view == 'price_review':
            render_publication_admin(properties, on_decision=decide_publication)
        elif view == 'integrity':
            render_listing_integrity(open_detail=open_detail)
        elif view == 'graph_analysis':
            from homenest.graph.relationship_graph_view import render_relationship_graph
            render_relationship_graph(navigate=navigate, open_detail=open_detail)
        elif view == "reports":
            render_reports(properties)
        elif view == "settings":
            render_settings(properties)
        if st.session_state.get("pending_delete") is not None:
            confirm_delete(st.session_state.pending_delete)
if st.session_state.logged_in and st.session_state.role in {'User', 'Manager'} and allowed_view(st.session_state.view):
    render_feedback_invitation()
write_route_url()
# Last on the page so the shared theme wins over page-specific stylesheets.
st.html(stylesheet("theme.css"))
