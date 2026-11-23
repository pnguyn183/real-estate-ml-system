import streamlit as st

from customer_portal import client
from customer_portal.services.catalog import public_catalog, number
from customer_portal.utils.display import money, price_suffix, text


def toggle_comparison(identifier):
    from homenest.auth.session_auth import current_identity
    from homenest.data import storage
    from homenest.data.gateway import load_properties
    identity = current_identity()
    if not identity or identity['role'] not in {'User', 'Manager'}:
        return
    values = list(st.session_state.get('_customer_compare_ids', []))
    if identifier in values:
        values.remove(identifier)
    elif not any(row.get('id') == identifier for row in public_catalog(load_properties())):
        st.session_state.flash_error = 'Tin không còn công khai để so sánh.'
        return
    elif len(values) >= 4:
        st.session_state.flash_error = 'Bạn có thể so sánh tối đa 4 bất động sản. Bỏ một tin trước khi thêm.'
        return
    else:
        values.append(identifier)
    st.session_state._customer_compare_ids = values


def render_comparison(records, ui):
    ui.heading('So sánh bất động sản', 'Chọn tối đa 4 tin để đối chiếu thông tin và đơn vị giá.', 'compare_arrows')
    catalog = {row['id']: row for row in public_catalog(records)}
    selected = st.session_state.get('_customer_compare_ids', [])
    visible = [identifier for identifier in selected if identifier in catalog][:4]
    if visible != selected:
        st.info('Một số tin đã ngừng công khai và được bỏ khỏi danh sách so sánh.')
        st.session_state._customer_compare_ids = visible
    candidate = st.selectbox('Thêm tin vào so sánh', [None, *[key for key in catalog if key not in visible]],
        format_func=lambda key: 'Chọn bất động sản' if key is None else f"#{key} · {catalog[key].get('title', '')}", key='cp_compare_add')
    if st.button('Thêm để so sánh', disabled=candidate is None, key='cp_compare_add_button'):
        toggle_comparison(candidate)
        st.rerun()
    if not visible:
        st.info('Chưa có tin để so sánh. Bạn cũng có thể chọn So sánh trên từng thẻ bất động sản.')
        st.button('Khám phá tin đăng', on_click=ui.navigate, args=('explore',), key='cp_compare_explore')
        return
    include_ml = st.button('Lấy giá dự đoán ML cho các tin đang so sánh', key='cp_compare_ml')
    report = client.post('/comparison', {'listing_ids': visible, 'include_ml': include_ml})
    if not report['same_price_unit']:
        st.warning('Các tin có đơn vị giá khác nhau. Giá bán và giá thuê theo tháng/ngày/năm được ghi riêng; không tính chênh lệch chung.')
    # Native columns stack on mobile, keeping each property's criteria together.
    for column, item in zip(st.columns(len(visible)), report['items']):
        with column, st.container(border=True):
            st.subheader(text(item.get('title')))
            suffix = price_suffix(item)
            st.caption(text(item.get('status')) + suffix)
            st.metric('Giá chào của người đăng' + suffix, money(item.get('price')))
            price, area = number(item.get('price')), number(item.get('area'))
            st.write('Giá chào / m²: ' + money(price / area if price is not None and area else None) + suffix)
            for field, label in (('area', 'Diện tích (m²)'), ('type', 'Loại hình'), ('location', 'Vị trí'),
                ('bedrooms', 'Phòng ngủ'), ('bathrooms', 'Phòng tắm'), ('amenities', 'Tiện ích'),
                ('legal', 'Pháp lý do người đăng cung cấp'), ('created_at', 'Ngày đăng')):
                st.text(label + ': ' + text(item.get(field)))
            estimate = report.get('estimates', {}).get(str(item['id']))
            st.write('Giá ước tính hệ thống: ' + money(estimate['price'] if estimate else None) + suffix)
            if estimate:
                st.caption('Snapshot định giá: ' + text(estimate.get('generated_at')))
            ml_estimate = report.get('ml_estimates', {}).get(str(item['id']))
            if ml_estimate:
                st.write('Giá dự đoán ML: ' + money(ml_estimate.get('price')))
                if ml_estimate.get('message'):
                    st.caption(ml_estimate['message'])
                else:
                    st.caption('Model ' + text((ml_estimate.get('model') or {}).get('model_version'))
                               + ' · Không phải giá giao dịch.')
            st.button('Xem chi tiết', on_click=ui.open_detail, args=(item['id'],), key=f"cp_compare_detail_{item['id']}")
            st.button('Bỏ khỏi so sánh', on_click=toggle_comparison, args=(item['id'],), key=f"cp_compare_remove_{item['id']}")
