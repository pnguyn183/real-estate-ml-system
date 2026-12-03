"""HTTP boundary for valuation; connection errors never produce local estimates."""
import os
from time import perf_counter
from urllib.parse import quote, urlencode, urlsplit, urlunsplit

import requests


class ValuationAPIError(RuntimeError):
    pass


def api_base_url():
    """Use the configured API origin/proxy prefix without duplicating /api/v1."""
    value = os.environ.get('VALUATION_API_URL', 'http://127.0.0.1:8000').strip()
    try:
        parts = urlsplit(value)
        if (parts.scheme not in {'http', 'https'} or not parts.hostname
                or parts.username is not None or parts.password is not None
                or parts.query or parts.fragment or any(char.isspace() for char in value)):
            raise ValueError('Invalid API URL')
        # Accessing port validates malformed/out-of-range port declarations.
        parts.port
    except ValueError as error:
        raise ValuationAPIError('VALUATION_API_URL chưa hợp lệ. Hãy dùng địa chỉ gốc của API '
                                '(ví dụ http://127.0.0.1:8000), không kèm tài khoản, '
                                'tham số hoặc dấu #.') from error
    path = parts.path.rstrip('/')
    if path.endswith('/api/v1'):
        path = path[:-len('/api/v1')].rstrip('/')
    return urlunsplit((parts.scheme, parts.netloc, path, '', ''))


def _error_message(response, path=''):
    status = response.status_code
    try:
        detail = response.json().get('detail')
    except (ValueError, AttributeError):
        detail = None
    if status == 401:
        return 'Phiên đăng nhập không hợp lệ hoặc đã hết hạn. Vui lòng đăng nhập lại.'
    if status == 403:
        return 'Tài khoản của bạn không có quyền thực hiện thao tác này.'
    if status == 400 and isinstance(detail, str):
        return detail
    if status == 422:
        if isinstance(detail, str) and detail.strip():
            # The API already wrote a plain Vietnamese sentence for this field.
            return detail.strip()
        if isinstance(detail, list):
            detail = "; ".join(
                str(item.get("msg", "Dữ liệu không hợp lệ")).removeprefix("Value error, ").rstrip(".")
                for item in detail if isinstance(item, dict)
            )
        return f'Dữ liệu gửi tới dịch vụ không hợp lệ: {detail or "hãy kiểm tra các trường nhập"}.'
    if status == 409:
        return str(detail or 'Email này đã được đăng ký.')
    if status == 429:
        return str(detail or 'Bạn thao tác quá nhanh. Vui lòng đợi trước khi thử lại.')
    if status == 404:
        generic = detail is None or (isinstance(detail, str) and detail.strip().casefold().rstrip('.')
                                     in {'', 'not found', '404 not found', '404: not found'})
        if generic:
            if path.split('?', 1)[0] == '/api/v1/account/settings':
                return ('Không lưu được nhu cầu gợi ý vì API hiện tại chưa có chức năng cài đặt tài khoản. '
                        'API có thể đang chạy phiên bản cũ hoặc website đang kết nối nhầm dịch vụ. '
                        'Hãy dừng và khởi động lại bằng run_local.py; nếu vẫn lỗi, kiểm tra VALUATION_API_URL.')
            return ('Không tìm thấy chức năng này trên API. API có thể đang chạy phiên bản cũ '
                    'hoặc website đang kết nối nhầm dịch vụ. Hãy khởi động lại backend '
                    'và kiểm tra VALUATION_API_URL.')
        return str(detail)
    if status == 503 and isinstance(detail, str):
        return detail
    if status >= 500:
        return 'Dịch vụ HomeNest đang gặp sự cố. Vui lòng thử lại sau.'
    return f'Dịch vụ HomeNest từ chối yêu cầu (HTTP {status}).'


def post(path, payload, access_token):
    base = api_base_url()
    if not access_token:
        raise ValuationAPIError('Không tìm thấy token đăng nhập OIDC. Vui lòng đăng nhập lại.')
    headers = {'Authorization': f'Bearer {access_token}'}
    started = perf_counter()
    try:
        response = requests.post(base + path, json=payload, headers=headers, timeout=(3, 45))
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError('API response must be a JSON object')
        result['_client_response_time_ms'] = round((perf_counter() - started) * 1000, 1)
        return result
    except requests.HTTPError as exc:
        raise ValuationAPIError(_error_message(exc.response, path)) from exc
    except (requests.ConnectionError, requests.Timeout) as exc:
        raise ValuationAPIError('Không kết nối được dịch vụ HomeNest. Vui lòng kiểm tra backend và thử lại.') from exc
    except (requests.RequestException, ValueError) as exc:
        raise ValuationAPIError('Dịch vụ HomeNest trả về dữ liệu không hợp lệ. Vui lòng thử lại.') from exc


def health():
    base = api_base_url()
    started = perf_counter()
    try:
        response = requests.get(base + '/health', timeout=(2, 4))
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError('Health response must be a JSON object')
        result['_client_response_time_ms'] = round((perf_counter() - started) * 1000, 1)
        return result
    except (requests.RequestException, ValueError) as exc:
        raise ValuationAPIError('Không thể kết nối tới trạng thái dịch vụ định giá.') from exc


def predict(subject, access_token):
    return post('/api/v1/valuations', subject, access_token)


def predict_batch(subjects, access_token):
    return post('/api/v1/valuations/batch', {'subjects': subjects}, access_token)


def micro_location_valuation(payload, access_token):
    return post('/api/v1/valuation/micro-location', payload, access_token)


def compare_micro_locations(payload, access_token):
    return post('/api/v1/valuation/compare', payload, access_token)


def micro_location_features(access_token):
    return get('/api/v1/valuation/location-features', access_token)


def integrity_summary(access_token, source='catalog'):
    return get('/api/v1/admin/duplicates/summary?' + urlencode({'source': source}), access_token)


def integrity_groups(params, access_token):
    query = urlencode({key: value for key, value in (params or {}).items() if value is not None})
    return get('/api/v1/admin/duplicates/groups' + ('?' + query if query else ''), access_token)


def integrity_group(group_id, access_token, source='catalog'):
    query = urlencode({'source': source})
    return get('/api/v1/admin/duplicates/groups/' + quote(str(group_id), safe='') + '?' + query, access_token)


def integrity_scan(payload, access_token):
    return post('/api/v1/admin/duplicates/scan', payload, access_token)


def integrity_references(access_token, source='catalog'):
    return get('/api/v1/admin/duplicates/references?' + urlencode({'source': source}), access_token)


def integrity_import_references(payload, access_token, source='catalog'):
    return post('/api/v1/admin/duplicates/references?' + urlencode({'source': source}), payload, access_token)


def integrity_clear_references(expected_revision, access_token, source='catalog'):
    return delete('/api/v1/admin/duplicates/references?' + urlencode({
        'source': source, 'expected_revision': expected_revision}), access_token)


def integrity_job(job_id, access_token):
    return get('/api/v1/admin/duplicates/jobs/' + quote(str(job_id), safe=''), access_token)


def integrity_review(group_id, payload, access_token, source='catalog'):
    query = urlencode({'source': source})
    return post('/api/v1/admin/duplicates/groups/' + quote(str(group_id), safe='') + '/review?' + query,
                payload, access_token)


def integrity_audit(params, access_token):
    query = urlencode({key: value for key, value in (params or {}).items() if value is not None})
    return get('/api/v1/admin/duplicates/audit-logs' + ('?' + query if query else ''), access_token)


def integrity_revert(action_id, payload, access_token, source='catalog'):
    query = urlencode({'source': source})
    return post('/api/v1/admin/duplicates/actions/' + quote(str(action_id), safe='') + '/revert?' + query,
                payload, access_token)


def integrity_export(access_token, source='catalog'):
    return get('/api/v1/admin/duplicates/export?' + urlencode({'source': source}), access_token)


def save_verified_micro_location_features(listing_id, payload, access_token):
    return post(f'/api/v1/admin/listings/{quote(str(listing_id), safe="")}/micro-location-features',
                payload, access_token)


def revoke_micro_location_feature(listing_id, feature, access_token):
    return delete(
        f'/api/v1/admin/listings/{quote(str(listing_id), safe="")}/micro-location-features/'
        f'{quote(str(feature), safe="")}', access_token,
    )


def register_account(email, full_name, password, *, phone, city, purpose, bio):
    """Start signup and send email OTP; this does not create an account yet."""
    return post_public('/api/v1/auth/register', {
        'email': email,
        'full_name': full_name,
        'password': password,
        'phone': phone, 'city': city, 'purpose': purpose, 'bio': bio,
    })


def verify_registration(challenge_id, code):
    return post_public('/api/v1/auth/register/verify', {'challenge_id': challenge_id, 'code': code})


def resend_registration_code(challenge_id):
    return post_public('/api/v1/auth/register/resend', {'challenge_id': challenge_id})


def login_account(email, password):
    return post_public('/api/v1/auth/login', {
        'email': email,
        'password': password,
    })


def login_with_google(id_token):
    return post_public('/api/v1/auth/google', {'id_token': id_token})


def request_password_reset(email):
    return post_public('/api/v1/auth/password-reset/request', {'email': email})


def verify_password_reset(challenge_id, code):
    return post_public('/api/v1/auth/password-reset/verify', {'challenge_id': challenge_id, 'code': code})


def confirm_password_reset(reset_token, new_password):
    return post_public('/api/v1/auth/password-reset/confirm', {
        'reset_token': reset_token, 'new_password': new_password,
    })


def create_browser_session(access_token):
    return post('/api/v1/auth/browser-session', {}, access_token)


def restore_browser_session(handle):
    return post_public('/api/v1/auth/browser-session/restore', {'browser_session': handle})


def revoke_browser_session(handle):
    return post_public('/api/v1/auth/browser-session/revoke', {'browser_session': handle})


def model_info(access_token):
    return get('/api/v1/model', access_token)


def get_account_identity(access_token):
    return get('/api/v1/auth/me', access_token)


def update_account_profile(payload, access_token):
    return post('/api/v1/auth/profile', payload, access_token)


def get_account_settings(access_token):
    return get('/api/v1/account/settings', access_token)


def update_account_settings(payload, access_token):
    return post('/api/v1/account/settings', payload, access_token)


def change_account_password(current_password, new_password, access_token):
    return post('/api/v1/account/password', {
        'current_password': current_password, 'new_password': new_password,
    }, access_token)


def revoke_account_sessions(current_password, access_token):
    return post('/api/v1/account/sessions/revoke', {
        'current_password': current_password,
    }, access_token)


def feedback_status(access_token):
    return get('/api/v1/feedback/status', access_token)


def feedback_heartbeat(access_token):
    return post('/api/v1/feedback/heartbeat', {}, access_token)


def submit_feedback(payload, access_token):
    return post('/api/v1/feedback', payload, access_token)


def snooze_feedback(access_token):
    return post('/api/v1/feedback/snooze', {}, access_token)


def admin_feedback(params=None, access_token=None):
    query = urlencode({key: value for key, value in (params or {}).items()
                       if value is not None and value != ''})
    return get('/api/v1/admin/feedback' + ('?' + query if query else ''), access_token)


def update_feedback_status(identifier, status, access_token):
    return post(f'/api/v1/admin/feedback/{quote(str(identifier), safe="")}/status', {'status': status}, access_token)


def retry_feedback_email(identifier, access_token):
    return post(f'/api/v1/admin/feedback/{quote(str(identifier), safe="")}/email-retry', {}, access_token)


def admin_list_users(access_token):
    return get('/api/v1/admin/users', access_token)


def admin_user_detail(email, access_token):
    return get(f'/api/v1/admin/users/{quote(email, safe="")}', access_token)


def admin_create_user(payload, access_token):
    return post('/api/v1/admin/users', payload, access_token)


def admin_update_user(email, payload, access_token):
    return post(f'/api/v1/admin/users/{quote(email, safe="")}/update', payload, access_token)


def admin_set_user_status(email, is_active, reason, access_token):
    return post(f'/api/v1/admin/users/{quote(email, safe="")}/status',
                {'is_active': is_active, 'reason': reason}, access_token)


def admin_reset_user_password(email, password, reason, access_token):
    return post(f'/api/v1/admin/users/{quote(email, safe="")}/password',
                {'password': password, 'reason': reason}, access_token)


def post_public(path, payload):
    base = api_base_url()
    try:
        response = requests.post(base + path, json=payload, timeout=(3, 10))
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError('API response must be a JSON object')
        return result
    except requests.HTTPError as exc:
        if path.endswith("/auth/login") and exc.response.status_code == 401:
            raise ValuationAPIError("Email hoặc mật khẩu không chính xác.") from exc
        raise ValuationAPIError(_error_message(exc.response, path)) from exc
    except (requests.ConnectionError, requests.Timeout) as exc:
        raise ValuationAPIError('Không kết nối được dịch vụ tài khoản. Hãy kiểm tra backend và thử lại.') from exc
    except (requests.RequestException, ValueError) as exc:
        raise ValuationAPIError('Dịch vụ tài khoản trả về dữ liệu không hợp lệ. Vui lòng thử lại.') from exc


def get(path, access_token):
    base = api_base_url()
    if not access_token:
        raise ValuationAPIError('Không tìm thấy token đăng nhập OIDC. Vui lòng đăng nhập lại.')
    started = perf_counter()
    try:
        response = requests.get(base + path, headers={'Authorization': f'Bearer {access_token}'},
                                timeout=(3, 8))
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError('API response must be a JSON object')
        result['_client_response_time_ms'] = round((perf_counter() - started) * 1000, 1)
        return result
    except requests.HTTPError as exc:
        raise ValuationAPIError(_error_message(exc.response, path)) from exc
    except (requests.ConnectionError, requests.Timeout) as exc:
        raise ValuationAPIError('Không kết nối được dịch vụ HomeNest. Vui lòng kiểm tra backend và thử lại.') from exc
    except (requests.RequestException, ValueError) as exc:
        raise ValuationAPIError('Dịch vụ HomeNest trả về dữ liệu không hợp lệ. Vui lòng thử lại.') from exc


def delete(path, access_token):
    base = api_base_url()
    if not access_token:
        raise ValuationAPIError('Không tìm thấy token đăng nhập OIDC. Vui lòng đăng nhập lại.')
    try:
        response = requests.delete(
            base + path, headers={'Authorization': f'Bearer {access_token}'}, timeout=(3, 8),
        )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError('API response must be a JSON object')
        return result
    except requests.HTTPError as exc:
        raise ValuationAPIError(_error_message(exc.response, path)) from exc
    except (requests.ConnectionError, requests.Timeout) as exc:
        raise ValuationAPIError('Không kết nối được dịch vụ HomeNest. Vui lòng kiểm tra backend và thử lại.') from exc
    except (requests.RequestException, ValueError) as exc:
        raise ValuationAPIError('Dịch vụ HomeNest trả về dữ liệu không hợp lệ. Vui lòng thử lại.') from exc
