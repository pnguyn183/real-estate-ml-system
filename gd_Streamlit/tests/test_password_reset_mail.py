"""Recovery codes use verified TLS and cannot become headers or public output."""

import json
import os
import smtplib
import ssl
import unittest
from unittest.mock import patch

from homenest.auth import password_reset_mail as mail


class PasswordResetMailTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {
            'HOMENEST_GMAIL_ENABLED': 'true', 'HOMENEST_GMAIL_SENDER': 'recovery@gmail.com',
            'HOMENEST_GMAIL_APP_PASSWORD': 'abcd efgh ijkl mnop',
            # Recovery must work even when satisfaction-email forwarding is off.
            'HOMENEST_FEEDBACK_ADMIN_EMAIL': '',
        })
        self.environment.start()
        self.addCleanup(self.environment.stop)
        factory = patch.object(mail.smtplib, 'SMTP_SSL')
        self.smtp_factory = factory.start()
        self.addCleanup(factory.stop)
        self.smtp = self.smtp_factory.return_value.__enter__.return_value
        self.smtp.send_message.return_value = {}

    def test_recovery_requires_only_sender_and_sends_plain_code_to_exact_recipient(self):
        self.assertTrue(mail.sender_configured())
        self.assertTrue(mail.send_password_reset_code('member@example.test', '001234'))
        call = self.smtp_factory.call_args
        self.assertEqual(call.args, ('smtp.gmail.com', 465))
        self.assertEqual(call.kwargs['timeout'], 10)
        self.assertEqual(call.kwargs['context'].verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(call.kwargs['context'].check_hostname)
        self.smtp.login.assert_called_once_with('recovery@gmail.com', 'abcdefghijklmnop')
        sent = self.smtp.send_message.call_args
        self.assertEqual(sent.kwargs['to_addrs'], ['member@example.test'])
        self.assertEqual(sent.kwargs['from_addr'], 'recovery@gmail.com')
        message = sent.args[0]
        self.assertEqual(str(message['To']), 'member@example.test')
        self.assertEqual(message.get_content_type(), 'text/plain')
        self.assertIn('001234', message.get_content())
        self.assertIn('10 phút', message.get_content())
        self.assertEqual(str(message['Subject']), '[HomeNest] Mã xác nhận đặt lại mật khẩu')
        self.assertTrue(message['Date'])
        self.assertTrue(message['Message-ID'])
        self.assertIn('Kính chào bạn,', message.get_content())
        self.assertIn('có thể đặt mật khẩu mới', message.get_content())
        self.assertIn('Mật khẩu hiện tại của bạn chưa bị thay đổi', message.get_content())
        self.assertIn('Đội ngũ HomeNest', message.get_content())
        self.assertIn('Vui lòng không trả lời', message.get_content())
        self.assertNotIn('hoàn tất tạo tài khoản', message.get_content())
        self.assertNotIn('abcdefghijklmnop', message.as_string())
        self.assertNotIn('abcd efgh', repr(mail._settings()))

    def test_missing_sender_config_does_not_connect_or_require_admin_recipient(self):
        with patch.dict(os.environ, {'HOMENEST_GMAIL_APP_PASSWORD': ''}):
            self.assertFalse(mail.sender_configured())
            self.assertFalse(mail.send_password_reset_code('member@example.test', '123456'))
        self.smtp_factory.assert_not_called()

    def test_malformed_recipient_code_sender_or_expiry_never_reaches_smtp(self):
        values = [('member@example.test\r\nBcc: attacker@example.test', '123456', 600),
                  ('member@example.test', '123456\r\nOther: x', 600),
                  ('member@example.test', 123456, 600), ('member@example.test', '１２３４５６', 600),
                  ('member@example.test', '123456', True), ('member@example.test', '123456', 601),
                  ('member@example.test', '123456', 0)]
        for email, code, expires_in in values:
            with self.subTest(email=email, code=code, expires_in=expires_in):
                self.assertFalse(mail.send_password_reset_code(email, code, expires_in=expires_in))
        with patch.dict(os.environ, {'HOMENEST_GMAIL_SENDER': 'recovery@gmail.com\r\nBcc: x@example.test'}):
            self.assertFalse(mail.sender_configured())
            self.assertFalse(mail.send_password_reset_code('member@example.test', '123456'))
        self.smtp_factory.assert_not_called()

    def test_smtp_authentication_and_recipient_failures_are_only_boolean_results(self):
        self.smtp.login.side_effect = smtplib.SMTPAuthenticationError(535, b'PRIVATE_PASSWORD_OR_RESPONSE')
        with self.assertNoLogs(mail.__name__):
            self.assertIs(mail.send_password_reset_code('member@example.test', '123456'), False)
        self.smtp.login.side_effect = None
        self.smtp.send_message.return_value = {'member@example.test': (550, b'PRIVATE_FAILURE')}
        result = mail.send_password_reset_code('member@example.test', '123456')
        self.assertIs(result, False)
        self.assertNotIn('PRIVATE_', json.dumps(result))


if __name__ == '__main__':
    unittest.main()
