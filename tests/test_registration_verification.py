"""Signup is impossible until an out-of-band, delivered OTP proves email access."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import api
from homenest.auth import auth_store
from homenest.auth.auth_store import AccountStore
from homenest.auth import registration_mail
from homenest.auth.registration_verification_store import (RegistrationVerificationStore, RegistrationInvalidError,
    RegistrationDuplicateError, RegistrationRateLimitError, MAX_CLIENT_REQUESTS)
from homenest.data import storage
from tests.api_patch import patch_api


PASSWORD = 'Verified-Signup-Password-123'


def payload(**changes):
    return {'email': 'new@example.test', 'full_name': 'Nguyễn Minh Anh', 'password': PASSWORD,
            'phone': '0912345678', 'city': 'Hà Nội', 'purpose': 'buy',
            'bio': 'Tìm căn hộ cho gia đình tại Hà Nội.', **changes}


class RegistrationStoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='registration-otp-store-')
        self.addCleanup(directory.cleanup)
        for patcher in (
            patch.dict(os.environ, {'AUTH_JWT_SECRET': 'signup-otp-secret-with-more-than-thirty-two-bytes'}),
            patch.object(auth_store, 'PBKDF2_ITERATIONS', 1000),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.accounts = AccountStore(Path(directory.name) / 'accounts.sqlite3')
        self.pending = RegistrationVerificationStore(self.accounts)
        self.saved = []

    def request(self, **changes):
        return self.pending.request(payload(**changes), 'browser-one', now=1000)

    def delivered(self):
        challenge = self.request()
        self.pending.mark_delivery(challenge['challenge_id'], True)
        return challenge

    def verify(self, challenge, code=None, **changes):
        return self.pending.verify(challenge['challenge_id'], challenge['code'] if code is None else code,
                                   'browser-one', persist_profile=self.saved.append, now=1001, **changes)

    def test_request_stores_only_salted_password_and_keyed_code_without_creating_account(self):
        with patch('homenest.auth.registration_verification_store.secrets.randbelow', return_value=42):
            challenge = self.request()
        self.assertEqual(challenge['code'], '000042')
        self.assertIsNone(self.accounts.get_user('new@example.test'))
        with self.accounts._connection() as connection:
            row = dict(connection.execute('SELECT * FROM registration_challenges').fetchone())
        self.assertEqual(len(row['password_salt']), 16)
        self.assertEqual(len(row['password_hash']), 32)
        self.assertEqual(len(row['code_digest']), 32)
        self.assertNotIn(PASSWORD, repr(row))
        self.assertNotIn(challenge['code'], repr(row))
        self.assertNotIn(challenge['challenge_id'], repr(row))
        self.assertNotIn('password', json.loads(row['profile_json']))
        self.assertEqual(self.saved, [])

    def test_delivery_gate_successful_single_use_verification_and_verified_timestamp(self):
        challenge = self.request()
        with self.assertRaises(RegistrationInvalidError):
            self.verify(challenge)
        self.pending.mark_delivery(challenge['challenge_id'], True)
        user = self.verify(challenge)
        self.assertEqual(user['role'], 'User')
        self.assertEqual(user['email'], 'new@example.test')
        self.assertIsNotNone(self.accounts.authenticate(user['email'], PASSWORD))
        self.assertEqual(len(self.saved), 1)
        with self.accounts._connection() as connection:
            stamp = connection.execute('SELECT email_verified_at FROM accounts').fetchone()['email_verified_at']
            count = connection.execute('SELECT COUNT(*) FROM registration_challenges').fetchone()[0]
        self.assertTrue(stamp)
        self.assertEqual(count, 0)
        with self.assertRaises(RegistrationInvalidError):
            self.verify(challenge)

    def test_undelivered_and_failed_delivery_codes_never_verify(self):
        challenge = self.request()
        self.pending.mark_delivery(challenge['challenge_id'], False)
        self.pending.mark_delivery(challenge['challenge_id'], True)
        with self.assertRaises(RegistrationInvalidError):
            self.verify(challenge)
        self.assertIsNone(self.accounts.get_user('new@example.test'))

    def test_five_wrong_attempts_are_persisted_and_lock_the_correct_code(self):
        challenge = self.delivered()
        wrong = '000000' if challenge['code'] != '000000' else '999999'
        for _ in range(5):
            with self.assertRaises(RegistrationInvalidError):
                self.verify(challenge, wrong)
        with self.assertRaises(RegistrationInvalidError):
            self.verify(challenge)
        with self.accounts._connection() as connection:
            row = connection.execute('SELECT attempts, consumed FROM registration_challenges').fetchone()
        self.assertEqual((row['attempts'], row['consumed']), (5, 1))

    def test_wrong_client_and_expired_challenge_cannot_create_accounts(self):
        challenge = self.delivered()
        with self.assertRaises(RegistrationInvalidError):
            self.pending.verify(challenge['challenge_id'], challenge['code'], 'other-browser',
                                persist_profile=self.saved.append, now=1001)
        with self.assertRaises(RegistrationInvalidError):
            self.pending.verify(challenge['challenge_id'], challenge['code'], 'browser-one',
                                persist_profile=self.saved.append, now=1600)
        self.assertIsNone(self.accounts.get_user('new@example.test'))

    def test_resend_enforces_cooldown_rotates_challenge_and_invalidates_old_delivery(self):
        original = self.delivered()
        with self.assertRaises(RegistrationRateLimitError) as caught:
            self.pending.resend(original['challenge_id'], 'browser-one', now=1059)
        self.assertEqual(caught.exception.retry_after, 1)
        with patch('homenest.auth.registration_verification_store.secrets.randbelow', return_value=123456):
            replacement = self.pending.resend(original['challenge_id'], 'browser-one', now=1060)
        self.assertNotEqual(replacement['challenge_id'], original['challenge_id'])
        self.pending.mark_delivery(original['challenge_id'], False)
        with self.assertRaises(RegistrationInvalidError):
            self.verify(original)
        self.pending.mark_delivery(replacement['challenge_id'], True)
        self.assertEqual(self.verify(replacement)['role'], 'User')

    def test_hourly_email_and_client_quotas_survive_rejected_requests(self):
        for index in range(MAX_CLIENT_REQUESTS):
            self.pending.request(payload(email=f'new-{index}@example.test'), 'browser-one', now=1000)
        with self.assertRaises(RegistrationRateLimitError):
            self.pending.request(payload(email='too-many@example.test'), 'browser-one', now=1000)
        other = RegistrationVerificationStore(self.accounts)
        for index in range(5):
            other.request(payload(email='rate@example.test'), f'other-browser-{index}', now=1000 + index * 60)
        with self.assertRaises(RegistrationRateLimitError):
            other.request(payload(email='rate@example.test'), 'another-browser', now=1300)

    def test_profile_failure_rolls_back_credentials_and_preserves_retryable_delivered_challenge(self):
        challenge = self.delivered()
        with self.assertRaises(OSError):
            self.pending.verify(challenge['challenge_id'], challenge['code'], 'browser-one',
                persist_profile=lambda profile: (_ for _ in ()).throw(OSError('disk unavailable')), now=1001)
        self.assertIsNone(self.accounts.get_user('new@example.test'))
        self.assertEqual(self.verify(challenge)['role'], 'User')

    def test_existing_account_appearing_after_request_cannot_be_overwritten(self):
        challenge = self.delivered()
        self.accounts.create_account('NEW@EXAMPLE.TEST', 'Provisioned Admin', PASSWORD, 'Admin')
        with self.assertRaises(RegistrationDuplicateError):
            self.verify(challenge)
        self.assertEqual(self.accounts.get_user('new@example.test')['role'], 'Admin')
        self.assertEqual(self.saved, [])

    def test_duplicate_profile_rejection_consumes_challenge_and_keeps_quota_events(self):
        challenge = self.delivered()
        with self.assertRaises(RegistrationDuplicateError):
            self.pending.verify(challenge['challenge_id'], challenge['code'], 'browser-one',
                persist_profile=lambda profile: (_ for _ in ()).throw(RegistrationDuplicateError()), now=1001)
        with self.assertRaises(RegistrationInvalidError):
            self.verify(challenge)
        self.assertIsNone(self.accounts.get_user('new@example.test'))
        with self.accounts._connection() as connection:
            self.assertEqual(connection.execute('SELECT COUNT(*) FROM account_audit').fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM registration_events WHERE action = 'verify_client'").fetchone()[0], 2)

    def test_concurrent_verification_creates_one_account_and_persists_profile_once(self):
        challenge = self.delivered()
        def verify(_):
            try:
                self.verify(challenge)
                return 'success'
            except RegistrationInvalidError:
                return 'invalid'
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(verify, range(2))), ['success', 'invalid'])
        self.assertEqual(len(self.saved), 1)
        self.assertEqual(len(self.accounts.list_users()), 1)


class RegistrationVerificationAPITests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='registration-otp-api-')
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.accounts = AccountStore(self.root / 'accounts.sqlite3')
        self.deliveries = []
        for patcher in (
            patch.dict(os.environ, {'AUTH_JWT_SECRET': 'signup-otp-api-secret-more-than-thirty-two-bytes'}),
            patch.object(auth_store, 'PBKDF2_ITERATIONS', 1000),
            patch_api('AccountStore', return_value=self.accounts),
            patch.object(storage, 'USERS_FILE', self.root / 'users.json'),
            patch.object(registration_mail, 'registration_mail_configured', return_value=True),
            patch.object(registration_mail, 'send_registration_code', side_effect=self.deliver),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        storage.save_users({})
        self.client = TestClient(api.app)
        self.addCleanup(self.client.close)

    def deliver(self, email, code, **kwargs):
        self.deliveries.append((email, code))
        return True

    def request(self, **changes):
        return self.client.post('/api/v1/auth/register', json=payload(**changes))

    def verify(self, challenge, code='AUTO'):
        return self.client.post('/api/v1/auth/register/verify', json={
            'challenge_id': challenge, 'code': self.deliveries[-1][1] if code == 'AUTO' else code})

    def test_public_registration_cannot_issue_credentials_or_create_user_before_delivered_code(self):
        response = self.request()
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(set(response.json()), {'message', 'challenge_id', 'expires_in', 'resend_after'})
        self.assertEqual(response.json()['expires_in'], 600)
        self.assertEqual(response.json()['resend_after'], 60)
        self.assertEqual(storage.load_users(), {})
        self.assertIsNone(self.accounts.authenticate('new@example.test', PASSWORD))
        self.assertNotIn(self.deliveries[0][1], response.text)
        completed = self.verify(response.json()['challenge_id'])
        self.assertEqual(completed.status_code, 201, completed.text)
        self.assertEqual(completed.json()['role'], 'User')
        self.assertIn('access_token', completed.json())
        self.assertEqual(storage.load_users()['new@example.test']['city'], 'Hà Nội')
        self.assertEqual(self.verify(response.json()['challenge_id']).status_code, 400)

    def test_missing_sender_fails_closed_before_account_lookup_or_pending_storage(self):
        with patch.object(registration_mail, 'registration_mail_configured', return_value=False), \
             patch_api('AccountStore') as factory:
            response = self.request()
        self.assertEqual(response.status_code, 503)
        factory.assert_not_called()
        self.assertEqual(storage.load_users(), {})
        self.assertEqual(self.deliveries, [])

    def test_smtp_failure_and_exceptions_never_enable_registration(self):
        with patch.object(registration_mail, 'send_registration_code', side_effect=OSError('PRIVATE_ERROR')):
            response = self.request()
        self.assertEqual(response.status_code, 202)
        self.assertNotIn('PRIVATE_ERROR', response.text)
        self.assertEqual(self.verify(response.json()['challenge_id'], '123456').status_code, 400)
        self.assertIsNone(self.accounts.get_user('new@example.test'))
        self.assertEqual(storage.load_users(), {})

    def test_existing_casefolded_canonical_profile_identity_cannot_be_taken_over(self):
        existing = {'NEW@EXAMPLE.TEST': {'full_name': 'Old profile'}}
        storage.save_users(existing)
        response = self.request()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(storage.load_users(), existing)
        self.assertEqual(self.deliveries, [])

    def test_unverified_editable_contact_fields_cannot_reserve_anothers_login_email(self):
        for index, field in enumerate(('email', 'contact_email')):
            with self.subTest(field=field):
                email = f'rightful-{index}@example.test'
                existing_profile = {'full_name': 'Existing profile', field: email.upper(), 'favorites': [3]}
                storage.save_users({'oidc-subject': existing_profile})
                response = self.request(email=email)
                self.assertEqual(response.status_code, 202, response.text)
                completed = self.verify(response.json()['challenge_id'])
                self.assertEqual(completed.status_code, 201, completed.text)
                self.assertEqual(completed.json()['email'], email)
                self.assertEqual(storage.load_users()['oidc-subject'], existing_profile)
                self.assertEqual(storage.load_users()[email]['email'], email)

    def test_profile_collision_after_pending_request_cannot_overwrite_or_create_account(self):
        response = self.request()
        original = {'NEW@EXAMPLE.TEST': {'email': 'old-contact@example.test', 'favorites': [3]}}
        storage.save_users(original)
        completed = self.verify(response.json()['challenge_id'])
        self.assertEqual(completed.status_code, 409)
        self.assertEqual(storage.load_users(), original)
        self.assertIsNone(self.accounts.get_user('new@example.test'))
        self.assertEqual(self.verify(response.json()['challenge_id']).status_code, 400)

    def test_contact_added_after_pending_request_does_not_block_verified_owner(self):
        response = self.request()
        original_profile = {'email': 'new@example.test', 'contact_email': 'new@example.test', 'favorites': [3]}
        storage.save_users({'alice@example.test': original_profile})
        completed = self.verify(response.json()['challenge_id'])
        self.assertEqual(completed.status_code, 201, completed.text)
        self.assertIsNotNone(self.accounts.get_user('new@example.test'))
        self.assertEqual(storage.load_users()['alice@example.test'], original_profile)

    def test_strict_codes_and_payloads_never_echo_secrets(self):
        for changes in ({'password': 'SecretShort'}, {'role': 'Admin'}, {'email': 'bad\r\nBcc: evil@example.test'},
                        {'email': 'tên@example.test'}, {'email': '.person@example.test'}):
            with self.subTest(changes=changes):
                response = self.request(**changes)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertNotIn('SecretShort', response.text)
                self.assertNotIn('"input":', response.text)
        for code in (123456, '１２３４５６', 'Secret', '12345', None):
            response = self.verify('a' * 43, code)
            self.assertEqual(response.status_code, 422)
            self.assertNotIn('Secret', response.text)
            self.assertEqual(response.headers['Cache-Control'], 'no-store')

    def test_database_failure_has_actionable_safe_response(self):
        with patch('homenest.auth.registration_verification_api.RegistrationVerificationStore',
                   side_effect=sqlite3.OperationalError('PRIVATE_PATH')):
            response = self.request()
        self.assertEqual(response.status_code, 503)
        self.assertIn('Vui lòng thử lại', response.text)
        self.assertNotIn('PRIVATE_PATH', response.text)


if __name__ == '__main__':
    unittest.main()
