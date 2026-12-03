"""Public, session-scoped password recovery with expiring single-use grants."""

import math
import re
from time import monotonic

import streamlit as st

from homenest.paths import PROJECT_ROOT
from homenest.integrations import api_client
from homenest.auth.auth_store import validate_password
from homenest.review.review_case_view import literal_text


_EMAIL = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
_GENERIC_NOTICE = 'Nếu email này có tài khoản đang hoạt động, bạn sẽ nhận được mã xác minh. Hãy kiểm tra cả thư mục thư rác.'
_SECRET_WIDGETS = ('recovery_code', 'recovery_new_password', 'recovery_password_confirm')


def clear_password_reset_state():
    """Call before rendering widgets or from a navigation callback."""
    for key in list(st.session_state):
        if key.startswith(('recovery_', '_recovery_')):
            st.session_state.pop(key, None)


def _cleanup_widgets():
    for key in st.session_state.pop('_recovery_clear_widgets', ()):
        st.session_state.pop(key, None)


def _notice(kind, message):
    st.session_state._recovery_notice = (kind, message)


def _restart(message=None):
    clear_password_reset_state()
    if message:
        _notice('warning', message)


def _back_to_login(on_login):
    clear_password_reset_state()
    on_login()


def _valid_email(value):
    return (isinstance(value, str) and len(value) <= 254 and bool(_EMAIL.fullmatch(value))
            and not any(ord(char) < 32 or ord(char) == 127 for char in value))


def _duration(response, field, maximum):
    value = response.get(field)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ValueError('Dịch vụ khôi phục trả về dữ liệu không hợp lệ. Vui lòng thử lại.')
    return min(value, maximum)


def _opaque(value):
    return isinstance(value, str) and 1 <= len(value) <= 2048 and not any(ord(char) < 32 for char in value)


def _deadline(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _flow():
    flow = st.session_state.get('_recovery_flow') or {'stage': 'email'}
    if not isinstance(flow, dict):
        _restart()
        return {'stage': 'email'}
    stage = flow.get('stage')
    if not isinstance(stage, str):
        _restart('Phiên khôi phục chưa hợp lệ. Hãy bắt đầu lại bằng email của bạn.')
        return {'stage': 'email'}
    if stage in {'email', 'complete'}:
        return flow
    required = ('challenge_id', 'challenge_deadline') if stage == 'code' else ('reset_token', 'grant_deadline')
    valid = (stage in {'code', 'password'} and _valid_email(flow.get('email'))
             and _opaque(flow.get(required[0])) and _deadline(flow.get(required[1]))
             and (stage != 'code' or _deadline(flow.get('next_resend_at'))))
    if not valid:
        _restart('Phiên khôi phục chưa hợp lệ. Hãy bắt đầu lại bằng email của bạn.')
        return {'stage': 'email'}
    if monotonic() >= flow[required[1]]:
        _restart('Mã xác minh đã hết hạn. Hãy nhập email để nhận mã mới.' if stage == 'code' else
                 'Phiên đặt lại mật khẩu đã hết hạn. Hãy xác minh email lại để tiếp tục.')
        return {'stage': 'email'}
    return flow


def _start_challenge(email, response):
    challenge = response.get('challenge_id')
    if not _opaque(challenge):
        raise ValueError('Dịch vụ khôi phục trả về dữ liệu không hợp lệ. Vui lòng thử lại.')
    lifetime = _duration(response, 'expires_in', 600)
    retry = _duration(response, 'retry_after', 3600)
    now = monotonic()
    st.session_state._recovery_flow = {
        'stage': 'code', 'email': email, 'challenge_id': challenge,
        'challenge_deadline': now + lifetime, 'next_resend_at': now + retry,
    }
    st.session_state._recovery_clear_widgets = ('recovery_email', *_SECRET_WIDGETS)
    st.session_state.pop('_recovery_notice', None)


def _masked_email(email):
    local, domain = email.rsplit('@', 1)
    return local[:1] + '***@' + domain


def _stepper(stage):
    active = {'email': 0, 'code': 1, 'password': 2, 'complete': 3}[stage]
    items = []
    for index, label in enumerate(('Email', 'Xác minh', 'Mật khẩu')):
        state = 'done' if index < active else 'current' if index == active else 'waiting'
        items.append(f'<li class="{state}"><span>{index + 1:02}</span><strong>{label}</strong></li>')
    st.html('<ol class="hn-recovery-steps" aria-label="Các bước khôi phục tài khoản">' + ''.join(items) + '</ol>')


@st.fragment(run_every='1s')
def _expiry_controls():
    flow = st.session_state.get('_recovery_flow', {})
    stage = flow.get('stage')
    if stage not in {'code', 'password'}:
        return
    key = 'challenge_deadline' if stage == 'code' else 'grant_deadline'
    remaining = max(0, math.ceil(flow[key] - monotonic()))
    if remaining <= 0:
        _restart('Mã xác minh đã hết hạn. Hãy nhập email để nhận mã mới.' if stage == 'code' else
                 'Phiên đặt lại mật khẩu đã hết hạn. Hãy xác minh email lại để tiếp tục.')
        st.rerun(scope='app')
    minutes, seconds = divmod(remaining, 60)
    st.caption(f'{"Mã xác minh" if stage == "code" else "Phiên đặt lại mật khẩu"} còn hiệu lực {minutes:02}:{seconds:02}.')
    if stage != 'code':
        return
    cooldown = max(0, math.ceil(flow.get('next_resend_at', 0) - monotonic()))
    if st.button('Gửi lại mã xác minh', key='recovery_resend', icon=':material/refresh:', disabled=cooldown > 0):
        # Recheck locally as well as relying on the API's request cooldown.
        if monotonic() < flow.get('next_resend_at', 0):
            return
        try:
            with st.spinner('Đang yêu cầu mã xác minh mới…'):
                response = api_client.request_password_reset(flow['email'])
            _start_challenge(flow['email'], response)
            st.rerun(scope='app')
        except (api_client.ValuationAPIError, ValueError) as error:
            _notice('error', str(error))
            st.rerun(scope='app')
    if cooldown:
        st.caption(f'Có thể yêu cầu mã mới sau {cooldown} giây.')


def _request_form():
    st.subheader('Nhập email tài khoản', anchor=False)
    st.write('Nhập email bạn đã dùng để đăng ký HomeNest. Bạn sẽ xác minh email trước khi tạo mật khẩu mới.')
    with st.form('recovery_email_form', border=False):
        email = st.text_input('Email đã đăng ký', key='recovery_email', max_chars=254,
                              placeholder='tenban@example.com', autocomplete='email')
        submitted = st.form_submit_button('Nhận mã xác minh', key='recovery_request', type='primary', icon=':material/mail:')
    if submitted:
        email = email.strip().casefold() if isinstance(email, str) else ''
        if not _valid_email(email):
            st.error('Vui lòng nhập địa chỉ email hợp lệ.')
            return
        try:
            with st.spinner('Đang tiếp nhận yêu cầu khôi phục…'):
                response = api_client.request_password_reset(email)
            _start_challenge(email, response)
            st.rerun()
        except (api_client.ValuationAPIError, ValueError) as error:
            st.error(literal_text(str(error)))


def _code_form(flow):
    st.subheader('Xác minh quyền truy cập email', anchor=False)
    st.info(_GENERIC_NOTICE, icon=':material/mark_email_unread:')
    st.text('Email đã nhập: ' + _masked_email(flow['email']))
    with st.form('recovery_code_form', border=False):
        code = st.text_input('Mã xác minh gồm 6 chữ số', key='recovery_code', max_chars=6,
                             type='password', placeholder='Nhập mã trong email', autocomplete='one-time-code')
        submitted = st.form_submit_button('Xác minh mã', key='recovery_verify', type='primary', icon=':material/verified_user:')
    if submitted:
        if not isinstance(code, str) or re.fullmatch(r'[0-9]{6}', code) is None:
            st.error('Mã xác minh cần gồm đúng 6 chữ số.')
        elif monotonic() >= flow['challenge_deadline']:
            _restart('Mã xác minh đã hết hạn. Hãy nhập email để nhận mã mới.')
            st.rerun()
        else:
            try:
                with st.spinner('Đang xác minh mã…'):
                    response = api_client.verify_password_reset(flow['challenge_id'], code)
                token = response.get('reset_token')
                if not _opaque(token):
                    raise ValueError('Dịch vụ khôi phục trả về dữ liệu không hợp lệ. Vui lòng yêu cầu mã mới.')
                lifetime = _duration(response, 'expires_in', 600)
                st.session_state._recovery_flow = {
                    'stage': 'password', 'email': flow['email'], 'reset_token': token,
                    'grant_deadline': monotonic() + lifetime,
                }
                st.session_state._recovery_clear_widgets = _SECRET_WIDGETS
                st.rerun()
            except (api_client.ValuationAPIError, ValueError) as error:
                st.session_state._recovery_clear_widgets = ('recovery_code',)
                _notice('error', str(error))
                st.rerun()
    _expiry_controls()
    st.caption('Mỗi mã có tối đa 5 lần thử. Khi nhận mã mới, mã cũ sẽ hết hiệu lực.')
    st.button('Dùng email khác', key='recovery_change_email', on_click=_restart, icon=':material/edit:')


def _password_form(flow):
    st.subheader('Tạo mật khẩu mới', anchor=False)
    st.success('Email đã được xác minh. Bạn có thể đặt mật khẩu mới.', icon=':material/check_circle:')
    st.caption('Dùng từ 12 đến 128 ký tự, không có dấu cách ở đầu hoặc cuối.')
    with st.form('recovery_password_form', border=False):
        password = st.text_input('Mật khẩu mới', key='recovery_new_password', type='password',
                                 max_chars=128, autocomplete='new-password')
        confirmation = st.text_input('Nhập lại mật khẩu mới', key='recovery_password_confirm', type='password',
                                     max_chars=128, autocomplete='new-password')
        submitted = st.form_submit_button('Lưu mật khẩu mới', key='recovery_confirm', type='primary', icon=':material/lock_reset:')
    if submitted:
        if not isinstance(password, str) or not isinstance(confirmation, str) or password != confirmation:
            st.error('Hai mật khẩu không trùng khớp. Hãy kiểm tra và nhập lại.')
        else:
            try:
                validate_password(password)
            except ValueError as error:
                st.error(literal_text(str(error)))
            else:
                if monotonic() >= flow['grant_deadline']:
                    _restart('Phiên đặt lại mật khẩu đã hết hạn. Hãy xác minh email lại để tiếp tục.')
                    st.rerun()
                try:
                    with st.spinner('Đang cập nhật mật khẩu…'):
                        api_client.confirm_password_reset(flow['reset_token'], password)
                    st.session_state._recovery_flow = {'stage': 'complete'}
                    st.session_state._recovery_clear_widgets = ('recovery_email', *_SECRET_WIDGETS)
                    st.rerun()
                except (api_client.ValuationAPIError, ValueError) as error:
                    st.session_state._recovery_clear_widgets = _SECRET_WIDGETS
                    _notice('error', str(error))
                    st.rerun()
    _expiry_controls()
    st.button('Bắt đầu lại bằng email', key='recovery_change_email', on_click=_restart, icon=':material/refresh:')


def render_password_reset(*, on_login):
    _cleanup_widgets()
    flow = _flow()
    st.html('<style>' + (PROJECT_ROOT / 'assets/password_reset.css').read_text(encoding='utf-8') + '</style>')
    with st.container(key='hn-password-reset'):
        st.caption('HOMENEST / KHÔI PHỤC TÀI KHOẢN')
        _stepper(flow['stage'])
        if notice := st.session_state.pop('_recovery_notice', None):
            kind, message = notice
            getattr(st, kind)(literal_text(message))
        if flow['stage'] == 'email':
            _request_form()
        elif flow['stage'] == 'code':
            _code_form(flow)
        elif flow['stage'] == 'password':
            _password_form(flow)
        else:
            st.subheader('Mật khẩu đã được cập nhật', anchor=False)
            st.success('Tất cả phiên đăng nhập trước đó đã được thu hồi.', icon=':material/verified_user:')
            st.write('Bạn hãy đăng nhập lại bằng email và mật khẩu mới để tiếp tục sử dụng HomeNest.')
        st.button('Quay lại đăng nhập', key='recovery_back_login', icon=':material/arrow_back:',
                  type='primary' if flow['stage'] == 'complete' else 'tertiary',
                  on_click=_back_to_login, args=(on_login,))
