"""The actual login page recovers an account through the authenticated mail proof."""

from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from homenest.integrations import api_client
from homenest.auth import password_reset_mail
from homenest.data import storage
from tests import test_app as app_suite


class PasswordResetIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.mailbox = []
        for patcher in (
            patch.object(password_reset_mail, 'sender_configured', return_value=True),
            patch.object(password_reset_mail, 'send_password_reset_code', side_effect=self.deliver),
        ):
            mocked = patcher.start()
            self.addCleanup(patcher.stop)
            if patcher.attribute == 'send_password_reset_code':
                self.delivery = mocked
        self.fixture = app_suite.AppInteractionTests(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.app = self.fixture.app
        self.email, _, self.old_password, _ = self.fixture.accounts['alice']

    def deliver(self, email, code, **kwargs):
        self.mailbox.append({'email': email, 'code': code})
        return True

    def open_recovery(self):
        self.app.button(key='forgot_account').click().run()
        self.fixture.assert_no_exception()
        self.assertEqual(self.app.session_state.auth_screen, 'recovery')
        self.assertEqual(self.app.query_params['view'], ['recovery'])

    def request(self):
        self.open_recovery()
        self.app.text_input(key='recovery_email').set_value(self.email)
        self.app.button(key='recovery_request').click().run()
        self.fixture.assert_no_exception()

    def test_email_code_new_password_then_normal_login_revokes_prior_sessions(self):
        old_session = api_client.login_account(self.email, self.old_password)
        browser_handle = api_client.create_browser_session(old_session['access_token'])['browser_session']
        profiles = deepcopy(storage.load_users())
        self.request()
        self.assertEqual(len(self.mailbox), 1)
        self.assertEqual(self.mailbox[0]['email'], self.email)
        code = self.mailbox[0]['code']
        wrong_code = '000000' if code != '000000' else '000001'
        self.app.text_input(key='recovery_code').set_value(wrong_code)
        self.app.button(key='recovery_verify').click().run()
        self.fixture.assert_no_exception()
        self.assertFalse(any(item.key == 'recovery_new_password' for item in self.app.text_input))
        self.app.text_input(key='recovery_code').set_value(code)
        self.app.button(key='recovery_verify').click().run()
        self.fixture.assert_no_exception()
        flow = self.app.session_state['_recovery_flow']
        grant = flow['reset_token']
        self.assertEqual(flow['stage'], 'password')
        self.assertNotIn(code, json.dumps(dict(self.app.query_params)))
        self.assertNotIn(grant, json.dumps(dict(self.app.query_params)))
        self.assertFalse(any(item.key == 'recovery_code' for item in self.app.text_input))
        new_password = 'Recovered-Password-456'
        self.app.text_input(key='recovery_new_password').set_value(new_password)
        self.app.text_input(key='recovery_password_confirm').set_value(new_password)
        self.app.button(key='recovery_confirm').click().run()
        self.fixture.assert_no_exception()
        self.assertEqual(self.app.session_state['_recovery_flow'], {'stage': 'complete'})
        self.assertFalse(self.app.session_state.logged_in)
        self.assertEqual(storage.load_users(), profiles)
        with self.assertRaises(api_client.ValuationAPIError):
            api_client.get_account_identity(old_session['access_token'])
        with self.assertRaises(api_client.ValuationAPIError):
            api_client.restore_browser_session(browser_handle)
        with self.assertRaises(api_client.ValuationAPIError):
            api_client.confirm_password_reset(grant, 'Another-Password-789')
        self.app.button(key='recovery_back_login').click().run()
        self.fixture.assert_no_exception()
        self.assertEqual(self.app.session_state.auth_screen, 'login')
        self.assertNotIn('_recovery_flow', self.app.session_state.filtered_state)
        self.app.text_input(key='login_email').set_value(self.email)
        self.app.text_input(key='login_password').set_value(new_password)
        self.app.button(key='account_login_submit').click().run()
        self.fixture.assert_no_exception()
        self.assertTrue(self.app.session_state.logged_in)
        self.assertEqual(self.app.session_state.username, self.email)
        with self.assertRaises(api_client.ValuationAPIError):
            api_client.login_account(self.email, self.old_password)

    def test_missing_gmail_does_not_advance_or_pretend_a_code_was_sent(self):
        with patch.object(password_reset_mail, 'sender_configured', return_value=False):
            self.request()
        self.assertEqual(self.mailbox, [])
        self.assertTrue(any('chưa sẵn sàng' in item.value for item in self.app.error))
        self.assertFalse(any(item.key == 'recovery_code' for item in self.app.text_input))
        self.assertIsNotNone(self.fixture.auth_store.authenticate(self.email, self.old_password))

    def test_public_recovery_route_refresh_and_leaving_clear_private_state(self):
        self.app = AppTest.from_file(str(app_suite.APP_FILE), default_timeout=20)
        self.app.query_params['view'] = 'recovery'
        self.app.run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(self.app.session_state.auth_screen, 'recovery')
        self.app.text_input(key='recovery_email').set_value(self.email)
        self.app.button(key='recovery_request').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertIn('_recovery_flow', self.app.session_state.filtered_state)
        self.app.button(key='back_to_landing').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertNotIn('_recovery_flow', self.app.session_state.filtered_state)
        self.assertFalse(any(key.startswith('recovery_') for key in self.app.session_state.filtered_state))


if __name__ == '__main__':
    unittest.main()
