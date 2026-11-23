"""Signed-in page chrome: brand bar, primary navigation and sidebar."""
from base64 import b64encode
from html import escape

import streamlit as st

from homenest.admin.admin_agent_view import render_agent_status
from homenest.integrations.api_client import health as valuation_health, ValuationAPIError
from homenest.pages.landing import photo_uri
from homenest.ui.components import image_path
from homenest.ui.data import load_users
from homenest.ui.navigation import logout, navigate
from homenest.ui.theme import icon


@st.cache_data(ttl=15, show_spinner=False)
def cached_valuation_health():
    return valuation_health()


def render_brandbar():
    role_labels = {"Admin": "Quản trị viên", "Manager": "Quản lý", "User": "Người dùng"}
    profile = load_users().get(st.session_state.username, {})
    display_name = str(profile.get("full_name") or st.session_state.get("display_name")
                       or st.session_state.username).strip()
    avatar = image_path(profile.get("avatar_image")) if profile.get("avatar_image") else None
    background = None
    background_choice = profile.get("header_background", "cover")
    if background_choice != "solid":
        background = photo_uri("hero-residence.jpg")
        cover = image_path(profile.get("cover_image")) if profile.get("cover_image") else None
        if background_choice == "cover" and cover:
            try:
                background = "data:image/jpeg;base64," + b64encode(cover.read_bytes()).decode("ascii")
            except OSError:
                pass
    background_image = f"url('{background}')" if background else "none"
    st.html(f"<style>.st-key-hn-header {{ --hn-header-image: {background_image}; }}</style>")
    name_parts = display_name.split()
    initials = (name_parts[0][0] + name_parts[-1][0] if len(name_parts) > 1
                else display_name[:2]).upper() or "HN"
    menu_label = display_name.replace("\\", "\\\\")
    for character in "*_`[]()~":
        menu_label = menu_label.replace(character, "\\" + character)

    with st.container(key="hn-brandbar", horizontal=True,
                      gap="small", vertical_alignment="center",
                      horizontal_alignment="distribute"):
        brand_caption = "Không gian quản trị" if st.session_state.role == "Admin" else "Không gian bất động sản"
        st.html('<div class="hn-brand-lockup hn-brand-lockup-compact">'
                '<span class="hn-brand-icon">H</span>'
                f'<span><strong>HomeNest</strong><small>{brand_caption}</small></span></div>',
                width="content")
        with st.container(horizontal=True, gap="xsmall", width="content",
                          vertical_alignment="center", key="hn-brandbar-user"):
            with st.container(width="content", key="hn-header-role"):
                st.text(role_labels.get(st.session_state.role, "Người dùng"))
            if avatar:
                st.image(str(avatar), width=36)
            else:
                st.html(f'<span class="hn-header-avatar" role="img" '
                        f'aria-label="Ảnh đại diện của {escape(display_name, quote=True)}">'
                        f'{escape(initials)}</span>', width="content")
            with st.container(width="content", key="header_account_menu"):
                with st.popover(menu_label, key=f"header_account_popover_{st.session_state.view}",
                                width="stretch", help="Mở menu tài khoản"):
                    with st.container(key="hn-account-menu", gap="xsmall"):
                        st.text(display_name)
                        st.caption(st.session_state.username)
                        st.caption(role_labels.get(st.session_state.role, "Người dùng"))
                        st.divider()
                        if st.button("Cài đặt tài khoản", icon=icon("manage_accounts"), type="tertiary",
                                     width="stretch", key="header_account_settings"):
                            navigate("account")
                            st.rerun(scope="app")
                        if st.session_state.role != "Admin":
                            if st.button("Hồ sơ cá nhân", icon=icon("person"), type="tertiary",
                                         width="stretch", key="header_profile"):
                                navigate("profile")
                                st.rerun(scope="app")
                        st.button("Đăng xuất", icon=icon("logout"), type="tertiary", width="stretch",
                                  key="header_logout", on_click=logout)


def render_primary_nav():
    is_admin = st.session_state.role == "Admin"
    primary = [
        ("admin_home", "Tổng quan", "overview", "dashboard"),
        ("admin_listings", "Tin đăng", "listings", "inventory_2"),
        ("admin_publication", "Duyệt tin", "price_review", "price_check"),
        ("admin_integrity", "Rà soát", "integrity", "fact_check"),
    ] if is_admin else [
        ("home", "Trang chủ", "overview", "home"),
        ("location", "Khám phá", "explore", "travel_explore"),
        ("valuation", "Định giá", "valuation", "query_stats"),
        ("mine", "Tin đăng của tôi", "mine", "inventory_2"),
    ]
    secondary = [
        ("admin_accounts", "Tài khoản", "accounts", "manage_accounts"),
        ("admin_reports", "Báo cáo", "reports", "assessment"),
        ("admin_messages", "Hỗ trợ", "messages", "support_agent"),
    ] if is_admin else [
        ("comparison", "So sánh", "comparison", "compare_arrows"),
        ("plan", "Mặt bằng giá", "market", "monitoring"),
        ("amenities", "Dịch vụ", "services", "apartment"),
        ("design", "Thiết kế", "design", "chair"),
        ("forum", "Diễn đàn", "forum", "forum"),
        ("contact", "Liên hệ", "contact", "support_agent"),
    ]
    active_view = st.session_state.view
    if active_view == "detail":
        active_view = st.session_state.get("return_view", "overview")

    def render_items(items):
        for key, label, view, symbol in items:
            st.button(
                label,
                icon=icon(symbol),
                key=f"primary_nav_{key}",
                width="stretch",
                type="primary" if active_view == view else "tertiary",
                help=f"Mở mục {label.lower()}",
                on_click=navigate,
                args=(view,),
            )

    with st.container(horizontal=True, key="hn-primary-nav", gap="xsmall",
                      horizontal_alignment="left", vertical_alignment="center"):
        render_items(primary)
        with st.popover("Khác", icon=icon("more_horiz"), key="hn-primary-nav-more"):
            st.caption("Các chức năng khác")
            render_items(secondary)


def render_sidebar():
    is_admin = st.session_state.role == "Admin"
    with st.sidebar:
        role_labels = {"Admin": "Quản trị viên", "Manager": "Quản lý", "User": "Người dùng"}
        role_icons = {"Admin": "admin_panel_settings", "Manager": "manage_accounts", "User": "person"}
        with st.container(key="hn-sidebar-brand"):
            st.html(
                '<div class="hn-brand-lockup hn-sidebar-lockup">'
                '<span class="hn-brand-icon">H</span>'
                '<span><strong>HomeNest</strong><small>KHÔNG GIAN BẤT ĐỘNG SẢN</small></span></div>'
            )
        with st.container(key="hn-sidebar-profile"):
            st.caption("KHÔNG GIAN QUẢN TRỊ" if is_admin else "KHÔNG GIAN THÀNH VIÊN")
            st.markdown(f"**{st.session_state.get('display_name', st.session_state.username)}**")
            st.badge(role_labels.get(st.session_state.role, "Người dùng"),
                     icon=icon(role_icons.get(st.session_state.role, "person")), color="orange")
        groups = ({"QUẢN TRỊ": [("overview", "Tổng quan quản trị", "admin_panel_settings"),
                                ("accounts", "Quản lý tài khoản User", "manage_accounts")],
                  "DUYỆT & RÀ SOÁT": [("integrity", "Rà soát tin đăng", "fact_check"),
                                      ("price_review", "Duyệt tin & giá", "price_check")],
                  "NỘI DUNG": [("listings", "Quản lý tin đăng", "inventory_2"),
                                 ("reports", "Báo cáo & xuất CSV", "assessment"),
                                 ("messages", "Hộp thư hỗ trợ", "inbox")],
                  "CẤU HÌNH & CÔNG CỤ": [("settings", "Cài đặt dữ liệu", "settings"),
                                          ("model_status", "Trạng thái model ML", "model_training"),
                                          ("feedback", "Đánh giá người dùng", "reviews"),
                                          ("account", "Cài đặt tài khoản", "manage_accounts")]}
                  if is_admin else {
                      "BẮT ĐẦU": [("overview", "Tổng quan", "space_dashboard"),
                                  ("explore", "Khám phá bất động sản", "travel_explore"),
                                  ("valuation", "Định giá bất động sản", "query_stats"),
                                  ("mine", "Tin đăng của tôi", "inventory_2")],
                      "TÌM & LỰA CHỌN": [("comparison", "So sánh bất động sản", "compare_arrows"),
                                        ("favorites", "Tin yêu thích", "bookmarks"),
                                        ("saved_searches", "Tìm kiếm đã lưu", "saved_search")],
                      "CÁ NHÂN & HỖ TRỢ": [("notifications", "Thông báo", "notifications"),
                                           ("valuation_history", "Lịch sử định giá", "history"),
                                           ("contact", "Liên hệ / Hỗ trợ", "support_agent"),
                                           ("messages", "Hộp thư", "inbox"),
                                           ("report_listing", "Phản ánh tin đăng", "flag"),
                                           ("profile", "Hồ sơ cá nhân", "account_circle"),
                                           ("account", "Cài đặt tài khoản", "manage_accounts")],
                      "KHÁM PHÁ THÊM": [("micro_valuation", "Vị trí vi mô", "location_searching"),
                                        ("recommendations", "Dành cho bạn", "recommend"),
                                        ("market", "Mặt bằng giá", "monitoring"),
                                        ("services", "Dịch vụ", "apartment"),
                                        ("design", "Thiết kế", "chair"),
                                        ("forum", "Diễn đàn", "forum")]})
        group_keys = {"QUẢN TRỊ": "admin", "DUYỆT & RÀ SOÁT": "agents", "NỘI DUNG": "content",
                      "CẤU HÌNH & CÔNG CỤ": "system", "BẮT ĐẦU": "start",
                      "TÌM & LỰA CHỌN": "choices", "CÁ NHÂN & HỖ TRỢ": "personal",
                      "KHÁM PHÁ THÊM": "discover"}
        for group, entries in groups.items():
            expanded = st.session_state.view in {entry[0] for entry in entries}
            container = (st.expander(group, expanded=expanded)
                         if group in {"CẤU HÌNH & CÔNG CỤ", "TÌM & LỰA CHỌN",
                                      "CÁ NHÂN & HỖ TRỢ", "KHÁM PHÁ THÊM"}
                         else st.container(key=f"hn-sidebar-group-{group_keys[group]}"))
            with container:
                if group not in {"CẤU HÌNH & CÔNG CỤ", "TÌM & LỰA CHỌN",
                                 "CÁ NHÂN & HỖ TRỢ", "KHÁM PHÁ THÊM"}:
                    st.caption(group)
                for view, label, symbol in entries:
                    st.button(label, icon=icon(symbol), key=f"nav_{view}", width="stretch",
                              type="primary" if st.session_state.view == view else "tertiary",
                              on_click=navigate, args=(view,))
        if is_admin:
            with st.expander("Công cụ nâng cao", expanded=st.session_state.view == "graph_analysis"):
                st.button("Mối liên hệ tin đăng", icon=icon("hub"), key="nav_graph_analysis",
                          width="stretch", type="primary" if st.session_state.view == "graph_analysis"
                          else "tertiary", on_click=navigate, args=("graph_analysis",))
        with st.container(key="hn-sidebar-publish"):
            st.button("Đăng tin mới", icon=icon("add_home"), width="stretch",
                      on_click=navigate, args=("editor",), key="nav_editor")
        with st.container(key="hn-sidebar-system"):
            st.caption("TÌNH TRẠNG DỊCH VỤ")
        if is_admin:
            render_agent_status(navigate)
        try:
            status = cached_valuation_health()
            api_online = status.get("api_ready") is True
            estimator_ready = status.get("estimator_ready") is True
            with st.container(key="hn-sidebar-health"):
                st.badge("API đang hoạt động" if api_online else "API chưa sẵn sàng",
                         icon=icon("cloud_done" if api_online else "cloud_off"),
                         color="green" if api_online else "red")
                if is_admin:
                    with st.expander("Chi tiết kết nối", expanded=False):
                        st.caption(f"Phản hồi API · {status['_client_response_time_ms']} ms")
                        if not status.get("catalog_ready"):
                            st.caption("Danh mục chưa có dữ liệu.")
                else:
                    st.caption("Bộ ước tính sẵn sàng" if estimator_ready else "Bộ ước tính chưa sẵn sàng")
                    st.caption(f"Phản hồi API · {status['_client_response_time_ms']} ms")
                    st.caption(f"Tin so sánh hợp lệ · {status.get('comparable_listing_count', 0)}")
                    if not status.get("catalog_ready"):
                        st.caption("Danh mục chưa có dữ liệu.")
        except ValuationAPIError:
            with st.container(key="hn-sidebar-health"):
                st.badge("Không kết nối được API", icon=icon("cloud_off"), color="red")
                st.caption("Hãy kiểm tra backend và thử lại.")
        with st.container(key="hn-sidebar-logout"):
            st.button("Đăng xuất", icon=icon("logout"), on_click=logout,
                      width="stretch", key="logout")
