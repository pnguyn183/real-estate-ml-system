"""Recovery codes never bypass delivery, single use, revocation or quotas."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from homenest.auth import auth_store
from homenest.auth.auth_store import AccountStore
from homenest.auth.password_reset_store import (PasswordResetStore, RecoveryInvalidError,
                                  RecoveryRateLimitError, CODE_ATTEMPTS)


class PasswordResetStoreTests(unittest.TestCase):
    now = 1_800_000_000
    client = 'client-fixture-1'
    email = 'person@example.test'
    old_password = 'Original-Password-123'
    new_password = 'Replacement-Password-456'

    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='homenest-reset-store-')
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for patcher in (patch.dict(os.environ, {'AUTH_JWT_SECRET': 'recovery-test-secret-at-least-thirty-two-bytes'}),
                        patch.object(auth_store, 'PBKDF2_ITERATIONS', 1000)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.accounts = AccountStore(self.root / 'accounts.sqlite3')
        self.accounts.create_user(self.email, 'Account Owner', self.old_password)
        self.store = PasswordResetStore(self.accounts)

    def request(self, email=None, client=None, now=None):
        return self.store.request(email or self.email, client or self.client, self.now if now is None else now)

    def delivered(self, email=None, now=None):
        request = self.request(email=email, now=now)
        self.store.mark_delivery(request['challenge_id'], True)
        return request

    def grant(self, email=None, now=None):
        request = self.delivered(email=email, now=now)
        result = self.store.verify(request['challenge_id'], request['code'], self.client,
                                   self.now if now is None else now)
        return result['reset_token']

    def assert_invalid(self, operation, *args):
        with self.assertRaises(RecoveryInvalidError) as invalid:
            operation(*args)
        self.assertNotIn(self.email, str(invalid.exception))

    def test_delivered_code_then_new_password_revokes_every_session_and_is_single_use(self):
        handle = self.accounts.create_browser_session(self.email, 0, int(time.time()) + 3600)['browser_session']
        request = self.delivered()
        self.assertRegex(request['code'], r'^[0-9]{6}$')
        self.assertEqual((request['expires_in'], request['retry_after']), (600, 60))
        grant = self.store.verify(request['challenge_id'], request['code'], self.client, self.now + 1)
        self.assert_invalid(self.store.verify, request['challenge_id'], request['code'], self.client, self.now + 2)
        result = self.store.reset(grant['reset_token'], self.new_password, self.client, self.now + 2)
        self.assertEqual(result, {'success': True})
        self.assertIsNone(self.accounts.authenticate(self.email, self.old_password))
        self.assertEqual(self.accounts.authenticate(self.email, self.new_password)['role'], 'User')
        self.assertEqual(self.accounts.get_session_version(self.email), 1)
        with self.assertRaises(ValueError):
            self.accounts.restore_browser_session(handle)
        self.assert_invalid(self.store.reset, grant['reset_token'], 'Another-Password-789', self.client, self.now + 3)
        audit = self.accounts.audit_history(self.email)
        self.assertEqual(audit[0]['action'], 'selfservice_recovery')
        self.assertEqual(audit[0]['details'], {'sessions_revoked': True, 'method': 'email_code'})

    def test_unknown_and_disabled_accounts_get_generic_unusable_decoys(self):
        self.accounts.set_user_status(self.email, False, 'Review', actor='admin')
        for email in (self.email, 'missing@example.test'):
            with self.subTest(email=email):
                request = self.request(email=email)
                self.assertIsNone(request['email'])
                self.assertIsNone(request['code'])
                self.store.mark_delivery(request['challenge_id'], True)
                self.assert_invalid(self.store.verify, request['challenge_id'], '000000', self.client, self.now)
        self.assertFalse(self.accounts.get_user(self.email)['is_active'])

    def test_code_cannot_be_used_before_delivery_or_after_delivery_failure(self):
        request = self.request()
        self.assert_invalid(self.store.verify, request['challenge_id'], request['code'], self.client, self.now)
        self.store.mark_delivery(request['challenge_id'], False)
        self.store.mark_delivery(request['challenge_id'], True)
        self.assert_invalid(self.store.verify, request['challenge_id'], request['code'], self.client, self.now)

    def test_five_wrong_attempts_remain_exhausted_after_store_restart(self):
        request = self.delivered()
        wrong = '999999' if request['code'] != '999999' else '111111'
        for _ in range(CODE_ATTEMPTS):
            self.assert_invalid(self.store.verify, request['challenge_id'], wrong, self.client, self.now)
        restarted = PasswordResetStore(AccountStore(self.accounts.path))
        self.assert_invalid(restarted.verify, request['challenge_id'], request['code'], self.client, self.now)
        with self.accounts._connection() as connection:
            row = connection.execute('SELECT attempts, consumed FROM password_reset_challenges').fetchone()
        self.assertEqual((row['attempts'], row['consumed']), (5, 1))

    def test_last_allowed_attempt_can_succeed_and_other_clients_cannot_consume_code(self):
        request = self.delivered()
        self.assert_invalid(self.store.verify, request['challenge_id'], request['code'], 'other-client', self.now)
        wrong = '111111' if request['code'] != '111111' else '222222'
        for _ in range(CODE_ATTEMPTS - 1):
            self.assert_invalid(self.store.verify, request['challenge_id'], wrong, self.client, self.now)
        grant = self.store.verify(request['challenge_id'], request['code'], self.client, self.now)
        self.assert_invalid(self.store.reset, grant['reset_token'], self.new_password, 'other-client', self.now)
        self.assertEqual(self.store.reset(grant['reset_token'], self.new_password, self.client, self.now), {'success': True})

    def test_code_and_grant_each_expire_at_exact_ten_minute_boundary(self):
        request = self.delivered()
        self.assert_invalid(self.store.verify, request['challenge_id'], request['code'], self.client, self.now + 600)
        grant = self.grant(now=self.now + 600)
        self.assert_invalid(self.store.reset, grant, self.new_password, self.client, self.now + 1200)

    def test_resend_supersedes_prior_codes_grants_and_late_delivery_results(self):
        original = self.delivered()
        grant = self.store.verify(original['challenge_id'], original['code'], self.client, self.now)
        replacement = self.request(now=self.now + 60)
        self.store.mark_delivery(original['challenge_id'], False)
        self.store.mark_delivery(original['challenge_id'], True)
        self.assert_invalid(self.store.verify, original['challenge_id'], original['code'], self.client, self.now + 60)
        self.assert_invalid(self.store.reset, grant['reset_token'], self.new_password, self.client, self.now + 60)
        self.store.mark_delivery(replacement['challenge_id'], True)
        self.assertIn('reset_token', self.store.verify(replacement['challenge_id'], replacement['code'], self.client,
                                                      self.now + 60))

    def test_request_cooldown_and_hourly_email_limit_survive_restart(self):
        self.request()
        with self.assertRaises(RecoveryRateLimitError) as cooldown:
            self.request(client='second-client', now=self.now + 59)
        self.assertEqual(cooldown.exception.retry_after, 1)
        for index in range(1, 5):
            self.request(now=self.now + index * 60)
        restarted = PasswordResetStore(self.accounts)
        with self.assertRaises(RecoveryRateLimitError):
            restarted.request(self.email, 'new-client', self.now + 300)
        self.assertTrue(restarted.request(self.email, 'new-client', self.now + 3600)['challenge_id'])

    def test_client_request_limit_counts_email_cooldown_rejections(self):
        self.request()
        for _ in range(19):
            with self.assertRaises(RecoveryRateLimitError):
                self.request()
        with self.assertRaises(RecoveryRateLimitError):
            self.request(email='unrelated@example.test')

    def test_client_verification_limit_persists_for_nonexistent_challenges(self):
        for _ in range(30):
            self.assert_invalid(self.store.verify, 'a' * 43, '123456', self.client, self.now)
        restarted = PasswordResetStore(self.accounts)
        with self.assertRaises(RecoveryRateLimitError):
            restarted.verify('a' * 43, '123456', self.client, self.now)

    def test_pending_codes_and_grants_are_invalid_after_admin_reset_or_account_lock(self):
        for phase in ('code', 'grant'):
            for change in ('reset', 'lock'):
                with self.subTest(phase=phase, change=change):
                    email = f'{phase}-{change}@example.test'
                    self.accounts.create_user(email, 'Target', self.old_password)
                    request = self.delivered(email=email)
                    grant = self.store.verify(request['challenge_id'], request['code'], self.client, self.now) if phase == 'grant' else None
                    if change == 'reset':
                        self.accounts.reset_user_password(email, 'Admin-Replacement-123', 'Recovery', actor='admin')
                    else:
                        self.accounts.set_user_status(email, False, 'Review', actor='admin')
                    if phase == 'code':
                        self.assert_invalid(self.store.verify, request['challenge_id'], request['code'], self.client, self.now)
                    else:
                        self.assert_invalid(self.store.reset, grant['reset_token'], self.new_password, self.client, self.now)

    def test_all_roles_can_recover_without_changing_role_or_disabled_status(self):
        for role in ('Manager', 'Admin'):
            email = role.lower() + '@example.test'
            self.accounts.create_account(email, role, self.old_password, role)
            token = self.grant(email=email)
            self.store.reset(token, self.new_password, self.client, self.now)
            account = self.accounts.authenticate(email, self.new_password)
            self.assertEqual(account['role'], role)
            self.assertTrue(account['is_active'])

    def test_secrets_are_not_persisted_as_codes_handles_or_plain_hashes(self):
        request = self.delivered()
        grant = self.store.verify(request['challenge_id'], request['code'], self.client, self.now)
        with self.accounts._connection() as connection:
            challenge = dict(connection.execute('SELECT * FROM password_reset_challenges').fetchone())
            stored_grant = dict(connection.execute('SELECT * FROM password_reset_grants').fetchone())
            events = [dict(row) for row in connection.execute('SELECT * FROM password_reset_events')]
        persisted = repr((challenge, stored_grant, events))
        for secret in (request['challenge_id'], request['code'], grant['reset_token'], self.client):
            self.assertNotIn(secret, persisted)
        self.assertNotEqual(challenge['code_digest'], hashlib.sha256(request['code'].encode()).digest())

    def test_parallel_verify_and_reset_each_have_exactly_one_winner(self):
        request = self.delivered()

        def verify(_):
            try:
                return self.store.verify(request['challenge_id'], request['code'], self.client, self.now)
            except RecoveryInvalidError:
                return None

        with ThreadPoolExecutor(max_workers=4) as pool:
            winners = [item for item in pool.map(verify, range(4)) if item]
        self.assertEqual(len(winners), 1)

        def reset(index):
            try:
                return self.store.reset(winners[0]['reset_token'], f'Concurrent-Password-{index}', self.client, self.now)
            except RecoveryInvalidError:
                return None

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = [item for item in pool.map(reset, range(4)) if item]
        self.assertEqual(results, [{'success': True}])
        self.assertEqual(self.accounts.get_session_version(self.email), 1)

    def test_revocation_racing_with_hashing_prevents_commit(self):
        grant = self.grant()
        original = auth_store._hash_password
        revoked = []

        def revoke_during_hash(password, salt):
            result = original(password, salt)
            if not revoked:
                revoked.append(True)
                self.accounts.set_user_status(self.email, False, 'Concurrent lock', actor='admin')
            return result

        with patch.object(auth_store, '_hash_password', side_effect=revoke_during_hash):
            self.assert_invalid(self.store.reset, grant, self.new_password, self.client, self.now)
        self.assertFalse(self.accounts.get_user(self.email)['is_active'])
        self.assertEqual(self.accounts.audit_history(self.email)[0]['action'], 'disable')

    def test_invalid_password_does_not_consume_a_verified_grant(self):
        grant = self.grant()
        for invalid in ('short', ' Leading-Password-123', self.old_password, None):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.store.reset(grant, invalid, self.client, self.now)
        self.assertEqual(self.store.reset(grant, self.new_password, self.client, self.now), {'success': True})

    def test_grant_expiring_during_hashing_cannot_change_credentials(self):
        grant = self.grant()
        with patch('homenest.auth.password_reset_store.time.time', side_effect=[self.now, self.now + 600]):
            self.assert_invalid(self.store.reset, grant, self.new_password, self.client)
        self.assertEqual(self.accounts.get_session_version(self.email), 0)
        self.assertIsNotNone(self.accounts.authenticate(self.email, self.old_password))

    def test_parallel_wrong_guesses_stop_at_five_persisted_attempts(self):
        request = self.delivered()
        wrong = '123456' if request['code'] != '123456' else '654321'

        def guess(_):
            self.assert_invalid(self.store.verify, request['challenge_id'], wrong, self.client, self.now)

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(guess, range(20)))
        with self.accounts._connection() as connection:
            row = connection.execute('SELECT attempts, consumed FROM password_reset_challenges').fetchone()
        self.assertEqual((row['attempts'], row['consumed']), (5, 1))

    def test_audit_failure_rolls_back_password_session_version_and_grant_consumption(self):
        grant = self.grant()
        with patch.object(self.accounts, '_audit', side_effect=OSError('disk unavailable')):
            with self.assertRaises(OSError):
                self.store.reset(grant, self.new_password, self.client, self.now)
        self.assertIsNotNone(self.accounts.authenticate(self.email, self.old_password))
        self.assertEqual(self.accounts.get_session_version(self.email), 0)
        self.assertEqual(self.store.reset(grant, self.new_password, self.client, self.now), {'success': True})

    def test_cleanup_removes_expired_material_and_events_after_twenty_four_hours(self):
        self.grant()
        self.request(email='missing@example.test', now=self.now + 86401)
        with self.accounts._connection() as connection:
            self.assertEqual(connection.execute('SELECT COUNT(*) FROM password_reset_grants').fetchone()[0], 0)
            self.assertEqual(connection.execute('SELECT COUNT(*) FROM password_reset_challenges').fetchone()[0], 1)
            self.assertEqual(connection.execute('SELECT COUNT(*) FROM password_reset_events').fetchone()[0], 2)


if __name__ == '__main__':
    unittest.main()
