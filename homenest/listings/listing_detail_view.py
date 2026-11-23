"""Listing detail page and the owner/admin delete confirmation."""
import streamlit as st

from homenest.admin.admin_ui import positive
from homenest.auth.session_auth import current_identity
from homenest.data.storage import DataStoreError, save_properties, transaction
from homenest.listings.listing_address import (is_current_address_record, legacy_address_value,
                                               primary_address)
from homenest.listings.publication_duplicate_history import remember_submission
from homenest.listings.publication_price_view import render_price_review
from homenest.listings.publication_visibility import can_view_listing
from homenest.review.review_case_view import literal_text
from homenest.ui.components import heading, image_path, money, property_photo, toggle_favorite
from homenest.ui.data import load_properties, load_users
from homenest.ui.navigation import navigate
from homenest.ui.theme import icon


def can_manage(prop):
    return st.session_state.role == "Admin" or prop.get("user_id") == st.session_state.username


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
