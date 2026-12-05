"""HTTP client for the authenticated ML prediction service."""

import os
from urllib.parse import quote, urlsplit

import requests


class MLPredictionAPIError(RuntimeError):
    def __init__(self, message, status_code=None):
        self.status_code = status_code
        super().__init__(message)


def api_base_url():
    value = os.environ.get('ML_PREDICTION_API_URL', 'http://127.0.0.1:8010').strip()
    try:
        parts = urlsplit(value)
        if (parts.scheme not in {'http', 'https'} or not parts.hostname
                or parts.username or parts.password or parts.path not in {'', '/'}
                or parts.query or parts.fragment):
            raise ValueError('invalid URL')
        parts.port
    except ValueError as error:
        raise MLPredictionAPIError(
            'Địa chỉ API mô hình ML chưa hợp lệ. Hãy dùng URL gốc như http://127.0.0.1:8010.'
        ) from error
    return value.rstrip('/')


def _request(method, path, *, token=None, payload=None):
    headers = {'Accept': 'application/json'}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    try:
        response = requests.request(method, api_base_url() + path, json=payload,
                                    headers=headers, timeout=(3, 20), allow_redirects=False)
    except requests.RequestException as error:
        raise MLPredictionAPIError(
            'Chưa kết nối được dịch vụ dự đoán ML. Kiểm tra API và ML_PREDICTION_API_URL.'
        ) from error
    if not response.ok:
        messages = {
            400: 'Mô hình ML không thể xử lý thông tin bất động sản này. Hãy kiểm tra dữ liệu đầu vào.',
            401: 'Thông tin đăng nhập ML không đúng hoặc phiên đã hết hạn.',
            403: 'Tài khoản ML chưa có quyền thực hiện thao tác này hoặc đã bị vô hiệu hóa.',
            409: 'Email này đã có tài khoản ML.',
            422: 'Thông tin chưa hợp lệ. Hãy kiểm tra email, mật khẩu và dữ liệu bất động sản.',
            429: 'Đã có quá nhiều lần đăng nhập. Vui lòng thử lại sau.',
            503: 'Mô hình ML chưa sẵn sàng. Hãy thử lại sau khi có artifact hợp lệ.',
        }
        message = messages.get(response.status_code, 'Dịch vụ ML đang gặp lỗi. Vui lòng thử lại sau.')
        raise MLPredictionAPIError(message, response.status_code)
    try:
        return response.json()
    except ValueError as error:
        raise MLPredictionAPIError('Dịch vụ ML trả về dữ liệu không hợp lệ.') from error


def _mapping(response):
    if not isinstance(response, dict):
        raise MLPredictionAPIError('Dịch vụ ML trả về dữ liệu không hợp lệ.')
    return response


def health():
    return _mapping(_request('GET', '/health'))


def ready():
    return _mapping(_request('GET', '/ready'))


def register_account(email, password, full_name=''):
    return _mapping(_request('POST', '/auth/register',
                             payload={'email': email, 'password': password, 'full_name': full_name}))


def login_account(email, password):
    return _mapping(_request('POST', '/auth/login',
                             payload={'email': email, 'password': password}))


def current_user(token):
    return _mapping(_request('GET', '/auth/me', token=token))


def predict_price(features, token):
    return _mapping(_request('POST', '/predict', token=token, payload=features))


def model_info(token):
    return _mapping(_request('GET', '/model/info', token=token))


def list_users(token):
    response = _request('GET', '/auth/users', token=token)
    if not isinstance(response, list) or any(not isinstance(user, dict) for user in response):
        raise MLPredictionAPIError('Danh sách tài khoản ML trả về không hợp lệ.')
    return response


def update_user_role(user_id, role, token):
    path = '/auth/users/' + quote(str(user_id), safe='')
    return _mapping(_request('PATCH', path + '/role', token=token, payload={'role': role}))


def update_user_status(user_id, is_active, token):
    path = '/auth/users/' + quote(str(user_id), safe='')
    return _mapping(_request('PATCH', path + '/status', token=token,
                             payload={'is_active': bool(is_active)}))
