"""Recovery navigation, expiry and secret cleanup without sending real email."""

import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from homenest.integrations import api_client
from homenest.auth import password_reset_view


HARNESS = '''
import streamlit as st
from homenest.auth.password_reset_view import render_password_reset, clear_password_reset_state
st.session_state.setdefault('logged_in', False)
def login():
    st.session_state['returned_to_login'] = True
if st.session_state.get('returned_to_login'):
    st.caption('LOGIN_SCREEN')
else:
    render_password_reset(on_login=login)
'''

EMAIL = 'alice@example.test'
CHALLENGE = 'challenge-for-ui-tests-only'
GRANT = 'grant-for-ui-tests-only'


class PasswordResetUITests(unittest.TestCase):
    def setUp(self):
        clock = patch.object(password_reset_view, 'monotonic', return_value=1000.0)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.calls = {}
        responses = {'request_password_reset': {'message': 'Thông báo chung.', 'challenge_id': CHALLENGE,
                                                 'expires_in': 600, 'retry_after': 60},
                     'verify_password_reset': {'reset_token': GRANT, 'expires_in': 600},
                     'confirm_password_reset': {'message': 'Mật khẩu đã được cập nhật.'}}
        for name, response in responses.items():
            replacement = patch.object(api_client, name, return_value=response, create=True)
            self.calls[name] = replacement.start()
            self.addCleanup(replacement.stop)
        self.app = AppTest.from_string(HARNESS, default_timeout=10).run()
        self.assert_clean()

    def assert_clean(self):
        self.assertEqual(list(self.app.exception), [])

    def request(self):
        self.app.text_input(key='recovery_email').set_value('  Alice@Example.Test  ')
        self.app.button(key='recovery_request').click().run()
        self.assert_clean()

    def verify(self):
        self.request()
        self.app.text_input(key='recovery_code').set_value('123456')
        self.app.button(key='recovery_verify').click().run()
        self.assert_clean()

    def password(self, password='New-Password-123', confirmation='New-Password-123'):
        self.app.text_input(key='recovery_new_password').set_value(password)
        self.app.text_input(key='recovery_password_confirm').set_value(confirmation)
        self.app.button(key='recovery_confirm').click().run()
        self.assert_clean()

    def rendered(self):
        return '\n'.join(str(item.value) for kind in ('markdown', 'caption', 'text', 'info', 'error', 'success')
                         for item in self.app.get(kind))

    def test_request_requires_explicit_valid_email_and_normalizes_only_after_entry(self):
        self.assertEqual(self.app.text_input(key='recovery_email').value, '')
        self.app.text_input(key='recovery_email').set_value('missing-at-sign')
        self.app.button(key='recovery_request').click().run()
        self.assert_clean()
        self.calls['request_password_reset'].assert_not_called()
        self.request()
        self.calls['request_password_reset'].assert_called_once_with(EMAIL)
        self.assertIn('Nếu email này có tài khoản', self.rendered())
        self.assertIn('a***@example.test', self.rendered())
        self.assertNotIn(EMAIL, self.rendered())
        self.assertNotIn(CHALLENGE, self.rendered())
        self.assertEqual(self.app.query_params, {})

    def test_unavailable_mail_does_not_advance_or_claim_delivery(self):
        self.calls['request_password_reset'].side_effect = api_client.ValuationAPIError('Dịch vụ Gmail chưa sẵn sàng. Vui lòng liên hệ quản trị viên.')
        self.request()
        self.assertTrue(any(item.key == 'recovery_email' for item in self.app.text_input))
        self.assertFalse(any(item.key == 'recovery_code' for item in self.app.text_input))
        self.assertTrue(any('Gmail chưa sẵn sàng' in item.value for item in self.app.error))
        self.assertNotIn('Nếu email này có tài khoản', self.rendered())

    def test_wrong_code_is_not_accepted_and_backend_error_clears_entered_code(self):
        self.request()
        self.app.text_input(key='recovery_code').set_value('abc123')
        self.app.button(key='recovery_verify').click().run()
        self.calls['verify_password_reset'].assert_not_called()
        self.calls['verify_password_reset'].side_effect = api_client.ValuationAPIError('Mã không hợp lệ hoặc đã hết hạn. Sau 5 lần thử, hãy yêu cầu mã mới.')
        self.app.text_input(key='recovery_code').set_value('654321')
        self.app.button(key='recovery_verify').click().run()
        self.assert_clean()
        self.calls['verify_password_reset'].assert_called_once_with(CHALLENGE, '654321')
        self.assertEqual(self.app.text_input(key='recovery_code').value, '')
        self.assertEqual(self.app.session_state['_recovery_flow']['stage'], 'code')
        self.assertTrue(any('Sau 5 lần thử' in item.value for item in self.app.error))

    def test_resend_waits_then_replaces_challenge_and_clears_previous_code(self):
        self.request()
        self.assertTrue(self.app.button(key='recovery_resend').disabled)
        self.clock.return_value = 1061.0
        self.app.run()
        self.assert_clean()
        self.assertFalse(self.app.button(key='recovery_resend').disabled)
        self.calls['request_password_reset'].return_value = {'message': 'Thông báo chung.', 'challenge_id': 'replacement-challenge',
                                                            'expires_in': 600, 'retry_after': 60}
        self.app.text_input(key='recovery_code').set_value('123456')
        self.app.button(key='recovery_resend').click().run()
        self.assert_clean()
        self.assertEqual(self.calls['request_password_reset'].call_count, 2)
        self.assertEqual(self.app.session_state['_recovery_flow']['challenge_id'], 'replacement-challenge')
        self.assertEqual(self.app.text_input(key='recovery_code').value, '')

    def test_verification_keeps_only_grant_and_drops_code_and_challenge(self):
        self.verify()
        flow = self.app.session_state['_recovery_flow']
        self.assertEqual(flow['stage'], 'password')
        self.assertEqual(flow['reset_token'], GRANT)
        self.assertNotIn('challenge_id', flow)
        self.assertNotIn('recovery_code', self.app.session_state)
        self.assertNotIn(GRANT, self.rendered())
        self.assertFalse(self.app.session_state.logged_in)
        self.assertEqual(self.app.query_params, {})

    def test_password_validation_precedes_api_and_success_cleans_all_secrets_without_login(self):
        self.verify()
        self.password('New-Password-123', 'Different-Password-123')
        self.calls['confirm_password_reset'].assert_not_called()
        self.password('short', 'short')
        self.calls['confirm_password_reset'].assert_not_called()
        self.password(' New-Password-123 ', ' New-Password-123 ')
        self.calls['confirm_password_reset'].assert_not_called()
        self.password()
        self.calls['confirm_password_reset'].assert_called_once_with(GRANT, 'New-Password-123')
        self.assertEqual(self.app.session_state['_recovery_flow'], {'stage': 'complete'})
        for key in ('recovery_code', 'recovery_new_password', 'recovery_password_confirm'):
            self.assertNotIn(key, self.app.session_state)
        self.assertFalse(self.app.session_state.logged_in)
        self.assertIn('phiên đăng nhập trước đó đã được thu hồi', self.rendered())
        self.app.button(key='recovery_back_login').click().run()
        self.assert_clean()
        self.assertTrue(self.app.session_state.returned_to_login)
        self.assertFalse(any(key.startswith(('recovery_', '_recovery_')) for key in self.app.session_state.filtered_state))

    def test_changing_email_drops_existing_grant(self):
        self.verify()
        self.app.button(key='recovery_change_email').click().run()
        self.assert_clean()
        self.assertEqual(self.app.text_input(key='recovery_email').value, '')
        self.assertNotIn('_recovery_flow', self.app.session_state)
        self.calls['confirm_password_reset'].assert_not_called()

    def test_expired_code_and_grant_return_to_email_with_sensitive_fields_removed(self):
        self.request()
        self.clock.return_value = 1601.0
        self.app.run()
        self.assert_clean()
        self.assertTrue(any('hết hạn' in item.value for item in self.app.warning))
        self.assertNotIn('recovery_code', self.app.session_state)
        self.verify()
        self.app.text_input(key='recovery_new_password').set_value('New-Password-123')
        self.clock.return_value = 2202.0
        self.app.run()
        self.assert_clean()
        self.assertTrue(any(item.key == 'recovery_email' for item in self.app.text_input))
        self.assertNotIn('_recovery_flow', self.app.session_state)
        self.assertNotIn('recovery_new_password', self.app.session_state)
        self.calls['confirm_password_reset'].assert_not_called()

    def test_incomplete_password_stage_cannot_skip_email_verification(self):
        self.app.session_state['_recovery_flow'] = {'stage': 'password', 'email': EMAIL}
        self.app.run()
        self.assert_clean()
        self.assertTrue(any(item.key == 'recovery_email' for item in self.app.text_input))
        self.assertFalse(any(item.key == 'recovery_new_password' for item in self.app.text_input))
        self.calls['confirm_password_reset'].assert_not_called()

    def test_failed_confirmation_clears_password_fields_and_retains_only_unexpired_grant(self):
        self.verify()
        self.calls['confirm_password_reset'].side_effect = api_client.ValuationAPIError('Kết nối bị gián đoạn. Vui lòng thử lại.')
        self.password()
        self.assertEqual(self.app.text_input(key='recovery_new_password').value, '')
        self.assertEqual(self.app.text_input(key='recovery_password_confirm').value, '')
        self.assertEqual(self.app.session_state['_recovery_flow']['reset_token'], GRANT)
        self.assertTrue(any('Kết nối bị gián đoạn' in item.value for item in self.app.error))


if __name__ == '__main__':
    unittest.main()
