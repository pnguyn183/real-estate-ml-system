"""Operational admin pages backed by the current inventory and authenticated data."""

from collections import Counter
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from statistics import median
from urllib.parse import urlsplit

import altair as alt
import pandas as pd
import streamlit as st

from homenest.admin.admin_ui import (LOCAL_TIME, admin_heading, display_listing_time, display_time, kpis,
                      listing_table, listing_timestamp, money, normalized, parsed_time,
                      positive, select_filter)
from homenest.integrations.api_client import ValuationAPIError, admin_list_users, integrity_summary, integrity_groups
from homenest.common.csv_export import spreadsheet_safe_csv
from homenest.auth.session_auth import api_bearer_token
from homenest.data.storage import load_users
from homenest.review.review_explanation import case_sort_key, explain_case
from homenest.publication.visibility import is_public_listing


PERIODS = ['Toàn bộ thời gian', '7 ngày gần đây', '30 ngày gần đây', '90 ngày gần đây']
STATUSES = ['Tất cả', 'Bán', 'Cho thuê']
QUALITIES = ['Tất cả', 'Chưa có ảnh', 'Thiếu liên hệ', 'Chưa rõ người đăng']
PUBLICATION_STATES = ['Tất cả', 'Chờ duyệt', 'Đã công khai', 'Cần bổ sung', 'Bị từ chối']
TIME_SORTS = {
    'Mới tạo nhất': ('created', True),
    'Cũ nhất': ('created', False),
    'Mới gửi duyệt nhất': ('submitted', True),
    'Đã gửi duyệt lâu nhất': ('submitted', False),
    'Mới công khai nhất': ('published', True),
    'Công khai lâu nhất': ('published', False),
    'Mới cập nhật nhất': ('updated', True),
}


def inventory_stats(records):
    sales = [prop for prop in records if prop.get('status') == 'Bán']
    prices = [value for prop in sales if (value := positive(prop.get('price'))) is not None]
    rates = [price / area for prop in sales
             if (price := positive(prop.get('price'))) is not None
             and (area := positive(prop.get('area'))) is not None]
    return {'total': len(records), 'sale': len(sales),
            'rent': sum(prop.get('status') == 'Cho thuê' for prop in records),
            'total_sale': sum(prices), 'median_unit': median(rates) if rates else None,
            'missing_images': sum(not prop.get('images') for prop in records),
            'missing_contact': sum(not str(prop.get('contact') or '').strip() for prop in records),
            'missing_owner': sum(not str(prop.get('user_id') or '').strip() for prop in records)}


def filter_inventory(records, *, query='', status='Tất cả', kind='Tất cả', location='Tất cả',
                     quality='Tất cả', period=PERIODS[0], publication_state='Tất cả',
                     owner='Tất cả', date_event=None, date_range=None, now=None):
    moment = now or datetime.now(LOCAL_TIME)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=LOCAL_TIME)
    start = moment - timedelta(days=int(period.split()[0])) if period in PERIODS[1:] else None
    result = []
    for prop in records:
        text = normalized(' '.join(str(prop.get(field) or '') for field in
                                   ('id', 'title', 'location', 'type', 'user_id')))
        if normalized(query) not in text:
            continue
        if any(value != 'Tất cả' and prop.get(field) != value for field, value in
               (('status', status), ('type', kind), ('location', location))):
            continue
        if owner != 'Tất cả' and prop.get('user_id') != owner:
            continue
        if publication_state == 'Chờ duyệt' and prop.get('publication_status') != 'pending_price_review':
            continue
        if publication_state == 'Đã công khai' and not is_public_listing(prop):
            continue
        if publication_state == 'Cần bổ sung' and prop.get('publication_status') != 'changes_requested':
            continue
        if publication_state == 'Bị từ chối' and prop.get('publication_status') != 'price_rejected':
            continue
        if quality == 'Chưa có ảnh' and prop.get('images'):
            continue
        if quality == 'Thiếu liên hệ' and str(prop.get('contact') or '').strip():
            continue
        if quality == 'Chưa rõ người đăng' and str(prop.get('user_id') or '').strip():
            continue
        if start is not None:
            created = parsed_time(prop.get('created_at'))
            if created is None or not start <= created <= moment:
                continue
        if date_event and date_range:
            timestamp = listing_timestamp(prop, date_event)
            if timestamp is None:
                continue
            if isinstance(date_range, date):
                selected_dates = [date_range]
            elif isinstance(date_range, (tuple, list)):
                selected_dates = [value for value in date_range if isinstance(value, date)]
            else:
                selected_dates = []
            if not selected_dates:
                continue
            first = min(selected_dates)
            last = max(selected_dates)
            if not first <= timestamp.date() <= last:
                continue
        result.append(prop)
    return result


def _recent_key(prop):
    moment = listing_timestamp(prop, 'created')
    return moment.timestamp() if moment else 0


def listing_sort_options(records):
    options = []
    for label, (event, _) in TIME_SORTS.items():
        if any(listing_timestamp(record, event) is not None for record in records):
            options.append(label)
    options.extend(('Giá tăng dần', 'Giá giảm dần', 'Diện tích lớn nhất'))
    return options


def sort_listings(records, order):
    if order in TIME_SORTS:
        event, descending = TIME_SORTS[order]
        present = [record for record in records if listing_timestamp(record, event) is not None]
        missing = [record for record in records if listing_timestamp(record, event) is None]
        present.sort(key=lambda record: str(record.get('id', '')))
        present.sort(key=lambda record: listing_timestamp(record, event), reverse=descending)
        missing.sort(key=lambda record: str(record.get('id', '')))
        return present + missing
    numeric = {
        'Giá tăng dần': ('price', False),
        'Giá giảm dần': ('price', True),
        'Diện tích lớn nhất': ('area', True),
    }
    field, descending = numeric.get(order, ('id', False))
    result = sorted(records, key=lambda record: str(record.get('id', '')))
    return sorted(result, key=lambda record: positive(record.get(field)) or 0, reverse=descending)


def _reset_listing_filters():
    st.session_state.update(manage_search='', admin_listing_status='Tất cả',
                            admin_listing_kind='Tất cả', admin_listing_location='Tất cả',
                            admin_listing_quality='Tất cả', admin_listing_publication='Tất cả',
                            admin_listing_owner='Tất cả', admin_listing_date_event='Không lọc',
                            admin_listing_date_range=(), admin_listing_sort='Mới tạo nhất',
                            admin_listing_page=1)


def _pagination(records, prefix):
    preference = load_users().get(st.session_state.get('username', ''), {}).get('page_size')
    sizes = [20, 50, 100]
    if type(preference) is int and preference in {9, 18, 27}:
        sizes = [9, 18, 20, 27, 50, 100]
        st.session_state.setdefault(f'{prefix}_size', preference)
    with st.container(horizontal=True, vertical_alignment='bottom', key=f'hn-admin-pagination-{prefix}'):
        size = select_filter('Số mục mỗi trang', sizes, f'{prefix}_size')
        pages = max(1, (len(records) + size - 1) // size)
        page = select_filter('Trang', list(range(1, pages + 1)), f'{prefix}_page')
        st.caption(f'{len(records)} mục · {pages} trang')
    return records[(page - 1) * size:page * size]


def _province_label(prop):
    """Short province name for charts: 'Thành phố Hồ Chí Minh' -> 'Hồ Chí Minh'."""
    name = str(prop.get('province') or '').strip()
    for prefix in ('Thành phố ', 'Tỉnh ', 'TP. ', 'TP '):
        if name.startswith(prefix):
            return name[len(prefix):]
    return name or 'Chưa rõ'


def _bar_chart(rows, x, y, *, color='#244a64', height=250, integer=False):
    chart = alt.Chart(pd.DataFrame(rows)).mark_bar(color=color, cornerRadiusEnd=4, size=22).encode(
        x=alt.X(f'{x}:Q', title=None, axis=alt.Axis(tickMinStep=1) if integer else alt.Axis()),
        y=alt.Y(f'{y}:N', title=None, sort='-x', axis=alt.Axis(labelLimit=155)),
        tooltip=[alt.Tooltip(f'{y}:N'), alt.Tooltip(f'{x}:Q', format=',.0f' if integer else ',.2f')],
    ).properties(height=height).configure_axis(labelFontSize=12, titleFontSize=12).configure_view(stroke=None)
    st.altair_chart(chart, width='stretch')


def render_inventory_charts(records, *, activity=False, prefix='overview'):
    with st.container(key=f'hn-admin-{prefix}-charts'):
        left, right = st.columns([1, 1.3], gap='medium')
        with left, st.container(border=True, key=f'hn-admin-chart-types-{prefix}'):
            st.subheader('Cơ cấu tin đăng', anchor=False)
            st.caption('Số lượng theo loại bất động sản')
            counts = Counter(prop.get('type') or 'Chưa phân loại' for prop in records)
            if counts:
                _bar_chart([{'Loại': kind, 'Số tin': count} for kind, count in counts.items()],
                           'Số tin', 'Loại', integer=True)
            else:
                st.info('Chưa có tin đăng trong phạm vi đã chọn.')
        with right, st.container(border=True, key=f'hn-admin-chart-activity-{prefix}'):
            if activity:
                st.subheader('Nhịp đăng tin', anchor=False)
                st.caption('Theo ngày tạo của các tin trong danh mục hiện tại')
                counts = Counter(created.date() for prop in records
                                 if (created := parsed_time(prop.get('created_at'))) is not None)
                if counts:
                    frame = pd.DataFrame([{'Ngày': day.isoformat(), 'Số tin': count}
                                          for day, count in sorted(counts.items())])
                    chart = alt.Chart(frame).mark_bar(color='#b8582a', cornerRadiusTopLeft=4,
                                                     cornerRadiusTopRight=4).encode(
                        x=alt.X('Ngày:T', title=None, axis=alt.Axis(format='%d/%m', labelAngle=0)),
                        y=alt.Y('Số tin:Q', title=None, axis=alt.Axis(tickMinStep=1)),
                        tooltip=[alt.Tooltip('Ngày:T', format='%d/%m/%Y'), 'Số tin:Q'],
                    ).properties(height=250).configure_axis(labelFontSize=12).configure_view(stroke=None)
                    st.altair_chart(chart, width='stretch')
                else:
                    st.info('Chưa có ngày tạo hợp lệ để thống kê.')
            else:
                st.subheader('Đơn giá rao bán theo tỉnh/thành', anchor=False)
                st.caption('10 tỉnh/thành có nhiều tin nhất · giá phổ biến (trung vị), triệu ₫/m²')
                rows = [{'Khu vực': _province_label(prop), 'Triệu ₫/m²': price / area / 1e6}
                        for prop in records if prop.get('status') == 'Bán'
                        and (price := positive(prop.get('price'))) is not None
                        and (area := positive(prop.get('area'))) is not None]
                if rows:
                    frame = pd.DataFrame(rows)
                    grouped = (frame.groupby('Khu vực')['Triệu ₫/m²'].agg(['median', 'size'])
                               .sort_values('size', ascending=False).head(10).reset_index()
                               .rename(columns={'median': 'Triệu ₫/m²'}))
                    _bar_chart(grouped[['Khu vực', 'Triệu ₫/m²']].to_dict('records'), 'Triệu ₫/m²', 'Khu vực',
                               color='#1B3666')
                else:
                    st.info('Chưa có tin bán hợp lệ trong phạm vi đã chọn.')


def review_workload(report):
    """Count completed work only when a decision matches current evidence."""
    cases = sorted(report['cases'], key=case_sort_key)
    pending = [case for case in cases if not case.get('decision')
               or case['decision']['decision'] == 'needs_verification']
    return {'pending': pending, 'resolved': len(cases) - len(pending),
            'high_priority': sum(explain_case(case)['priority'] == 'high' for case in pending),
            'reopened': sum(bool(case.get('previous_decision')) for case in pending)}


def _open_review(navigate, group_id=None, source='catalog'):
    # Every entry point opens the same queue and writes the same decision store.
    st.session_state.update(integrity_source=source, integrity_query='', integrity_status='all',
                            integrity_confidence='all', integrity_conflict='all',
                            integrity_sort='priority', integrity_page=1, integrity_origin='all',
                            integrity_view='all' if group_id else 'open')
    if group_id:
        st.session_state.integrity_selected_group = group_id
        st.session_state.integrity_detail_open = True
    else:
        st.session_state.pop('integrity_selected_group', None)
    navigate('integrity')


def moderation_workload():
    """Read the authoritative group queue, including current admin dispositions."""
    try:
        token = api_bearer_token()
        report = integrity_summary(token, source='catalog')
        # Pending, verification-requested and manual-review groups all need work.
        groups = []
        for status in ('pending', 'verification_requested', 'manual_review'):
            response = integrity_groups({'source': 'catalog', 'status': status,
                                         'page': 1, 'page_size': 3, 'sort': 'priority'}, token)
            groups.extend(response.get('items') or [])
        return {**report, 'items': groups[:3]}
    except (ValuationAPIError, RuntimeError):
        return None


def render_ai_operations(records, navigate, report=None):
    pending = [record for record in records if record.get('publication_status') == 'pending_price_review']
    running = sum((record.get('publication_review_job') or {}).get('status') in {'queued', 'reviewing'}
                  for record in pending)
    groups = (report or {}).get('items') or []
    summary = (report or {}).get('summary') or {}
    pending_groups = summary.get('groups_pending')
    if report is None:
        integrity_action, integrity_args = navigate, ('integrity',)
    else:
        integrity_action = _open_review
        integrity_args = (navigate, groups[0]['group_id'] if groups else None)
    with st.container(horizontal=True, key='hn-admin-ai-operations'):
        with st.container(border=True, key='hn-admin-ai-integrity', width='stretch'):
            st.badge(f'{pending_groups} nhóm cần rà soát' if pending_groups is not None else
                     'Chưa tải được số liệu', icon=':material/fact_check:',
                     color='orange' if pending_groups else 'gray')
            st.subheader('Rà soát tin trùng', anchor=False)
            st.write('Kiểm tra các tin có thể trùng hoặc thông tin chưa khớp, xem căn cứ rồi lưu kết luận.')
            if report is not None and report.get('stale'):
                st.caption('Có dữ liệu mới; kết quả rà soát đang được cập nhật.')
            elif report is None:
                st.caption('Bạn vẫn có thể mở danh sách để kiểm tra thủ công.')
            st.button('Mở danh sách rà soát', key='admin_review_agent_open',
                      icon=':material/fact_check:', on_click=integrity_action, args=integrity_args,
                      width='stretch')
        with st.container(border=True, key='hn-admin-ai-publication', width='stretch'):
            st.badge(f'{len(pending)} tin chờ duyệt', icon=':material/price_check:',
                     color='orange' if pending else 'gray')
            st.subheader('Duyệt tin đăng', anchor=False)
            st.write('Xem nội dung và thông tin giá trước khi quyết định cho phép tin xuất hiện.')
            if running:
                st.caption(f'{running} tin đang được hệ thống kiểm tra.')
            st.button('Xem tin chờ duyệt', key='admin_publication_open', icon=':material/arrow_forward:',
                      on_click=navigate, args=('price_review',), width='stretch')


def _count_since(values, days, now):
    cutoff = now - timedelta(days=days)
    return sum(1 for value in values if (moment := parsed_time(value)) is not None and moment >= cutoff)


def _portal_activity():
    try:
        from homenest.portal.repositories.store import CustomerStore
        return CustomerStore().activity_summary(30)
    except Exception:  # the overview must still render when one store is unavailable
        return {}


def _feedback_metrics():
    try:
        from homenest.community.feedback_store import list_feedback
        return list_feedback(page=1, page_size=1)['metrics']
    except Exception:
        return {}


def _model_health():
    try:
        import homenest.valuation.ml.model_report as model_report
        card = model_report.load_model_card()
    except Exception:
        return None
    return card if card.get('available') else None


def _section(title, caption=None):
    st.subheader(title, anchor=False)
    if caption:
        st.caption(caption)


PUBLICATION_LABELS = {'published': 'Đang hiển thị', 'pending_price_review': 'Chờ duyệt',
                      'changes_requested': 'Cần bổ sung', 'price_rejected': 'Bị từ chối'}


def _render_land_validity_alerts(navigate):
    """Warn before the review agent stops using an official land price table."""
    try:
        from homenest.government_land.government_land_store import validity_alerts
        alerts = validity_alerts()
    except Exception:  # the overview must render even if the reference DB is busy
        return
    for alert in alerts:
        day = alert['expires_at'].astimezone(LOCAL_TIME).strftime('%d/%m/%Y')
        if alert['lapsed']:
            st.error(f"Bảng giá đất {alert['document_number']} đã quá hạn kiểm tra hiệu lực pháp lý (hạn {day}). "
                     'Hệ thống rà soát đang KHÔNG dùng bảng này. Hãy đối chiếu văn bản còn hiệu lực rồi ghi nhận lại.',
                     icon=':material/gavel:')
        else:
            st.warning(f"Bảng giá đất {alert['document_number']} cần kiểm tra lại hiệu lực pháp lý trước {day} "
                       f"(còn {max(1, int(alert['days_left']))} ngày). Sau hạn này hệ thống rà soát sẽ ngừng dùng bảng.",
                       icon=':material/gavel:')
    if alerts:
        st.button('Mở trang kiểm tra hiệu lực bảng giá đất', key='admin_land_validity_open', icon=':material/open_in_new:',
                  on_click=navigate, args=('price_review',))


def render_overview(records, *, navigate, refresh, messages):
    admin_heading('Tổng quan quản trị', 'Những việc cần làm và tình hình hoạt động của HomeNest.')
    now = datetime.now(LOCAL_TIME)
    review_report = moderation_workload()
    with st.container(horizontal=True, vertical_alignment='bottom', key='hn-admin-toolbar'):
        st.button('Làm mới dữ liệu', icon=':material/refresh:', key='admin_overview_refresh', on_click=refresh)
        st.button('Thêm tin đăng', icon=':material/add_home:', type='primary',
                  key='admin_overview_publish', on_click=navigate, args=('editor',))
    users = None
    try:
        users = admin_list_users(api_bearer_token())['users']
    except (ValuationAPIError, RuntimeError):
        st.warning('Chưa tải được số liệu tài khoản. Bấm "Làm mới dữ liệu" để thử lại.')
    support = [item for item in messages if item.get('to') == 'support']
    activity = _portal_activity()
    reports = activity.get('report', {})
    pending = [r for r in records if r.get('publication_status') == 'pending_price_review']
    changes = [r for r in records if r.get('publication_status') == 'changes_requested']
    public = [r for r in records if is_public_listing(r)]
    pending_groups = ((review_report or {}).get('summary') or {}).get('groups_pending')

    # 1. What needs a decision: every card opens the page where that work is done.
    _section('Việc cần xử lý', 'Bấm "Mở" để tới đúng trang xử lý.')
    _render_land_validity_alerts(navigate)
    todo = [
        ('Tin chờ duyệt', len(pending), 'price_check', 'price_review', 'admin_publication_open',
         'Tin người dùng gửi lên, chưa hiển thị công khai.'),
        ('Nhóm tin nghi trùng', pending_groups if pending_groups is not None else '—', 'fact_check',
         'integrity', 'admin_review_agent_open',
         'Các tin có thể là cùng một bất động sản hoặc có thông tin mâu thuẫn.'),
        ('Phản ánh tin (30 ngày)', reports.get('recent', 0), 'flag', 'integrity', 'admin_todo_reports',
         'Người dùng báo tin sai, có dấu hiệu lừa đảo hoặc đã bán.'),
        ('Yêu cầu hỗ trợ', len(support), 'support_agent', 'messages', 'admin_todo_support',
         'Tin nhắn người dùng gửi tới HomeNest.'),
    ]
    with st.container(horizontal=True, key='hn-admin-todo'):
        for label, value, symbol, view, key, help_text in todo:
            with st.container(border=True, key=f'hn-admin-todo-{key}'):
                st.metric(label, value, help=help_text)
                if key == 'admin_review_agent_open' and review_report is not None:
                    groups = review_report.get('items') or []
                    action, args = _open_review, (navigate, groups[0]['group_id'] if groups else None)
                else:
                    action, args = navigate, (view,)
                st.button('Mở', icon=f':material/{symbol}:', key=key, on_click=action, args=args,
                          width='stretch', type='primary' if value not in (0, '—') else 'secondary')

    # 2. Catalogue numbers a manager can repeat in a meeting.
    created = [r.get('created_at') for r in records]
    new_7 = _count_since(created, 7, now)
    prev_7 = _count_since(created, 14, now) - new_7
    with_photo = sum(bool(r.get('images')) for r in public)
    _section('Danh mục tin đăng', f'Tin mới tuần này: {new_7} · tuần trước: {prev_7}.')
    kpis([
        ('Tin đang hiển thị', len(public), 'visibility', 'Tin đã duyệt, người dùng đang nhìn thấy.'),
        ('Tổng số tin', len(records), 'inventory_2', 'Gồm cả tin chờ duyệt, cần bổ sung và bị từ chối.'),
        ('Cần người đăng bổ sung', len(changes), 'edit_note', 'Tin đã trả lại để người đăng sửa.'),
        ('Tin có ảnh thật', f'{with_photo * 100 // len(public)}%' if public else '—', 'image',
         'Tỷ lệ tin đang hiển thị có ảnh do người đăng tải lên.'),
    ], key='hn-admin-kpis-catalog')

    # 3. People and usage over the last 30 days.
    _section('Người dùng và mức sử dụng', 'Số liệu 30 ngày gần nhất.')
    members = [u for u in (users or []) if u.get('role') != 'Admin']
    valuations = activity.get('preview', {})
    feedback = _feedback_metrics()
    average = feedback.get('average_rating')
    kpis([
        ('Thành viên', len(members) if users is not None else '—', 'group',
         'Tài khoản người dùng và quản lý (không tính quản trị viên).'),
        ('Đăng ký mới', _count_since([u.get('created_at') for u in members], 30, now)
         if users is not None else '—', 'person_add', 'Tài khoản mới tạo trong 30 ngày.'),
        ('Có đăng nhập', _count_since([u.get('last_login_at') for u in members], 30, now)
         if users is not None else '—', 'login', 'Thành viên có đăng nhập trong 30 ngày.'),
        ('Lượt định giá', valuations.get('recent', 0), 'query_stats',
         f"{valuations.get('people', 0)} người đã dùng công cụ định giá."),
        ('Mức hài lòng', f'{average:.1f}/5'.replace('.', ',') if average else '—', 'star',
         f"{feedback.get('total', 0)} lượt đánh giá."),
    ], key='hn-admin-kpis-people')

    # 4. Trends.
    left, right = st.columns(2, gap='medium')
    with left, st.container(border=True, key='hn-admin-chart-weekly'):
        st.markdown('**Tin mới theo tuần**')
        weeks = []
        monday = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
        for back in range(7, -1, -1):
            start = monday - timedelta(days=7 * back)
            end = start + timedelta(days=7)
            weeks.append({'Tuần': start.strftime('%d/%m'), 'Số tin': sum(
                1 for value in created if (moment := parsed_time(value)) and start <= moment < end)})
        if any(row['Số tin'] for row in weeks):
            chart = alt.Chart(pd.DataFrame(weeks)).mark_bar(
                color='#1B3666', cornerRadiusTopLeft=4, cornerRadiusTopRight=4).encode(
                x=alt.X('Tuần:N', sort=None, title=None, axis=alt.Axis(labelAngle=0)),
                y=alt.Y('Số tin:Q', title=None, axis=alt.Axis(tickMinStep=1)),
                tooltip=['Tuần:N', 'Số tin:Q']).properties(height=220).configure_view(stroke=None)
            st.altair_chart(chart, width='stretch')
        else:
            st.info('Chưa có tin mới trong 8 tuần qua.')
    with right, st.container(border=True, key='hn-admin-chart-status'):
        st.markdown('**Trạng thái các tin đăng**')
        counts = Counter(PUBLICATION_LABELS.get(r.get('publication_status'),
                                                'Đang hiển thị' if is_public_listing(r) else 'Khác')
                         for r in records)
        if counts:
            _bar_chart([{'Trạng thái': k, 'Số tin': v} for k, v in counts.items()], 'Số tin', 'Trạng thái',
                       color='#1B3666', height=220, integer=True)
        else:
            st.info('Chưa có tin đăng nào.')

    # 5. System status in plain words.
    _section('Tình trạng hệ thống')
    model = _model_health()
    with st.container(horizontal=True, key='hn-admin-system'):
        with st.container(border=True):
            st.markdown('**Công cụ định giá**')
            if model:
                mdape = (model.get('metrics') or {}).get('mdape')
                st.write(f"Phiên bản {model.get('version')}. "
                         + (f'Thường lệch khoảng {mdape * 100:.0f}% so với giá thật.' if mdape is not None else ''))
            else:
                st.write('Chưa nạp được model. Người dùng chỉ nhận giá theo tin tương tự.')
            st.button('Xem chi tiết model', key='admin_overview_model', icon=':material/model_training:',
                      on_click=navigate, args=('model_status',), type='tertiary')
        with st.container(border=True):
            st.markdown('**Kiểm tra tin tự động**')
            if review_report is None:
                st.write('Chưa kết nối được. Bạn vẫn có thể rà soát thủ công.')
            elif review_report.get('stale'):
                st.write('Đang cập nhật kết quả cho các tin mới.')
            else:
                st.write(f"Lần kiểm tra gần nhất: {display_time(review_report.get('generated_at'))}.")


def render_listings(records, *, navigate, refresh, open_detail, request_delete):
    admin_heading('Quản lý tin đăng', 'Tìm đúng tin, kiểm tra nội dung và cập nhật danh mục.', 'TIN ĐĂNG')
    stats = inventory_stats(records)
    kpis([('Tổng tin đăng', len(records), 'inventory_2', ''),
          ('Tin bán', stats['sale'], 'sell', ''), ('Tin cho thuê', stats['rent'], 'key', '')])
    with st.container(horizontal=True, key='hn-admin-toolbar'):
        st.button('Thêm tin đăng', key='admin_listing_create', icon=':material/add_home:',
                  type='primary', on_click=navigate, args=('editor',))
        st.button('Tải lại danh sách', key='admin_listing_refresh', icon=':material/refresh:', on_click=refresh)
        st.button('Xóa bộ lọc', key='admin_listing_reset', icon=':material/filter_alt_off:', on_click=_reset_listing_filters)
    with st.container(border=True, key='hn-admin-list-filters'):
        # Everyday filters first; the rest wait behind "Lọc thêm".
        a, b, c = st.columns([1.7, 1, 1], gap='small')
        st.session_state.setdefault('manage_search', '')
        query = a.text_input('Tìm tin', value=None, key='manage_search',
                             placeholder='Mã tin, tiêu đề, khu vực hoặc người đăng', persist_state='session')
        with b:
            publication_state = select_filter('Trạng thái duyệt', PUBLICATION_STATES, 'admin_listing_publication')
        with c:
            kind = select_filter('Loại bất động sản', ['Tất cả'] + sorted({prop['type'] for prop in records}), 'admin_listing_kind')
        with st.expander('Lọc thêm', icon=':material/tune:'):
            a, b = st.columns(2, gap='small')
            with a:
                status = select_filter('Nhu cầu', STATUSES, 'admin_listing_status')
                location = select_filter('Khu vực', ['Tất cả'] + sorted({prop['location'] for prop in records}), 'admin_listing_location')
                quality = select_filter('Thiếu thông tin', QUALITIES, 'admin_listing_quality')
            with b:
                owners = ['Tất cả'] + sorted({str(prop['user_id']) for prop in records
                                              if isinstance(prop.get('user_id'), str) and prop['user_id'].strip()})
                owner = select_filter('Người đăng', owners, 'admin_listing_owner')
                date_labels = {'Không lọc': None, 'Ngày tạo': 'created',
                               'Ngày gửi duyệt': 'submitted', 'Ngày công khai': 'published'}
                date_label = select_filter('Lọc theo ngày', list(date_labels), 'admin_listing_date_event')
                date_event = date_labels[date_label]
                date_range = st.date_input('Khoảng ngày', value=(), format='DD/MM/YYYY',
                                           key='admin_listing_date_range', persist_state='session',
                                           help='Chọn một ngày hoặc hai ngày để lọc cả khoảng.')
        filtered = filter_inventory(
            records, query=query, status=status, kind=kind, location=location, quality=quality,
            publication_state=publication_state, owner=owner, date_event=date_event, date_range=date_range)
        sort_options = listing_sort_options(filtered)
        preferred_sort = ('Đã gửi duyệt lâu nhất'
                          if publication_state == 'Chờ duyệt' and 'Đã gửi duyệt lâu nhất' in sort_options
                          else 'Mới tạo nhất' if 'Mới tạo nhất' in sort_options else sort_options[0])
        if st.session_state.get('admin_listing_sort') not in sort_options:
            st.session_state.admin_listing_sort = preferred_sort
        order = select_filter('Sắp xếp', sort_options, 'admin_listing_sort')
    filtered = sort_listings(filtered, order)
    with st.container(border=True, key='hn-admin-list-table'):
        st.subheader('Danh sách tin đăng', anchor=False)
        st.caption(f'{len(filtered)} / {len(records)} tin phù hợp với bộ lọc')
        if not filtered:
            st.info('Chưa có tin phù hợp. Thử thay đổi từ khóa hoặc dùng “Xóa bộ lọc”.')
            return
        page = _pagination(filtered, 'admin_listing')
        listing_table(page, key='admin_listings_table', include_lifecycle=True)
    with st.container(border=True, key='hn-admin-record-actions'):
        selected = select_filter('Chọn tin', [prop['id'] for prop in page], 'manage_selected')
        chosen = next(prop for prop in page if prop['id'] == selected)
        st.write(f'**#{selected} · {chosen["title"]}**')
        st.caption(f'{chosen["location"]} · {chosen["status"]} · {money(chosen["price"])}')
        st.caption('Tạo: ' + display_listing_time(chosen, 'created')
                   + ' · Gửi duyệt: ' + display_listing_time(chosen, 'submitted')
                   + ' · Công khai: ' + display_listing_time(chosen, 'published'))
        with st.container(horizontal=True):
            st.button('Xem chi tiết', key='manage_detail', icon=':material/open_in_new:', on_click=open_detail, args=(selected,))
            st.button('Chỉnh sửa', key='manage_edit', icon=':material/edit_note:', type='primary', on_click=navigate, args=('editor', selected))
            st.button('Xóa tin', key='manage_delete', icon=':material/delete_outline:', on_click=request_delete, args=(selected,))
        st.caption('Xóa tin cần xác nhận riêng. Hãy kiểm tra đúng mã tin trước khi thực hiện.')


def render_duplicates(records, *, open_detail):
    from homenest.integrity.view import render_listing_integrity
    render_listing_integrity(open_detail=open_detail)


def render_reports(records):
    admin_heading('Báo cáo danh mục', 'Theo dõi nguồn cung, so sánh giá chào bán và xuất đúng phạm vi dữ liệu cần dùng.', 'BÁO CÁO')
    with st.container(border=True, key='hn-admin-report-filters'):
        a, b, c, d = st.columns(4, gap='small')
        with a:
            period = select_filter('Thời gian tạo tin', PERIODS, 'admin_report_period')
        with b:
            status = select_filter('Nhu cầu', STATUSES, 'admin_report_status')
        with c:
            kind = select_filter('Loại bất động sản', ['Tất cả'] + sorted({prop['type'] for prop in records}), 'admin_report_kind')
        with d:
            location = select_filter('Khu vực', ['Tất cả'] + sorted({prop['location'] for prop in records}), 'admin_report_location')
    filtered = filter_inventory(records, period=period, status=status, kind=kind, location=location)
    stats = inventory_stats(filtered)
    kpis([('Tin phù hợp', len(filtered), 'inventory_2', 'Theo bộ lọc báo cáo.'),
          ('Tổng giá chào bán', money(stats['total_sale']), 'payments', 'Chỉ cộng tin bán có giá hợp lệ, không cộng giá cho thuê.'),
          ('Trung vị đơn giá bán / m²', money(stats['median_unit']) if stats['median_unit'] is not None else '—', 'square_foot', 'Giá chào bán chia diện tích từ các tin hợp lệ.'),
          ('Tin cho thuê', stats['rent'], 'key', 'Số tin cho thuê trong phạm vi đang chọn.')])
    st.caption('Giá chào bán trong danh mục không phải doanh thu hay giá giao dịch đã xác nhận. Tin thuê được tách khỏi tổng giá bán.')
    render_inventory_charts(filtered, prefix='report')
    with st.container(border=True, key='hn-admin-report-data'):
        with st.container(horizontal=True, horizontal_alignment='distribute', vertical_alignment='center'):
            st.subheader('Dữ liệu báo cáo', anchor=False)
            st.download_button('Xuất danh mục CSV', data=spreadsheet_safe_csv(pd.DataFrame(filtered)),
                               file_name=f'homenest_{datetime.now(LOCAL_TIME):%Y%m%d}.csv', mime='text/csv',
                               key='admin_report_export', icon=':material/download:', type='primary', disabled=not filtered)
        st.caption(f'{len(filtered)} / {len(records)} tin · CSV xuất toàn bộ kết quả phù hợp, gồm các trang chưa hiển thị.')
        if filtered:
            listing_table(_pagination(sorted(filtered, key=_recent_key, reverse=True), 'admin_report'), key='admin_report_table')
        else:
            st.info('Không có dữ liệu cho bộ lọc này. Thử thay đổi thời gian, nhu cầu hoặc khu vực.')


def render_support(messages):
    admin_heading('Hộp thư hỗ trợ', 'Đọc và tra cứu các yêu cầu gửi đến HomeNest cùng tin nhắn dành cho tài khoản Admin.', 'HỖ TRỢ')
    scoped = [item for item in messages if item.get('to') in {'support', st.session_state.username}]
    support = [item for item in scoped if item.get('to') == 'support']
    kpis([('Yêu cầu hỗ trợ', len(support), 'support_agent', 'Tổng yêu cầu đã gửi, chưa phân loại tiến độ xử lý.'),
          ('Tin gửi riêng cho bạn', len(scoped) - len(support), 'inbox', ''),
          ('Người gửi yêu cầu', len({item.get('from') for item in support}), 'group', '')])
    with st.container(border=True, key='hn-admin-support-filters'):
        a, b, c = st.columns([1.6, 1, 1], gap='small')
        query = a.text_input('Tìm trong hộp thư', key='admin_support_search',
                             placeholder='Người gửi, tiêu đề hoặc nội dung', persist_state='session')
        with b:
            channel = select_filter('Loại tin nhắn', ['Tất cả', 'Yêu cầu hỗ trợ', 'Gửi riêng cho bạn'], 'admin_support_channel')
        with c:
            order = select_filter('Sắp xếp', ['Mới nhất', 'Cũ nhất'], 'admin_support_sort')
    filtered = [item for item in scoped
                if normalized(query) in normalized(' '.join(str(item.get(field) or '') for field in ('from', 'subject', 'content')))
                and (channel == 'Tất cả' or (item.get('to') == 'support') == (channel == 'Yêu cầu hỗ trợ'))]
    filtered.sort(key=_recent_key, reverse=order == 'Mới nhất')
    st.caption(f'{len(filtered)} / {len(scoped)} tin nhắn phù hợp · Thời gian hiển thị theo giờ Việt Nam.')
    with st.container(key='hn-admin-messages'):
        if not filtered:
            st.info('Chưa có tin nhắn phù hợp. Bạn có thể đổi từ khóa hoặc loại tin nhắn.')
        else:
            for number, item in enumerate(_pagination(filtered, 'admin_support')):
                with st.container(border=True, key=f'hn-admin-message-{number}'):
                    with st.container(horizontal=True, horizontal_alignment='distribute'):
                        st.badge('Yêu cầu hỗ trợ' if item.get('to') == 'support' else 'Gửi riêng cho bạn', color='gray')
                        st.caption(display_time(item.get('created_at')))
                    st.subheader(item.get('subject') or 'Tin nhắn không có tiêu đề', anchor=False)
                    st.caption('Người gửi · ' + str(item.get('from') or 'Chưa xác định'))
                    st.write(item.get('content') or 'Chưa có nội dung.')


def render_settings(records, *, navigate, refresh):
    admin_heading('Cài đặt dữ liệu', 'Đồng bộ danh mục và truy cập các công cụ quản trị hệ thống.', 'CÀI ĐẶT')
    stats = inventory_stats(records)
    kpis([('Tin trong phiên', len(records), 'inventory_2', 'Số tin đang được nạp trong phiên làm việc.'),
          ('Có ảnh đính kèm', len(records) - stats['missing_images'], 'photo_library', ''),
          ('Có thông tin liên hệ', len(records) - stats['missing_contact'], 'contact_phone', '')])
    with st.container(key='hn-admin-settings-grid'):
        with st.container(border=True, key='hn-admin-settings-card-data'):
            st.badge('Danh mục', icon=':material/database:', color='gray')
            st.subheader('Đồng bộ dữ liệu', anchor=False)
            st.write('Nạp lại danh mục để nhận các cập nhật từ phiên làm việc khác.')
            st.button('Tải lại dữ liệu', key='admin_settings_refresh', icon=':material/sync:', on_click=refresh, type='primary')
            st.caption('Thao tác này nạp lại dữ liệu đã lưu, không xóa hoặc khôi phục dữ liệu mẫu.')
        with st.container(border=True, key='hn-admin-settings-card-accounts'):
            st.badge('Tài khoản', icon=':material/manage_accounts:', color='gray')
            st.subheader('Tài khoản và phân quyền', anchor=False)
            st.write('Quản lý hồ sơ, khóa hoặc khôi phục quyền truy cập và xem nhật ký của tài khoản User.')
            st.button('Mở quản lý tài khoản User', key='settings_accounts', icon=':material/manage_accounts:', on_click=navigate, args=('accounts',))
            st.caption('Việc cấp vai trò Manager hoặc Admin thuộc quyền người vận hành hệ thống.')
        with st.container(border=True, key='hn-admin-settings-card-export'):
            st.badge('Dữ liệu', icon=':material/download:', color='gray')
            st.subheader('Xuất danh mục tin đăng', anchor=False)
            st.write('Chọn phạm vi trong báo cáo để tải CSV phục vụ đối chiếu và lưu trữ danh mục.')
            st.button('Mở báo cáo & xuất CSV', key='admin_settings_reports', icon=':material/assessment:', on_click=navigate, args=('reports',))
            st.caption('CSV danh mục không bao gồm tài khoản, mật khẩu hoặc nội dung hộp thư.')
        with st.container(border=True, key='hn-admin-settings-card-access'):
            st.badge('Truy cập', icon=':material/security:', color='gray')
            st.subheader('Phạm vi quản trị', anchor=False)
            st.write('Admin quản lý toàn bộ tin đăng, tài khoản User, báo cáo và hộp thư hỗ trợ. '
                     'Các thao tác xóa tin, khóa tài khoản và đặt lại mật khẩu có bước xác nhận riêng.')
            try:
                roles = st.secrets.get('roles', {})
            except FileNotFoundError:
                roles = {}
            url = roles.get('admin_console_url') if isinstance(roles, Mapping) else None
            if url:
                parsed = urlsplit(str(url))
                if parsed.scheme == 'https' and parsed.hostname and not parsed.username and not parsed.password:
                    st.link_button('Mở trang quản trị tài khoản OIDC', str(url), icon=':material/open_in_new:')
                else:
                    st.error('roles.admin_console_url phải là URL HTTPS hợp lệ.')
