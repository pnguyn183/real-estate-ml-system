"""A stale settings API must preserve the member's draft and explain recovery."""

from copy import deepcopy
import os
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import requests

from homenest.integrations import api_client
from homenest.data import storage
from tests import test_app as app_suite


class RecommendationMissingAPITests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {'VALUATION_API_URL': 'http://127.0.0.1:8000'})
        environment.start()
        self.addCleanup(environment.stop)
        self.fixture = app_suite.AppInteractionTests(methodName='runTest')
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.app = self.fixture.app
        self.email = self.fixture.accounts['alice'][0]
        self.initial_preferences = {
            'address': '12 Đường mẫu, Quận 7, TP.HCM', 'district': 'Quận 7',
            'latitude': 10.734, 'longitude': 106.719, 'radius_km': 3,
            'property_types': ['Căn hộ'], 'budget_min': None,
            'budget_max': 4_000_000_000, 'transaction': 'auto',
        }
        profiles = storage.load_users()
        profiles[self.email].update(city='TP.HCM', purpose='buy', phone='0912345678',
                                    favorites=[1, 4], recommendation_preferences=deepcopy(self.initial_preferences))
        storage.save_users(profiles)

    def test_missing_settings_route_preserves_draft_and_retry_saves_after_backend_upgrade(self):
        # Keep real in-process login, identity checks and every other API route;
        # only simulate the one route an older backend version does not expose.
        healthy_post = api_client.requests.post.side_effect
        failed_settings_requests = []
        healthy_paths = []

        def old_backend(url, **kwargs):
            path = urlsplit(url).path
            if path != '/api/v1/account/settings':
                healthy_paths.append(path)
                return healthy_post(url, **kwargs)
            failed_settings_requests.append(deepcopy(kwargs['json']))
            response = requests.Response()
            response.status_code = 404
            response._content = b'{"detail":"Not Found"}'
            response.headers['Content-Type'] = 'application/json'
            response.url = url
            response.request = requests.Request('POST', url).prepare()
            return response

        before_users = deepcopy(storage.load_users())
        before_bytes = storage.USERS_FILE.read_bytes()
        before_catalog = storage.DATA_FILE.read_bytes()
        with patch.object(api_client.requests, 'post', side_effect=old_backend):
            self.fixture.login('alice')
            self.fixture.navigate('recommendations')
            self.app.button(key='personal_recommendations_preferences').click().run()
            self.fixture.assert_no_exception()
            self.assertEqual(self.app.session_state.view, 'account')
            self.assertEqual(self.app.session_state.account_tabs, 'Tùy chọn')
            self.app.text_input(key='rec_pref_address').set_value('99 Đường mới').run()
            self.app.text_input(key='rec_pref_district').set_value('Quận 1').run()
            self.app.selectbox(key='rec_pref_transaction').select('rent')
            self.app.multiselect(key='rec_pref_types').set_value(['Căn hộ', 'Nhà phố'])
            self.app.number_input(key='rec_pref_budget_min').set_value(5_000_000.0)
            self.app.number_input(key='rec_pref_budget_max').set_value(20_000_000.0)
            self.app.number_input(key='rec_pref_radius').set_value(5.0)
            self.app.button(key='rec_pref_save').click().run()
            self.fixture.assert_no_exception()

            self.assertTrue(self.app.session_state.logged_in)
            self.assertIn('/api/v1/auth/login', healthy_paths)
            self.assertEqual(len(failed_settings_requests), 1, 'Do not retry or bypass a missing authenticated API.')
            error = '\n'.join(item.value for item in self.app.error)
            self.assertIn('API', error)
            self.assertIn('khởi động lại', error)
            self.assertNotEqual(error.strip(), 'Not Found')
            self.assertEqual(storage.USERS_FILE.read_bytes(), before_bytes)
            self.assertEqual(storage.load_users(), before_users)
            self.assertEqual(storage.DATA_FILE.read_bytes(), before_catalog)
            self.assertEqual(self.app.text_input(key='rec_pref_address').value, '99 Đường mới')
            self.assertEqual(self.app.text_input(key='rec_pref_district').value, 'Quận 1')
            self.assertEqual(self.app.selectbox(key='rec_pref_transaction').value, 'rent')
            self.assertEqual(self.app.multiselect(key='rec_pref_types').value, ['Căn hộ', 'Nhà phố'])
            self.assertEqual(self.app.number_input(key='rec_pref_budget_min').value, 5_000_000)
            self.assertEqual(self.app.number_input(key='rec_pref_budget_max').value, 20_000_000)
            self.assertEqual(self.app.number_input(key='rec_pref_radius').value, 5)
            self.assertIsNone(self.app.session_state['_rec_pref_point'])
            self.assertFalse(any('Đã lưu khu vực' in item.value for item in self.app.success))
            self.assertEqual(api_client.get_account_identity(self.app.session_state.auth_token)['user']['email'], self.email)

        # The settings API now exists again. The retained draft can be saved
        # directly, without logging out, re-entering fields or changing routes.
        self.app.button(key='rec_pref_save').click().run()
        self.fixture.assert_no_exception()
        self.assertEqual(list(self.app.error), [])
        self.assertTrue(any('Đã lưu khu vực và nhu cầu gợi ý.' in item.value for item in self.app.success))
        expected = {
            'address': '99 Đường mới', 'district': 'Quận 1', 'latitude': None, 'longitude': None,
            'radius_km': 5.0, 'property_types': ['Căn hộ', 'Nhà phố'],
            'budget_min': 5_000_000.0, 'budget_max': 20_000_000.0, 'transaction': 'rent',
        }
        saved = storage.load_users()
        self.assertEqual(saved[self.email]['recommendation_preferences'], expected)
        self.assertEqual(saved[self.email]['favorites'], before_users[self.email]['favorites'])
        self.assertEqual(saved[self.email]['phone'], before_users[self.email]['phone'])
        for username in before_users:
            if username != self.email:
                self.assertEqual(saved[username], before_users[username])
        self.assertEqual(storage.DATA_FILE.read_bytes(), before_catalog)


if __name__ == '__main__':
    unittest.main()
