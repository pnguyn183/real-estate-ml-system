"""Listing management table and the create/edit form that queues publication review."""
from datetime import datetime, timezone
from uuid import uuid4

import streamlit as st

from homenest.portal.editor_context import render_context, validate_context
from homenest.admin import admin_dashboard
from homenest.admin.admin_ui import positive
from homenest.auth.registration_profile import normalize_registration_phone
from homenest.auth.session_auth import current_identity
from homenest.data import storage
from homenest.data.storage import DataStoreError, transaction
import homenest.publication.service as publication_service
from homenest.listings.listing_address import confirm_listing_address, validate_listing_address
from homenest.listings.listing_address_view import render_listing_address
from homenest.listings.price_input import (UNITS, amount_in_unit, default_unit, price_problem,
                                          price_summary, to_vnd)
from homenest.listings.listing_detail_view import can_manage, request_delete
from homenest.publication.duplicate_history import remember_submission
from homenest.publication.service import decide_pending_publication, queue_publication
from homenest.media.listing_media import MAX_LISTING_IMAGES, prepare_listing_images
from homenest.review.review_case_view import literal_text
from homenest.ui.components import heading, table
from homenest.ui.data import load_properties, load_users
from homenest.ui.navigation import navigate, open_detail, refresh_properties
from homenest.ui.theme import icon, PROPERTY_TYPES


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
            # People say "7,8 tỷ" or "15 triệu", so the amount comes with a unit.
            saved_price = int(defaults.get("price", 0) or 0)
            start_unit = default_unit(saved_price, status)
            amount_column, unit_column = st.columns([2, 1], gap="small", vertical_alignment="bottom")
            with unit_column:
                price_unit = st.selectbox("Đơn vị", list(UNITS), index=list(UNITS).index(start_unit),
                                          key=f"{prefix}_price_unit")
            with amount_column:
                amount = st.number_input("Giá chào *", min_value=0.0,
                                         value=amount_in_unit(saved_price, start_unit),
                                         step={"tỷ": 0.1, "triệu": 1.0, "đồng": 1_000_000.0}[price_unit],
                                         format="%.2f" if price_unit == "tỷ" else "%.0f",
                                         key=f"{prefix}_price")
            price = to_vnd(amount, price_unit)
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
        if summary := price_summary(price, area, status, rental_period):
            problem = price_problem(price, area, status, rental_period)
            (st.warning if problem else st.caption)(problem or summary, **({'icon': icon('warning')} if problem else {}))
            if problem:
                st.caption(summary)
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
    if st.session_state.role in {'User','Manager'}:
        # Instant price check: runs by itself once price, area and ward are filled in.
        from homenest.government_land.government_land_view import render_editor_price_check
        with st.container(border=True):
            st.subheader("So sánh giá", anchor=False)
            render_editor_price_check({'price':price,'area':area,'type':kind,'status':status,
                'rental_period':rental_period,**address_fields,**declared_context},prefix)
    from homenest.publication.reference_store import publication_mode
    if publication_mode() == 'auto_decide':
        st.caption('Sau khi gửi, hệ thống kiểm tra thông tin và giá. Tin có giá hợp lý được hiển thị ngay; tin sai giá rõ ràng '
                   'được trả lại để bạn sửa; trường hợp chưa chắc chắn chờ quản trị viên duyệt.')
    elif publication_mode() == 'auto_when_clear':
        st.caption('Sau khi gửi, HomeNest kiểm tra thông tin và giá. Nếu không có dấu hiệu bất thường, tin được hiển thị '
                   'ngay; nếu có, tin chờ quản trị viên duyệt.')
    else:
        st.caption('Sau khi gửi, HomeNest kiểm tra thông tin và giá rồi chuyển cho quản trị viên duyệt. '
                   'Tin sẽ hiện công khai ngay khi được duyệt.')
    submitted = st.button("Gửi lại để duyệt" if prop else "Đăng tin", type="primary",
                          icon=icon("save" if prop else "publish"), width="stretch", key="submit_editor")
    with st.container(horizontal=True):
        st.button("Khôi phục nội dung" if prop else "Xóa form", icon=icon("restart_alt"), on_click=reset_editor, key="reset_editor")
        st.button("Về danh sách", icon=icon("arrow_back"), on_click=navigate,
                  args=("listings" if st.session_state.role == "Admin" else "mine",), key="editor_back")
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
    # A new or changed contact must be a callable Vietnamese number; untouched older
    # records (for example imported market listings) keep their stored contact text.
    if isinstance(contact, str) and contact.strip() and contact.strip() != str(defaults.get("contact", "")).strip():
        try:
            normalize_registration_phone(contact.strip())
        except ValueError:
            missing.append("Số điện thoại liên hệ chưa hợp lệ (ví dụ 0912345678 hoặc +84912345678)")
    if positive(price) is None:
        missing.append("Giá phải lớn hơn 0")
    elif problem := price_problem(price, area, status, rental_period):
        missing.append(problem.rstrip('.'))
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
                target = storage.IMAGES_DIR / filename
                written.append(target)
                target.write_bytes(image_data)
                images.append(filename)
            record = queue_publication(record)
            updated = [record if p["id"] == pid else p for p in current] if prop else current + [record]
            storage.save_properties(updated)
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
    publication_service.ensure_publication_worker()
    st.session_state.properties = updated
    st.session_state.flash = ('Đã nhận tin đăng. Hệ thống đang kiểm tra thông tin và giá; tin hợp lý sẽ được hiển thị ngay, '
                              'các trường hợp khác bạn sẽ thấy nhận xét tại trang tin.'
                              if publication_mode() == 'auto_decide' else
                              'Đã nhận tin đăng. Hệ thống sẽ rà soát và gửi admin phê duyệt; tin chưa công khai.')
    if history_delayed:
        st.session_state.flash += ' Lịch sử bài đăng đang chờ hệ thống hoàn tất kiểm tra.'
    st.session_state.return_view = "listings" if st.session_state.role == "Admin" else "mine"
    navigate("detail", pid)
    st.rerun()


def decide_publication(listing_id, **decision):
    identity = current_identity()
    if identity is None or identity['role'] != 'Admin':
        raise PermissionError('Chỉ quản trị viên đã xác thực mới được duyệt tin.')
    return decide_pending_publication(listing_id, actor=identity['username'], role=identity['role'], **decision)
