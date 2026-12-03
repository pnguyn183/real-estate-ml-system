"""A stale/wrong API must not turn a preferences save into a misleading account error."""

import json
import os
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from fastapi import FastAPI
from fastapi.testclient import TestClient
import requests

from homenest.integrations import api_client


def http_response(status, payload=None, *, text=None, url='http://backend.test/api/v1/account/settings'):
    response = requests.Response()
    response.status_code = status
    response.url = url
    response._content = (text if text is not None else json.dumps(payload)).encode('utf-8')
    response.headers['Content-Type'] = 'text/html' if text is not None else 'application/json'
    return response


class MissingAPIRouteTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {'VALUATION_API_URL': 'http://old-api.test'})
        environment.start()
        self.addCleanup(environment.stop)
        self.old_app = FastAPI()

        @self.old_app.get('/health')
        def healthy_old_api():
            return {'status': 'ok'}

        self.client = TestClient(self.old_app)
        self.addCleanup(self.client.close)

    def transport(self, method):
        def send(url, **kwargs):
            path = urlsplit(url).path
            response = self.client.request(method, path, json=kwargs.get('json'), headers=kwargs.get('headers'))
            return http_response(response.status_code, response.json(), url=url)
        return send

    def test_old_api_can_be_healthy_but_cannot_save_settings_and_reports_the_correct_diagnosis(self):
        self.assertEqual(self.client.get('/health').status_code, 200)
        self.assertEqual(self.client.post('/api/v1/account/settings', json={}).json(), {'detail': 'Not Found'})
        with patch.object(api_client.requests, 'post', side_effect=self.transport('POST')) as send:
            with self.assertRaises(api_client.ValuationAPIError) as raised:
                api_client.update_account_settings({'recommendation_preferences': {'district': 'Quận 7'}}, 'private-token')
        message = str(raised.exception)
        self.assertIn('Không lưu được nhu cầu gợi ý', message)
        self.assertIn('API', message)
        self.assertIn('phiên bản cũ', message)
        self.assertIn('khởi động lại', message)
        self.assertIn('run_local.py', message)
        self.assertIn('VALUATION_API_URL', message)
        self.assertNotIn('Not Found', message)
        self.assertNotIn('Không tìm thấy tài khoản người dùng', message)
        self.assertNotIn('private-token', message)
        self.assertEqual(raised.exception.__cause__.response.status_code, 404)
        send.assert_called_once()

    def test_get_and_public_post_route_errors_also_receive_the_missing_function_diagnosis(self):
        for method, operation in (
            ('get', lambda: api_client.get_account_settings('private-token')),
            ('post', lambda: api_client.login_account('member@example.test', 'Private-Password-123')),
        ):
            with self.subTest(method=method), patch.object(api_client.requests, method,
                    side_effect=self.transport(method.upper())) as send:
                with self.assertRaises(api_client.ValuationAPIError) as raised:
                    operation()
                self.assertIn('API', str(raised.exception))
                self.assertIn('VALUATION_API_URL', str(raised.exception))
                self.assertNotIn('Not Found', str(raised.exception))
                self.assertNotIn('Private-Password-123', str(raised.exception))
                send.assert_called_once()

    def test_plain_or_html_proxy_404_does_not_claim_a_missing_user_account(self):
        for response in (http_response(404, {}), http_response(404, {'detail': ''}),
                         http_response(404, {'detail': '404: Not Found'}),
                         http_response(404, text='<html><body>404 Not Found</body></html>')):
            with self.subTest(body=response.text[:40]):
                message = api_client._error_message(response, '/api/v1/account/settings')
                self.assertIn('Không lưu được nhu cầu gợi ý', message)
                self.assertIn('khởi động lại', message)

    def test_specific_resource_not_found_is_preserved_instead_of_becoming_a_version_error(self):
        detail = 'Không tìm thấy tài khoản User này.'
        response = http_response(404, {'detail': detail})
        self.assertEqual(api_client._error_message(response, '/api/v1/admin/users/missing@example.test'), detail)
        self.assertEqual(api_client._error_message(response), detail)


class APIBaseURLTests(unittest.TestCase):
    def test_default_base_and_supported_proxy_prefixes_are_not_duplicated(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(api_client.api_base_url(), 'http://127.0.0.1:8000')
        for configured, expected in (
            (' http://127.0.0.1:8000/ ', 'http://127.0.0.1:8000'),
            ('http://127.0.0.1:8000/api/v1/', 'http://127.0.0.1:8000'),
            ('https://example.test/homenest/api/v1/', 'https://example.test/homenest'),
            ('https://example.test/homenest/', 'https://example.test/homenest'),
            ('https://example.test/api/v10', 'https://example.test/api/v10'),
        ):
            with self.subTest(configured=configured), patch.dict(os.environ, {'VALUATION_API_URL': configured}):
                self.assertEqual(api_client.api_base_url(), expected)

    def test_all_transports_share_the_same_normalized_base(self):
        response = http_response(200, {'status': 'ok'})
        with patch.dict(os.environ, {'VALUATION_API_URL': 'https://example.test/homenest/api/v1/'}), \
                patch.object(api_client.requests, 'get', return_value=response) as get, \
                patch.object(api_client.requests, 'post', return_value=response) as post:
            api_client.get_account_settings('private-token')
            api_client.health()
            api_client.update_account_settings({'full_name': 'Member'}, 'private-token')
            api_client.login_account('member@example.test', 'Private-Password-123')
        self.assertEqual([call.args[0] for call in get.call_args_list], [
            'https://example.test/homenest/api/v1/account/settings',
            'https://example.test/homenest/health',
        ])
        self.assertEqual([call.args[0] for call in post.call_args_list], [
            'https://example.test/homenest/api/v1/account/settings',
            'https://example.test/homenest/api/v1/auth/login',
        ])

    def test_invalid_config_does_not_send_credentials_or_echo_the_config(self):
        for value in ('', 'backend.test', 'ftp://example.test', 'http://example.test:99999',
                      'http://Private-User:Private-Password@example.test',
                      'http://example.test?secret=Private-Query', 'http://example.test/#Private-Fragment',
                      'http://example.test/bad path'):
            with self.subTest(config=value), patch.dict(os.environ, {'VALUATION_API_URL': value}), \
                    patch.object(api_client.requests, 'post') as send:
                with self.assertRaises(api_client.ValuationAPIError) as raised:
                    api_client.update_account_settings({'full_name': 'Member'}, 'private-token')
                self.assertIn('VALUATION_API_URL', str(raised.exception))
                self.assertNotIn('Private-', str(raised.exception))
                self.assertNotIn('private-token', str(raised.exception))
                send.assert_not_called()


if __name__ == '__main__':
    unittest.main()
