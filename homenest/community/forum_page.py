"""Community forum page: topic detail, replies, likes and new topics."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import streamlit as st

from customer_portal.services.catalog import public_catalog
from homenest.auth.session_auth import current_identity
from homenest.community.forum_view import format_forum_time, render_forum_header, render_forum_home
from homenest.data import storage
from homenest.data.storage import DataStoreError, transaction
from homenest.media.forum_media import MAX_FORUM_IMAGES, prepare_forum_images
from homenest.ui.components import image_path
from homenest.ui.data import load_forum_posts
from homenest.ui.navigation import navigate, write_route_url
from homenest.ui.theme import icon, PROPERTY_ASSETS, stylesheet


FORUM_ILLUSTRATIONS = {
    "Bắt đầu": "hero-residence.jpg",
    "Mua bán": "modern-home.jpg",
    "Cho thuê": "interior-living.jpg",
    "Định giá": "garden-home.jpg",
    "Pháp lý": "modern-home.jpg",
    "Khu vực & quy hoạch": "city-residences.jpg",
    "Khác": "interior-living.jpg",
}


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
            storage.save_forum_posts(posts)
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
                    storage.save_forum_posts(latest_posts)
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
                        target = storage.IMAGES_DIR / filename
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
                        storage.save_forum_posts(latest_posts)
                except (OSError, DataStoreError) as error:
                    for path in written_images:
                        path.unlink(missing_ok=True)
                    st.error(f"Chưa đăng được chủ đề. {error}", icon=icon("error_outline"))
                    return
                st.session_state.flash = "Đã đăng chủ đề. Cùng bắt đầu cuộc trò chuyện!"
                st.rerun()


def render_forum():
    posts = load_forum_posts()
    st.html(stylesheet("forum.css"))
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
