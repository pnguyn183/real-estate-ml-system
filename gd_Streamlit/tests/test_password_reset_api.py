"""Anonymous recovery stays opaque until a delivered code proves email access."""

import asyncio
import os
from pathlib import Path
import secrets
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from homenest.auth import auth_store
from homenest.auth.auth_store import AccountStore
from homenest.auth.internal_auth import issue_token, verify_internal_token
from homenest.auth.password_reset_api import create_password_reset_router
from homenest.auth import password_reset_api as recovery_api
from homenest.auth import password_reset_mail
from homenest.auth import password_reset_store


PREFIX = '/api/v1/auth/password-reset'
OLD_PASSWORD = 'Original-Password-123'
NEW_PASSWORD = 'Replacement-Password-456'


class PasswordResetAPITests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='password-reset-api-')
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        for patcher in (patch.dict(os.environ, {'AUTH_JWT_SECRET': 'recovery-test-signing-secret-more-than-32-bytes',
                    'HOMENEST_GMAIL_ENABLED': 'true', 'HOMENEST_GMAIL_SENDER': 'recovery@gmail.com',
                    'HOMENEST_GMAIL_APP_PASSWORD': 'abcd efgh ijkl mnop', 'HOMENEST_FEEDBACK_ADMIN_EMAIL': ''}),
                        patch.object(auth_store, 'PBKDF2_ITERATIONS', 1000)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.store = AccountStore(self.directory / 'accounts.sqlite3')
        self.member = self.store.create_account('member@example.test', 'Member', OLD_PASSWORD, 'User')
        self.disabled = self.store.create_account('disabled@example.test', 'Disabled', OLD_PASSWORD, 'User')
        self.store.set_user_status(self.disabled['email'], False, 'Fixture only', actor='test-admin')
        self.factory = Mock(return_value=self.store)
        self.deliveries = []

        def deliver(email, code, **kwargs):
            self.deliveries.append({'email': email, 'code': code, **kwargs})
            return True

        delivery = patch.object(password_reset_mail, 'send_password_reset_code', side_effect=deliver)
        self.delivery = delivery.start()
        self.addCleanup(delivery.stop)
        self.application = FastAPI()
        self.application.include_router(create_password_reset_router(self.factory))
        self.client = TestClient(self.application)
        self.addCleanup(self.client.close)

    def request(self, email='member@example.test', **kwargs):
        return self.client.post(PREFIX + '/request', json={'email': email}, **kwargs)

    def verify(self, challenge_id, code):
        return self.client.post(PREFIX + '/verify', json={'challenge_id': challenge_id, 'code': code})

    def confirm(self, reset_token, password=NEW_PASSWORD):
        return self.client.post(PREFIX + '/confirm', json={'reset_token': reset_token, 'new_password': password})

    def test_active_disabled_unknown_and_oidc_only_accounts_get_same_public_receipt(self):
        bodies = []
        for email in ('member@example.test', 'disabled@example.test', 'missing@example.test', 'oidc-only@example.test'):
            with self.subTest(email=email):
                response = self.request(email)
                self.assertEqual(response.status_code, 200, response.text)
                body = response.json()
                self.assertEqual(set(body), {'message', 'challenge_id', 'expires_in', 'retry_after'})
                self.assertEqual(len(body['challenge_id']), 43)
                self.assertEqual(body['expires_in'], 600)
                self.assertEqual(body['retry_after'], 60)
                self.assertNotIn(email, response.text)
                self.assertNotIn('reset_token', response.text)
                body.pop('challenge_id')
                bodies.append(body)
        self.assertTrue(all(body == bodies[0] for body in bodies))
        self.assertEqual(len(self.deliveries), 1)
        self.assertEqual(self.deliveries[0]['email'], 'member@example.test')

    def test_code_then_single_use_grant_changes_password_and_revokes_existing_session(self):
        old_token = issue_token(self.member)['access_token']
        response = self.request('  MEMBER@EXAMPLE.TEST ')
        challenge = response.json()['challenge_id']
        code = self.deliveries[0]['code']
        self.assertNotIn(code, response.text)
        self.assertEqual(self.verify(challenge, '000000' if code != '000000' else '111111').status_code, 400)
        verified = self.verify(challenge, code)
        self.assertEqual(verified.status_code, 200, verified.text)
        self.assertEqual(set(verified.json()), {'reset_token', 'expires_in'})
        grant = verified.json()['reset_token']
        self.assertEqual(self.verify(challenge, code).status_code, 400)
        confirmed = self.confirm(grant)
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        self.assertTrue(confirmed.json()['success'])
        self.assertNotIn('access_token', confirmed.text)
        self.assertIsNone(self.store.authenticate(self.member['email'], OLD_PASSWORD))
        self.assertIsNotNone(self.store.authenticate(self.member['email'], NEW_PASSWORD))
        with self.assertRaises(Exception) as caught:
            verify_internal_token(old_token, self.store)
        self.assertEqual(caught.exception.status_code, 401)
        self.assertEqual(self.confirm(grant, 'Another-Password-789').status_code, 400)

    def test_global_service_configuration_is_checked_before_account_lookup(self):
        with patch.dict(os.environ, {'HOMENEST_GMAIL_APP_PASSWORD': ''}):
            responses = [self.request(email) for email in ('member@example.test', 'missing@example.test')]
        for response in responses:
            self.assertEqual(response.status_code, 503)
            self.assertIn('chưa sẵn sàng', response.json()['detail'])
            self.assertNotIn('APP_PASSWORD', response.text)
        self.assertEqual(responses[0].json(), responses[1].json())
        self.factory.assert_not_called()
        self.delivery.assert_not_called()
        with patch.dict(os.environ, {'AUTH_JWT_SECRET': ''}):
            self.assertEqual(self.request().status_code, 503)
        self.factory.assert_not_called()

    def test_smtp_failure_and_undelivered_code_do_not_reveal_account_or_allow_reset(self):
        self.delivery.side_effect = lambda *args, **kwargs: False
        with patch.object(password_reset_store.secrets, 'randbelow', return_value=123456):
            failed = self.request()
        self.assertEqual(failed.status_code, 200)
        self.assertEqual(self.verify(failed.json()['challenge_id'], '123456').status_code, 400)
        self.assertIsNotNone(self.store.authenticate(self.member['email'], OLD_PASSWORD))

    def test_strict_payloads_reject_forged_fields_and_non_ascii_or_numeric_codes(self):
        for body in ({'email': 'member@example.test', 'code': '123456'}, {'email': None},
                     {'email': 'member@example.test\r\nBcc: attacker@example.test'}, {'email': 'bad'},
                     {'email': 'x' * 255 + '@example.test'}):
            with self.subTest(body=body):
                self.assertEqual(self.client.post(PREFIX + '/request', json=body).status_code, 422)
        challenge = 'a' * 43
        for code in (123456, '１２３４５６', '12345', None):
            with self.subTest(code=code):
                self.assertEqual(self.verify(challenge, code).status_code, 422)
        for body in ({'reset_token': 'a' * 43, 'new_password': 'short'},
                     {'reset_token': 'a' * 43, 'new_password': NEW_PASSWORD, 'email': 'forged@example.test'},
                     {'reset_token': None, 'new_password': NEW_PASSWORD}):
            with self.subTest(body=body):
                self.assertEqual(self.client.post(PREFIX + '/confirm', json=body).status_code, 422)
        self.delivery.assert_not_called()

    def test_email_cooldown_and_untrusted_forwarded_headers_cannot_bypass_peer_limit(self):
        self.assertEqual(self.request().status_code, 200)
        throttled = self.request(headers={'X-Forwarded-For': '203.0.113.99'})
        self.assertEqual(throttled.status_code, 429)
        self.assertGreaterEqual(int(throttled.headers['Retry-After']), 1)
        for index in range(password_reset_store.MAX_CLIENT_REQUESTS - 2):
            self.assertEqual(self.request(f'unknown-{index}@example.test',
                headers={'X-Forwarded-For': f'203.0.113.{index + 1}'}).status_code, 200)
        self.assertEqual(self.request('one-too-many@example.test', headers={'X-Forwarded-For': '192.0.2.1'}).status_code, 429)

    def test_validation_errors_never_echo_passwords_codes_or_grants(self):
        cases = [('/confirm', {'reset_token': 'a' * 43, 'new_password': 'PwdEcho123'}, 'PwdEcho123'),
                 ('/verify', {'challenge_id': 'a' * 43, 'code': 'T0K3N!'}, 'T0K3N!'),
                 ('/confirm', {'reset_token': 'PRIVATE_GRANT', 'new_password': NEW_PASSWORD}, 'PRIVATE_GRANT')]
        for path, body, secret in cases:
            with self.subTest(path=path):
                response = self.client.post(PREFIX + path, json=body)
                self.assertEqual(response.status_code, 422)
                self.assertNotIn(secret, response.text)
                self.assertNotIn('input', response.text)
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
                self.assertTrue(response.json()['detail'])

    def test_database_or_storage_failures_return_safe_service_unavailable(self):
        with patch.object(password_reset_store.PasswordResetStore, 'verify',
                          side_effect=sqlite3.OperationalError('PRIVATE_DB_PATH/accounts.sqlite3 is locked')):
            response = self.verify('a' * 43, '123456')
        self.assertEqual(response.status_code, 503)
        self.assertIn('Vui lòng thử lại', response.json()['detail'])
        self.assertNotIn('PRIVATE_DB_PATH', response.text)
        self.assertNotIn('sqlite', response.text)
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        self.factory.side_effect = OSError('PRIVATE_STORAGE_PATH permission denied')
        unavailable = self.request()
        self.assertEqual(unavailable.status_code, 503)
        self.assertNotIn('PRIVATE_STORAGE_PATH', unavailable.text)

    def test_same_password_policy_error_is_actionable_without_consuming_the_valid_grant(self):
        challenge = self.request().json()['challenge_id']
        grant = self.verify(challenge, self.deliveries[0]['code']).json()['reset_token']
        response = self.confirm(grant, OLD_PASSWORD)
        self.assertEqual(response.status_code, 422)
        self.assertIn('khác mật khẩu hiện tại', response.json()['detail'])
        self.assertEqual(self.confirm(grant).status_code, 200)

    def test_public_http_body_is_sent_before_any_background_smtp_work(self):
        events = []
        code_store = Mock()
        code_store.request.return_value = {'challenge_id': secrets.token_urlsafe(32), 'code': '123456',
            'email': 'member@example.test', 'expires_in': 600, 'retry_after': 60}

        def delivered(*args, **kwargs):
            events.append('smtp')
            self.assertIn('http.response.body', events)
            return True

        application = FastAPI()
        application.include_router(create_password_reset_router(lambda: self.store))
        receive_called = False

        async def receive():
            nonlocal receive_called
            if receive_called:
                return {'type': 'http.disconnect'}
            receive_called = True
            return {'type': 'http.request', 'body': b'{"email":"member@example.test"}', 'more_body': False}

        async def send(message):
            events.append(message['type'])

        scope = {'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1', 'method': 'POST',
                 'scheme': 'http', 'path': PREFIX + '/request', 'raw_path': (PREFIX + '/request').encode(),
                 'query_string': b'', 'root_path': '', 'headers': [(b'content-type', b'application/json')],
                 'client': ('203.0.113.10', 12345), 'server': ('testserver', 80)}
        with patch.object(password_reset_store, 'PasswordResetStore', return_value=code_store), \
                patch.object(password_reset_mail, 'send_password_reset_code', side_effect=delivered):
            asyncio.run(application(scope, receive, send))
        self.assertLess(events.index('http.response.body'), events.index('smtp'))
        code_store.mark_delivery.assert_called_once_with(code_store.request.return_value['challenge_id'], True)


if __name__ == '__main__':
    unittest.main()
