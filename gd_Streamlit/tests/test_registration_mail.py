"""Signup OTP mail is clear about its purpose and uses the configured TLS sender."""

import os
import smtplib
import ssl
import unittest
from unittest.mock import patch

from homenest.auth import password_reset_mail
from homenest.auth import registration_mail


class RegistrationMailTests(unittest.TestCase):
    def setUp(self):
        for patcher in (
            patch.dict(os.environ, {
                'HOMENEST_GMAIL_ENABLED': 'true',
                'HOMENEST_GMAIL_SENDER': 'verify@gmail.com',
                'HOMENEST_GMAIL_APP_PASSWORD': 'abcd efgh ijkl mnop',
                'HOMENEST_FEEDBACK_ADMIN_EMAIL': '',
            }),
            patch.object(password_reset_mail.smtplib, 'SMTP_SSL'),
        ):
            value = patcher.start()
            self.addCleanup(patcher.stop)
            if getattr(patcher, 'attribute', None) == 'SMTP_SSL':
                self.factory = value
        self.smtp = self.factory.return_value.__enter__.return_value
        self.smtp.send_message.return_value = {}

    def test_registration_mail_contains_clear_instructions_and_no_recovery_message(self):
        self.assertTrue(registration_mail.registration_mail_configured())
        self.assertTrue(registration_mail.send_registration_code('new@example.test', '000123'))
        call = self.factory.call_args
        self.assertEqual(call.args, ('smtp.gmail.com', 465))
        self.assertEqual(call.kwargs['context'].verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(call.kwargs['context'].check_hostname)
        self.smtp.login.assert_called_once_with('verify@gmail.com', 'abcdefghijklmnop')
        sent = self.smtp.send_message.call_args
        self.assertEqual(sent.kwargs['to_addrs'], ['new@example.test'])
        self.assertEqual(sent.kwargs['from_addr'], 'verify@gmail.com')
        message = sent.args[0]
        self.assertEqual(str(message['Subject']), '[HomeNest] Mã xác nhận đăng ký tài khoản')
        self.assertEqual(str(message['To']), 'new@example.test')
        self.assertEqual(message.get_content_type(), 'text/plain')
        self.assertTrue(message['Date'])
        self.assertTrue(message['Message-ID'])
        content = message.get_content()
        for required in ('Kính chào bạn,', '000123', '10 phút', 'chỉ sử dụng một lần',
                         'Xác nhận email', 'hoàn tất tạo tài khoản', 'không yêu cầu',
                         'chưa xác nhận mã', 'Đội ngũ HomeNest', 'Vui lòng không trả lời'):
            self.assertIn(required, content)
        self.assertNotIn('đặt lại mật khẩu', content)
        self.assertNotIn('abcdefghijklmnop', message.as_string())
        self.assertNotIn('000123', str(message['Subject']))

    def test_disabled_or_missing_gmail_never_connects(self):
        for changes in ({'HOMENEST_GMAIL_ENABLED': 'false'},
                        {'HOMENEST_GMAIL_APP_PASSWORD': ''},
                        {'HOMENEST_GMAIL_SENDER': ''}):
            with self.subTest(changes=tuple(changes)), patch.dict(os.environ, changes):
                self.assertFalse(registration_mail.registration_mail_configured())
                self.assertFalse(registration_mail.send_registration_code('new@example.test', '000123'))
        self.factory.assert_not_called()

    def test_header_injection_bad_code_and_invalid_purpose_never_connect(self):
        for recipient, code in (('new@example.test\r\nBcc: attacker@example.test', '123456'),
                                ('new@example.test', '123456\n'),
                                ('new@example.test', '１２３４５６'),
                                ('new@example.test', 123456)):
            with self.subTest(recipient=recipient, code=code):
                self.assertFalse(registration_mail.send_registration_code(recipient, code))
        for purpose in ('arbitrary', None, []):
            self.assertFalse(password_reset_mail.send_email_verification_code(
                'new@example.test', '123456', purpose=purpose))
        self.factory.assert_not_called()

    def test_short_lifetime_and_smtp_failures_do_not_expose_secrets(self):
        self.assertTrue(registration_mail.send_registration_code('new@example.test', '000123', expires_in=30))
        self.assertIn('30 giây', self.smtp.send_message.call_args.args[0].get_content())
        self.smtp.login.side_effect = smtplib.SMTPAuthenticationError(535, b'PRIVATE_SMTP_REPLY')
        with self.assertNoLogs(password_reset_mail.__name__):
            self.assertIs(registration_mail.send_registration_code('new@example.test', '000123'), False)


if __name__ == '__main__':
    unittest.main()
