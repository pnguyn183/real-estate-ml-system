"""Public HomeNest introduction, shown before the authentication screens."""

from base64 import b64encode
from collections import Counter
from html import escape
from pathlib import Path

import streamlit as st

from homenest.paths import PROJECT_ROOT

ASSETS = PROJECT_ROOT / "assets"


@st.cache_data(max_entries=4, show_spinner=False)
def photo_uri(filename):
    return "data:image/jpeg;base64," + b64encode(
        (ASSETS / "properties" / filename).read_bytes()).decode("ascii")


def line_icon(name, color="#1f3a68"):
    """Small local vector icons, with no external font or network dependency."""
    paths = {
        "home": '<path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1Z"/>',
        "search": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5M8 11h5m-2.5-2.5v5"/>',
        "chart": '<path d="M4 3v17h17M8 15l4-5 4 2 5-7M17 5h4v4"/>',
        "edit": '<path d="M13 5H5a2 2 0 0 0-2 2v13h13a2 2 0 0 0 2-2v-7M15 3l6 6M10 14l2-6 6-6 6 6-6 6-6 2Z"/>',
        "bookmark": '<path d="M6 3h12v18l-6-4-6 4Z"/>',
        "forum": '<path d="M21 11a8 8 0 0 1-8 8H6l-4 3V11a9 9 0 0 1 18-3M7 9h8M7 13h5"/>',
        "dashboard": '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="11" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><path d="M14 18h7m-7 3h7"/>',
        "check": '<path d="m5 12 4 4L19 6"/>',
        "arrow": '<path d="M4 12h16m-6-6 6 6-6 6"/>',
        "shield": '<path d="m12 2 9 4v6c0 5-9 10-9 10S3 17 3 12V6Z"/><path d="m8 12 3 3 5-6"/>',
        "home-search": '<path d="M3 10.5 12 3l9 7.5M5 9v11h6"/><circle cx="16.5" cy="16.5" r="3.5"/><path d="m19 19 2.5 2.5"/>',
        "key": '<circle cx="8" cy="15" r="4"/><path d="m11 12 9-9m-4 4 3 3m-5-1 2 2"/>',
        "briefcase": '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2M3 13h18M11 13v2h2v-2"/>',
        "admin": '<path d="m12 2 8 3.5V11c0 5-8 10-8 10s-8-5-8-10V5.5Z"/><circle cx="12" cy="10" r="2.5"/><path d="M8.5 16a4 4 0 0 1 7 0"/>',
    }
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
            'stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" '
            f'>{paths[name]}</svg>')
    # Streamlit sanitizes inline SVG; an image keeps the local vector intact.
    encoded = b64encode(svg.encode("utf-8")).decode("ascii")
    return f'<img class="hn-lp-icon" alt="" aria-hidden="true" src="data:image/svg+xml;base64,{encoded}">'


def section_title(eyebrow, title, description, anchor):
    st.html(f'<div class="hn-lp-section-title" id="{anchor}">'
            f'<span class="hn-lp-eyebrow">{eyebrow}</span><h2>{title}</h2>'
            f'<p>{description}</p></div>')


def _catalog_facts(properties):
    """Honest numbers for the hero: only what the catalogue really contains."""
    from statistics import median
    provinces = {str(p.get("province") or "").strip() for p in properties if p.get("province")}
    rates = [p["price"] / p["area"] for p in properties
             if p.get("status") == "Bán" and isinstance(p.get("price"), (int, float))
             and isinstance(p.get("area"), (int, float)) and p["price"] > 0 and p["area"] > 0]
    return {"count": len(properties), "provinces": len(provinces),
            "median_rate": median(rates) if rates else None}


def _million(value):
    return f"{value / 1e6:,.0f}".replace(",", ".")


def render_landing(properties, on_login):
    """Keep authentication actions native so they share the existing session flow."""
    st.html("<style>" + (ASSETS / "landing.css").read_text(encoding="utf-8") + "</style>")
    facts = _catalog_facts(properties)
    sale_count = sum(p.get("status") == "Bán" for p in properties)
    rent_count = sum(p.get("status") == "Cho thuê" for p in properties)

    with st.container(key="hn-landing", gap=None):
        # ---- Hero: deep blue band, warm call to action, live catalogue numbers ----
        with st.container(key="hn-lp-hero", gap=None):
            with st.container(horizontal=True, vertical_alignment="center",
                              horizontal_alignment="distribute", key="hn-lp-header"):
                st.html(f'<a class="hn-lp-brand" href="#homenest" aria-label="HomeNest — Trang giới thiệu">'
                        f'<span class="hn-lp-brand-symbol">{line_icon("home")}</span>'
                        '<span><strong>HomeNest</strong><small>Nhà đất rõ giá, chọn nhà an tâm</small></span></a>')
                st.html('<nav class="hn-lp-nav" aria-label="Điều hướng trang giới thiệu">'
                        '<a href="#tinh-nang">Tính năng</a><a href="#cach-hoat-dong">Cách hoạt động</a>'
                        '<a href="#danh-cho-ai">Dành cho ai</a><a href="#cau-hoi">Hỏi đáp</a></nav>')
                st.button("Đăng nhập", icon=":material/login:", type="primary",
                          key="landing_login", on_click=on_login, args=("login",))

            copy, visual = st.columns([1.08, 0.92], gap="large", vertical_alignment="center")
            with copy:
                badge = (f"{facts['count']:,} tin rao thật · cập nhật mỗi 30 phút".replace(",", ".")
                         if facts["count"] else "Danh mục đang được cập nhật")
                stats = [
                    (f"{facts['count']:,}".replace(",", ".") if facts["count"] else "—", "tin đang hiển thị"),
                    (str(facts["provinces"]) if facts["provinces"] else "—", "tỉnh/thành có tin"),
                    ("0 đ", "định giá & đăng tin"),
                ]
                st.html(
                    '<div class="hn-lp-hero-copy" id="homenest">'
                    f'<span class="hn-lp-badge">{line_icon("shield")}{escape(badge)}</span>'
                    '<h1>Căn nhà của bạn<br><em>đáng giá bao nhiêu?</em></h1>'
                    '<p>Nhập vị trí và diện tích, HomeNest đối chiếu với những tin rao cùng khu vực '
                    'và model định giá để cho bạn một con số tham khảo rõ ràng, kèm khoảng giá và lý do.</p>'
                    '<ul class="hn-lp-stats">'
                    + "".join(f'<li><strong>{value}</strong><span>{label}</span></li>' for value, label in stats)
                    + '</ul></div>')
                with st.container(horizontal=True, key="hn-lp-hero-actions"):
                    st.button("Định giá miễn phí", icon=":material/query_stats:", type="primary",
                              key="landing_project_register", on_click=on_login, args=("register", "valuation"))
                    st.button("Xem tin đang rao", icon=":material/travel_explore:",
                              key="landing_start", on_click=on_login, args=("login", "explore"))
                st.html('<p class="hn-lp-hero-note">Miễn phí · Không cần đăng tin · Kết quả có giải thích</p>')
            with visual:
                rate = facts["median_rate"]
                st.html(
                    '<div class="hn-lp-showcase">'
                    f'<img src="{photo_uri("modern-home.jpg")}" alt="Ảnh minh họa một ngôi nhà hiện đại">'
                    '<div class="hn-lp-float hn-lp-float-price"><span>Đơn giá rao bán phổ biến</span>'
                    + (f'<strong>{_million(rate)} triệu/m²</strong>' if rate else '<strong>Đang cập nhật</strong>')
                    + '<small>Trung vị các tin rao bán hiện có</small></div>'
                    '<div class="hn-lp-float hn-lp-float-check">'
                    f'{line_icon("check")}<span>Ghi rõ nguồn tin<br>và link tin gốc</span></div>'
                    '</div>')

        # ---- Problems people actually have ----
        with st.container(key="hn-lp-problems"):
            section_title("Khó khăn thường gặp", "Mua, bán hay thuê nhà, ai cũng từng băn khoăn",
                          "HomeNest được làm ra để trả lời ba câu hỏi quen thuộc nhất.", "kho-khan")
            st.html(
                '<div class="hn-lp-problem-grid">'
                '<article><span class="hn-lp-problem-tag">"Giá này có hợp lý không?"</span>'
                '<h3>Không biết giá thật của khu vực</h3>'
                '<p>HomeNest so căn nhà với các tin rao cùng phường, cùng loại hình và cho biết khoảng giá phổ biến.</p></article>'
                '<article><span class="hn-lp-problem-tag">"Tin này có đáng tin?"</span>'
                '<h3>Tin rao trùng lặp, thông tin lệch nhau</h3>'
                '<p>Tin được rà soát trùng và kiểm tra giá trước khi hiển thị; tin thu thập luôn ghi rõ nguồn.</p></article>'
                '<article><span class="hn-lp-problem-tag">"So sánh mất cả buổi"</span>'
                '<h3>Phải mở hàng chục tab để so sánh</h3>'
                '<p>Lưu tin, đặt tìm kiếm và so sánh tối đa 4 căn trên cùng một màn hình.</p></article>'
                '</div>')

        # ---- Features: numbered cards on a blue band ----
        with st.container(key="hn-lp-features"):
            section_title("Tính năng", "Mọi thứ bạn cần trong một nơi",
                          "Từ tìm nhà đến định giá và đăng tin, không cần kiến thức kỹ thuật.", "tinh-nang")
            features = [
                ("search", "Tìm nhà theo cách bạn nói", "Gõ \"căn hộ 2 phòng ngủ Thanh Xuân\" hay \"can ho\" đều ra kết quả; lọc thêm theo giá, diện tích.", "Tìm nhà", "explore"),
                ("chart", "Định giá trong một phút", "Giá từ model đã huấn luyện, giá các tin tương tự và khoảng giá có khả năng cao nhất.", "Định giá", "valuation"),
                ("edit", "Đăng tin dễ dàng", "Điền thông tin, tải tối đa 5 ảnh; HomeNest kiểm tra rồi chuyển quản trị viên duyệt.", "Đăng tin", "mine"),
                ("bookmark", "Lưu và so sánh", "Lưu tin yêu thích, đặt tìm kiếm để nhận thông báo khi có tin mới phù hợp.", "Tin đã lưu", "favorites"),
                ("dashboard", "Trang cá nhân gọn gàng", "Tin của bạn, kết quả định giá đã lưu và thông báo nằm chung một chỗ.", "Trang của tôi", "overview"),
                ("forum", "Hỏi cộng đồng", "Trao đổi kinh nghiệm mua bán, thuê nhà trên diễn đàn hoặc nhắn HomeNest hỗ trợ.", "Diễn đàn", "forum"),
            ]
            for start in range(0, len(features), 3):
                for column, (number, (symbol, title, description, label, destination)) in zip(
                    st.columns(3, gap="medium"), enumerate(features[start:start + 3], start=start + 1)
                ):
                    with column, st.container(key=f"hn-lp-feature-card-{destination}"):
                        st.html(
                            '<article class="hn-lp-feature">'
                            f'<div class="hn-lp-feature-top"><span class="hn-lp-feature-icon">{line_icon(symbol)}</span>'
                            f'<span class="hn-lp-feature-number">{number:02d}</span></div>'
                            f'<h3>{title}</h3><p>{description}</p></article>'
                        )
                        st.button(label, icon=":material/arrow_forward:", type="tertiary",
                                  key=f"landing_feature_{destination}",
                                  on_click=on_login, args=("login", destination))

        # ---- How it works: three steps + live catalogue snapshot ----
        with st.container(key="hn-lp-method"):
            left, right = st.columns([1.05, 1], gap="large", vertical_alignment="center")
            with left:
                st.html('<div class="hn-lp-method-copy" id="cach-hoat-dong">'
                        '<span class="hn-lp-eyebrow">Cách hoạt động</span>'
                        '<h2>Định giá chỉ với 3 bước</h2>'
                        '<ol class="hn-lp-steps">'
                        '<li><span>1</span><div><h3>Nhập thông tin</h3>'
                        '<p>Loại nhà, diện tích, tỉnh/thành và phường/xã. Thông tin khác không bắt buộc.</p></div></li>'
                        '<li><span>2</span><div><h3>HomeNest đối chiếu</h3>'
                        '<p>Model định giá kết hợp với giá các tin rao tương tự trong cùng khu vực.</p></div></li>'
                        '<li><span>3</span><div><h3>Nhận kết quả rõ ràng</h3>'
                        '<p>Giá tham khảo, khoảng giá, số tin dùng để so sánh và mức độ tin cậy. Lưu lại khi cần.</p></div></li>'
                        '</ol><div class="hn-lp-method-note">Đây là giá tham khảo để bạn tự tin trao đổi, '
                        'không thay cho chứng thư thẩm định.</div></div>')
            with right:
                render_catalog_snapshot(properties)

        # ---- Who it is for ----
        st.html('<section class="hn-lp-audience" id="danh-cho-ai">'
                '<div class="hn-lp-section-title"><span class="hn-lp-eyebrow">Dành cho ai</span>'
                '<h2>Mỗi người một nhu cầu, cùng một nơi</h2></div>'
                '<div class="hn-lp-audience-grid">'
                f'<article><span class="hn-lp-audience-icon">{line_icon("home-search")}</span><h3>Người mua & thuê nhà</h3><p>Biết mức giá hợp lý trước khi đi xem nhà và trả giá.</p></article>'
                f'<article><span class="hn-lp-audience-icon">{line_icon("key")}</span><h3>Chủ nhà</h3><p>Định giá trước khi rao, đăng tin miễn phí và theo dõi lượt quan tâm.</p></article>'
                f'<article><span class="hn-lp-audience-icon">{line_icon("briefcase")}</span><h3>Môi giới & nhà đầu tư</h3><p>So sánh nhanh nhiều căn, xem mặt bằng giá theo khu vực.</p></article>'
                f'<article><span class="hn-lp-audience-icon">{line_icon("admin")}</span><h3>Quản trị viên</h3><p>Duyệt tin, xử lý tin trùng và theo dõi số liệu trên một bảng điều khiển.</p></article>'
                '</div></section>')

        with st.container(key="hn-lp-faq"):
            section_title("Hỏi đáp", "Câu hỏi thường gặp",
                          "Những điều nhiều người hỏi trước khi bắt đầu.", "cau-hoi")
            questions = [
                ("HomeNest có mất phí không?", "Không. Tạo tài khoản, tìm nhà, định giá và đăng tin đều miễn phí."),
                ("Giá định giá được tính như thế nào?", "HomeNest dùng hai cách và cho bạn xem cả hai: model định giá đã được huấn luyện trên hàng nghìn tin rao, và giá trung bình của các tin rao cùng khu vực, cùng loại nhà. Kết quả luôn kèm khoảng giá và số tin dùng để so sánh."),
                ("Tin trên HomeNest lấy từ đâu?", "Có hai loại: tin do thành viên đăng (được quản trị viên duyệt trước khi hiển thị) và tin tham khảo thị trường thu thập từ các trang bất động sản khác, luôn ghi rõ nguồn và có nút mở tin gốc."),
                ("Tôi đăng tin bán hoặc cho thuê thế nào?", "Đăng nhập, bấm Đăng tin mới, điền thông tin và tải tối đa 5 ảnh. Tin sẽ hiện công khai ngay khi được duyệt; bạn có thể sửa hoặc gỡ tin bất cứ lúc nào."),
                ("Thông tin cá nhân của tôi có an toàn không?", "Mật khẩu được mã hóa, số điện thoại chỉ hiện ở tin bạn chủ động đăng, và kết quả định giá cá nhân không được dùng để huấn luyện model."),
            ]
            for question, answer in questions:
                with st.expander(question):
                    st.write(answer)

        # ---- Closing call to action on the same deep blue as the hero ----
        with st.container(key="hn-lp-cta", horizontal_alignment="center"):
            parts = [f"{n:,} tin {label}".replace(",", ".")
                     for n, label in ((sale_count, "bán"), (rent_count, "cho thuê")) if n]
            invite = (" và ".join(parts) + " đang chờ bạn khám phá." if parts
                      else "Tạo tài khoản miễn phí trong một phút.")
            st.html('<div class="hn-lp-cta-copy"><h2>Sẵn sàng biết giá căn nhà của bạn?</h2>'
                    f'<p>{invite}</p></div>')
            st.button("Bắt đầu miễn phí", icon=":material/arrow_forward:",
                      type="primary", key="landing_cta", on_click=on_login, args=("login",))

        st.html(f'<footer class="hn-lp-footer"><div><a class="hn-lp-brand" href="#homenest">'
                f'<span class="hn-lp-brand-symbol">{line_icon("home")}</span>'
                '<span><strong>HomeNest</strong><small>Nhà đất rõ giá, chọn nhà an tâm</small></span></a>'
                '<p>Ảnh minh họa. Số liệu lấy từ danh mục HomeNest tại thời điểm xem trang.</p></div>'
                '<div class="hn-lp-footer-links"><a href="#tinh-nang">Tính năng</a>'
                '<a href="#cach-hoat-dong">Cách hoạt động</a><a href="#danh-cho-ai">Dành cho ai</a>'
                '<a href="#cau-hoi">Hỏi đáp</a></div></footer>')


def render_catalog_snapshot(properties):
    """A small, accessible chart derived from the same catalogue as the dashboard."""
    counts = Counter(p.get("type", "Khác") for p in properties)
    largest = max(counts.values(), default=1)
    bars = "".join(
        f'<li><span>{escape(str(kind))}</span><div class="hn-lp-bar-track">'
        f'<div style="width:{count / largest * 100:.2f}%"></div></div><strong>{count}</strong></li>'
        for kind, count in counts.most_common(5))
    if not bars:
        bars = '<li class="hn-lp-chart-empty">Danh mục đang chờ những tin đăng đầu tiên.</li>'
    sale_count = sum(p.get("status") == "Bán" for p in properties)
    rent_count = sum(p.get("status") == "Cho thuê" for p in properties)
    st.html('<div class="hn-lp-snapshot-wrap"><div class="hn-lp-snapshot">'
            '<div class="hn-lp-snapshot-top"><span>Danh mục HomeNest</span>'
            f'<span class="hn-lp-snapshot-icon">{line_icon("dashboard")}</span></div>'
            f'<h3>Tin đăng theo loại hình</h3><div class="hn-lp-snapshot-number">{len(properties):,}'
            '<span>tin hiện có</span></div>'
            '<div class="hn-lp-chart-heading">Cơ cấu theo loại hình <span>Số tin</span></div>'
            f'<ul class="hn-lp-bars" aria-label="Số tin theo loại bất động sản">{bars}</ul>'
            '<div class="hn-lp-snapshot-bottom">'
            f'<span><i></i> {sale_count} tin bán</span><span><i></i> {rent_count} tin cho thuê</span></div>'
            '<p>Thống kê từ danh mục HomeNest; không đại diện toàn bộ thị trường.</p></div></div>')
