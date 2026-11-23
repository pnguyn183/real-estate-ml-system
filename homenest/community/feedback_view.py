"""Authenticated satisfaction feedback and a manageable administrator inbox."""

from hashlib import sha256
from datetime import datetime, timedelta, timezone
import json
from time import monotonic
from uuid import uuid4

import pandas as pd
import streamlit as st

from homenest.paths import PROJECT_ROOT
from homenest.integrations import api_client
from homenest.admin.admin_ui import admin_heading, display_time, kpis, select_filter
from homenest.common.csv_export import spreadsheet_safe_csv
from homenest.review.review_case_view import literal_text
from homenest.auth.session_auth import api_bearer_token
from homenest.community.feedback_activity import activity_state


RATINGS = {1: 'Rất không hài lòng', 2: 'Không hài lòng', 3: 'Bình thường',
           4: 'Hài lòng', 5: 'Rất hài lòng'}
CATEGORIES = {'': 'Không chọn chủ đề', 'general': 'Trải nghiệm chung', 'interface': 'Giao diện và cách sử dụng',
              'agent': 'Trợ lý rà soát', 'data': 'Chất lượng dữ liệu', 'performance': 'Tốc độ và độ ổn định',
              'other': 'Chủ đề khác'}
STATUSES = {'all': 'Tất cả trạng thái', 'new': 'Chưa xem', 'reviewed': 'Đã xem'}
NOTIFICATIONS = {'pending': 'Chờ gửi email', 'sending': 'Đang gửi email', 'sent': 'Đã gửi email',
                 'failed': 'Gửi email chưa thành công', 'disabled': 'Chưa bật thông báo email'}


def _style():
    st.html('<style>' + (PROJECT_ROOT / 'assets/feedback.css').read_text(encoding='utf-8') + '</style>')


def _identity(token):
    return (st.session_state.get('username'), st.session_state.get('role'), sha256(token.encode()).hexdigest())


def _clear_status_cache():
    st.session_state.pop('_feedback_status_cache', None)


def _clear_admin_cache():
    st.session_state.pop('_feedback_admin_cache', None)


def _status(*, force=False):
    """Cache only inside the current session, bound to account and token."""
    token = api_bearer_token()
    identity = _identity(token)
    cached = st.session_state.get('_feedback_status_cache', {})
    if not force and cached.get('identity') == identity and monotonic() - cached.get('at', 0) < 300:
        if cached.get('error'):
            raise api_client.ValuationAPIError(cached['error'])
        return cached['value']
    try:
        value = api_client.feedback_status(access_token=token)
    except api_client.ValuationAPIError as error:
        st.session_state._feedback_status_cache = {'identity': identity, 'at': monotonic(), 'error': str(error)}
        raise
    st.session_state._feedback_status_cache = {'identity': identity, 'at': monotonic(), 'value': value}
    return value


def _can_give_feedback():
    return bool(st.session_state.get('logged_in')) and st.session_state.get('role') in {'User', 'Manager'}


def _prompt_owner():
    return (st.session_state.get('username'), st.session_state.get('role'))


def _activity_state():
    scope = sha256(json.dumps(_prompt_owner()).encode()).hexdigest()
    return activity_state(scope)


def _dismiss_feedback_prompt():
    st.session_state._feedback_prompt_open = False
    st.session_state._feedback_prompt_suppressed_until = monotonic() + 24 * 60 * 60
    if not _can_give_feedback():
        return
    try:
        api_client.snooze_feedback(access_token=api_bearer_token())
        _clear_status_cache()
        st.session_state.pop('_feedback_heartbeat_cache', None)
    except (api_client.ValuationAPIError, RuntimeError):
        # Closing the invitation always works, including during an API outage.
        pass


def _usage_status():
    token = api_bearer_token()
    identity = _identity(token)
    cached = st.session_state.get('_feedback_heartbeat_cache', {})
    if cached.get('identity') == identity and monotonic() - cached.get('at', 0) < 15:
        return cached.get('value')
    try:
        status = api_client.feedback_heartbeat(access_token=token)
    except (api_client.ValuationAPIError, RuntimeError):
        st.session_state._feedback_heartbeat_cache = {'identity': identity, 'at': monotonic(), 'value': None}
        return None
    st.session_state._feedback_heartbeat_cache = {'identity': identity, 'at': monotonic(), 'value': status}
    return status


@st.dialog('Bạn hài lòng với HomeNest chứ?', icon=':material/sentiment_satisfied:',
           dismissible=True, on_dismiss=_dismiss_feedback_prompt)
def _feedback_dialog():
    if not _can_give_feedback():
        return
    _style()
    if st.session_state.pop('_feedback_reset_form', False):
        for key in ('feedback_rating', 'feedback_category', 'feedback_comment'):
            st.session_state.pop(key, None)
    with st.container(key='hn-feedback-prompt'):
        st.caption('Một đánh giá ngắn sẽ giúp chúng mình cải thiện trải nghiệm của bạn.')
        with st.form('feedback_prompt_form', border=False):
            rating = st.radio('Bạn hài lòng ở mức nào?', list(RATINGS), index=None,
                format_func=lambda value: f'{value} · {RATINGS[value]}', key='feedback_rating')
            with st.expander('Thêm góp ý (không bắt buộc)', icon=':material/chat_bubble:'):
                category = st.selectbox('Chủ đề', list(CATEGORIES), index=list(CATEGORIES).index('general'),
                                         format_func=CATEGORIES.get, key='feedback_category')
                comment = st.text_area('Điều bạn muốn chia sẻ', max_chars=2000, height=100,
                                        key='feedback_comment', placeholder='Điều bạn thích hoặc muốn cải thiện…')
            send, later = st.columns([3, 2])
            submitted = send.form_submit_button('Gửi đánh giá', type='primary', icon=':material/send:',
                                                 key='feedback_prompt_submit', width='stretch')
            deferred = later.form_submit_button('Để sau', key='feedback_invitation_snooze', width='stretch')
        if deferred:
            _dismiss_feedback_prompt()
            st.rerun()
        if submitted:
            if type(rating) is not int or rating not in RATINGS:
                st.warning('Bạn hãy chọn một mức độ hài lòng trước khi gửi.')
                return
            try:
                api_client.submit_feedback(_submission_payload(rating, category, comment),
                                            access_token=api_bearer_token())
            except (api_client.ValuationAPIError, RuntimeError) as error:
                st.warning(literal_text(str(error)))
                return
            st.session_state._feedback_prompt_open = False
            st.session_state._feedback_prompt_suppressed_until = monotonic() + 24 * 60 * 60
            st.session_state._feedback_reset_form = True
            st.session_state._feedback_prompt_thanks = True
            st.session_state.pop('_feedback_submission_request', None)
            st.session_state.pop('_feedback_heartbeat_cache', None)
            _clear_status_cache()
            st.rerun()


@st.fragment(run_every=15)
def render_feedback_invitation(navigate=None):
    """Poll in an independent fragment; never navigate away from the user's page."""
    if not _can_give_feedback():
        return
    owner = _prompt_owner()
    if st.session_state.get('_feedback_prompt_owner') != owner:
        for key in ('_feedback_prompt_open', '_feedback_prompt_suppressed_until', '_feedback_heartbeat_cache',
                    '_feedback_submission_request', 'feedback_rating', 'feedback_category', 'feedback_comment'):
            st.session_state.pop(key, None)
        st.session_state._feedback_prompt_owner = owner
    if st.session_state.pop('_feedback_prompt_thanks', False):
        st.toast('Cảm ơn bạn! Đánh giá đã được lưu để admin xem xét.', icon=':material/check_circle:')
    activity = _activity_state()
    if st.session_state.get('_feedback_prompt_open'):
        _feedback_dialog()
        return
    if activity.get('visible') is not True:
        return
    if monotonic() < st.session_state.get('_feedback_prompt_suppressed_until', 0):
        return
    status = _usage_status()
    protected = st.session_state.get('view') in {'editor', 'profile', 'account', 'forum', 'contact', 'valuation'}
    if (not isinstance(status, dict) or status.get('due') is not True or status.get('can_submit') is False
            or protected or st.session_state.get('pending_delete') is not None
            or activity.get('quiet') is not True or activity.get('dialog_open') is True):
        return
    # A later invitation is a new response, while retries inside this dialog
    # keep their existing request ID until the submission is acknowledged.
    st.session_state.pop('_feedback_submission_request', None)
    st.session_state._feedback_prompt_open = True
    _feedback_dialog()


def _submission_payload(rating, category, comment):
    body = {'rating': rating, 'category': category, 'comment': comment.strip()}
    signature = sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    request = st.session_state.get('_feedback_submission_request', {})
    # Token rotation for the same actor must preserve retry idempotency.
    identity = (st.session_state.get('username'), st.session_state.get('role'), st.session_state.get('auth_mode'))
    if request.get('signature') != signature or request.get('identity') != identity:
        request = {'signature': signature, 'identity': identity, 'request_id': str(uuid4())}
        st.session_state._feedback_submission_request = request
    return {'request_id': request['request_id'], **body}


def _admin_result(params):
    token = api_bearer_token()
    key = (_identity(token), json.dumps(params, sort_keys=True))
    cached = st.session_state.get('_feedback_admin_cache', {})
    if cached.get('key') == key and monotonic() - cached.get('at', 0) < 30:
        return cached['value']
    result = api_client.admin_feedback(params, access_token=token)
    st.session_state._feedback_admin_cache = {'key': key, 'at': monotonic(), 'value': result}
    return result


def _reset_admin_filters():
    st.session_state.update(feedback_admin_rating='all', feedback_admin_status='all',
                            feedback_admin_query='', feedback_admin_page=1)
    _clear_admin_cache()


def _email_configuration(configuration):
    with st.expander('Trạng thái thông báo email', icon=':material/mail:'):
        if not isinstance(configuration, dict):
            st.caption('Dịch vụ chưa cung cấp trạng thái cấu hình email.')
            return
        if configuration.get('enabled') and configuration.get('configured'):
            st.success('Cấu hình thông báo Gmail đã sẵn sàng.', icon=':material/mark_email_read:')
            st.caption('Trạng thái gửi thực tế được hiển thị ở từng phản hồi bên dưới.')
        elif not configuration.get('enabled'):
            st.info('Thông báo email đang tắt. Phản hồi vẫn được lưu vào hộp thư quản trị.')
        else:
            st.warning('Thông báo email đã bật nhưng cấu hình chưa đầy đủ. Cập nhật cấu hình dịch vụ để nhận thông báo.')
        if configuration.get('recipient_masked'):
            st.text('Hộp thư nhận: ' + str(configuration['recipient_masked']))
        if configuration.get('sender_masked'):
            st.text('Hộp thư gửi: ' + str(configuration['sender_masked']))
        st.caption('Thông tin kết nối và mật khẩu ứng dụng được quản lý trong cấu hình máy chủ.')


def _retryable_notification(item):
    if item.get('notification_attempts', 0) >= 5:
        return False
    state = item.get('notification_state')
    if state in {'failed', 'pending', 'disabled'}:
        return True
    if state == 'sending':
        try:
            updated = datetime.fromisoformat(str(item.get('notification_updated_at')).replace('Z', '+00:00'))
            return updated.tzinfo is not None and datetime.now(timezone.utc) >= updated + timedelta(minutes=10)
        except (ValueError, TypeError, OverflowError):
            return False
    return False


def _feedback_item(item, *, can_retry_email=False):
    identifier = str(item['id'])
    with st.container(border=True, key=f'hn-feedback-item-{identifier}'):
        with st.container(horizontal=True, vertical_alignment='center'):
            st.badge('Chưa xem' if item.get('status') == 'new' else 'Đã xem',
                     color='orange' if item.get('status') == 'new' else 'green')
            rating = item.get('rating')
            st.badge(f'{rating}/5 · {RATINGS.get(rating, "Chưa xác định")}', color='blue', icon=':material/star:')
            st.caption(display_time(item.get('created_at')))
        st.text('Người gửi: ' + str(item.get('actor') or 'Chưa có thông tin'))
        st.caption(CATEGORIES.get(item.get('category'), 'Chủ đề khác'))
        if item.get('comment'):
            st.text(item['comment'])
        else:
            st.caption('Người dùng chỉ gửi điểm hài lòng, không kèm nội dung.')
        notification = item.get('notification_state', 'disabled')
        st.caption('Thông báo · ' + NOTIFICATIONS.get(notification, 'Chưa có trạng thái'))
        if item.get('reviewed_at'):
            st.caption('Được đánh dấu đã xem · ' + display_time(item['reviewed_at']))
            if item.get('reviewed_by'):
                st.text('Người xem: ' + str(item['reviewed_by']))
        with st.container(horizontal=True):
            target = 'reviewed' if item.get('status') == 'new' else 'new'
            if st.button('Đánh dấu đã xem' if target == 'reviewed' else 'Đưa về chưa xem',
                         key=f'feedback_mark_{identifier}', icon=':material/done_all:' if target == 'reviewed' else ':material/mark_chat_unread:'):
                try:
                    api_client.update_feedback_status(identifier, target, access_token=api_bearer_token())
                    _clear_admin_cache()
                    st.session_state._feedback_admin_notice = 'Đã cập nhật trạng thái phản hồi.'
                    st.rerun()
                except (api_client.ValuationAPIError, RuntimeError) as error:
                    st.warning(literal_text(str(error)))
            if can_retry_email and _retryable_notification(item):
                if st.button('Thử gửi thông báo email', key=f'feedback_retry_email_{identifier}', icon=':material/forward_to_inbox:'):
                    try:
                        api_client.retry_feedback_email(identifier, access_token=api_bearer_token())
                        _clear_admin_cache()
                        st.session_state._feedback_admin_notice = 'Đã yêu cầu gửi lại thông báo. Kiểm tra trạng thái của phản hồi sau khi làm mới.'
                        st.rerun()
                    except (api_client.ValuationAPIError, RuntimeError) as error:
                        st.warning(literal_text(str(error)))


def render_admin_feedback():
    if not st.session_state.get('logged_in') or st.session_state.get('role') != 'Admin':
        st.error('Chỉ quản trị viên có quyền đọc và xử lý phản hồi của người dùng.')
        return
    _style()
    admin_heading('Lắng nghe người dùng', 'Theo dõi mức độ hài lòng, đọc góp ý và ghi nhận những phản hồi đã xem.', 'TRẢI NGHIỆM NGƯỜI DÙNG')
    if notice := st.session_state.pop('_feedback_admin_notice', None):
        st.success(notice, icon=':material/check_circle:')
    with st.container(border=True, key='hn-feedback-admin-filters'):
        with st.form('feedback_admin_filter_form', border=False):
            query = st.text_input('Tìm phản hồi', key='feedback_admin_query', max_chars=200,
                                  placeholder='Tìm trong người gửi và nội dung góp ý', icon=':material/search:')
            with st.container(horizontal=True):
                rating = st.selectbox('Mức hài lòng', ['all', 1, 2, 3, 4, 5], key='feedback_admin_rating',
                                      format_func=lambda value: 'Tất cả mức điểm' if value == 'all' else f'{value}/5 · {RATINGS[value]}')
                status = st.selectbox('Trạng thái xử lý', list(STATUSES), key='feedback_admin_status', format_func=STATUSES.get)
            st.form_submit_button('Áp dụng bộ lọc', icon=':material/filter_alt:')
        with st.container(horizontal=True):
            st.button('Xóa bộ lọc', key='feedback_admin_reset', icon=':material/filter_alt_off:', on_click=_reset_admin_filters)
            st.button('Làm mới phản hồi', key='feedback_admin_refresh', icon=':material/refresh:', on_click=_clear_admin_cache)
    signature = (query, rating, status)
    if st.session_state.get('_feedback_admin_filter_signature') != signature:
        st.session_state.feedback_admin_page = 1
        st.session_state._feedback_admin_filter_signature = signature
    st.session_state.setdefault('feedback_admin_size', 10)
    st.session_state.setdefault('feedback_admin_page', 1)
    params = {'page': st.session_state.feedback_admin_page, 'page_size': st.session_state.feedback_admin_size}
    if query.strip():
        params['query'] = query.strip()
    if rating != 'all':
        params['rating'] = rating
    if status != 'all':
        params['status'] = status
    try:
        result = _admin_result(params)
    except (api_client.ValuationAPIError, RuntimeError) as error:
        st.error(literal_text(str(error)))
        return
    metrics = result.get('metrics', {})
    average = metrics.get('average_rating')
    kpis([('Tổng phản hồi', metrics.get('total', 0), 'forum', ''),
          ('Điểm hài lòng trung bình', f'{average:.1f}/5'.replace('.', ',') if isinstance(average, (int, float)) else 'Chưa có', 'star', ''),
          ('Chưa xem', metrics.get('new_count', 0), 'mark_chat_unread', ''),
          ('Cần quan tâm (1–2 điểm)', metrics.get('low_rating_count', 0), 'sentiment_dissatisfied', '')], key='hn-feedback-kpis')
    st.caption('Các chỉ số và phân bố điểm tính trên toàn bộ phản hồi. Bộ lọc áp dụng cho danh sách bên dưới.')
    with st.expander('Phân bố mức độ hài lòng', icon=':material/bar_chart:'):
        histogram = result.get('histogram', {})
        if metrics.get('total', 0):
            frame = pd.DataFrame([{'Mức điểm': f'{value}/5', 'Số phản hồi': histogram.get(str(value), 0)} for value in RATINGS])
            st.bar_chart(frame, x='Mức điểm', y='Số phản hồi', color='#216d78', height=220)
        else:
            st.caption('Biểu đồ sẽ xuất hiện khi có đánh giá đầu tiên.')
    _email_configuration(result.get('email_configuration'))
    pages = max(1, int(result.get('pages', 1)))
    if st.session_state.feedback_admin_page > pages:
        st.session_state.feedback_admin_page = 1
        _clear_admin_cache()
        st.rerun()
    with st.container(horizontal=True, vertical_alignment='bottom', key='hn-feedback-admin-pagination'):
        select_filter('Số phản hồi mỗi trang', [10, 20, 50], 'feedback_admin_size')
        select_filter('Trang phản hồi', list(range(1, pages + 1)), 'feedback_admin_page')
        st.caption(f'{result.get("total", 0)} phản hồi phù hợp · {pages} trang')
    items = result.get('items', [])
    if not items:
        if metrics.get('total', 0):
            st.info('Không có phản hồi phù hợp. Xóa bộ lọc để xem lại hộp thư.')
        else:
            st.info('Chưa có đánh giá trải nghiệm. Khi thành viên gửi phản hồi, bạn có thể đọc và xử lý tại đây.')
        return
    configuration = result.get('email_configuration') or {}
    can_retry_email = bool(configuration.get('enabled') and configuration.get('configured'))
    for item in items:
        _feedback_item(item, can_retry_email=can_retry_email)
    exported = pd.DataFrame([{'Thời gian': display_time(item.get('created_at')), 'Người gửi': item.get('actor'),
                              'Mức hài lòng': item.get('rating'), 'Chủ đề': CATEGORIES.get(item.get('category'), 'Khác'),
                              'Nội dung': item.get('comment') or '', 'Trạng thái': STATUSES.get(item.get('status'), ''),
                              'Thông báo email': NOTIFICATIONS.get(item.get('notification_state'), '')} for item in items])
    st.download_button('Tải CSV trang hiện tại', spreadsheet_safe_csv(exported), 'phan_hoi_nguoi_dung.csv',
                       mime='text/csv', key='feedback_admin_export', icon=':material/download:')
