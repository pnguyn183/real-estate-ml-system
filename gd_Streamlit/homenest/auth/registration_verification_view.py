"""Two-step public signup; credentials become usable only after email OTP."""

import math
import re
from time import monotonic

import streamlit as st

from homenest.integrations import api_client
from homenest.auth.auth_store import validate_registration
from homenest.auth.registration_profile import PURPOSE_LABELS, validate_registration_profile
from homenest.review.review_case_view import literal_text


_PROFILE_WIDGETS = ('register_full_name', 'register_email', 'register_phone',
                    'register_city', 'register_purpose', 'register_bio')
_SECRET_WIDGETS = ('register_password', 'register_password_confirm', 'register_code')
_INVALID_RESPONSE = 'Dịch vụ xác thực trả về dữ liệu không hợp lệ. Vui lòng thử lại.'


def clear_registration_state():
    """Clear from a navigation callback, or before rendering any auth widgets."""
    for key in list(st.session_state):
        if key.startswith(('register_', '_registration_')):
            st.session_state.pop(key, None)


def _cleanup_widgets():
    for key in st.session_state.pop('_registration_clear_widgets', ()):
        st.session_state.pop(key, None)


def _notice(kind, message):
    st.session_state._registration_notice = (kind, message)


def _restart(message=None):
    draft = st.session_state.get('_registration_draft')
    clear_registration_state()
    if isinstance(draft, dict):
        st.session_state._registration_draft = draft
    if message:
        _notice('warning', message)


def _finite(value):
    return type(value) in {int, float} and math.isfinite(value)


def _flow():
    flow = st.session_state.get('_registration_flow')
    if flow is None:
        return {'stage': 'profile'}
    valid = (isinstance(flow, dict) and flow.get('stage') == 'code'
             and isinstance(flow.get('email'), str)
             and isinstance(flow.get('challenge_id'), str)
             and 1 <= len(flow['challenge_id']) <= 2048
             and _finite(flow.get('challenge_deadline'))
             and _finite(flow.get('next_resend_at')))
    if not valid:
        _restart('Phiên đăng ký không hợp lệ. Vui lòng nhập lại hồ sơ.')
        return {'stage': 'profile'}
    if monotonic() >= flow['challenge_deadline']:
        _restart('Mã xác nhận đã hết hạn. Vui lòng nhập lại mật khẩu để yêu cầu mã mới.')
        return {'stage': 'profile'}
    return flow


def _start_challenge(email, response):
    if not isinstance(response, dict):
        raise ValueError(_INVALID_RESPONSE)
    challenge = response.get('challenge_id')
    lifetime = response.get('expires_in')
    cooldown = response.get('resend_after')
    if (not isinstance(challenge, str) or not 1 <= len(challenge) <= 2048
            or any(ord(char) < 32 for char in challenge)
            or not _finite(lifetime) or not 0 < lifetime <= 600
            or not _finite(cooldown) or not 0 < cooldown <= 3600):
        raise ValueError(_INVALID_RESPONSE)
    now = monotonic()
    st.session_state._registration_flow = {
        'stage': 'code', 'email': email, 'challenge_id': challenge,
        'challenge_deadline': now + lifetime, 'next_resend_at': now + cooldown,
    }
    # Delete secret widget values at the start of the following run. Never
    # copy the password or the OTP into the flow or the non-secret draft.
    st.session_state._registration_clear_widgets = _SECRET_WIDGETS


def _profile_form():
    draft = st.session_state.get('_registration_draft', {})
    if isinstance(draft, dict):
        for key in _PROFILE_WIDGETS:
            if key in draft:
                st.session_state.setdefault(key, draft[key])
    with st.form('register_form', border=False):
        st.caption('Điền đầy đủ hồ sơ. Tài khoản chỉ được tạo sau khi xác thực email bằng mã 6 chữ số.')
        full_name = st.text_input('Họ và tên', max_chars=120, key='register_full_name', autocomplete='name')
        email = st.text_input('Email', max_chars=254, key='register_email', autocomplete='email')
        phone = st.text_input('Số điện thoại', max_chars=30, key='register_phone',
                              placeholder='0912345678 hoặc +84912345678')
        city = st.text_input('Tỉnh/thành phố', max_chars=120, key='register_city',
                             placeholder='Ví dụ: Thành phố Hồ Chí Minh')
        purpose = st.selectbox('Nhu cầu sử dụng', list(PURPOSE_LABELS), format_func=PURPOSE_LABELS.get,
                               index=None, placeholder='Chọn nhu cầu của bạn', key='register_purpose')
        bio = st.text_area('Giới thiệu ngắn', max_chars=2000, height=100, key='register_bio',
                           placeholder='Giới thiệu nhu cầu, khu vực quan tâm hoặc mục tiêu của bạn (ít nhất 10 ký tự).')
        password = st.text_input('Mật khẩu', type='password', max_chars=128,
                                 help='Dùng từ 12 đến 128 ký tự.', key='register_password', autocomplete='new-password')
        confirmation = st.text_input('Nhập lại mật khẩu', type='password', max_chars=128,
                                     key='register_password_confirm', autocomplete='new-password')
        submitted = st.form_submit_button('Gửi mã xác nhận', icon=':material/mail:',
                                          type='primary', width='stretch', key='register_submit')
    if not submitted:
        return
    if not isinstance(password, str) or password != confirmation:
        st.error('Hai mật khẩu không trùng khớp.')
        return
    try:
        if not isinstance(email, str) or not isinstance(full_name, str):
            raise ValueError('Họ tên và email phải là văn bản.')
        normalized_email, name = validate_registration(email, full_name, password)
        profile = validate_registration_profile(phone=phone, city=city, purpose=purpose, bio=bio)
        with st.spinner('Đang gửi mã xác nhận email…'):
            response = api_client.register_account(normalized_email, name, password, **profile)
        _start_challenge(normalized_email, response)
    except (api_client.ValuationAPIError, ValueError) as error:
        st.error(literal_text(str(error)))
        return
    st.session_state._registration_draft = dict(zip(_PROFILE_WIDGETS, (
        name, normalized_email, profile['phone'], profile['city'], profile['purpose'], profile['bio'],
    )))
    st.rerun()


@st.fragment(run_every='1s')
def _expiry_controls():
    flow = st.session_state.get('_registration_flow', {})
    if flow.get('stage') != 'code':
        return
    remaining = max(0, math.ceil(flow['challenge_deadline'] - monotonic()))
    if remaining <= 0:
        _restart('Mã xác nhận đã hết hạn. Vui lòng nhập lại mật khẩu để yêu cầu mã mới.')
        st.rerun(scope='app')
    minutes, seconds = divmod(remaining, 60)
    st.caption(f'Mã xác nhận còn hiệu lực {minutes:02}:{seconds:02}.')
    cooldown = max(0, math.ceil(flow['next_resend_at'] - monotonic()))
    if st.button('Gửi lại mã xác nhận', key='register_resend', icon=':material/refresh:', disabled=cooldown > 0):
        if monotonic() < flow['next_resend_at']:
            return
        try:
            with st.spinner('Đang gửi mã xác nhận mới…'):
                response = api_client.resend_registration_code(flow['challenge_id'])
            _start_challenge(flow['email'], response)
            _notice('success', 'Đã gửi yêu cầu mã mới. Hãy kiểm tra email và dùng mã mới nhất.')
        except (api_client.ValuationAPIError, ValueError) as error:
            _notice('error', str(error))
        st.rerun(scope='app')
    if cooldown:
        st.caption(f'Có thể gửi lại mã sau {cooldown} giây.')


def _code_form(flow, on_registered):
    st.subheader('Xác nhận email của bạn', anchor=False)
    local, _, domain = flow['email'].rpartition('@')
    st.text('Email nhận mã: ' + local[:1] + '***@' + domain)
    st.info('HomeNest đã tiếp nhận yêu cầu gửi mã xác nhận gồm 6 chữ số tới email bạn đăng ký. '
            'Hãy kiểm tra cả thư mục thư rác. Tài khoản chưa được tạo cho đến khi mã được xác nhận.',
            icon=':material/mark_email_unread:')
    with st.form('register_code_form', border=False):
        code = st.text_input('Mã xác nhận gồm 6 chữ số', key='register_code', max_chars=6,
                             type='password', placeholder='Nhập mã trong email', autocomplete='one-time-code')
        submitted = st.form_submit_button('Xác nhận và tạo tài khoản', key='register_verify',
                                          type='primary', width='stretch', icon=':material/verified_user:')
    if submitted:
        if not isinstance(code, str) or re.fullmatch(r'[0-9]{6}', code) is None:
            st.error('Mã xác nhận cần gồm đúng 6 chữ số.')
        elif monotonic() >= flow['challenge_deadline']:
            _restart('Mã xác nhận đã hết hạn. Vui lòng nhập lại mật khẩu để yêu cầu mã mới.')
            st.rerun()
        else:
            try:
                with st.spinner('Đang xác nhận email và tạo tài khoản…'):
                    account = api_client.verify_registration(flow['challenge_id'], code)
                if (not isinstance(account, dict) or account.get('role') != 'User'
                        or account.get('email') != flow['email'] or not account.get('access_token')):
                    raise ValueError(_INVALID_RESPONSE)
            except (api_client.ValuationAPIError, ValueError) as error:
                st.session_state._registration_clear_widgets = ('register_code',)
                _notice('error', str(error))
                st.rerun()
            else:
                clear_registration_state()
                on_registered(account)
                return
    _expiry_controls()
    st.caption('Mã có hiệu lực tối đa 10 phút và tối đa 5 lần thử. Mã cũ hết hiệu lực sau khi gửi lại.')
    st.button('Sửa hồ sơ hoặc dùng email khác', key='register_edit', icon=':material/edit:', on_click=_restart)


def render_registration(*, on_registered):
    _cleanup_widgets()
    flow = _flow()
    active = flow['stage'] == 'code'
    with st.container(key='hn-registration-verification'):
        st.caption('BƯỚC 2/2 · XÁC THỰC EMAIL' if active else 'BƯỚC 1/2 · HỒ SƠ TÀI KHOẢN')
        st.progress(0.5 if active else 0.0, text='Hồ sơ → Xác thực email → Hoàn tất')
        if notice := st.session_state.pop('_registration_notice', None):
            kind, message = notice
            getattr(st, kind)(literal_text(message))
        if active:
            _code_form(flow, on_registered)
        else:
            _profile_form()
