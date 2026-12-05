"""Use the existing HomeNest HTTP client and session; no additional auth system."""
import requests

from homenest.integrations import api_client
from homenest.auth.session_auth import api_bearer_token

BASE = '/api/v1/customer'


def get(path):
    return api_client.get(BASE + path, api_bearer_token())


def post(path, payload=None):
    return api_client.post(BASE + path, payload or {}, api_bearer_token())


def delete(path):
    return api_client.delete(BASE + path, api_bearer_token())


def pdf(identifier):
    path = BASE + f'/valuations/{identifier}/pdf'
    try:
        response = requests.get(api_client.api_base_url() + path,
            headers={'Authorization': 'Bearer ' + api_bearer_token()}, timeout=(3, 20))
        response.raise_for_status()
        if not response.headers.get('content-type', '').startswith('application/pdf'):
            raise api_client.ValuationAPIError('Dịch vụ chưa trả về báo cáo PDF hợp lệ.')
        return response.content
    except requests.HTTPError as error:
        raise api_client.ValuationAPIError(api_client._error_message(error.response, path)) from error
    except (requests.ConnectionError, requests.Timeout) as error:
        raise api_client.ValuationAPIError('Chưa tải được báo cáo. Vui lòng thử lại.') from error
    except requests.RequestException as error:
        raise api_client.ValuationAPIError('Dịch vụ báo cáo chưa sẵn sàng.') from error
