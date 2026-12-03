"""SMTP stays opt-in and cannot undo a durable user's satisfaction rating."""

from email.policy import default
import json
import os
from pathlib import Path
import smtplib
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from homenest.community import feedback_mail as mail
from homenest.community import feedback_store as store
from run_local import load_local_auth_secret
from homenest.data import storage


class FeedbackMailTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='homenest-mail-test-')
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for patcher in (patch.object(storage, 'DATA_FILE', self.root / 'properties.json'),
                        patch.dict(os.environ, {
                            'HOMENEST_GMAIL_ENABLED': 'false', 'HOMENEST_GMAIL_SENDER': '',
                            'HOMENEST_GMAIL_APP_PASSWORD': '', 'HOMENEST_FEEDBACK_ADMIN_EMAIL': '',
                        }), patch.object(mail.smtplib, 'SMTP_SSL')):
            mocked = patcher.start()
            self.addCleanup(patcher.stop)
            if hasattr(mocked, 'assert_called'):
                self.smtp_factory = mocked
        self.smtp = self.smtp_factory.return_value.__enter__.return_value
        self.smtp.send_message.return_value = {}

    def configure(self, **changes):
        values = {'HOMENEST_GMAIL_ENABLED': 'true', 'HOMENEST_GMAIL_SENDER': 'notifications@gmail.com',
                  'HOMENEST_GMAIL_APP_PASSWORD': 'abcd efgh ijkl mnop',
                  'HOMENEST_FEEDBACK_ADMIN_EMAIL': 'admin@example.test', **changes}
        patcher = patch.dict(os.environ, values)
        patcher.start()
        self.addCleanup(patcher.stop)

    def feedback(self):
        return store.submit_feedback('member@example.test', request_id=str(uuid4()), rating=2,
                                     comment='Phản hồi tiếng Việt.\nTo: injected@example.test')['feedback']

    def test_no_configuration_never_connects_and_remains_retryable_after_setup(self):
        item = self.feedback()
        result = mail.deliver_feedback_notification(item)
        self.assertEqual(result['notification_state'], 'disabled')
        self.assertEqual(result['notification_attempts'], 0)
        self.smtp_factory.assert_not_called()
        self.assertEqual(store.list_feedback()['total'], 1)
        self.configure()
        self.assertEqual(mail.deliver_feedback_notification(item)['notification_state'], 'sent')

    def test_verified_gmail_tls_fixed_recipient_and_literal_feedback_body(self):
        self.configure()
        item = self.feedback()
        result = mail.deliver_feedback_notification(item)
        self.assertEqual(result['notification_state'], 'sent')
        arguments = self.smtp_factory.call_args
        self.assertEqual(arguments.args, ('smtp.gmail.com', 465))
        self.assertEqual(arguments.kwargs['timeout'], 10)
        context = arguments.kwargs['context']
        self.assertTrue(context.check_hostname)
        self.smtp.login.assert_called_once_with('notifications@gmail.com', 'abcdefghijklmnop')
        call = self.smtp.send_message.call_args
        message = call.args[0]
        self.assertEqual(call.kwargs['to_addrs'], ['admin@example.test'])
        self.assertEqual(str(message['To']), 'admin@example.test')
        self.assertEqual(message.get_content_type(), 'text/plain')
        self.assertIn('To: injected@example.test', message.get_content())
        self.assertIn('Phản hồi tiếng Việt', message.get_content())
        self.assertNotIn('abcdefghijklmnop', message.as_string(policy=default))
        self.assertEqual(store.list_feedback()['total'], 1)
        mail.deliver_feedback_notification(item)
        self.assertEqual(self.smtp.send_message.call_count, 1)

    def test_authentication_error_is_sanitized_and_rating_survives_retry(self):
        self.configure()
        self.smtp.login.side_effect = smtplib.SMTPAuthenticationError(535, b'private-secret-from-smtp')
        item = self.feedback()
        result = mail.deliver_feedback_notification(item)
        self.assertEqual(result['notification_state'], 'failed')
        self.assertNotIn('private-secret', json.dumps(result))
        self.assertNotIn('abcdefghijklmnop', json.dumps(mail.mail_configuration()))
        self.assertIn('Gmail từ chối xác thực', result['last_notification_error'])
        self.assertEqual(store.list_feedback()['total'], 1)
        self.smtp.login.side_effect = None
        self.assertEqual(mail.deliver_feedback_notification(item)['notification_state'], 'sent')

    def test_invalid_recipient_cannot_inject_headers_or_redirect_delivery(self):
        self.configure(HOMENEST_FEEDBACK_ADMIN_EMAIL='admin@example.test\r\nBcc: attacker@example.test')
        self.assertFalse(mail.mail_configuration()['configured'])
        self.assertEqual(mail.deliver_feedback_notification(self.feedback())['notification_state'], 'disabled')
        self.smtp_factory.assert_not_called()

    def test_refused_recipient_is_failed_without_removing_feedback(self):
        self.configure()
        self.smtp.send_message.return_value = {'admin@example.test': (550, b'refused')}
        result = mail.deliver_feedback_notification(self.feedback())
        self.assertEqual(result['notification_state'], 'failed')
        self.assertEqual(store.list_feedback()['total'], 1)

    def test_server_config_loads_from_dotenv_without_overriding_terminal_or_leaking_password(self):
        contents = ('HOMENEST_GMAIL_ENABLED=true\nHOMENEST_GMAIL_SENDER=notifications@gmail.com\n'
                    'HOMENEST_GMAIL_APP_PASSWORD="abcd efgh ijkl mnop"\n'
                    'HOMENEST_FEEDBACK_ADMIN_EMAIL=admin@example.test\n')
        (self.root / '.env').write_text(contents, encoding='utf-8')
        with patch.dict(os.environ, {'HOMENEST_FEEDBACK_ADMIN_EMAIL': 'operator@example.test'}, clear=True):
            load_local_auth_secret(self.root, required=False)
            public = mail.mail_configuration()
            self.assertTrue(public['configured'])
            self.assertEqual(public['recipient_masked'], 'o***@example.test')
            self.assertNotIn('abcdefghijklmnop', json.dumps(public))
            self.assertNotIn('abcd efgh', repr(mail._settings()))


if __name__ == '__main__':
    unittest.main()
