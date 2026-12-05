"""Personal account settings, appearance and security controls."""

from base64 import b64encode
from html import escape

import streamlit as st

from homenest.auth.registration_profile import normalize_registration_phone
from homenest.paths import PROJECT_ROOT
from homenest.data import storage
from homenest.media.account_media import save_account_images
from homenest.integrations.api_client import (ValuationAPIError, update_account_settings,
                        change_account_password, revoke_account_sessions)
from homenest.auth.auth_store import validate_contact_email
from homenest.pages.landing import photo_uri
from homenest.media.listing_media import readable_listing_image
from homenest.auth.session_auth import api_bearer_token, current_identity
from homenest.auth.registration_profile import (PURPOSE_LABELS, normalize_registration_city,
                                  normalize_registration_purpose)
from homenest.recommendations.recommendation_preferences import normalize_recommendation_preferences


def _image_uri(filename):
    if not isinstance(filename, str) or not filename:
        return None
    path = (storage.IMAGES_DIR / filename).resolve()
    if path.parent != storage.IMAGES_DIR.resolve() or not path.is_file() or not readable_listing_image(path):
        return None
    try:
        return "data:image/jpeg;base64," + b64encode(path.read_bytes()).decode("ascii")
    except OSError:
        return None


def _payload(profile, **changes):
    payload = {
        "full_name": profile.get("full_name") or st.session_state.get("display_name", ""),
        "phone": profile.get("phone", ""),
        "contact_email": profile.get("email", st.session_state.get("username", "") if "@" in st.session_state.get("username", "") else ""),
        "bio": profile.get("bio", ""),
        **{field: profile.get(field, "") for field in ("city", "purpose") if field in profile},
        **({'recommendation_preferences': profile['recommendation_preferences']}
           if 'recommendation_preferences' in profile else {}),
        "default_listing_status": profile.get("default_listing_status", "Bán"),
        "page_size": profile.get("page_size", 9),
        "header_background": profile.get("header_background", "cover"),
    }
    return {**payload, **changes}


def _save_settings(profile, **changes):
    identity = current_identity()
    if identity is None:
        raise RuntimeError("Phiên đăng nhập không còn hợp lệ. Vui lòng đăng nhập lại.")
    payload = _payload(profile, **changes)
    if not payload["full_name"].strip() or len(payload["full_name"]) > 120:
        raise ValueError("Họ và tên cần có từ 1 đến 120 ký tự.")
    if len(payload["phone"]) > 30 or len(payload["bio"]) > 2000:
        raise ValueError("Thông tin liên hệ hoặc giới thiệu vượt quá độ dài cho phép.")
    if payload["phone"].strip() and "phone" in changes:
        payload["phone"] = normalize_registration_phone(payload["phone"].strip())
    if payload["default_listing_status"] not in {"Bán", "Cho thuê"}:
        raise ValueError("Nhu cầu mặc định không hợp lệ.")
    if type(payload["page_size"]) is not int or payload["page_size"] not in {9, 18, 27}:
        raise ValueError("Số mục mỗi trang không hợp lệ.")
    if payload["header_background"] not in {"cover", "default", "solid"}:
        raise ValueError("Kiểu nền header không hợp lệ.")
    email = validate_contact_email(payload["contact_email"])
    if 'recommendation_preferences' in payload:
        if 'recommendation_preferences' in changes and changes['recommendation_preferences'] is None:
            raise ValueError('Tùy chọn gợi ý phải là một đối tượng dữ liệu hợp lệ.')
        payload['recommendation_preferences'] = normalize_recommendation_preferences(payload['recommendation_preferences'])
    for field, normalizer in (("city", normalize_registration_city),
                               ("purpose", normalize_registration_purpose)):
        if field in payload:
            value = payload[field]
            payload[field] = '' if isinstance(value, str) and not value.strip() else normalizer(value)
    if ('city' in changes and 'recommendation_preferences' not in changes
            and payload.get('city', '').casefold() != ' '.join(str(profile.get('city') or '').split()).casefold()
            and 'recommendation_preferences' in payload):
        payload['recommendation_preferences'] = {**payload['recommendation_preferences'],
                                               'latitude': None, 'longitude': None}
    if st.session_state.get("auth_mode") == "internal":
        result = update_account_settings(payload, api_bearer_token())
        st.session_state.display_name = result["user"]["full_name"]
    else:
        # OIDC credentials stay with the provider; local preferences and contact
        # details still belong to the verified provider subject.
        with storage.transaction("users"):
            users = storage.load_users()
            users[identity["username"]] = {
                **users.get(identity["username"], {}),
                "full_name": payload["full_name"].strip(), "phone": payload["phone"].strip(),
                "email": email, "bio": payload["bio"].strip(),
                "default_listing_status": payload["default_listing_status"], "page_size": payload["page_size"],
                "header_background": payload["header_background"],
                **{field: payload[field] for field in ("city", "purpose") if field in payload},
                **({'recommendation_preferences': payload['recommendation_preferences']}
                   if 'recommendation_preferences' in payload else {}),
            }
            storage.save_users(users)
        st.session_state.display_name = payload["full_name"].strip()


def _notice(message):
    st.session_state._account_notice = message
    st.rerun()


def save_recommendation_preferences(preferences):
    """Save the signed-in member's criteria through the existing account flow."""
    if st.session_state.get('role') not in {'User', 'Manager'}:
        raise ValueError('Tùy chọn gợi ý dành cho tài khoản thành viên.')
    profile = storage.load_users().get(st.session_state.get('username'), {})
    _save_settings(profile, recommendation_preferences=normalize_recommendation_preferences(preferences))


def _logout_after_security_change(on_logout, message):
    on_logout()
    st.session_state.update(auth_notice=message, public_page="auth", auth_screen="login")
    st.rerun()


def render_account_settings(*, on_logout):
    if st.session_state.pop("_account_reset_images", False):
        for key in ("account_avatar_upload", "account_cover_upload", "account_remove_avatar", "account_remove_cover"):
            st.session_state.pop(key, None)
    st.html("<style>" + (PROJECT_ROOT / "assets/account.css").read_text(encoding="utf-8") + "</style>")
    username = st.session_state.username
    try:
        profile = storage.load_users().get(username, {})
    except storage.DataStoreError as error:
        st.error(str(error))
        return
    full_name = profile.get("full_name") or st.session_state.get("display_name", username)
    cover = _image_uri(profile.get("cover_image")) or photo_uri("hero-residence.jpg")
    avatar = _image_uri(profile.get("avatar_image"))
    name_parts = str(full_name).strip().split()
    initials = ((name_parts[0][0] + name_parts[-1][0]) if len(name_parts) > 1
                else str(full_name).strip()[:2]).upper() or "HN"
    avatar_html = f'<img src="{avatar}" alt="Ảnh đại diện" />' if avatar else escape(initials)
    role = {"Admin": "Quản trị viên", "Manager": "Quản lý", "User": "Người dùng"}.get(st.session_state.role, "Thành viên")
    with st.container(key="hn-account"):
        st.caption("HOMENEST / TÀI KHOẢN CỦA BẠN")
        st.title("Cài đặt tài khoản")
        st.write("Quản lý hồ sơ, hình ảnh cá nhân và bảo mật trong cùng một nơi.")
        st.html(
            '<section class="hn-account-identity">'
            f'<div class="hn-account-cover" style="background-image:url(\'{cover}\')"></div>'
            '<div class="hn-account-identity-body">'
            f'<div class="hn-account-avatar">{avatar_html}</div>'
            f'<div class="hn-account-name"><h2>{escape(str(full_name))}</h2>'
            f'<p>{escape(role)} <span>·</span> {escape(username)}</p></div>'
            '<span class="hn-account-status">Tài khoản đang hoạt động</span>'
            '</div></section>'
        )
        if notice := st.session_state.pop("_account_notice", None):
            st.success(notice, icon=":material/check_circle:")
        profile_tab, images_tab, security_tab, preferences_tab = st.tabs(
            ["Hồ sơ", "Ảnh cá nhân", "Bảo mật", "Tùy chọn"], key="account_tabs", on_change="rerun")

        with profile_tab, st.container(border=True, key="account-profile-card"):
            st.subheader("Thông tin cá nhân")
            st.caption("Thông tin liên hệ giúp người quan tâm kết nối với bạn.")
            with st.form("profile_form"):
                left, right = st.columns(2)
                name = left.text_input("Họ và tên", value=full_name, max_chars=120, key="account_full_name")
                phone = right.text_input("Số điện thoại", value=profile.get("phone", ""), max_chars=30, key="account_phone")
                left, right = st.columns(2)
                city = left.text_input("Tỉnh/thành phố", value=profile.get("city", ""), max_chars=120,
                                       key="account_city", placeholder="Ví dụ: Thành phố Hồ Chí Minh")
                purposes = {"": "Chưa cập nhật", **PURPOSE_LABELS}
                current_purpose = profile.get("purpose", "")
                purpose = right.selectbox("Nhu cầu sử dụng", list(purposes),
                                           index=list(purposes).index(current_purpose) if current_purpose in purposes else 0,
                                           format_func=purposes.get, key="account_purpose")
                email = st.text_input("Email", value=profile.get("email", username if "@" in username else ""),
                                      max_chars=254, key="account_contact_email",
                                      help="Email liên hệ trong hồ sơ. Email đăng nhập được giữ cố định để bảo vệ tài khoản.")
                bio = st.text_area("Giới thiệu", value=profile.get("bio", ""), max_chars=2000,
                                   height=120, key="account_bio")
                st.caption(f"Định danh đăng nhập: {username}")
                if st.form_submit_button("Lưu hồ sơ", icon=":material/save:", type="primary", key="account_save_profile"):
                    try:
                        _save_settings(profile, full_name=name.strip(), phone=phone.strip(),
                                       contact_email=email.strip(), bio=bio.strip(), city=city, purpose=purpose)
                    except (ValuationAPIError, OSError, RuntimeError, ValueError) as error:
                        st.error(str(error))
                    else:
                        _notice("Hồ sơ đã được cập nhật.")

        with images_tab, st.container(border=True, key="account-images-card"):
            st.subheader("Ảnh đại diện & ảnh bìa")
            st.caption("JPG, PNG hoặc WEBP · tối đa 5 MB/ảnh. Ảnh được kiểm tra và gỡ metadata trước khi lưu.")
            with st.form("account_images_form", clear_on_submit=True):
                left, right = st.columns(2)
                with left:
                    avatar_upload = st.file_uploader("Ảnh đại diện mới", type=["jpg", "jpeg", "png", "webp"],
                                                     max_upload_size=5, key="account_avatar_upload")
                    remove_avatar = st.checkbox("Xóa ảnh đại diện hiện tại", key="account_remove_avatar",
                                                disabled=not bool(profile.get("avatar_image")))
                with right:
                    cover_upload = st.file_uploader("Ảnh bìa mới", type=["jpg", "jpeg", "png", "webp"],
                                                    max_upload_size=5, key="account_cover_upload")
                    remove_cover = st.checkbox("Dùng ảnh bìa mặc định", key="account_remove_cover",
                                               disabled=not bool(profile.get("cover_image")))
                if st.form_submit_button("Lưu hình ảnh", icon=":material/add_photo_alternate:", type="primary", key="account_save_images"):
                    try:
                        identity = current_identity()
                        if identity is None:
                            raise RuntimeError("Phiên đăng nhập không còn hợp lệ. Vui lòng đăng nhập lại.")
                        save_account_images(identity["username"], avatar=avatar_upload, cover=cover_upload,
                                            remove_avatar=remove_avatar, remove_cover=remove_cover)
                    except (OSError, RuntimeError, ValueError) as error:
                        st.error(str(error))
                    else:
                        st.session_state._account_reset_images = True
                        _notice("Hình ảnh cá nhân đã được cập nhật.")

        with security_tab:
            if st.session_state.get("auth_mode") != "internal":
                st.info("Bạn đăng nhập qua nhà cung cấp danh tính. Hãy đổi mật khẩu và quản lý phiên tại nhà cung cấp đó.", icon=":material/lock:")
            else:
                with st.container(border=True, key="account-password-card"):
                    st.subheader("Đổi mật khẩu")
                    st.caption("Dùng mật khẩu từ 12–128 ký tự. Đổi thành công sẽ đăng xuất tất cả thiết bị, bao gồm phiên này.")
                    with st.form("account_password_form", clear_on_submit=True):
                        current = st.text_input("Mật khẩu hiện tại", type="password", key="account_current_password")
                        left, right = st.columns(2)
                        new = left.text_input("Mật khẩu mới", type="password", max_chars=128, key="account_new_password")
                        confirmation = right.text_input("Nhập lại mật khẩu mới", type="password", max_chars=128, key="account_confirm_password")
                        if st.form_submit_button("Đổi mật khẩu", icon=":material/lock_reset:", type="primary", key="account_change_password"):
                            if new != confirmation:
                                st.error("Mật khẩu nhập lại chưa khớp.")
                            elif not current or not new:
                                st.error("Vui lòng nhập đầy đủ mật khẩu hiện tại và mật khẩu mới.")
                            elif not 12 <= len(new) <= 128:
                                st.error("Mật khẩu mới cần có từ 12 đến 128 ký tự.")
                            else:
                                try:
                                    change_account_password(current, new, api_bearer_token())
                                except (ValuationAPIError, RuntimeError) as error:
                                    st.error(str(error))
                                else:
                                    _logout_after_security_change(on_logout, "Đã đổi mật khẩu. Vui lòng đăng nhập lại bằng mật khẩu mới.")
                with st.container(border=True, key="account-sessions-card"):
                    st.subheader("Đăng xuất trên tất cả thiết bị")
                    st.caption("Kết thúc toàn bộ phiên đăng nhập của tài khoản khi bạn dùng máy chung hoặc nghi ngờ có truy cập lạ.")
                    with st.form("account_sessions_form", clear_on_submit=True):
                        password = st.text_input("Xác nhận mật khẩu hiện tại", type="password", key="account_revoke_password")
                        if st.form_submit_button("Đăng xuất tất cả thiết bị", icon=":material/devices:", key="account_revoke_sessions"):
                            if not password:
                                st.error("Vui lòng nhập mật khẩu hiện tại để xác nhận.")
                            else:
                                try:
                                    revoke_account_sessions(password, api_bearer_token())
                                except (ValuationAPIError, RuntimeError) as error:
                                    st.error(str(error))
                                else:
                                    _logout_after_security_change(on_logout, "Đã đăng xuất tất cả thiết bị. Vui lòng đăng nhập lại.")

        with preferences_tab, st.container(border=True, key="account-preferences-card"):
            st.subheader("Tùy chọn sử dụng")
            st.caption("Các lựa chọn được lưu theo tài khoản và áp dụng khi bạn tiếp tục sử dụng HomeNest.")
            default_status = profile.get("default_listing_status", "Bán")
            page_size = profile.get("page_size", 9)
            backgrounds = {"Ảnh bìa cá nhân": "cover", "Ảnh HomeNest": "default", "Màu xanh tối giản": "solid"}
            background_labels = list(backgrounds)
            current_background = profile.get("header_background", "cover")
            with st.form("account_preferences_form"):
                left, right = st.columns(2)
                selected_status = left.selectbox("Nhu cầu mặc định khi đăng tin", ["Bán", "Cho thuê"],
                                                 index=1 if default_status == "Cho thuê" else 0, key="account_default_listing_status")
                selected_size = right.selectbox("Số mục mặc định mỗi trang quản trị" if st.session_state.role == "Admin"
                                                else "Số tin trên mỗi trang khám phá", [9, 18, 27],
                                                index=[9, 18, 27].index(page_size) if page_size in [9, 18, 27] else 0,
                                                key="account_page_size")
                selected_background = st.selectbox("Nền header", background_labels,
                                                    index=list(backgrounds.values()).index(current_background)
                                                    if current_background in backgrounds.values() else 0,
                                                    key="account_header_background",
                                                    help="Ảnh bìa cá nhân sẽ dùng ảnh HomeNest khi bạn chưa tải ảnh bìa.")
                if st.session_state.role == "Admin":
                    st.caption("Số mục mặc định áp dụng cho bảng tin đăng, báo cáo và hộp thư quản trị.")
                if st.form_submit_button("Lưu tùy chọn", icon=":material/tune:", type="primary", key="account_save_preferences"):
                    try:
                        _save_settings(profile, default_listing_status=selected_status, page_size=selected_size,
                                       header_background=backgrounds[selected_background])
                    except (ValuationAPIError, OSError, RuntimeError, ValueError) as error:
                        st.error(str(error))
                    else:
                        st.session_state.search_page = 1
                        for key in ("admin_listing_size", "admin_report_size", "admin_support_size"):
                            st.session_state.pop(key, None)
                        _notice("Tùy chọn đã được lưu. Các tin mới và trang khám phá sẽ dùng lựa chọn này.")
            if st.session_state.get('role') in {'User', 'Manager'}:
                from homenest.recommendations.recommendation_view import render_recommendation_preferences
                render_recommendation_preferences(
                    profile, save=lambda preferences: _save_settings(profile, recommendation_preferences=preferences))
