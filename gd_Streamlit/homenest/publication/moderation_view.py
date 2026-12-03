"""Administrator-only evidence comparisons and publication decision timeline."""

from collections.abc import Mapping
import pandas as pd
import streamlit as st

from homenest.admin.admin_ui import money, positive
from homenest.common.csv_export import spreadsheet_safe_csv
from homenest.review.review_case_view import literal_text


def duplicate_report(record):
    value = record.get('duplicate_review')
    return value if isinstance(value, Mapping) else {}


def needs_duplicate_review(record):
    return duplicate_report(record).get('status') == 'needs_admin_review'


def _facts(record):
    price, area = positive(record.get('price')), positive(record.get('area'))
    return {
        'Tiêu đề': str(record.get('title') or 'Chưa có tiêu đề'),
        'Địa chỉ': str(record.get('address') or record.get('location') or 'Chưa xác định'),
        'Số căn/phòng': str(record.get('apartment_number') or record.get('unit_number') or '—'),
        'Loại hình': str(record.get('type') or 'Chưa xác định'),
        'Giao dịch': str(record.get('status') or 'Chưa xác định'),
        'Giá chào': money(price) if price else 'Chưa xác định',
        'Diện tích': f'{area:g} m²' if area else 'Chưa xác định',
        'Ngày gửi': str(record.get('created_at') or 'Chưa ghi nhận'),
    }


def render_duplicate_comparison(record):
    report = duplicate_report(record)
    if report.get('status') != 'needs_admin_review':
        return
    matches = report.get('matches')
    matches = [item for item in matches if isinstance(item, Mapping)] if isinstance(matches, list) else []
    with st.container(border=True, key='hn-publication-duplicates'):
        st.badge('Nghi đăng lại bất động sản', color='orange', icon=':material/content_copy:')
        st.subheader('Đối chiếu lịch sử của người đăng', anchor=False)
        st.caption('Cần xác minh đây là đăng trùng hay một lần đăng lại hợp lệ. Bài được giữ riêng tư trong khi xử lý.')
        if not matches:
            st.info('Chưa tải được bài gốc. Cập nhật hàng chờ trước khi quyết định.')
            return
        for index, match in enumerate(matches[:10], 1):
            previous = match.get('snapshot')
            previous = previous if isinstance(previous, Mapping) else {}
            identifier = match.get('listing_id', previous.get('id', '—'))
            st.markdown(f'**Bài gốc #{literal_text(str(identifier))} · đối chiếu {index}**')
            before, after = _facts(previous), _facts(record)
            frame = pd.DataFrame([{'Thông tin': key, 'Bài trong lịch sử': value,
                                   'Bài đang xét': after[key]}
                                  for key, value in before.items()])
            st.dataframe(frame, hide_index=True, width='stretch')
            evidence = match.get('evidence')
            for reason in evidence[:10] if isinstance(evidence, list) else []:
                if isinstance(reason, str):
                    st.text('• ' + reason)
            if previous.get('description'):
                with st.expander(f'Nội dung bài gốc #{identifier}', icon=':material/article:'):
                    st.text(str(previous['description'])[:10000])
        count = report.get('candidate_count', len(matches))
        if type(count) is int and count > 10:
            st.caption(f'Hiển thị 10 trong {count} kết quả cần kiểm tra.')
        if report.get('truncated'):
            st.warning('Lịch sử còn kết quả chưa được kiểm tra hết. Cần xác minh thêm trước khi cho phép đăng lại.')


def render_publication_history(records):
    entries = []
    for record in records:
        if not isinstance(record, Mapping):
            continue
        history = record.get('publication_history')
        for event in history if isinstance(history, list) else []:
            if not isinstance(event, Mapping):
                continue
            entries.append({'Mã tin': record.get('id'), 'Bài đăng': str(record.get('title') or ''),
                'Người đăng': str(record.get('user_id') or ''),
                'Quyết định': {'approve': 'Đã phê duyệt', 'reject': 'Đã từ chối',
                              'request_changes': 'Yêu cầu chỉnh sửa'}.get(event.get('decision'), 'Đã xử lý'),
                'Admin': str(event.get('actor') or ''), 'Thời điểm': str(event.get('reviewed_at') or ''),
                'Lý do': str(event.get('reason') or '')})
    if not entries:
        return
    entries.sort(key=lambda item: item['Thời điểm'], reverse=True)
    with st.expander('Lịch sử quyết định trong danh mục', icon=':material/history:'):
        query = st.text_input('Tìm theo mã tin, người đăng hoặc admin', key='publication_history_search').strip().casefold()
        filtered = [item for item in entries if not query or query in ' '.join(str(value) for value in item.values()).casefold()]
        st.caption(f'{len(filtered)} quyết định · thời gian, người xử lý và lý do được lưu cùng bài đăng.')
        if not filtered:
            st.info('Không có quyết định khớp tìm kiếm.')
            return
        pages = (len(filtered) + 19) // 20
        if st.session_state.get('publication_history_page', 1) not in range(1, pages + 1):
            st.session_state.publication_history_page = 1
        page = st.selectbox('Trang lịch sử', list(range(1, pages + 1)), key='publication_history_page')
        frame = pd.DataFrame(filtered[(page - 1) * 20:page * 20])
        st.dataframe(frame, hide_index=True, width='stretch')
        st.download_button('Xuất lịch sử đang lọc', spreadsheet_safe_csv(pd.DataFrame(filtered)),
                           'lich_su_duyet_tin.csv', mime='text/csv', key='publication_history_export',
                           icon=':material/download:')
