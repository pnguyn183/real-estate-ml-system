"""Reusable listing presentation: headings, price formatting, cards, grids and tables."""

import pandas as pd
import streamlit as st

from homenest.portal.comparison_view import toggle_comparison
from homenest.portal.utils.display import money as customer_money, price_suffix
from homenest.admin.admin_ui import admin_heading, positive
from homenest.auth.session_auth import current_identity
from homenest.data import storage
from homenest.data.storage import DataStoreError, transaction
from homenest.listings.listing_address import is_current_address_record, primary_address
from homenest.media.listing_media import readable_listing_image
from homenest.review.review_case_view import literal_text
from homenest.ui.data import load_users
from homenest.ui.navigation import open_detail
from homenest.ui.theme import icon, PROPERTY_ASSETS, PROPERTY_PHOTOS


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
            'model_training': 'MODEL ĐỊNH GIÁ',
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


def image_path(filename):
    candidate = (storage.IMAGES_DIR / str(filename)).resolve()
    return candidate if (candidate.parent == storage.IMAGES_DIR.resolve() and candidate.is_file()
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
            storage.save_users(users)
    except (OSError, DataStoreError):
        st.session_state.flash_error = "Chưa lưu được mục yêu thích. Vui lòng thử lại."
        return
    st.session_state.favorites = favorites


def render_card(prop, prefix):
    with st.container(border=True, height="stretch", key=f"property-card-{prefix}-{prop['id']}"):
        photo, is_actual_photo = property_photo(prop)
        st.image(str(photo), width="stretch")
        if not is_actual_photo:
            st.caption("Ảnh tham khảo")
        with st.container(horizontal=True, key=f"property-tags-{prefix}-{prop['id']}"):
            st.badge(literal_text(prop.get("status") or "Chưa xác định"), color="green" if prop.get("status") == "Bán" else "blue")
            st.badge(literal_text(prop.get("type") or "Khác"), color="gray")
            if prop.get("market_reference"):
                st.badge("Tin tham khảo · " + literal_text(prop.get("source_label") or "web"), color="violet",
                         help="Tin thu thập từ website bất động sản khác, chỉ để tham khảo giá thị trường.")
        st.subheader(literal_text(prop.get("title") or "Chưa có tiêu đề"))
        if positive(prop.get('price')):
            price_label = money(prop.get('price'), compact=True)
            if st.session_state.role != 'Admin':
                price_label += price_suffix(prop)
        else:
            price_label = customer_money(prop.get('price'))
        unit_label = ''
        price_value, area_value = positive(prop.get('price')), positive(prop.get('area'))
        if prop.get('status') == 'Bán' and price_value and area_value:
            unit_label = f"<span class='hn-property-unit'>{money(price_value / area_value, compact=True)}/m²</span>"
        st.markdown(f"<span class='hn-property-price'>{price_label}</span>{unit_label}",
                    unsafe_allow_html=True)
        st.caption(f"{icon('location_on')} {literal_text(primary_address(prop))}")
        if not is_current_address_record(prop) and not prop.get("market_reference"):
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
            if prop.get("market_reference") and str(prop.get("source_url", "")).startswith("https://"):
                st.link_button("Tin gốc", prop["source_url"], icon=icon("open_in_new"))
            else:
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
