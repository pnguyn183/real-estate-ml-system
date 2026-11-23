"""HomeNest: listing management and comparable asking-price analysis."""
from datetime import datetime, timedelta, timezone
from contextlib import nullcontext
from base64 import b64encode
from html import escape
from pathlib import Path
from statistics import median
from uuid import uuid4

import pandas as pd
import streamlit as st

from homenest.integrations.api_client import (ValuationAPIError, health as valuation_health,
                        login_account, update_account_profile)
from homenest.media.forum_media import MAX_FORUM_IMAGES, prepare_forum_images
from homenest.media.listing_media import MAX_LISTING_IMAGES, prepare_listing_images, readable_listing_image
from homenest.community.forum_view import format_forum_time, render_forum_header, render_forum_home
from homenest.pages.services_view import render_services_page
from homenest.pages.design_view import render_design_page
from homenest.auth.session_auth import (current_identity, oidc_auth_configured,
                          oidc_id_token_exposed, api_bearer_token)
# Listings are read through the gateway; the other stores come straight from storage.
from homenest.data.gateway import load_properties
from homenest.data.storage import (IMAGES_DIR, save_properties, load_users,
                     save_users, load_messages, save_messages, load_forum_posts,
                     save_forum_posts, DataStoreError, transaction)
from homenest.valuation.valuation import render_valuation
from homenest.valuation.micro_location_view import render_micro_location
from homenest.listings.listing_integrity_view import render_listing_integrity
from homenest.pages.landing import photo_uri, render_landing
from homenest.admin.admin_accounts import render_accounts
from homenest.admin.admin_ui import admin_heading, positive
from homenest.admin.admin_agent_view import render_agent_status
from homenest.admin import admin_dashboard
from homenest.auth import browser_auth
from homenest.auth.account_settings import render_account_settings
from homenest.auth.registration_verification_view import render_registration, clear_registration_state
from homenest.community.feedback_view import render_feedback_invitation, render_admin_feedback
from homenest.auth.password_reset_view import render_password_reset, clear_password_reset_state
from homenest.recommendations.recommendation_view import render_recommendation_section, render_recommendations_page
from homenest.review.review_case_view import literal_text
from homenest.listings.publication_visibility import public_listings, can_view_listing
from homenest.listings.publication_price_view import render_price_review, render_publication_admin
from homenest.listings.publication_service import queue_publication, ensure_publication_worker, decide_pending_publication
from homenest.listings.listing_address import (confirm_listing_address, is_current_address_record,
                             legacy_address_value, primary_address, validate_listing_address)
from homenest.listings.listing_address_view import render_listing_address
from homenest.listings.publication_duplicate_history import remember_submission
from customer_portal.router import render_customer_page
from customer_portal.ui import PortalUI
from customer_portal.comparison_view import toggle_comparison
from customer_portal.editor_context import render_context, validate_context
from customer_portal.services.catalog import public_catalog
from customer_portal.utils.display import money as customer_money, price_suffix

st.set_page_config(page_title="HomeNest | Phân tích bất động sản",
                   page_icon=":material/real_estate_agent:", layout="wide")

st.html("<style>" + (Path(__file__).parent / "assets/style.css").read_text(encoding="utf-8") + "</style>")


def _load_store(loader):
    try:
        return loader()
    except DataStoreError as error:
        st.error(str(error), icon=":material/error_outline:")
        st.stop()


_load_properties, _load_users = load_properties, load_users
_load_messages, _load_forum_posts = load_messages, load_forum_posts


def load_properties():
    return _load_store(_load_properties)


def load_users():
    return _load_store(_load_users)


def load_messages():
    return _load_store(_load_messages)


def load_forum_posts():
    return _load_store(_load_forum_posts)


PROPERTY_ASSETS = Path(__file__).parent / "assets" / "properties"
PROPERTY_PHOTOS = (
    PROPERTY_ASSETS / "modern-home.jpg",
    PROPERTY_ASSETS / "interior-living.jpg",
    PROPERTY_ASSETS / "garden-home.jpg",
)
FORUM_ILLUSTRATIONS = {
    "Bắt đầu": "hero-residence.jpg",
    "Mua bán": "modern-home.jpg",
    "Cho thuê": "interior-living.jpg",
    "Định giá": "garden-home.jpg",
    "Pháp lý": "modern-home.jpg",
    "Khu vực & quy hoạch": "city-residences.jpg",
    "Khác": "interior-living.jpg",
}
HERO_PHOTO = PROPERTY_PHOTOS[0]
LOGIN_PHOTO = PROPERTY_ASSETS / "hero-residence.jpg"
PROPERTY_TYPES = ["Căn hộ", "Nhà phố", "Đất nền", "Biệt thự", "Khác"]
ADMIN_VIEWS = {"overview", "listings", "editor", "detail", "accounts", "duplicates", "integrity", "reports", "settings", "messages", "account", "feedback", "price_review", "graph_analysis"}
MEMBER_VIEWS = {"overview", "valuation", "micro_valuation", "explore", "market", "services", "design", "forum", "contact",
                "detail", "mine", "editor", "favorites", "messages", "profile", "account", "recommendations",
                "comparison", "valuation_history", "saved_searches", "notifications", "report_listing"}


def allowed_view(view):
    return view in (ADMIN_VIEWS if st.session_state.get("role") == "Admin" else MEMBER_VIEWS)


def icon(name):
    return f":material/{name}:"


def money(value, compact=False):
    value = float(value or 0)
    if compact:
        for divisor, unit in [(1e9, "tỷ ₫"), (1e6, "triệu ₫")]:
            if abs(value) >= divisor:
                return f"{value / divisor:.2f}".rstrip("0").rstrip(".").replace(".", ",") + f" {unit}"
    return f"{value:,.0f}".replace(",", ".") + " ₫"


def heading(title, description, symbol="dashboard"):
    if st.session_state.get("role") == "Admin":
        admin_heading(title, description, section={
            'inventory_2': 'TIN ĐĂNG', 'add_home': 'ĐĂNG TIN',
            'edit_note': 'CHỈNH SỬA TIN', 'home_work': 'CHI TIẾT TIN',
        }.get(symbol, 'TỔNG QUAN'))
        return
    with st.container(key="hn-page-heading"):
        copy, visual = st.columns([1, 0.24], gap="medium", vertical_alignment="center")
        with copy:
            st.caption("HOMENEST / KHÔNG GIAN QUẢN TRỊ" if st.session_state.get("role") == "Admin"
                       else "HOMENEST / KHÔNG GIAN BẤT ĐỘNG SẢN")
            st.title(f"{icon(symbol)} {literal_text(title)}")
            st.caption(literal_text(description))
        with visual:
            image_name = {
                "travel_explore": "city-residences.jpg",
                "query_stats": "garden-home.jpg",
                "monitoring": "city-residences.jpg",
                "inventory_2": "modern-home.jpg",
                "add_home": "modern-home.jpg",
                "forum": "interior-living.jpg",
                "contact_support": "interior-living.jpg",
                "account_circle": "hero-residence.jpg",
                "manage_accounts": "hero-residence.jpg",
                "admin_panel_settings": "city-residences.jpg",
            }.get(symbol, "modern-home.jpg")
            st.image(str(PROPERTY_ASSETS / image_name), width="stretch")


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


def can_manage(prop):
    return st.session_state.role == "Admin" or prop.get("user_id") == st.session_state.username


def image_path(filename):
    candidate = (IMAGES_DIR / str(filename)).resolve()
    return candidate if (candidate.parent == IMAGES_DIR.resolve() and candidate.is_file()
                         and readable_listing_image(candidate)) else None


def property_photo(prop):
    images = [image_path(name) for name in prop.get("images", [])]
    images = [path for path in images if path]
    if images:
        return images[0], True
    photo_index = sum(map(ord, str(prop.get("id", 0)))) % len(PROPERTY_PHOTOS)
    return PROPERTY_PHOTOS[photo_index], False


def toggle_favorite(property_id):
    identity = current_identity()
    if not identity or identity["role"] == "Admin":
        return
    try:
        with transaction("users"):
            users = load_users()
            profile = users.setdefault(identity["username"], {})
            favorites = list(profile.get("favorites", []))
            if property_id in favorites:
                favorites.remove(property_id)
            else:
                favorites.append(property_id)
            profile["favorites"] = favorites
            save_users(users)
    except (OSError, DataStoreError):
        st.session_state.flash_error = "Chưa lưu được mục yêu thích. Vui lòng thử lại."
        return
    st.session_state.favorites = favorites


def render_card(prop, prefix):
    with st.container(border=True, height="stretch", key=f"property-card-{prefix}-{prop['id']}"):
        photo, is_actual_photo = property_photo(prop)
        st.image(str(photo), width="stretch")
        if not is_actual_photo:
            st.caption("Ảnh tham khảo · Chưa có ảnh thực tế khả dụng")
        with st.container(horizontal=True, key=f"property-tags-{prefix}-{prop['id']}"):
            st.badge(literal_text(prop.get("status") or "Chưa xác định"), color="green" if prop.get("status") == "Bán" else "blue")
            st.badge(literal_text(prop.get("type") or "Khác"), color="gray")
        st.subheader(literal_text(prop.get("title") or "Chưa có tiêu đề"))
        price_label = (customer_money(prop.get('price')) + price_suffix(prop)) if st.session_state.role != 'Admin' else money(prop.get('price'), compact=True)
        st.markdown(f"<span class='hn-property-price'>{price_label}</span>",
                    unsafe_allow_html=True)
        st.caption(f"{icon('location_on')} {literal_text(primary_address(prop))}")
        if not is_current_address_record(prop):
            st.badge('Địa chỉ cần xác minh', color='orange')
        area = positive(prop.get('area'))
        area_label = f'{area:g} m²' if area is not None else 'Chưa rõ diện tích'
        bedrooms = positive(prop.get('bedrooms')) or 0
        bedroom_label = f'{bedrooms:g} phòng ngủ' if prop.get('bedrooms') is not None else 'Chưa rõ số phòng'
        st.caption(f"{icon('square_foot')} {area_label}  ·  {icon('bed')} {bedroom_label}")
        description = prop.get("description") if isinstance(prop.get("description"), str) else ''
        st.write(literal_text(description[:110].rstrip() + ("…" if len(description) > 110 else "")))
        rating = positive(prop.get('rating'))
        if rating is not None and rating <= 5:
            st.caption(f"{icon('star')} {rating:g}/5 · {positive(prop.get('reviews')) or 0:g} đánh giá")
        with st.container(horizontal=True, gap="xsmall"):
            st.button("Chi tiết", icon=icon("open_in_new"), key=f"{prefix}_detail_{prop['id']}",
                      on_click=open_detail, args=(prop["id"],), type="primary")
            saved = prop["id"] in st.session_state.favorites
            st.button("Đã lưu" if saved else "Lưu tin", icon=icon("bookmark" if saved else "bookmark_add"),
                      key=f"{prefix}_fav_{prop['id']}", on_click=toggle_favorite, args=(prop["id"],))
            st.button("Liên hệ", icon=icon("call"), key=f"{prefix}_contact_{prop['id']}",
                      on_click=open_detail, args=(prop["id"], True))
            if st.session_state.role in {'User', 'Manager'}:
                compared = prop['id'] in st.session_state.get('_customer_compare_ids', [])
                st.button('Bỏ so sánh' if compared else 'So sánh', icon=icon('compare_arrows'),
                          key=f"{prefix}_compare_{prop['id']}", on_click=toggle_comparison, args=(prop['id'],))


def render_grid(properties, prefix):
    for start in range(0, len(properties), 3):
        for col, prop in zip(st.columns(3), properties[start:start + 3]):
            with col:
                render_card(prop, prefix)


def table(properties):
    rows = [{"ID": p["id"], "Tin đăng": p["title"], "Khu vực": primary_address(p),
             "Địa chỉ": 'Đã xác nhận' if is_current_address_record(p) else 'Cần xác minh',
             "Loại": p["type"], "Giá chào (₫)": p["price"], "Diện tích (m²)": p["area"],
             "Trạng thái": p["status"],
             "Duyệt bài đăng": {'pending_price_review': 'Chờ duyệt, chưa công khai',
                              'changes_requested': 'Cần chỉnh sửa để gửi lại',
                            'price_rejected': 'Đã từ chối', 'published': 'Đã công khai'}.get(
                                p.get('publication_status'), 'Tin hiện có'),
             "Ngày đăng": p.get("created_at", "")} for p in properties]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config={
        "Giá chào (₫)": st.column_config.NumberColumn(format="%,.0f"),
        "Diện tích (m²)": st.column_config.NumberColumn(format="%.1f"),
        "Tin đăng": st.column_config.TextColumn(width="large"),
    })


def render_metrics(properties):
    sale = [p for p in properties if p.get("status") == "Bán"]
    rates = [p["price"] / p["area"] for p in sale if p.get("area", 0) > 0 and p.get("price", 0) > 0]
    with st.container(horizontal=True, key="hn-kpi-row"):
        st.metric("Tin trong danh mục", len(properties), border=True)
        st.metric("Đang chào bán", len(sale), border=True)
        st.metric("Đang cho thuê", sum(p.get("status") == "Cho thuê" for p in properties), border=True)
        st.metric("Trung vị giá bán / m²", money(median(rates), True) if rates else "—", border=True,
                  help="Trung vị đơn giá các tin bán hợp lệ; chưa điều chỉnh khu vực hoặc loại.")


def render_dashboard_metrics(properties):
    rates = [p["price"] / p["area"] for p in properties
             if p.get("status") == "Bán" and p.get("area", 0) > 0 and p.get("price", 0) > 0]
    if st.session_state.role == "User":
        mine = [p for p in properties if p.get("user_id") == st.session_state.username]
        with st.container(horizontal=True, key="hn-kpi-row"):
            st.metric("Tin của tôi", len(mine), border=True)
            st.metric("Đang bán", sum(p.get("status") == "Bán" for p in mine), border=True)
            st.metric("Tin đã lưu", len(st.session_state.favorites), border=True)
            st.metric("Trung vị thị trường / m²",
                      money(median(rates), True) if rates else "—", border=True,
                      help="Tham khảo từ tin bán hiện có trong HomeNest.")
        return
    render_metrics(properties)


def render_charts(properties):
    left, right = st.columns([1, 1.3])
    with left, st.container(border=True, height="stretch", key="hn-chart-types"):
        st.subheader("Cơ cấu danh mục")
        st.caption("Số tin theo loại bất động sản")
        if properties:
            counts = pd.Series([p["type"] for p in properties]).value_counts()
            st.bar_chart(counts.rename_axis("Loại").rename("Số tin").reset_index(),
                         x="Loại", y="Số tin", horizontal=True, height=270)
        else:
            st.info("Chưa có tin đăng để thống kê.", icon=icon("inventory_2"))
    with right, st.container(border=True, height="stretch", key="hn-chart-prices"):
        st.subheader("Mặt bằng giá chào bán")
        st.caption("Trung vị đơn giá theo khu vực · triệu đồng/m²")
        rows = [{"Khu vực": p["location"], "Triệu đồng/m²": p["price"] / p["area"] / 1e6}
                for p in properties if p.get("status") == "Bán" and p.get("area", 0) > 0 and p.get("price", 0) > 0]
        if rows:
            frame = pd.DataFrame(rows).groupby("Khu vực", as_index=False)["Triệu đồng/m²"].median()
            st.bar_chart(frame, x="Khu vực", y="Triệu đồng/m²", horizontal=True, height=270)
        else:
            st.info("Chưa có tin bán hợp lệ để so sánh.", icon=icon("query_stats"))
    st.caption("Thống kê từ danh mục hiện có, chưa đại diện cho toàn bộ thị trường. Tin cho thuê được tách khỏi phân tích giá bán.")


def render_overview(properties):
    first_name = st.session_state.get("display_name", "").strip().split(" ")[0]
    greeting = f"Chào {first_name}, cùng khám phá nơi bạn muốn gọi là nhà." if first_name else "Khám phá nơi bạn muốn gọi là nhà."
    sale_count = sum(prop.get("status") == "Bán" for prop in properties)
    rent_count = sum(prop.get("status") == "Cho thuê" for prop in properties)
    with st.container(key="hn-member-home"):
        st.html(
            "<style>.st-key-hn-member-home-hero { --hn-home-hero-image: url('"
            + photo_uri("hero-residence.jpg") + "'); }</style>"
        )
        with st.container(key="hn-member-home-hero"):
            with st.container(key="hn-member-home-hero-content"):
                st.caption("HOMENEST · KHÔNG GIAN SỐNG CỦA BẠN")
                st.markdown(f"# {literal_text(greeting)}")
                st.write(
                    "Khám phá những không gian sống nổi bật, tìm tin phù hợp và tham khảo "
                    "mặt bằng giá — tất cả trong một trải nghiệm bất động sản liền mạch."
                )
                with st.container(horizontal=True, key="hn-member-home-actions"):
                    st.button("Khám phá bất động sản", icon=icon("travel_explore"),
                              type="primary", key="home_explore",
                              on_click=navigate, args=("explore",))
                    st.button("Tham khảo giá", icon=icon("query_stats"), key="home_price_guide",
                              on_click=navigate, args=("valuation",))
                with st.container(horizontal=True, key="hn-member-home-stats"):
                    st.metric("Tin đang bán", sale_count)
                    st.metric("Tin cho thuê", rent_count)
                    st.metric("Lựa chọn đang có", len(properties))
                st.caption("Ảnh minh họa · Thông tin và giá tham khảo theo danh mục HomeNest")

        render_recommendation_section(properties, render_card=render_card, navigate=navigate, limit=3)

        st.markdown("### Dự án & bất động sản tiêu biểu")
        st.caption(
            "Một vài lựa chọn nổi bật từ danh mục HomeNest. Mỗi tin đăng giúp bạn khám phá "
            "thêm một khu vực và phong cách sống khác nhau."
        )
        featured = sorted(
            properties,
            key=lambda prop: (prop.get("rating", 0), prop.get("created_at", "")),
            reverse=True,
        )[:3]
        if featured:
            render_grid(featured, "home_featured")
            with st.container(horizontal=True, key="hn-member-home-project-link"):
                st.caption("Đang tìm một lựa chọn khác? Xem toàn bộ tin và lọc theo nhu cầu.")
                st.button("Xem tất cả bất động sản", icon=icon("arrow_forward"),
                          key="home_all_properties", on_click=navigate, args=("explore",))
        else:
            st.info("Danh mục đang được cập nhật. Hãy quay lại để khám phá các lựa chọn mới.",
                    icon=icon("add_home"))

        with st.container(key="hn-member-home-transparency"):
            st.caption("HOMENEST · THÔNG TIN RÕ RÀNG")
            st.markdown("### Tìm hiểu kỹ hơn trước khi lựa chọn")
            st.write(
                "Hình ảnh giúp bạn hình dung không gian; thông tin trong từng tin đăng "
                "và dữ liệu danh mục giúp bạn có thêm cơ sở để tham khảo."
            )
            trust_columns = st.columns(3)
            trust_items = [
                ("interior-living.jpg", "Hình ảnh để hình dung",
                 "Ảnh minh họa giúp khám phá phong cách không gian; hãy xem ghi chú ảnh và "
                 "thông tin thực tế của từng tin đăng."),
                ("city-residences.jpg", "Thông tin theo từng tin",
                 "Xem loại hình, khu vực, diện tích và trạng thái bán hoặc cho thuê trước khi liên hệ."),
                ("garden-home.jpg", "Giá có ngữ cảnh",
                 "Mức giá dùng để tham khảo từ danh mục HomeNest, không đại diện giá giao dịch "
                 "hay định giá độc lập."),
            ]
            for column, (photo, title, description) in zip(trust_columns, trust_items):
                with column, st.container(key=f"hn-member-home-transparency-{photo}",
                                          border=True, height="stretch"):
                    st.image(str(PROPERTY_ASSETS / photo), width="stretch")
                    st.caption("ẢNH THAM KHẢO")
                    st.subheader(title)
                    st.write(description)

        st.markdown("### Một nền tảng, nhiều cách tìm thấy tổ ấm")
        st.caption(
            "HomeNest kết nối việc khám phá tin đăng, tham khảo giá và trao đổi với cộng đồng "
            "trong cùng một không gian dễ sử dụng."
        )
        story_columns = st.columns(3)
        stories = [
            ("city-residences.jpg", "Khám phá đa dạng",
             "Tìm căn hộ, nhà phố, đất nền và biệt thự theo khu vực, loại hình và ngân sách.",
             "travel_explore", "Tìm bất động sản", "explore"),
            ("modern-home.jpg", "Tham khảo giá rõ ràng",
             "Đối chiếu giá chào bán với các tin tương đồng trong danh mục HomeNest.",
             "query_stats", "Xem phân tích giá", "valuation"),
            ("garden-home.jpg", "Lựa chọn tự tin hơn",
             "Lưu tin yêu thích, trao đổi với người đăng và theo dõi các lựa chọn của bạn.",
             "forum", "Ghé thăm cộng đồng", "forum"),
        ]
        for column, (photo, title, description, symbol, label, destination) in zip(
            story_columns, stories
        ):
            with column, st.container(key=f"hn-member-home-story-{destination}",
                                      border=True, height="stretch"):
                st.image(str(PROPERTY_ASSETS / photo), width="stretch")
                st.subheader(title)
                st.write(description)
                st.button(label, icon=icon(symbol), key=f"home_story_{destination}",
                          on_click=navigate, args=(destination,))

        with st.container(key="hn-member-home-cta"):
            cta_copy, cta_action = st.columns([1, 0.34], gap="medium",
                                               vertical_alignment="center")
            with cta_copy:
                st.caption("BẮT ĐẦU HÀNH TRÌNH CỦA BẠN")
                st.subheader("Ngôi nhà phù hợp có thể bắt đầu từ một lần khám phá.")
                st.write("Dùng bộ lọc HomeNest để tìm lựa chọn gần hơn với mong muốn của bạn.")
            with cta_action:
                st.button("Tìm không gian phù hợp", icon=icon("arrow_forward"),
                          type="primary", key="home_final_explore", width="stretch",
                          on_click=navigate, args=("explore",))


def render_admin_overview(properties):
    admin_dashboard.render_overview(properties, navigate=navigate, refresh=refresh_properties,
                                    messages=load_messages())


def render_explore(properties):
    heading("Khám phá bất động sản", "Tìm tin theo nhu cầu và lưu những bất động sản bạn quan tâm.", "travel_explore")
    with st.container(border=True):
        st.markdown(f"**{icon('tune')} Bộ lọc tìm kiếm**")
        a, b, c = st.columns([2, 1, 1])
        search = a.text_input("Từ khóa", placeholder="Tiêu đề, khu vực hoặc mô tả", key="search_query", persist_state="session")
        types = sorted(set(PROPERTY_TYPES) | {p["type"] for p in properties})
        kind = b.selectbox("Loại bất động sản", ["Tất cả"] + types, key="search_type", persist_state="session")
        status = c.selectbox("Nhu cầu", ["Tất cả", "Bán", "Cho thuê"], key="search_status", persist_state="session")
        a, b = st.columns([2, 1])
        max_price = a.number_input("Ngân sách tối đa (VNĐ)", min_value=0, value=0, step=100000000,
                                   help="Để 0 để xem mọi mức giá.", key="search_budget", persist_state="session")
        order = b.selectbox("Sắp xếp", ["Mới nhất", "Giá tăng dần", "Giá giảm dần", "Diện tích lớn nhất"], key="search_sort", persist_state="session")
    query = search.strip().casefold()
    filtered = [p for p in properties if
                (not query or query in " ".join(str(p.get(k, "")) for k in ("title", "location", "description")).casefold())
                and (kind == "Tất cả" or p["type"] == kind)
                and (status == "Tất cả" or p["status"] == status)
                and (max_price == 0 or p["price"] <= max_price)]
    sort_key = {"Mới nhất": "created_at", "Giá tăng dần": "price", "Giá giảm dần": "price", "Diện tích lớn nhất": "area"}[order]
    filtered.sort(key=lambda p: p.get(sort_key, ""), reverse=order != "Giá tăng dần")
    st.subheader(f"{len(filtered)} bất động sản phù hợp")
    if not filtered:
        st.info("Chưa có kết quả. Hãy thử từ khóa khác hoặc nới bộ lọc.", icon=icon("search_off"))
        return
    preference = load_users().get(st.session_state.username, {}).get("page_size", 9)
    page_size = preference if type(preference) is int and preference in {9, 18, 27} else 9
    page_count = (len(filtered) - 1) // page_size + 1
    if st.session_state.get("search_page", 1) > page_count:
        st.session_state.search_page = 1
    page = st.selectbox("Trang kết quả", range(1, page_count + 1), key="search_page", persist_state="session")
    render_grid(filtered[(page - 1) * page_size:page * page_size], "search")


def request_delete(property_id):
    st.session_state.pending_delete = property_id


def clear_delete():
    st.session_state.pop("pending_delete", None)


@st.dialog("Xóa tin đăng", icon=":material/delete:", on_dismiss=clear_delete)
def confirm_delete(property_id):
    # Dialog buttons rerun only this fragment, bypassing the app's auth check.
    identity = current_identity()
    if identity is None:
        clear_delete()
        st.rerun()
        return
    st.session_state.update(username=identity["username"], role=identity["role"],
                            display_name=identity["display_name"])
    current = load_properties()
    prop = next((p for p in current if p["id"] == property_id), None)
    if not prop or not can_manage(prop):
        st.error("Tin không còn tồn tại hoặc bạn không có quyền xóa.")
        return
    st.write(f"Bạn muốn xóa tin “{prop['title']}” khỏi danh mục?")
    left, right = st.columns(2)
    if left.button("Xóa tin", type="primary", icon=icon("delete"), key="confirm_delete"):
        try:
            with transaction("properties"):
                current = load_properties()
                prop = next((p for p in current if p["id"] == property_id), None)
                if prop is None or not can_manage(prop):
                    st.error("Tin không còn tồn tại hoặc bạn không có quyền xóa.")
                    return
                if isinstance(prop.get('user_id'), str) and prop['user_id'].strip():
                    remember_submission(prop)
                updated = [p for p in current if p["id"] != property_id]
                save_properties(updated)
        except (OSError, DataStoreError):
            st.error("Chưa xóa được tin. Vui lòng thử lại.")
            return
        st.session_state.properties = updated
        st.session_state.flash = "Tin đăng đã được xóa."
        navigate("listings" if st.session_state.role == "Admin" else "mine")
        st.rerun()
    if right.button("Giữ lại", icon=icon("close"), key="cancel_delete"):
        clear_delete()
        st.rerun()


def render_detail(properties):
    prop = next((p for p in properties if p["id"] == st.session_state.selected_id), None)
    st.button("Quay lại danh sách", icon=icon("arrow_back"), on_click=navigate,
              args=(st.session_state.get("return_view", "overview"),), key="detail_back")
    if prop is None or not can_view_listing(prop, viewer_id=st.session_state.username, role=st.session_state.role):
        st.info("Tin đăng không còn trong danh mục.", icon=icon("info"))
        return
    heading(prop["title"], primary_address(prop), "home_work")
    if not is_current_address_record(prop):
        st.warning('Địa chỉ hành chính mới chưa được xác minh. Tin này chưa đủ căn cứ để đối chiếu theo phường/xã.')
        if st.session_state.role == 'Admin' or can_manage(prop):
            legacy = legacy_address_value(prop)
            if legacy:
                st.caption('Địa chỉ gốc cần đối chiếu: ' + literal_text(str(legacy)[:500]))
    if prop.get('publication_status') == 'pending_price_review':
        job = prop.get('publication_review_job') or {}
        progress = {
            'queued': 'Agent đã nhận tin và đang chờ rà soát.',
            'reviewing': 'Agent đang rà soát thông tin bất động sản và nguồn giá tham chiếu.',
            'completed': 'Agent đã gửi nhận xét cho admin. Tin đang chờ quyết định phê duyệt.',
            'failed': 'Agent chưa hoàn tất rà soát tự động. Tin đã được giữ lại để admin kiểm tra.',
        }.get(job.get('status'), 'Tin đang chờ admin kiểm tra và phê duyệt.')
        st.warning('Tin chưa công khai. ' + progress, icon=icon('pending_actions'))
        st.caption('Bạn có thể rời trang này. Chỉ người đăng và admin xem được tin cho đến khi được phê duyệt.')
        st.button('Cập nhật trạng thái', icon=icon('refresh'), key='publication_status_refresh')
        gate = (prop.get('pricing_review') or {}).get('publication_gate') or {}
        if gate.get('status') == 'blocked':
            st.error(str(gate.get('reason') or 'Giá chưa phù hợp với dữ liệu đối chiếu. Hãy chỉnh sửa để gửi rà soát lại.'),
                     icon=icon('price_change'))
        if (prop.get('duplicate_review') or {}).get('status') == 'needs_admin_review':
            st.info('Tin có dấu hiệu trùng với lịch sử đăng của bạn và đã được chuyển admin xử lý.',
                    icon=icon('content_copy'))
    elif prop.get('publication_status') == 'changes_requested':
        st.warning('Admin yêu cầu chỉnh sửa tin trước khi đăng. Xem nhận xét bên dưới và gửi lại sau khi cập nhật.',
                   icon=icon('edit_note'))
    elif prop.get('publication_status') == 'price_rejected':
        st.error('Tin đã bị từ chối sau rà soát và chưa được công khai. Bạn có thể chỉnh sửa để gửi rà soát lại.')
    left, right = st.columns([2, 1])
    with left:
        images = [path for name in prop.get("images", []) if (path := image_path(name))]
        if images:
            st.image(str(images[0]), width="stretch")
            if len(images) > 1:
                with st.expander(f"Xem thêm {len(images) - 1} ảnh", icon=icon("photo_library")):
                    st.image([str(path) for path in images[1:]], width="stretch")
        else:
            st.image(str(property_photo(prop)[0]), width="stretch")
            st.caption("Ảnh tham khảo HomeNest · Chưa có ảnh thực tế khả dụng.")
        st.subheader("Thông tin bất động sản")
        with st.container(horizontal=True):
            area = positive(prop.get('area'))
            st.metric("Diện tích", f"{area:g} m²" if area is not None else 'Chưa xác định', border=True)
            st.metric("Phòng ngủ", f"{positive(prop.get('bedrooms')) or 0:g}", border=True)
            st.metric("Phòng tắm", f"{positive(prop.get('bathrooms')) or 0:g}", border=True)
        st.subheader("Mô tả chi tiết")
        st.write(literal_text(prop.get("description") or "Chưa có mô tả."))
        declared = []
        for field, labels in (
            ('access_type', {'frontage': 'Mặt tiền đường', 'alley': 'Trong hẻm / ngõ'}),
            ('terrain', {'flat': 'Tương đối bằng phẳng', 'slope': 'Có độ dốc', 'low_lying': 'Trũng, thấp'}),
        ):
            if prop.get(field) in labels:
                declared.append(labels[prop[field]])
        if declared or prop.get('disadvantages'):
            from homenest.listings.publication_price_view import DISADVANTAGES
            st.caption('ĐIỀU KIỆN DO NGƯỜI ĐĂNG KHAI BÁO · CHƯA XÁC MINH ĐỘC LẬP')
            for fact in declared:
                st.text(fact)
            for fact in (prop.get('disadvantages') or []):
                if isinstance(fact, str) and fact in DISADVANTAGES:
                    st.text('Lưu ý: ' + DISADVANTAGES[fact])
    with right, st.container(border=True):
        st.badge(literal_text(prop.get("status") or 'Chưa xác định'), color="green")
        st.subheader(money(prop["price"], True))
        st.caption(money(prop["price"]))
        if area is not None and (unit_price := positive((positive(prop.get('price')) or 0) / area)) is not None:
            st.caption(f"Đơn giá · {money(unit_price)}/m²")
        st.markdown(f"**{icon('call')} {'Thông tin liên hệ' if st.session_state.role == 'Admin' else 'Liên hệ người đăng'}**")
        st.write(literal_text(prop.get("contact") or "Chưa có thông tin liên hệ"))
        owner = prop.get("user_id")
        users = load_users()
        st.caption(literal_text(f"Người đăng · {users.get(owner, {}).get('full_name') or owner or 'Ẩn danh'}"))
        st.caption(literal_text(f"Ngày đăng · {prop.get('created_at', 'Chưa có thông tin')}"))
        if st.session_state.get("contact_mode"):
            st.info("Bạn có thể liên hệ trực tiếp qua số điện thoại ở trên.", icon=icon("contact_phone"))
        if st.session_state.role != "Admin":
            saved = prop["id"] in st.session_state.favorites
            st.button("Bỏ lưu tin" if saved else "Lưu vào yêu thích", icon=icon("bookmark"),
                      on_click=toggle_favorite, args=(prop["id"],), width="stretch", key="detail_favorite")
        if can_manage(prop):
            st.button("Chỉnh sửa tin", icon=icon("edit_note"), on_click=navigate,
                      args=("editor", prop["id"]), width="stretch", key="detail_edit")
            st.button("Xóa tin đăng", icon=icon("delete_outline"), width="stretch", key="detail_delete",
                      on_click=request_delete, args=(prop["id"],))
    manual = prop.get('admin_price_decision')
    if can_manage(prop) and isinstance(manual, dict) and st.session_state.role != 'Admin':
        st.caption('Nhận xét của admin')
        st.text(str(manual.get('reason') or 'Chưa có nhận xét.'))
    if st.session_state.role == 'Admin' and prop.get('pricing_review'):
        with st.expander('Kết quả rà soát đơn giá của tin', expanded=prop.get('publication_status') != 'published'):
            render_price_review(prop['pricing_review'])
            manual = prop.get('admin_price_decision')
            if isinstance(manual, dict):
                st.text('Quyết định admin: ' + {'approve': 'Cho phép công khai', 'reject': 'Từ chối',
                    'request_changes': 'Yêu cầu chỉnh sửa'}.get(manual.get('decision'), 'Đang xử lý'))
                st.text('Lý do: ' + str(manual.get('reason', '')))


def render_listing_management(properties, mine=False):
    if st.session_state.role == 'Admin' and not mine:
        admin_dashboard.render_listings(properties, navigate=navigate, refresh=refresh_properties,
                                        open_detail=open_detail, request_delete=request_delete)
        return
    heading("Bài đăng của tôi" if mine else "Quản lý tin đăng",
            "Theo dõi, cập nhật nội dung và quản lý các bất động sản trong danh mục.", "inventory_2")
    records = [p for p in properties if not mine or p.get("user_id") == st.session_state.username]
    st.button("Thêm tin đăng", icon=icon("add_home"), type="primary", on_click=navigate, args=("editor",))
    query = st.text_input("Tìm trong danh sách", placeholder="Tiêu đề hoặc khu vực", key="manage_search")
    records = [p for p in records if not query or query.casefold() in f"{p['title']} {p['location']}".casefold()]
    records.sort(key=lambda p: p.get("created_at", ""), reverse=True)
    if not records:
        st.info("Chưa có tin phù hợp trong danh sách.", icon=icon("inventory_2"))
        return
    st.caption(f"{len(records)} tin đăng")
    table(records)
    with st.container(border=True):
        st.markdown("**Thao tác với tin đăng**")
        selected = st.selectbox("Chọn tin", [p["id"] for p in records],
                                format_func=lambda pid: next(f"#{p['id']} · {p['title']}" for p in records if p["id"] == pid),
                                key="manage_selected")
        with st.container(horizontal=True):
            st.button("Xem chi tiết", icon=icon("open_in_new"), on_click=open_detail, args=(selected,), key="manage_detail")
            st.button("Chỉnh sửa", icon=icon("edit_note"), on_click=navigate, args=("editor", selected), key="manage_edit")
            st.button("Xóa tin", icon=icon("delete_outline"), key="manage_delete", on_click=request_delete, args=(selected,))


def reset_editor():
    st.session_state.editor_revision += 1


def render_editor(properties):
    selected = st.session_state.selected_id
    prop = next((p for p in properties if p["id"] == selected), None) if selected is not None else None
    if selected is not None and (prop is None or not can_manage(prop)):
        st.error("Tin đăng không tồn tại hoặc bạn không có quyền chỉnh sửa.")
        return
    heading("Chỉnh sửa tin đăng" if prop else "Đăng bất động sản mới",
            "Nhập thông tin căn bán hoặc cho thuê. Hệ thống sẽ rà soát và gửi admin duyệt trước khi hiển thị.",
            "edit_note" if prop else "add_home")
    prefix = f"editor_{st.session_state.editor_revision}"
    valuation_draft = st.session_state.pop('_cp_listing_draft', None)
    if valuation_draft is not None and prop is None:
        st.session_state._editor_valuation_seed = (prefix, valuation_draft)
    snapshot_key = (prefix, selected)
    if st.session_state.get("_editor_snapshot_key") != snapshot_key:
        st.session_state._editor_snapshot_key = snapshot_key
        st.session_state._editor_snapshot = prop
    seed = st.session_state.get('_editor_valuation_seed')
    defaults = prop or (seed[1] if seed and seed[0] == prefix else {})
    if prop is None and seed and seed[0] == prefix:
        st.info('Đã điền thông tin từ lần định giá. Hãy kiểm tra, bổ sung thông tin và tự nhập giá chào bán trước khi gửi Admin duyệt.')
    preferred_status = load_users().get(st.session_state.username, {}).get("default_listing_status", "Bán")
    types = list(dict.fromkeys(PROPERTY_TYPES + ([defaults["type"]] if defaults.get("type") else [])))
    # Location selectors must rerun immediately. Keyed inputs retain the draft.
    with st.container(border=True):
        st.subheader("Thông tin bất động sản", anchor=False)
        title = st.text_input("Tiêu đề *", value=defaults.get("title", ""), key=f"{prefix}_title",
                              max_chars=200, placeholder="Ví dụ: Căn hộ 2 phòng ngủ, ban công rộng")
        a, b = st.columns(2)
        with a:
            kind = st.selectbox("Loại bất động sản *", types, index=types.index(defaults.get("type", "Căn hộ")), key=f"{prefix}_type")
            status = st.selectbox("Nhu cầu *", ["Bán", "Cho thuê"], index=0 if defaults.get("status", preferred_status) == "Bán" else 1, key=f"{prefix}_status")
            price = st.number_input("Giá chào (VNĐ) *", min_value=0, value=int(defaults.get("price", 0)), step=1000000, key=f"{prefix}_price")
            rental_period = defaults.get('rental_period') if defaults.get('rental_period') in ('month', 'day', 'year') else 'month'
            if status == 'Cho thuê':
                rental_period = st.selectbox('Kỳ thanh toán tiền thuê', ['month', 'day', 'year'],
                    index=['month', 'day', 'year'].index(rental_period),
                    format_func={'month': 'Theo tháng', 'day': 'Theo ngày', 'year': 'Theo năm'}.get,
                    key=f'{prefix}_rental_period')
        with b:
            area = st.number_input("Diện tích (m²) *", min_value=0.0, value=float(defaults.get("area", 0)), step=1.0, key=f"{prefix}_area")
            bedrooms = st.number_input("Phòng ngủ", min_value=0, value=int(defaults.get("bedrooms", 0)), step=1, key=f"{prefix}_bedrooms")
            bathrooms = st.number_input("Phòng tắm", min_value=0, value=int(defaults.get("bathrooms", 0)), step=1, key=f"{prefix}_bathrooms")
            contact = st.text_input("Số điện thoại liên hệ *", value=defaults.get("contact", ""), max_chars=40, key=f"{prefix}_contact")
        description = st.text_area("Mô tả chi tiết *", value=defaults.get("description", ""), height=150,
                                   max_chars=10000, key=f"{prefix}_description")
    address_fields = render_listing_address(defaults, prefix, kind)
    declared_context = render_context(defaults, prefix)
    with st.container(border=True):
        st.subheader("Hình ảnh bất động sản", anchor=False)
        existing = defaults.get("images", [])
        replace_images = st.checkbox("Thay thế toàn bộ ảnh hiện tại", value=False, key=f"{prefix}_replace") if existing else False
        if existing:
            st.caption(f"Tin đang có {len(existing)} ảnh. Ảnh mới sẽ được bổ sung nếu bạn không chọn thay thế.")
        files = st.file_uploader("Ảnh thực tế (tổng cộng tối đa 5 ảnh)", type=["jpg", "jpeg", "png"],
                                 accept_multiple_files=True, max_upload_size=5,
                                 help="Mỗi ảnh tối đa 5 MB. Ảnh được kiểm tra và gỡ metadata trước khi lưu.",
                                 key=f"{prefix}_images")
    st.caption('Sau khi gửi, Agent rà soát trong nền và chuyển nhận xét cho admin. '
               'Bài đăng chỉ hiển thị công khai sau khi admin phê duyệt.')
    submitted = st.button("Gửi lại để duyệt" if prop else "Đăng tin", type="primary",
                          icon=icon("save" if prop else "publish"), width="stretch", key="submit_editor")
    with st.container(horizontal=True):
        st.button("Khôi phục nội dung" if prop else "Xóa form", icon=icon("restart_alt"), on_click=reset_editor, key="reset_editor")
        st.button("Về danh sách", icon=icon("arrow_back"), on_click=navigate,
                  args=("listings" if st.session_state.role == "Admin" else "mine",), key="editor_back")
    if st.session_state.role in {'User','Manager'}:
        from homenest.government_land.government_land_view import render_editor_price_check
        render_editor_price_check({'price':price,'area':area,'type':kind,'status':status,
            'rental_period':rental_period,**address_fields,**declared_context},prefix)
    if not submitted:
        return
    publishing_identity = current_identity()
    if publishing_identity is None:
        st.error('Phiên đăng nhập đã hết hiệu lực. Vui lòng đăng nhập lại trước khi đăng tin.')
        return
    st.session_state.update(username=publishing_identity['username'], role=publishing_identity['role'])
    try:
        address_fields = validate_listing_address(address_fields)
        declared_context = validate_context(declared_context)
    except ValueError as error:
        st.error(literal_text(str(error)))
        return
    missing = [label for label, value in [("Tiêu đề", title), ("Liên hệ", contact), ("Mô tả", description)]
               if not isinstance(value, str) or not value.strip()]
    if kind not in types or status not in {'Bán', 'Cho thuê'} or rental_period not in {'month', 'day', 'year'}:
        missing.append('Loại bất động sản hoặc nhu cầu không hợp lệ')
    if any(isinstance(value, str) and len(value) > limit
           for value, limit in ((title, 200), (contact, 40), (description, 10000))):
        missing.append('Tiêu đề, liên hệ hoặc mô tả vượt quá độ dài cho phép')
    if positive(price) is None:
        missing.append("Giá phải lớn hơn 0")
    if positive(area) is None:
        missing.append("Diện tích phải lớn hơn 0")
    images = [] if replace_images else list(existing)
    if len(images) + len(files) > MAX_LISTING_IMAGES:
        missing.append("Tổng số ảnh không được vượt quá 5")
    if missing:
        st.error("Vui lòng kiểm tra: " + "; ".join(missing) + ".", icon=icon("error_outline"))
        return
    try:
        prepared_images = prepare_listing_images(files, existing_count=len(images))
    except ValueError as error:
        st.error(str(error), icon=icon("error_outline"))
        return
    written = []
    try:
        with transaction("properties"):
            current = load_properties()
            latest = next((p for p in current if p["id"] == selected), None) if prop else None
            if prop and (latest is None or not can_manage(latest)):
                st.error("Tin đã thay đổi hoặc bị xóa. Hãy tải lại danh sách.")
                return
            snapshot = st.session_state._editor_snapshot or {}
            internal = {'pricing_review', 'publication_review_job', 'duplicate_review'}
            if prop and ({key: value for key, value in latest.items() if key not in internal}
                         != {key: value for key, value in snapshot.items() if key not in internal}):
                st.error("Tin đã được cập nhật từ phiên khác. Chọn Khôi phục nội dung để tải bản mới trước khi sửa tiếp.")
                return
            if latest and isinstance(latest.get('user_id'), str) and latest['user_id'].strip():
                remember_submission(latest)
            pid = prop["id"] if prop else max((p["id"] for p in current), default=0) + 1
            record = {**(latest or {}), "id": pid, "title": title.strip(), "type": kind,
                      "price": int(price), "area": float(area),
                      "bedrooms": int(bedrooms), "bathrooms": int(bathrooms), "status": status,
                      "description": description.strip(), "contact": contact.strip(), "images": images}
            record = confirm_listing_address(
                record, address_fields, confirmed_by=publishing_identity['username'])
            record.update(unit_number=address_fields.get('apartment_number', ''), rental_period=rental_period)
            # Remove old self-declared location factors when resubmitting.
            for field in ('district', 'segment_from', 'segment_to', 'land_use', 'price_scope', 'area_basis',
                          'land_area_m2', 'access_type', 'alley_width_m', 'alley_depth_m', 'alley_turns',
                          'terrain', 'road_surface', 'disadvantages'):
                record.pop(field, None)
            record.update(declared_context)
            # These aliases belong to imported source snapshots. The editor's
            # canonical values replace them together, before the price gate.
            for alias in ('price_vnd', 'area_m2', 'property_type', 'transaction', 'transaction_type', 'listing_type', 'position_code'):
                record.pop(alias, None)
            if not prop:
                record.update(user_id=st.session_state.username, property_uid=uuid4().hex, rating=0, reviews=0,
                              created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
            else:
                record["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            for image_data in prepared_images:
                filename = f"{pid}_{uuid4().hex}.jpg"
                target = IMAGES_DIR / filename
                written.append(target)
                target.write_bytes(image_data)
                images.append(filename)
            record = queue_publication(record)
            updated = [record if p["id"] == pid else p for p in current] if prop else current + [record]
            save_properties(updated)
    except ValueError as error:
        for path in written:
            path.unlink(missing_ok=True)
        st.error(literal_text(str(error)), icon=icon('error_outline'))
        return
    except (OSError, DataStoreError):
        for path in written:
            path.unlink(missing_ok=True)
        st.error("Chưa lưu được tin đăng. Nội dung nhập vẫn được giữ để bạn thử lại.")
        return
    history_delayed = False
    try:
        remember_submission(record)
    except DataStoreError:
        # The durable job can recover this write; the saved listing remains private.
        history_delayed = True
    ensure_publication_worker()
    st.session_state.properties = updated
    st.session_state.flash = 'Đã nhận tin đăng. Agent sẽ rà soát và gửi admin phê duyệt; tin chưa công khai.'
    if history_delayed:
        st.session_state.flash += ' Lịch sử bài đăng đang chờ hệ thống hoàn tất kiểm tra.'
    st.session_state.return_view = "listings" if st.session_state.role == "Admin" else "mine"
    navigate("detail", pid)
    st.rerun()


def render_favorites(properties):
    heading("Bất động sản đã lưu", "Danh sách quan tâm được lưu theo tài khoản để bạn tiếp tục theo dõi.", "bookmarks")
    records = [p for p in properties if p["id"] in st.session_state.favorites]
    if records:
        render_grid(records, "saved")
    else:
        st.info("Bạn chưa lưu tin nào. Chọn Lưu tin khi khám phá bất động sản.", icon=icon("bookmark_add"))


def decide_publication(listing_id, **decision):
    identity = current_identity()
    if identity is None or identity['role'] != 'Admin':
        raise PermissionError('Chỉ quản trị viên đã xác thực mới được duyệt tin.')
    return decide_pending_publication(listing_id, actor=identity['username'], role=identity['role'], **decision)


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


def render_profile():
    render_account_settings(on_logout=logout)


def render_duplicates(properties):
    render_listing_integrity(open_detail=open_detail)


def render_reports(properties):
    admin_dashboard.render_reports(properties)


def render_settings(properties):
    admin_dashboard.render_settings(properties, navigate=navigate, refresh=refresh_properties)


@st.cache_data(ttl=15, show_spinner=False)
def cached_valuation_health():
    return valuation_health()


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
        left, right = st.columns([1.2, 0.88], gap="large", vertical_alignment="center")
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
                st.caption("Mật khẩu cần dài ít nhất 12 ký tự.")
                render_user_registration()
            else:
                render_internal_login()
                st.button("Quên tài khoản", icon=icon("lock_reset"), key="forgot_account",
                          type="tertiary", on_click=set_auth_screen, args=("recovery",))
                with st.container(horizontal=True, key="hn-register-prompt"):
                    st.caption("Chưa có tài khoản?")
                    st.button("Tạo tài khoản", icon=icon("person_add"),
                              on_click=set_auth_screen, args=("register",),
                              key="show_register")

        if oidc_auth_configured() and not is_recovery:
            with right:
                st.divider()
                st.caption("Dành cho nhân viên và quản trị viên được cấp quyền.")
                if not oidc_id_token_exposed():
                    st.error("Cấu hình OIDC cần expose_tokens = [\"id\"] để gửi bearer token tới API.")
                elif st.button("Đăng nhập nhân viên / quản trị viên",
                               icon=icon("admin_panel_settings"), key="oidc_login"):
                    st.login()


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


def render_market_overview(properties):
    heading("Mặt bằng giá", "Tham khảo giá chào bán theo khu vực từ các tin hiện có trong HomeNest.",
            "monitoring")
    sale = [
        prop for prop in properties
        if prop.get("status") == "Bán"
        and prop.get("price", 0) > 0
        and prop.get("area", 0) > 0
        and prop.get("location")
    ]
    rates = [prop["price"] / prop["area"] for prop in sale]
    locations = pd.DataFrame([
        {
            "Khu vực": prop["location"],
            "Số tin": 1,
            "Giá chào (₫)": prop["price"],
            "Đơn giá (triệu ₫/m²)": prop["price"] / prop["area"] / 1e6,
        }
        for prop in sale
    ])
    with st.container(horizontal=True, key="hn-market-kpis"):
        st.metric("Tin bán hợp lệ", len(sale), border=True)
        st.metric("Khu vực có dữ liệu", locations["Khu vực"].nunique() if not locations.empty else 0,
                  border=True)
        st.metric("Trung vị đơn giá", money(median(rates), True) if rates else "—", border=True)
    if locations.empty:
        st.info("Chưa có tin bán đủ giá và diện tích để tổng hợp.", icon=icon("query_stats"))
    else:
        summary = locations.groupby("Khu vực", as_index=False).agg(
            **{
                "Số tin": ("Khu vực", "size"),
                "Trung vị đơn giá (triệu ₫/m²)": ("Đơn giá (triệu ₫/m²)", "median"),
                "Giá chào thấp nhất (₫)": ("Giá chào (₫)", "min"),
                "Giá chào cao nhất (₫)": ("Giá chào (₫)", "max"),
            }
        ).sort_values("Trung vị đơn giá (triệu ₫/m²)", ascending=False)
        left, right = st.columns([1.15, 0.85])
        with left, st.container(border=True, key="hn-market-chart"):
            st.subheader("Đơn giá theo khu vực")
            st.caption("Trung vị giá chào bán trên mỗi m², triệu đồng.")
            chart_data = summary[["Khu vực", "Trung vị đơn giá (triệu ₫/m²)"]]
            st.bar_chart(chart_data, x="Khu vực", y="Trung vị đơn giá (triệu ₫/m²)",
                         horizontal=True, height=340)
        with right, st.container(border=True, key="hn-market-table"):
            st.subheader("So sánh nhanh")
            st.dataframe(
                summary,
                hide_index=True,
                width="stretch",
                column_config={
                    "Trung vị đơn giá (triệu ₫/m²)": st.column_config.NumberColumn(format="%.1f"),
                    "Giá chào thấp nhất (₫)": st.column_config.NumberColumn(format="%,.0f"),
                    "Giá chào cao nhất (₫)": st.column_config.NumberColumn(format="%,.0f"),
                },
            )
    st.caption("Đây là thống kê mô tả từ giá chào trong danh mục hiện tại, không phải giá giao dịch hoặc báo giá được thẩm định.")
    st.button("Tự định giá một bất động sản", icon=icon("query_stats"),
              type="primary", key="market_to_valuation",
              on_click=navigate, args=("valuation",))


def render_services():
    render_services_page(public_catalog(st.session_state.properties), navigate=navigate,
                         on_batch=open_services_batch)


def open_services_batch():
    if st.session_state.get("role") != "Manager":
        return
    st.session_state._open_batch_from_services = True
    navigate("valuation")


def open_property_category(category):
    st.session_state.search_type = category
    st.session_state._cp_apply_filters = {'property_type': category}
    st.session_state.search_page = 1
    navigate("explore")


def render_design_catalog(properties):
    render_design_page(properties, property_types=PROPERTY_TYPES,
                       on_category=open_property_category, navigate=navigate)


FORUM_CATEGORIES = [
    "Bắt đầu", "Mua bán", "Cho thuê", "Định giá", "Pháp lý", "Khu vực & quy hoạch", "Khác",
]


def forum_post_images(post):
    images = [
        (path, False)
        for filename in post.get("images", [])
        if (path := image_path(filename)) is not None
    ]
    if images or not post.get("pinned"):
        return images
    illustration = FORUM_ILLUSTRATIONS.get(post.get("category"), "hero-residence.jpg")
    return [(PROPERTY_ASSETS / illustration, True)]


def open_forum_post(post_id):
    st.session_state.forum_selected_id = post_id
    write_route_url()


def toggle_forum_like(post_id):
    identity = current_identity()
    if not identity or identity["role"] == "Admin":
        return
    try:
        with transaction("forum"):
            posts = load_forum_posts()
            post = next((item for item in posts if item.get("id") == post_id), None)
            if post is None:
                return
            likes = list(post.get("likes", []))
            username = identity["username"]
            if username in likes:
                likes.remove(username)
            else:
                likes.append(username)
            post["likes"] = likes
            save_forum_posts(posts)
    except (OSError, DataStoreError):
        st.session_state.flash_error = "Chưa lưu được lượt thích. Vui lòng thử lại."


def render_forum_detail(post, posts):
    if st.button("Quay lại diễn đàn", icon=icon("arrow_back"), key="forum_back"):
        st.session_state.pop("forum_selected_id", None)
        st.rerun()

    with st.container(border=True, key="hn-forum-detail"):
        with st.container(horizontal=True, vertical_alignment="center",
                          key="hn-forum-detail-meta"):
            st.badge(post.get("category", "Khác"), icon=icon("forum"), color="green")
            if post.get("pinned"):
                st.badge("Chủ đề ghim", icon=icon("push_pin"), color="orange")
            st.caption(format_forum_time(post.get("created_at")))
        st.title(post.get("title", "Chủ đề"))
        st.caption(f"Đăng bởi {post.get('author', 'Thành viên')}")
        st.markdown(post.get("content", ""))
        images = forum_post_images(post)
        if images:
            st.subheader("Hình ảnh" if not images[0][1] else "Ảnh minh họa")
            columns = st.columns(min(len(images), 3))
            for column, (path, is_illustration) in zip(columns, images):
                with column:
                    st.image(
                        str(path),
                        caption="Ảnh minh họa HomeNest" if is_illustration else None,
                        width="stretch",
                    )
        with st.container(horizontal=True, vertical_alignment="center",
                          key="hn-forum-detail-actions"):
            username = st.session_state.username
            likes = post.get("likes", [])
            st.button(
                f"{'Bỏ thích' if username in likes else 'Thích'} · {len(likes)}",
                icon=icon("favorite" if username not in likes else "heart_check"),
                key=f"forum_detail_like_{post['id']}",
                on_click=toggle_forum_like,
                args=(post["id"],),
            )
            st.caption(f"{len(post.get('comments', []))} phản hồi")

    comments = post.setdefault("comments", [])
    st.subheader(f"Trao đổi ({len(comments)})")
    if comments:
        for comment in comments:
            with st.container(border=True, key=f"hn-forum-comment-{comment.get('id', uuid4().hex)}"):
                with st.container(horizontal=True, vertical_alignment="center",
                                  key=f"hn-forum-comment-meta-{comment.get('id', uuid4().hex)}"):
                    st.markdown(f"**{comment.get('author', 'Thành viên')}**")
                    st.caption(format_forum_time(comment.get("created_at")))
                st.write(comment.get("content", ""))
    else:
        st.info("Chưa có phản hồi. Bạn có thể là người đầu tiên chia sẻ góc nhìn.", icon=icon("forum"))

    with st.container(border=True, key="hn-forum-comment-compose"):
        st.subheader("Viết phản hồi")
        st.caption("Chia sẻ thông tin có ích, tránh đăng dữ liệu cá nhân.")
        with st.form(f"forum_comment_form_{post['id']}", clear_on_submit=True):
            comment_text = st.text_area(
                "Nội dung phản hồi", max_chars=1200,
                placeholder="Viết ý kiến hoặc kinh nghiệm của bạn...",
                key=f"forum_comment_text_{post['id']}"
            )
            submitted = st.form_submit_button(
                "Gửi phản hồi", icon=icon("send"), type="primary",
                key=f"forum_submit_comment_{post['id']}",
            )
    if submitted:
        if len(comment_text.strip()) < 3:
            st.error("Phản hồi cần có ít nhất 3 ký tự.")
        else:
            comment = {
                "id": uuid4().hex,
                "author": st.session_state.get("display_name", st.session_state.username),
                "author_id": st.session_state.username,
                "content": comment_text.strip(),
                "created_at": datetime.now(timezone(timedelta(hours=7))).isoformat(timespec="minutes"),
            }
            try:
                with transaction("forum"):
                    latest_posts = load_forum_posts()
                    latest_post = next((item for item in latest_posts if item.get("id") == post["id"]), None)
                    if latest_post is None:
                        st.error("Chủ đề đã bị xóa. Vui lòng quay lại diễn đàn.")
                        return
                    latest_post.setdefault("comments", []).append(comment)
                    save_forum_posts(latest_posts)
            except (OSError, DataStoreError):
                st.error("Chưa gửi được phản hồi. Vui lòng thử lại.")
                return
            st.rerun()


def render_forum_compose(posts):
    with st.container(border=True, key="hn-forum-compose"):
        st.subheader("Tạo chủ đề")
        st.caption("Mô tả rõ câu hỏi; có thể đính kèm ảnh để bổ sung bối cảnh.")
        post_images = st.file_uploader(
            "Ảnh đính kèm (không bắt buộc)",
            type=["jpg", "jpeg", "png", "webp"],
            accept_multiple_files=True,
            max_upload_size=5,
            help=f"Tối đa {MAX_FORUM_IMAGES} ảnh, mỗi ảnh không quá 5 MB. Ảnh sẽ được chuẩn hóa và gỡ metadata.",
            key="forum_new_images",
        )
        if post_images:
            try:
                previews = prepare_forum_images(post_images)
            except ValueError as error:
                st.warning(str(error))
            else:
                preview_columns = st.columns(len(previews))
                for column, upload, preview in zip(preview_columns, post_images, previews):
                    with column:
                        st.image(preview, caption=upload.name, width="stretch")
        with st.form("forum_new_post_form", clear_on_submit=True):
            post_category = st.selectbox(
                "Danh mục", FORUM_CATEGORIES, key="forum_new_category"
            )
            post_title = st.text_input(
                "Tiêu đề", max_chars=120, placeholder="Ví dụ: Cần lưu ý gì khi thuê căn hộ?",
                key="forum_new_title"
            )
            post_content = st.text_area(
                "Nội dung", max_chars=4000, height=180,
                placeholder="Nêu bối cảnh, khu vực và điều bạn muốn hỏi...",
                key="forum_new_content"
            )
            st.caption("Tối thiểu 8 ký tự cho tiêu đề và 20 ký tự cho nội dung.")
            submitted = st.form_submit_button(
                "Đăng chủ đề", icon=icon("add_comment"),
                type="primary", width="stretch", key="forum_submit_post",
            )
        if submitted:
            if len(post_title.strip()) < 8:
                st.error("Tiêu đề cần có ít nhất 8 ký tự.")
            elif len(post_content.strip()) < 20:
                st.error("Nội dung cần có ít nhất 20 ký tự.")
            else:
                try:
                    image_data = prepare_forum_images(post_images or [])
                except ValueError as error:
                    st.error(str(error), icon=icon("error_outline"))
                    return
                saved_images = []
                written_images = []
                try:
                    for data in image_data:
                        filename = f"forum_{uuid4().hex}.jpg"
                        target = IMAGES_DIR / filename
                        written_images.append(target)
                        target.write_bytes(data)
                        saved_images.append(filename)
                    post = {
                            "id": uuid4().hex,
                            "category": post_category,
                            "title": post_title.strip(),
                            "content": post_content.strip(),
                            "author": st.session_state.get("display_name", st.session_state.username),
                            "author_id": st.session_state.username,
                            "created_at": datetime.now(timezone(timedelta(hours=7))).isoformat(timespec="minutes"),
                            "images": saved_images,
                            "pinned": False,
                            "likes": [],
                            "comments": [],
                    }
                    with transaction("forum"):
                        latest_posts = load_forum_posts()
                        latest_posts.append(post)
                        save_forum_posts(latest_posts)
                except (OSError, DataStoreError) as error:
                    for path in written_images:
                        path.unlink(missing_ok=True)
                    st.error(f"Chưa đăng được chủ đề. {error}", icon=icon("error_outline"))
                    return
                st.session_state.flash = "Đã đăng chủ đề. Cùng bắt đầu cuộc trò chuyện!"
                st.rerun()


def render_forum():
    posts = load_forum_posts()
    st.html("<style>" + (Path(__file__).parent / "assets/forum.css").read_text(encoding="utf-8") + "</style>")
    with st.container(key="hn-community"):
        render_forum_header(posts)
        selected_id = st.session_state.get("forum_selected_id")
        selected_post = next((post for post in posts if post.get("id") == selected_id), None)
        if selected_post:
            render_forum_detail(selected_post, posts)
            return
        st.session_state.pop("forum_selected_id", None)
        render_forum_home(
            posts, public_catalog(st.session_state.properties),
            categories=FORUM_CATEGORIES, post_images=forum_post_images,
            open_post=open_forum_post, like_post=toggle_forum_like,
            create_post=lambda: render_forum_compose(posts), navigate=navigate,
        )


def render_contact():
    if st.session_state.pop("_clear_support_form", False):
        st.session_state.support_subject = ""
        st.session_state.support_content = ""
    heading("Liên hệ HomeNest", "Gửi yêu cầu hỗ trợ; đội ngũ quản trị có thể tiếp nhận trong hộp thư hỗ trợ.",
            "contact_support")
    left, right = st.columns([0.8, 1.2])
    with left, st.container(border=True, key="hn-contact-info"):
        st.markdown("### Chúng tôi có thể hỗ trợ")
        st.write("Hướng dẫn sử dụng, hỗ trợ tin đăng, tài khoản và cách đọc kết quả tham khảo giá.")
        st.caption(f"Tài khoản gửi · {st.session_state.get('display_name', st.session_state.username)}")
        st.caption("Yêu cầu được lưu trong hộp thư nội bộ HomeNest.")
    with right, st.container(border=True, key="hn-contact-form-card"):
        st.subheader("Gửi yêu cầu")
        feedback = st.empty()
        with st.form("support_contact_form"):
            topic = st.selectbox(
                "Chủ đề",
                ["Hỗ trợ tài khoản", "Tin đăng bất động sản", "Kết quả định giá", "Góp ý khác"],
                key="support_topic",
            )
            subject = st.text_input("Tiêu đề", max_chars=120, key="support_subject")
            content = st.text_area("Nội dung", max_chars=2000, height=150, key="support_content")
            submitted = st.form_submit_button(
                "Gửi yêu cầu", icon=icon("send"), type="primary", width="stretch",
                key="support_submit",
            )
        if submitted:
            st.session_state.pop("support_request_sent", None)
            if not subject.strip() or not content.strip():
                feedback.error("Vui lòng nhập tiêu đề và nội dung yêu cầu.", icon=icon("error_outline"))
            else:
                try:
                    message = {
                        "from": st.session_state.username,
                        "to": "support",
                        "subject": f"{topic} · {subject.strip()}",
                        "content": content.strip(),
                        "created_at": datetime.now(timezone(timedelta(hours=7))).isoformat(timespec="minutes"),
                    }
                    with transaction("messages"):
                        messages = load_messages()
                        messages.append(message)
                        save_messages(messages)
                except (OSError, DataStoreError):
                    feedback.error("Chưa gửi được yêu cầu. Vui lòng thử lại.", icon=icon("error_outline"))
                else:
                    st.session_state.support_request_sent = True
                    st.session_state._clear_support_form = True
                    st.rerun()
        if st.session_state.get("support_request_sent"):
            feedback.success(
                "Đã gửi yêu cầu thành công. Yêu cầu của bạn đã được chuyển đến hộp thư hỗ trợ HomeNest.",
                icon=icon("check_circle"),
            )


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


if st.session_state.pop("_clear_auth_form", False):
    for key in ("login_password", "register_password", "register_password_confirm"):
        st.session_state.pop(key, None)

browser_auth.restore_login()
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
# Read a fresh catalog on every full rerun so other sessions' changes are visible.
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
        st.html('<style>' + (Path(__file__).parent / 'assets/admin.css').read_text(encoding='utf-8') + '</style>')
    with st.container(key='hn-admin') if is_admin_workspace else nullcontext():
        view = st.session_state.view
        if not allowed_view(view):
            st.error("Bạn không có quyền truy cập mục này.")
        elif not is_admin_workspace and render_customer_page(view, properties, PortalUI(
                heading=heading, navigate=navigate, open_detail=open_detail, render_grid=render_grid,
                render_card=render_card, request_delete=request_delete, image_path=image_path,
                property_photo=property_photo, toggle_favorite=toggle_favorite)):
            pass
        elif view == "overview":
            if st.session_state.role == "Admin":
                render_admin_overview(properties)
            else:
                render_overview(public_properties)
        elif view == "accounts":
            render_accounts(on_open_listing=open_managed_listing)
        elif view == "feedback":
            render_admin_feedback()
        elif view == "valuation":
            render_valuation(public_properties)
        elif view == "micro_valuation":
            render_micro_location(public_properties)
        elif view == "explore":
            render_explore(public_properties)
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
        elif view == "contact":
            render_contact()
        elif view == "detail":
            with st.container(key='hn-admin-detail') if st.session_state.role == 'Admin' else nullcontext():
                render_detail(properties)
        elif view in {"listings", "mine"}:
            render_listing_management(properties, mine=view == "mine")
        elif view == "editor":
            with st.container(key='hn-admin-editor') if st.session_state.role == 'Admin' else nullcontext():
                render_editor(properties)
        elif view == "favorites":
            render_favorites(public_properties)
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
