"""Independent checks of the public signup and recovery email-proof boundary."""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import api
from homenest.auth import auth_store
from homenest.auth.auth_store import AccountStore
from homenest.auth import password_reset_mail
from homenest.auth import password_reset_store
from homenest.auth import registration_mail
from homenest.auth import registration_verification_store
from homenest.data import storage
from tests.api_patch import patch_api


class EmailVerificationSecurityTests(unittest.TestCase):
    email = 'verified-owner@example.test'
    password = 'Email-Verification-Password-123'

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='homenest-email-security-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.accounts = AccountStore(self.root / 'accounts.sqlite3')
        self.signup_mail, self.reset_mail = [], []
        for patcher in (
            patch_api('AccountStore', return_value=self.accounts),
            patch.object(auth_store, 'PBKDF2_ITERATIONS', 1000),
            patch.dict(os.environ, {'AUTH_JWT_SECRET': 'email-security-test-key-more-than-thirty-two-bytes'}),
            patch.multiple(storage, DATA_FILE=self.root / 'properties.json', USERS_FILE=self.root / 'users.json',
                           MESSAGES_FILE=self.root / 'messages.json', FORUM_FILE=self.root / 'forum.json'),
            patch.object(registration_mail, 'registration_mail_configured', return_value=True),
            patch.object(password_reset_mail, 'sender_configured', return_value=True),
            patch.object(registration_mail, 'send_registration_code', side_effect=self.deliver_signup),
            patch.object(password_reset_mail, 'send_password_reset_code', side_effect=self.deliver_reset),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        storage.save_users({})
        storage.save_properties([])
        storage.save_messages([])
        storage.save_forum_posts([])
        self.client = TestClient(api.app)
        self.addCleanup(self.client.close)

    def deliver_signup(self, email, code, **kwargs):
        self.signup_mail.append({'email': email, 'code': code})
        return True

    def deliver_reset(self, email, code, **kwargs):
        self.reset_mail.append({'email': email, 'code': code})
        return True

    def payload(self, **changes):
        return {'email': self.email, 'full_name': 'Email Owner', 'password': self.password,
                'phone': '0912345678', 'city': 'Hà Nội', 'purpose': 'buy',
                'bio': 'Tôi tìm nhà ở cho gia đình.', **changes}

    def start(self, **changes):
        response = self.client.post('/api/v1/auth/register', json=self.payload(**changes))
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()

    def verify(self, challenge, code=None, client=None, **extra):
        return (client or self.client).post('/api/v1/auth/register/verify', json={
            'challenge_id': challenge['challenge_id'],
            'code': self.signup_mail[-1]['code'] if code is None else code, **extra})

    def test_pending_signup_has_no_account_profile_token_or_recoverable_credentials(self):
        receipt = self.start()
        self.assertEqual(set(receipt), {'message', 'challenge_id', 'expires_in', 'resend_after'})
        self.assertNotIn(self.signup_mail[0]['code'], str(receipt))
        self.assertIsNone(self.accounts.get_user(self.email))
        self.assertEqual(storage.load_users(), {})
        login = self.client.post('/api/v1/auth/login', json={'email': self.email, 'password': self.password})
        self.assertEqual(login.status_code, 401)
        recovery = self.client.post('/api/v1/auth/password-reset/request', json={'email': self.email})
        self.assertEqual(recovery.status_code, 200)
        self.assertEqual(self.reset_mail, [])
        code = self.signup_mail[0]['code']
        reset_verify = self.client.post('/api/v1/auth/password-reset/verify', json={
            'challenge_id': recovery.json()['challenge_id'], 'code': code})
        self.assertEqual(reset_verify.status_code, 400)
        self.assertIsNone(self.accounts.get_user(self.email))

    def test_signup_code_cannot_be_reused_as_recovery_proof_or_reset_grant(self):
        challenge = self.start()
        signup_code = self.signup_mail[0]['code']
        self.assertEqual(self.verify(challenge).status_code, 201)
        self.assertEqual(self.verify(challenge, signup_code).status_code, 400)
        cross_challenge = self.client.post('/api/v1/auth/password-reset/verify', json={
            'challenge_id': challenge['challenge_id'], 'code': signup_code})
        self.assertEqual(cross_challenge.status_code, 400)
        cross_grant = self.client.post('/api/v1/auth/password-reset/confirm', json={
            'reset_token': challenge['challenge_id'], 'new_password': 'Attacker-Replacement-123'})
        self.assertEqual(cross_grant.status_code, 400)
        distinct_code = (int(signup_code) + 1) % 1_000_000
        with patch.object(password_reset_store.secrets, 'randbelow', return_value=distinct_code):
            recovery = self.client.post('/api/v1/auth/password-reset/request', json={'email': self.email})
        reset_receipt = recovery.json()
        wrong_purpose = self.client.post('/api/v1/auth/password-reset/verify', json={
            'challenge_id': reset_receipt['challenge_id'], 'code': signup_code})
        self.assertEqual(wrong_purpose.status_code, 400)
        correct = self.client.post('/api/v1/auth/password-reset/verify', json={
            'challenge_id': reset_receipt['challenge_id'], 'code': self.reset_mail[0]['code']})
        self.assertEqual(correct.status_code, 200)
        self.assertNotIn('access_token', correct.text)

    def test_signup_verification_is_bound_to_peer_and_stored_profile_cannot_be_retargeted(self):
        challenge = self.start()
        with TestClient(api.app, client=('203.0.113.80', 4567)) as other_client:
            self.assertEqual(self.verify(challenge, client=other_client).status_code, 400)
        forged = self.verify(challenge, email='attacker@example.test', role='Admin', full_name='Attacker')
        self.assertEqual(forged.status_code, 422)
        self.assertIsNone(self.accounts.get_user(self.email))
        verified = self.verify(challenge)
        self.assertEqual(verified.status_code, 201)
        self.assertEqual(verified.json()['role'], 'User')
        self.assertEqual(storage.load_users()[self.email]['full_name'], 'Email Owner')
        self.assertIsNone(self.accounts.get_user('attacker@example.test'))

    def test_unverified_contact_alias_added_after_request_cannot_deny_verified_signup(self):
        for field in ('email', 'contact_email'):
            with self.subTest(field=field):
                target = field + '@example.test'
                challenge = self.start(email=target)
                profiles = {'oidc-existing-subject': {field: target.upper(), 'full_name': 'Existing identity',
                                                       'favorites': [42], 'private_note': 'KEEP_ME'}}
                storage.save_users(profiles)
                verified = self.verify(challenge)
                self.assertEqual(verified.status_code, 201, verified.text)
                self.assertEqual(self.accounts.get_user(target)['role'], 'User')
                saved = storage.load_users()
                self.assertEqual(saved['oidc-existing-subject'], profiles['oidc-existing-subject'])
                self.assertEqual(saved[target]['email'], target)
                self.assertEqual(len(self.accounts.audit_history(target)), 1)

    def test_canonical_profile_identity_blocks_signup_before_and_after_request(self):
        challenge = self.start()
        profiles = {self.email.upper(): {'full_name': 'Existing canonical identity', 'favorites': [42]}}
        storage.save_users(profiles)
        failed = self.verify(challenge)
        self.assertEqual(failed.status_code, 409, failed.text)
        self.assertIsNone(self.accounts.get_user(self.email))
        self.assertEqual(storage.load_users(), profiles)
        self.assertEqual(self.accounts.audit_history(self.email), [])
        another_request = self.client.post('/api/v1/auth/register', json=self.payload())
        self.assertEqual(another_request.status_code, 409)
        self.assertEqual(len(self.signup_mail), 1)

    def test_editing_another_accounts_contact_email_cannot_deny_the_otp_owners_signup(self):
        self.accounts.create_user('alice@example.test', 'Alice', 'Alice-Password-123')
        login = self.client.post('/api/v1/auth/login', json={
            'email': 'alice@example.test', 'password': 'Alice-Password-123'})
        token = login.json()['access_token']
        changed = self.client.post('/api/v1/account/settings', json={
            'full_name': 'Alice', 'contact_email': self.email},
            headers={'Authorization': 'Bearer ' + token})
        self.assertEqual(changed.status_code, 200)
        alice_profile = storage.load_users()['alice@example.test']
        self.assertEqual(alice_profile['email'], self.email)
        challenge = self.start()
        self.assertIsNone(self.accounts.get_user(self.email))
        verified = self.verify(challenge)
        self.assertEqual(verified.status_code, 201, verified.text)
        saved = storage.load_users()
        self.assertEqual(saved['alice@example.test'], alice_profile)
        self.assertEqual(saved[self.email]['email'], self.email)
        self.assertEqual(saved[self.email]['full_name'], 'Email Owner')

    def test_admin_provisioning_between_request_and_verify_never_changes_that_account(self):
        challenge = self.start()
        self.accounts.create_account(self.email, 'Provisioned Admin', 'Provisioned-Admin-Password-123', 'Admin')
        before = self.accounts.get_user(self.email)
        failed = self.verify(challenge)
        self.assertEqual(failed.status_code, 409)
        self.assertEqual(self.accounts.get_user(self.email), before)
        self.assertIsNotNone(self.accounts.authenticate(self.email, 'Provisioned-Admin-Password-123'))
        self.assertIsNone(self.accounts.authenticate(self.email, self.password))
        self.assertEqual(storage.load_users(), {})

    def test_parallel_verify_creates_exactly_one_account_profile_and_signup_audit(self):
        challenge = self.start()

        def verify(_):
            with TestClient(api.app) as client:
                return self.verify(challenge, client=client).status_code

        with ThreadPoolExecutor(max_workers=4) as pool:
            statuses = list(pool.map(verify, range(4)))
        self.assertEqual(statuses.count(201), 1)
        self.assertEqual(statuses.count(400), 3)
        self.assertEqual(set(storage.load_users()), {self.email})
        self.assertEqual(len(self.accounts.audit_history(self.email)), 1)
        with self.accounts._connection() as connection:
            verified_at = connection.execute('SELECT email_verified_at FROM accounts WHERE email = ?',
                                             (self.email,)).fetchone()[0]
        self.assertTrue(verified_at)

    def test_failed_profile_write_does_not_create_login_or_consume_the_otp(self):
        challenge = self.start()
        with patch_api('save_users', side_effect=OSError('PRIVATE_STORAGE_FAILURE')):
            failed = self.verify(challenge)
        self.assertEqual(failed.status_code, 503)
        self.assertNotIn('PRIVATE_STORAGE_FAILURE', failed.text)
        self.assertIsNone(self.accounts.get_user(self.email))
        self.assertEqual(storage.load_users(), {})
        self.assertEqual(self.verify(challenge).status_code, 201)

    def test_delivery_failure_cannot_be_bypassed_even_with_the_actual_generated_code(self):
        with patch.object(registration_mail, 'send_registration_code', return_value=False), \
                patch.object(registration_verification_store.secrets, 'randbelow', return_value=123456):
            challenge = self.start()
        self.assertEqual(self.verify(challenge, '123456').status_code, 400)
        self.assertIsNone(self.accounts.get_user(self.email))
        self.assertEqual(storage.load_users(), {})

    def test_expired_registration_otp_cannot_materialize_credentials(self):
        with patch.object(registration_verification_store, '_timestamp', return_value=1_800_000_000):
            challenge = self.start()
        with patch.object(registration_verification_store, '_timestamp', return_value=1_800_000_600):
            expired = self.verify(challenge)
        self.assertEqual(expired.status_code, 400)
        self.assertIsNone(self.accounts.get_user(self.email))
        self.assertEqual(storage.load_users(), {})

    def test_validation_errors_do_not_echo_passwords_codes_or_untrusted_grants(self):
        invalid_requests = [('/api/v1/auth/register', self.payload(password='PwdEcho123'), 'PwdEcho123'),
                            ('/api/v1/auth/register/verify', {'challenge_id': 'a' * 43, 'code': 'SECRET'}, 'SECRET'),
                            ('/api/v1/auth/register/resend', {'challenge_id': 'PRIVATE_HANDLE'}, 'PRIVATE_HANDLE')]
        for path, payload, secret in invalid_requests:
            with self.subTest(path=path):
                response = self.client.post(path, json=payload)
                self.assertEqual(response.status_code, 422)
                self.assertNotIn(secret, response.text)
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
        self.assertEqual(self.signup_mail, [])


if __name__ == '__main__':
    unittest.main()
