import streamlit as st

from homenest.publication.visibility import can_view_listing
from homenest.listings.property_map import listing_coordinates
from homenest.listings.property_map_view import render_map_html
from homenest.portal.services.catalog import public_catalog, own_listing_payload, listing_payload, number, real_listing
from homenest.portal.utils.display import money, price_suffix, text, STATUS_LABELS
from homenest.portal.comparison_view import toggle_comparison


def _when(value):
    from datetime import datetime, timezone, timedelta
    try:
        moment = datetime.fromisoformat(str(value)).astimezone(timezone(timedelta(hours=7)))
        return moment.strftime('%H:%M ngày %d/%m/%Y')
    except ValueError:
        return 'chưa rõ thời điểm'


def open_valuation(prop, ui):
    st.session_state._cp_value_mode = 'micro' if prop.get('status') == 'Cho thuê' else 'basic'
    st.session_state._cp_value_subject = {key: value for key, value in prop.items()
        if key in {'title', 'location', 'province', 'ward', 'street', 'type', 'area', 'status', 'rental_period', 'price'}}
    if any(row['id'] == prop['id'] for row in public_catalog([prop])):
        st.session_state._cp_value_subject['listing_id'] = prop['id']
    ui.navigate('valuation')


def render_detail(records, ui):
    identifier = st.session_state.get('selected_id')
    raw = next((row for row in records if row.get('id') == identifier), None)
    st.button('Quay lại danh sách', icon=':material/arrow_back:', on_click=ui.navigate,
              args=(st.session_state.get('return_view', 'explore'),), key='detail_back')
    # Same rule as the Explore list: whatever the catalog shows must open here.
    public = bool(raw) and bool(public_catalog([raw]))
    private_ok = bool(raw) and real_listing(raw) and can_view_listing(
        raw, viewer_id=st.session_state.username, role=st.session_state.role)
    if not (public or private_ok):
        st.info('Tin này đã được gỡ hoặc chưa được duyệt. Hãy quay lại danh sách để xem tin khác.')
        return
    own = raw.get('user_id') == st.session_state.username
    prop = own_listing_payload(raw) if own else listing_payload(raw)
    ui.heading(prop.get('title') or 'Chi tiết bất động sản', prop.get('location') or 'Chưa có địa chỉ', 'home_work')
    if own and not public:
        decision = raw.get('admin_price_decision') if isinstance(raw.get('admin_price_decision'), dict) else {}
        if raw.get('publication_status') == 'changes_requested' and decision.get('automatic'):
            st.warning('Tin chưa công khai · HomeNest đã tự động trả lại tin để bạn kiểm tra giá.')
            from homenest.review.review_case_view import literal_text
            st.markdown(literal_text(text(decision.get('reason'))))
        else:
            st.warning('Tin chưa công khai · ' + STATUS_LABELS.get(prop.get('publication_status'), 'Đang chờ xử lý'))
        st.caption('Chỉ bạn và quản trị viên được xem. Chỉnh sửa rồi gửi duyệt lại để cập nhật.')
        if raw.get('publication_status') == 'pending_price_review':
            from homenest.listings.listing_detail_view import render_poster_price_notice
            render_poster_price_notice(raw)
    if own:
        from homenest.publication.price_review import listing_price_fingerprint
        from homenest.government_land.government_land_view import render_government_result
        report = raw.get('pricing_review') or {}
        if report.get('record_fingerprint') == listing_price_fingerprint(raw) and isinstance(report.get('government_price'),dict):
            st.caption('Kết quả rà soát lúc ' + _when(report.get('checked_at'))
                       + '. Nguồn hoặc hiệu lực có thể đã thay đổi sau thời điểm này.')
            render_government_result(report['government_price'],key='government_owner_price_analysis')
    left, right = st.columns([1.7, 1])
    with left:
        images = [path for name in prop.get('images', []) if (path := ui.image_path(name))]
        if images:
            st.image(str(images[0]), width='stretch')
            if len(images) > 1:
                with st.expander('Xem tất cả ảnh'):
                    st.image([str(path) for path in images[1:]], width='stretch')
        else:
            st.image(str(ui.property_photo(prop)[0]), width='stretch')
            st.caption('Ảnh tham khảo HomeNest · Chưa có ảnh thực tế khả dụng.')
        st.subheader('Thông tin và đặc điểm')
        for field, label in (('type', 'Loại hình'), ('area', 'Diện tích (m²)'), ('bedrooms', 'Phòng ngủ'),
            ('bathrooms', 'Phòng tắm'), ('legal', 'Pháp lý do người đăng cung cấp'), ('amenities', 'Tiện ích')):
            st.text(label + ': ' + text(prop.get(field)))
        st.subheader('Mô tả của người đăng')
        st.text(text(prop.get('description')))
        context = {key: prop.get(key) for key in ('area_basis', 'land_area_m2', 'access_type', 'alley_width_m', 'alley_depth_m', 'land_use', 'disadvantages') if prop.get(key) not in (None, '', [])}
        if context:
            st.caption('Thông tin bối cảnh do người đăng tự khai · Chưa xác minh độc lập')
            labels = {'area_basis': 'Ngữ cảnh diện tích', 'land_area_m2': 'Diện tích đất', 'access_type': 'Tiếp cận',
                      'alley_width_m': 'Rộng hẻm (m)', 'alley_depth_m': 'Sâu hẻm (m)', 'land_use': 'Đặc điểm sử dụng', 'disadvantages': 'Điều kiện bất lợi'}
            for key, value in context.items():
                st.text(labels[key] + ': ' + text(value))
        st.subheader('Vị trí')
        st.text(' · '.join(str(prop.get(key)) for key in ('province', 'ward') if prop.get(key)) or 'Chưa có địa chỉ theo danh mục')
        st.text(text(prop.get('location')))
        point = listing_coordinates(prop)
        if point:
            accuracy = prop.get('coordinate_accuracy') or prop.get('location_accuracy')
            st.caption('Tọa độ do người đăng cung cấp · ' + (str(accuracy) if accuracy else 'Chưa xác minh độ chính xác; vị trí tham khảo'))
            st.iframe(render_map_html(*point, area=True), height=380)
        else:
            st.caption('Chưa có tọa độ được cung cấp để hiển thị bản đồ.')
    with right, st.container(border=True):
        suffix = price_suffix(prop)
        st.metric('Giá chào của người đăng' + suffix, money(prop.get('price')))
        price, area = number(prop.get('price')), number(prop.get('area'))
        st.caption('Giá chào / m²: ' + money(price / area if price is not None and area else None) + suffix)
        st.text('Nhu cầu: ' + text(prop.get('status')))
        st.caption('Ngày đăng: ' + text(prop.get('created_at')))
        st.caption('Cập nhật: ' + text(prop.get('updated_at')))
        market = prop.get('market_reference') and str(prop.get('source_url', '')).startswith('https://')
        if market:
            st.info(f"Tin tham khảo thị trường, lấy từ {prop.get('source_label') or 'website khác'}. "
                    'Để liên hệ người bán, hãy mở tin gốc.')
            st.link_button('Mở tin gốc trên ' + str(prop.get('source_label') or 'website nguồn'),
                           prop['source_url'], icon=':material/open_in_new:', width='stretch')
        else:
            st.caption('Nguồn: Tin đăng trong danh mục HomeNest; nội dung do người đăng cung cấp.')
        if public:
            st.button('Lưu vào yêu thích', on_click=ui.toggle_favorite, args=(identifier,), key='detail_favorite', width='stretch')
            st.button('So sánh', on_click=toggle_comparison, args=(identifier,), key='cp_detail_compare', width='stretch')
            if not market:
                st.text('Thông tin liên hệ công khai: ' + text(prop.get('contact')))
            if not market and st.button('Gửi yêu cầu liên hệ', key='cp_detail_contact', width='stretch'):
                st.session_state._cp_contact_listing = identifier
                ui.navigate('contact')
                st.rerun()
            st.button('Xem định giá tham khảo', on_click=open_valuation, args=(prop, ui), key='cp_detail_valuation', width='stretch')
            if st.button('Báo cáo thông tin nghi vấn', key='cp_detail_report', width='stretch'):
                st.session_state._cp_report_listing = identifier
                ui.navigate('report_listing')
                st.rerun()
        if own:
            st.button('Chỉnh sửa tin', on_click=ui.navigate, args=('editor', identifier), key='detail_edit', width='stretch')
            st.button('Xóa tin đăng', on_click=ui.request_delete, args=(identifier,), key='detail_delete', width='stretch')
            if prop.get('owner_message'):
                st.caption('Nhận xét được gửi cho người đăng')
                st.text(prop['owner_message'])
            with st.expander('Lịch sử trạng thái'):
                for event in prop.get('status_history', []):
                    st.text(text(event.get('reviewed_at')) + ' · ' + text(event.get('decision')))
                    st.text(text(event.get('reason')))
                if not prop.get('status_history'):
                    st.caption('Chưa có quyết định kiểm duyệt được ghi nhận.')
