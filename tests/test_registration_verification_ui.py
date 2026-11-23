"""Registration requires a mailed OTP and clears secrets across transitions."""

import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from homenest.integrations import api_client
from homenest.auth import registration_verification_view as view


HARNESS = '''
import streamlit as st
from homenest.auth.registration_verification_view import render_registration, clear_registration_state
def registered(account):
    st.session_state.logged_in = True
    st.session_state.verified_email = account['email']
    st.rerun()
def leave():
    clear_registration_state()
    st.session_state.left = True
st.session_state.setdefault('logged_in', False)
if st.session_state.get('left'):
    st.caption('LOGIN_SCREEN')
elif st.session_state.logged_in:
    st.caption('VERIFIED_ACCOUNT')
else:
    st.button('Quay lại đăng nhập', key='leave', on_click=leave)
    render_registration(on_registered=registered)
'''

EMAIL = 'alice@example.test'
PASSWORD = 'Signup-Password-123'
CHALLENGE = 'test-signup-challenge-opaque'


class RegistrationVerificationUITests(unittest.TestCase):
    def setUp(self):
        clock = patch.object(view, 'monotonic', return_value=1000.0)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.calls = {}
        for name, response in {
            'register_account': {'challenge_id': CHALLENGE, 'expires_in': 600, 'resend_after': 60},
            'resend_registration_code': {'challenge_id': 'replacement-signup-challenge',
                                         'expires_in': 600, 'resend_after': 60},
            'verify_registration': {'email': EMAIL, 'role': 'User', 'access_token': 'verified-token'},
        }.items():
            mock = patch.object(api_client, name, return_value=response)
            self.calls[name] = mock.start()
            self.addCleanup(mock.stop)
        self.app = AppTest.from_string(HARNESS, default_timeout=10).run()
        self.clean()

    def clean(self):
        self.assertEqual(list(self.app.exception), [])

    def fill(self):
        self.app.text_input(key='register_full_name').set_value('Alice Nguyễn')
        self.app.text_input(key='register_email').set_value('  Alice@Example.Test  ')
        self.app.text_input(key='register_phone').set_value('+84912345678')
        self.app.text_input(key='register_city').set_value('  Hà Nội  ')
        self.app.selectbox(key='register_purpose').select('buy')
        self.app.text_area(key='register_bio').set_value('Tôi muốn mua một căn hộ cho gia đình.')
        self.app.text_input(key='register_password').set_value(PASSWORD)
        self.app.text_input(key='register_password_confirm').set_value(PASSWORD)

    def start(self):
        self.fill()
        self.app.button(key='register_submit').click().run()
        self.clean()

    def rendered(self):
        return '\n'.join(str(item.value) for kind in ('markdown', 'caption', 'text', 'info', 'error', 'success', 'warning')
                         for item in self.app.get(kind))

    def test_profile_is_validated_before_mail_and_account_stays_unsigned_until_correct_code(self):
        self.app.button(key='register_submit').click().run()
        self.clean()
        self.calls['register_account'].assert_not_called()
        self.start()
        self.calls['register_account'].assert_called_once_with(
            EMAIL, 'Alice Nguyễn', PASSWORD, phone='0912345678', city='Hà Nội', purpose='buy',
            bio='Tôi muốn mua một căn hộ cho gia đình.')
        self.assertFalse(self.app.session_state.logged_in)
        self.calls['verify_registration'].assert_not_called()
        self.assertIn('Tài khoản chưa được tạo', self.rendered())
        self.assertIn('a***@example.test', self.rendered())
        self.assertNotIn(EMAIL, self.rendered())
        self.assertNotIn(CHALLENGE, self.rendered())
        self.assertEqual(self.app.query_params, {})
        self.assertNotIn('register_password', self.app.session_state)
        self.assertNotIn('register_password_confirm', self.app.session_state)
        self.assertNotIn(PASSWORD, repr(self.app.session_state['_registration_flow']))
        self.assertNotIn(PASSWORD, repr(self.app.session_state['_registration_draft']))

    def test_password_confirmation_and_profile_failures_do_not_send_mail(self):
        self.fill()
        self.app.text_input(key='register_password_confirm').set_value('Different-Password-123')
        self.app.button(key='register_submit').click().run()
        self.calls['register_account'].assert_not_called()
        self.app.text_input(key='register_password_confirm').set_value(PASSWORD)
        self.app.text_input(key='register_phone').set_value('123')
        self.app.button(key='register_submit').click().run()
        self.clean()
        self.calls['register_account'].assert_not_called()
        self.assertFalse(self.app.session_state.logged_in)

    def test_unavailable_mail_or_duplicate_email_does_not_claim_delivery_or_open_code_step(self):
        for error in ('Dịch vụ Gmail chưa sẵn sàng.', 'Địa chỉ email này đã được đăng ký.'):
            with self.subTest(error=error):
                self.calls['register_account'].side_effect = api_client.ValuationAPIError(error)
                self.start()
                self.assertIn(error, self.rendered())
                self.assertFalse(any(item.key == 'register_code' for item in self.app.text_input))
                self.assertFalse(self.app.session_state.logged_in)

    def test_only_six_ascii_digits_are_submitted_and_wrong_code_clears_widget(self):
        self.start()
        for invalid in ('12a456', '１２３４５６', '12345'):
            self.app.text_input(key='register_code').set_value(invalid)
            self.app.button(key='register_verify').click().run()
            self.clean()
            self.calls['verify_registration'].assert_not_called()
        self.calls['verify_registration'].side_effect = api_client.ValuationAPIError('Mã không đúng hoặc đã hết hạn.')
        self.app.text_input(key='register_code').set_value('654321')
        self.app.button(key='register_verify').click().run()
        self.clean()
        self.calls['verify_registration'].assert_called_once_with(CHALLENGE, '654321')
        self.assertFalse(self.app.session_state.logged_in)
        self.assertEqual(self.app.text_input(key='register_code').value, '')

    def test_verified_account_logs_in_and_removes_registration_state(self):
        self.start()
        self.app.text_input(key='register_code').set_value('123456')
        self.app.button(key='register_verify').click().run()
        self.clean()
        self.assertTrue(self.app.session_state.logged_in)
        self.assertEqual(self.app.session_state.verified_email, EMAIL)
        self.assertFalse(any(key.startswith(('register_', '_registration_'))
                             for key in self.app.session_state.filtered_state))
        self.assertEqual(self.app.query_params, {})

    def test_unexpected_role_or_email_cannot_establish_session(self):
        self.start()
        for response in ({'role': 'Admin', 'email': EMAIL, 'access_token': 'token'},
                         {'role': 'User', 'email': 'other@example.test', 'access_token': 'token'},
                         {'role': 'User', 'email': EMAIL}):
            self.calls['verify_registration'].return_value = response
            self.app.text_input(key='register_code').set_value('123456')
            self.app.button(key='register_verify').click().run()
            self.clean()
            self.assertFalse(self.app.session_state.logged_in)

    def test_resend_cooldown_and_success_replace_challenge_and_clear_previous_code(self):
        self.start()
        self.assertTrue(self.app.button(key='register_resend').disabled)
        self.clock.return_value = 1061.0
        self.app.run()
        self.assertFalse(self.app.button(key='register_resend').disabled)
        self.app.text_input(key='register_code').set_value('111111')
        self.app.button(key='register_resend').click().run()
        self.clean()
        self.calls['resend_registration_code'].assert_called_once_with(CHALLENGE)
        self.assertEqual(self.app.session_state['_registration_flow']['challenge_id'], 'replacement-signup-challenge')
        self.assertEqual(self.app.text_input(key='register_code').value, '')
        self.assertTrue(self.app.button(key='register_resend').disabled)

    def test_failed_resend_retains_existing_challenge(self):
        self.start()
        self.clock.return_value = 1061.0
        self.calls['resend_registration_code'].side_effect = api_client.ValuationAPIError('Không thể gửi email lúc này.')
        self.app.run()
        self.app.button(key='register_resend').click().run()
        self.clean()
        self.assertEqual(self.app.session_state['_registration_flow']['challenge_id'], CHALLENGE)
        self.assertIn('Không thể gửi email lúc này.', self.rendered())

    def test_edit_preserves_nonsecret_profile_and_requires_password_again(self):
        self.start()
        self.app.text_input(key='register_code').set_value('123456')
        self.app.button(key='register_edit').click().run()
        self.clean()
        self.assertEqual(self.app.text_input(key='register_email').value, EMAIL)
        self.assertEqual(self.app.text_input(key='register_full_name').value, 'Alice Nguyễn')
        self.assertEqual(self.app.text_input(key='register_password').value, '')
        self.assertEqual(self.app.text_input(key='register_password_confirm').value, '')
        self.assertNotIn('_registration_flow', self.app.session_state)
        self.assertNotIn('register_code', self.app.session_state)

    def test_expiry_returns_to_profile_and_drops_challenge_and_secrets(self):
        self.start()
        self.clock.return_value = 1601.0
        self.app.run()
        self.clean()
        self.assertIn('Mã xác nhận đã hết hạn', self.rendered())
        self.assertNotIn('_registration_flow', self.app.session_state)
        self.assertNotIn('register_code', self.app.session_state)
        self.assertFalse(self.app.session_state.logged_in)

    def test_leaving_signup_clears_profile_challenge_and_secrets(self):
        self.start()
        self.app.button(key='leave').click().run()
        self.clean()
        self.assertIn('LOGIN_SCREEN', self.rendered())
        self.assertFalse(any(key.startswith(('register_', '_registration_'))
                             for key in self.app.session_state.filtered_state))

    def test_malformed_challenge_does_not_advance(self):
        for response in ({'challenge_id': CHALLENGE, 'expires_in': True, 'resend_after': 60},
                         {'challenge_id': '', 'expires_in': 600, 'resend_after': 60},
                         {'challenge_id': CHALLENGE, 'expires_in': 600, 'resend_after': float('nan')}):
            self.calls['register_account'].return_value = response
            self.start()
            self.assertFalse(any(item.key == 'register_code' for item in self.app.text_input))
            self.assertFalse(self.app.session_state.logged_in)


if __name__ == '__main__':
    unittest.main()
