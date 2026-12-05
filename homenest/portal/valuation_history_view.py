import streamlit as st
from datetime import datetime, timedelta, timezone

from homenest.portal import client
from homenest.portal.ui import flash
from homenest.portal.utils.display import money, text
from homenest.portal.services.catalog import number
from homenest.portal.services.valuation import DEMO_DISCLAIMER, INSUFFICIENT_MESSAGE


def _display_time(value):
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if stamp.tzinfo is not None:
            return stamp.astimezone(timezone(timedelta(hours=7))).strftime('%d/%m/%Y %H:%M:%S (UTC+7)')
    except (ValueError, AttributeError, TypeError):
        pass
    return text(value)


def _compact_money(value):
    parsed = number(value)
    if parsed is None or parsed <= 0:
        return 'Chưa có dữ liệu'
    if parsed >= 1e9:
        return f'{parsed / 1e9:.2f}'.replace('.', ',') + ' tỷ đồng'
    if parsed >= 1e6:
        return f'{parsed / 1e6:.2f}'.replace('.', ',') + ' triệu đồng'
    return money(parsed)


def _percent(value):
    parsed = number(value)
    return 'Chưa xác định' if parsed is None or parsed > 1 else f'{parsed * 100:.0f}%'


def _render_ml_card(result):
    """Same outputs, in the same order, as the reference prediction result panel."""
    latency = number(result.get('latency_ms'))
    unit = result.get('unit_price_vnd_m2', result.get('unit_price'))
    with st.container(key='hn-ml-result'):
        st.metric('Giá dự đoán', _ml_billion(result.get('price')), border=True)
        left, right = st.columns(2)
        left.metric('Giá trị đầy đủ', money(result.get('price')), border=True)
        right.metric('Đơn giá / m²', money(unit) if number(unit) else 'Chưa có dữ liệu', border=True)
        left, right = st.columns(2)
        left.metric('Độ tin cậy', _percent(result.get('confidence_score')), border=True,
                    help='Điểm do model tính từ mức đầy đủ dữ liệu và độ rộng dải sai số; không phải xác suất đúng.')
        right.metric('Thời gian xử lý', 'Chưa xác định' if latency is None else f'{latency:.1f} ms', border=True)
        st.caption('Độ đầy đủ dữ liệu đầu vào: ' + _percent(result.get('feature_quality_score'))
                   + ' (diện tích, phòng ngủ, phòng tắm, loại BĐS, tỉnh/thành, quận/huyện, mô tả).')
        observed = result.get('prediction_range') or {}
        low, high = observed.get('confidence_low_vnd'), observed.get('confidence_high_vnd')
        if number(high) and number(low) is not None:
            st.success('Khoảng giá AI: ' + _ml_billion(low) + ' – ' + _ml_billion(high), icon=':material/straighten:')
            st.caption('Dải lấy từ sai số kiểm thử của model (phân vị 80%), chưa được hiệu chỉnh thành khoảng tin cậy.')
        explanations = [str(item) for item in result.get('explanations') or [] if str(item).strip()]
        if explanations:
            st.markdown(':material/lightbulb: **Căn cứ của model**')
            for item in explanations:
                with st.container(border=True):
                    st.text(item)


def _ml_billion(value):
    parsed = number(value)
    if parsed is None:
        return 'Chưa có dữ liệu'
    return f'{parsed / 1e9:.3f}'.replace('.', ',') + ' tỷ đồng'


def rerun_valuation(snapshot, ui):
    # Copy input only; the saved snapshot is never modified by revaluation.
    st.session_state._cp_value_subject = dict(snapshot['subject'])
    st.session_state._cp_value_mode = snapshot.get('mode', 'basic')
    ui.navigate('valuation')


def render_snapshot(snapshot, prefix):
    from homenest.valuation.micro_location_view import _render_evidence, _safe_link
    subject, result = snapshot['subject'], snapshot['result']
    transaction = 'rent' if subject.get('transaction') == 'rent' or subject.get('status') == 'Cho thuê' else 'sale'
    if snapshot.get('demo_mode') or result.get('data_mode') == 'demo':
        st.warning(snapshot.get('demo_disclaimer') or result.get('disclaimer') or DEMO_DISCLAIMER)
    ml = result.get('method') == 'export-price-model'
    if ml:
        _render_ml_card(result)
    st.text('Tài sản: ' + text(subject.get('title') or subject.get('location')))
    st.text('Loại: ' + text(subject.get('type')) + ' · Diện tích: ' + text(subject.get('area')) + ' m²')
    from homenest.listings.listing_address import compose_address
    st.text('Vị trí: ' + text(compose_address(subject) or subject.get('location')))
    if subject.get('price'):
        st.text(('Giá thuê chào của người đăng: ' if transaction == 'rent' else 'Giá bán chào của người đăng: ')
                + money(subject.get('price'))
                + ('' if transaction == 'sale' else ' / ' + {'month': 'tháng', 'day': 'ngày', 'year': 'năm'}.get(subject.get('rental_period'), 'kỳ thuê')))
    st.caption('Thời điểm tính: ' + _display_time(result.get('generated_at')))
    if result.get('method') == 'export-price-model':
        st.info('Giá dự đoán ML từ model xuất ngày 20/11/2026. Kết quả tham khảo, không phải giá giao dịch.')
        st.caption('Phiên bản model: ' + text((result.get('model') or {}).get('model_version')))
    if not ml:
        st.caption('Số mẫu sử dụng: ' + text(result.get('sample_count')))
    if result.get('data_mode') == 'demo':
        st.caption(f"Số mẫu đầu vào: {text(result.get('input_count'))} · Sau lọc: {text(result.get('candidate_count'))} · "
                   f"Được dùng: {text(result.get('sample_count'))}")
        excluded = result.get('excluded') or {}
        labels = {'self_listing': 'tin đang định giá', 'type_mismatch': 'khác loại tài sản',
                  'transaction_mismatch': 'khác giao dịch', 'rental_period_mismatch': 'khác kỳ thuê',
                  'location_mismatch': 'khác khu vực', 'invalid_or_stale': 'giá/diện tích/độ mới không hợp lệ',
                  'duplicates': 'trùng tin hoặc tài sản', 'demo_or_synthetic': 'ngoài dataset demo được phép',
                  'non_public': 'không công khai'}
        reasons = [f'{labels[key]}: {value}' for key, value in excluded.items()
                   if key in labels and type(value) is int and value > 0]
        if reasons:
            st.caption('Mẫu bị loại: ' + ' · '.join(reasons))
    if result.get('status') == 'ok' and result.get('method') == 'comparable-median-v1':
        st.info('Giá tham khảo từ trung vị tin chào thuê tương đồng trong danh mục HomeNest.'
                if transaction == 'rent' else
                'Giá tham khảo từ trung vị tin chào bán tương đồng trong danh mục HomeNest.')
    suffix = '' if transaction == 'sale' else ' / ' + {'month': 'tháng', 'day': 'ngày', 'year': 'năm'}.get(subject.get('rental_period'), 'kỳ thuê')
    if result.get('status') == 'insufficient_data':
        st.warning(INSUFFICIENT_MESSAGE)
    elif not ml:
        price_label = 'Giá bán tham khảo' if transaction == 'sale' else 'Giá thuê tham khảo' + suffix
        unit_label = 'Đơn giá bán tham khảo / m²' if transaction == 'sale' else 'Đơn giá thuê tham khảo / m²' + suffix
        with st.container(horizontal=True):
            st.metric(price_label, _compact_money(result.get('price')), border=True)
            st.metric(unit_label,
                      _compact_money(result.get('unit_price_vnd_m2', result.get('unit_price'))), border=True)
        st.caption(('Tổng giá bán: ' if transaction == 'sale' else 'Tổng tiền thuê: ')
                   + money(result.get('price')) + suffix)
        low, high = number(result.get('low')), number(result.get('high'))
        if (result.get('status') != 'validated_model' and (result.get('sample_count') or 0) >= 2
                and low and high and low <= high):
            st.caption('Dải giá quan sát từ mẫu: ' + money(low) + ' – ' + money(high) + suffix
                       + '. Đây không phải khoảng tin cậy hoặc giá giao dịch được bảo đảm.')
    methods = {'comparable-median-v1': ('Trung vị đơn giá tin chào bán cùng khu vực và loại tài sản'
                                        if transaction == 'sale' else
                                        'Trung vị đơn giá tin chào thuê cùng khu vực, loại tài sản và kỳ thuê'),
               'export-price-model': 'Model ML xuất ngày 20/11/2026',
               'micro-cohort-median-v1': 'Trung vị nhóm mẫu có đặc điểm vị trí đã xác minh',
               'validated-micro-model': 'Mô hình vị trí vi mô đã qua kiểm định',
               'demo-building-median-v1': 'Trung vị mẫu demo cùng dự án và tòa nhà',
               'demo-project-median-v1': 'Trung vị mẫu demo cùng dự án',
               'demo-area-median-v1': 'Trung vị mẫu demo cùng khu vực'}
    method = 'Mô hình vị trí vi mô đã qua kiểm định' if result.get('status') == 'validated_model' else methods.get(result.get('method'), 'Chưa có phương pháp khả dụng')
    st.caption('Phương pháp: ' + method)
    if result.get('comparison_scope'):
        st.caption('Phạm vi so sánh: ' + text(result['comparison_scope']))
    if result.get('status') == 'baseline_fallback':
        st.info('Đang dùng định giá cơ sở. Chưa đủ bằng chứng để điều chỉnh giá theo vị trí vi mô.')
    if result.get('method') != 'export-price-model':
        for explanation in result.get('explanations') or []:
            st.text(str(explanation))
    display_result = dict(result)
    model = result.get('model') or {}
    if model.get('reason') and '_' in str(model['reason']):
        display_result['model'] = {**model, 'reason': 'Mô hình chưa đủ điều kiện sử dụng. Chỉ tham khảo mẫu đối chiếu nếu có.'}
    _render_evidence(display_result, prefix=prefix)
    st.caption('Kết quả tham khảo; không phải chứng thư thẩm định hoặc xác nhận pháp lý. Dữ liệu cá nhân không được dùng để huấn luyện.')


def render_history(records, ui):
    ui.heading('Lịch sử định giá', 'Các snapshot bạn chủ động lưu. Định giá lại sẽ tạo kết quả mới.', 'history')
    query = st.text_input('Tìm lịch sử', max_chars=200, key='cp_history_query')
    kind = st.selectbox('Loại tài sản', ['', 'Căn hộ', 'Nhà phố', 'Đất nền', 'Biệt thự', 'Khác'],
        format_func=lambda value: value or 'Tất cả', key='cp_history_type')
    from urllib.parse import urlencode
    response = client.get('/valuations?' + urlencode({'query': query, 'property_type': kind}))
    items = response['items']
    if response['total'] > response['history_limit']:
        st.caption(f"Đang tra cứu {response['history_limit']} bản ghi gần nhất trên tổng số {response['total']} kết quả đã lưu.")
    if not items:
        st.info('Chưa có kết quả đã lưu phù hợp. Mở Định giá để tính và lưu một kết quả tham khảo.')
        return
    # Load a single owned record for detail/export. Never render an arbitrary cached account snapshot.
    identifier = st.selectbox('Chọn kết quả đã lưu', [row['id'] for row in items],
        format_func=lambda value: next(row['created_at'] + ' · ' + str(row['subject'].get('title') or row['subject'].get('location') or 'Tài sản') for row in items if row['id'] == value), key='cp_history_selected')
    snapshot = client.get('/valuations/' + identifier)['valuation']
    with st.container(border=True):
        render_snapshot(snapshot, 'cp_history_result')
        st.caption('Lưu lúc ' + snapshot['created_at'] + ' · Mã ' + identifier)
        st.button('Định giá lại', on_click=rerun_valuation, args=(snapshot, ui), key='cp_history_revalue')
        if st.button('Chuẩn bị báo cáo PDF', icon=':material/picture_as_pdf:', key='cp_history_pdf'):
            data = client.pdf(identifier)
            # Keep bytes for this rerun only. Every subsequent preparation rechecks ownership.
            st.download_button('Tải PDF tiếng Việt', data, file_name=f'homenest-{identifier}.pdf', mime='application/pdf',
                key='cp_history_pdf_download', on_click='ignore')
        confirmed = st.checkbox('Tôi xác nhận xóa kết quả định giá này', key='cp_history_confirm_' + identifier)
        if st.button('Xóa kết quả', disabled=not confirmed, key='cp_history_delete'):
            client.delete('/valuations/' + identifier)
            flash('Đã xóa kết quả định giá của bạn.')
