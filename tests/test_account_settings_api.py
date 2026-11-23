"""Self-service settings and credential changes use isolated JSON/SQLite stores."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import api
from homenest.auth import auth_store
from homenest.auth.auth_store import AccountStore
from homenest.auth.internal_auth import issue_token
from homenest.data import storage
from tests.api_patch import patch_api


class AccountSettingsAPITests(unittest.TestCase):
    password = 'Original-Password-123'
    new_password = 'Replacement-Password-456'
    settings = {'full_name': 'Updated name', 'phone': '0901234567',
                'contact_email': 'contact@example.test', 'bio': 'Updated profile',
                'default_listing_status': 'Cho thuê', 'page_size': 18, 'header_background': 'solid'}

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='homenest-account-settings-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.store = AccountStore(self.root / 'accounts.sqlite3')
        for patcher in (
            patch_api('AccountStore', return_value=self.store),
            patch.object(auth_store, 'PBKDF2_ITERATIONS', 1000),
            patch.dict(os.environ, {'AUTH_JWT_SECRET': 'settings-test-signing-key-more-than-32-bytes'}),
            patch.multiple(storage, DATA_FILE=self.root / 'properties.json',
                           USERS_FILE=self.root / 'users.json', MESSAGES_FILE=self.root / 'messages.json',
                           FORUM_FILE=self.root / 'forum.json'),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = TestClient(api.app)
        self.addCleanup(self.client.close)
        self.accounts = {}
        for role in ('User', 'Manager', 'Admin'):
            email = role.lower() + '@example.test'
            user = self.store.create_account(email, role + ' Name', self.password, role)
            self.accounts[role] = {**user, **issue_token(user)}
        storage.save_users({})

    def headers(self, role='User'):
        return {'Authorization': 'Bearer ' + self.accounts[role]['access_token']}

    def post(self, path, body, role='User'):
        return self.client.post('/api/v1/account/' + path, json=body, headers=self.headers(role))

    def browser_handles(self, role='User'):
        return [self.store.create_browser_session(self.accounts[role]['email'], 0,
                                                  int(time.time()) + 300)['browser_session']
                for _ in range(2)]

    def assert_handles_valid(self, handles, valid):
        for handle in handles:
            if valid:
                self.store.restore_browser_session(handle)
            else:
                with self.assertRaises(ValueError):
                    self.store.restore_browser_session(handle)

    def test_all_internal_roles_read_safe_settings_with_functional_defaults(self):
        for role, account in self.accounts.items():
            response = self.client.get('/api/v1/account/settings', headers=self.headers(role))
            self.assertEqual(response.status_code, 200)
            body = response.json()
            self.assertEqual(body['user']['email'], account['email'])
            self.assertEqual(body['user']['role'], role)
            self.assertEqual(body['profile'], {
                'full_name': account['full_name'], 'phone': '', 'contact_email': account['email'],
                'bio': '', 'default_listing_status': 'Bán', 'page_size': 9, 'header_background': 'cover',
                'avatar_image': '', 'cover_image': '',
            })
            for secret in ('password_hash', 'password_salt', 'session_version', 'admin_note', self.password):
                self.assertNotIn(secret, json.dumps(body))

    def test_all_roles_update_only_their_profile_and_preserve_media_and_favorites(self):
        profiles = {account['email']: {'favorites': [1, 3], 'avatar_image': 'avatar.jpg',
                    'cover_image': 'cover.jpg', 'custom': 'preserved'}
                    for account in self.accounts.values()}
        storage.save_users(profiles)
        for role, account in self.accounts.items():
            expected_others = {email: profile for email, profile in storage.load_users().items()
                               if email != account['email']}
            response = self.post('settings', self.settings, role)
            self.assertEqual(response.status_code, 200)
            body = response.json()
            self.assertEqual(body['user']['role'], role)
            self.assertEqual(body['user']['email'], account['email'])
            self.assertEqual(body['profile'], {**self.settings, 'avatar_image': 'avatar.jpg',
                                               'cover_image': 'cover.jpg'})
            self.assertEqual(self.store.get_user(account['email'])['full_name'], self.settings['full_name'])
            saved = storage.load_users()
            self.assertEqual({email: value for email, value in saved.items() if email != account['email']},
                             expected_others)
            self.assertEqual(saved[account['email']]['favorites'], [1, 3])
            self.assertEqual(saved[account['email']]['custom'], 'preserved')
            self.assertEqual(saved[account['email']]['email'], self.settings['contact_email'])
            self.assertEqual(self.store.get_session_version(account['email']), 0)
        # Existing role restrictions on the legacy endpoint remain intact.
        legacy = self.client.post('/api/v1/auth/profile', headers=self.headers('Admin'),
                                  json={'full_name': 'Legacy attempt'})
        self.assertEqual(legacy.status_code, 403)

    def test_settings_reject_unknown_identity_fields_and_non_strict_preferences(self):
        invalid = [
            {'role': 'Admin'}, {'email': 'other@example.test'}, {'user_id': 'other@example.test'},
            {'session_version': 5}, {'avatar_image': '../secrets'}, {'page_size': True},
            {'page_size': 9.0}, {'page_size': '9'}, {'page_size': 10}, {'page_size': 0},
            {'default_listing_status': 'invalid'}, {'header_background': 'invalid'}, {'full_name': '   '},
            {'contact_email': 'not-an-email'}, {'phone': 123}, {'bio': None},
        ]
        original = storage.USERS_FILE.read_bytes()
        for change in invalid:
            with self.subTest(change=change):
                self.assertEqual(self.post('settings', {**self.settings, **change}).status_code, 422)
                self.assertEqual(storage.USERS_FILE.read_bytes(), original)
                self.assertEqual(self.store.get_user(self.accounts['User']['email'])['full_name'], 'User Name')

    def test_every_account_endpoint_requires_authentication(self):
        calls = [('GET', 'settings', None), ('POST', 'settings', self.settings),
                 ('POST', 'password', {'current_password': self.password, 'new_password': self.new_password}),
                 ('POST', 'sessions/revoke', {'current_password': self.password})]
        for method, path, payload in calls:
            response = self.client.request(method, '/api/v1/account/' + path, json=payload)
            self.assertEqual(response.status_code, 401)

    def test_oidc_identity_cannot_use_internal_account_endpoints(self):
        claims = {'iss': 'https://identity.example.test', 'sub': 'external-user',
                  'email': self.accounts['User']['email']}
        with patch_api('verify_id_token', return_value=claims):
            headers = {'Authorization': 'Bearer external-token'}
            for method, path, payload in [
                ('GET', 'settings', None), ('POST', 'settings', self.settings),
                ('POST', 'password', {'current_password': self.password, 'new_password': self.new_password}),
                ('POST', 'sessions/revoke', {'current_password': self.password}),
            ]:
                response = self.client.request(method, '/api/v1/account/' + path, headers=headers, json=payload)
                self.assertEqual(response.status_code, 403)

    def test_wrong_current_password_never_changes_credentials_or_revokes_sessions(self):
        handles = self.browser_handles()
        email = self.accounts['User']['email']
        for path, payload in [('password', {'new_password': self.new_password}), ('sessions/revoke', {})]:
            response = self.post(path, {'current_password': 'Incorrect-Password-123', **payload})
            self.assertEqual(response.status_code, 422)
            self.assertIn('Mật khẩu hiện tại', response.json()['detail'])
            self.assertEqual(self.store.get_session_version(email), 0)
            self.assert_handles_valid(handles, True)
            self.assertIsNotNone(self.store.authenticate(email, self.password))
            self.assertEqual(self.store.audit_history(email), [])

    def test_password_change_for_all_roles_revokes_all_tokens_and_browser_handles(self):
        for role, account in self.accounts.items():
            handles = self.browser_handles(role)
            response = self.post('password', {'current_password': self.password,
                                              'new_password': self.new_password}, role)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {'changed': True})
            self.assertEqual(self.store.get_session_version(account['email']), 1)
            self.assertEqual(self.client.get('/api/v1/account/settings', headers=self.headers(role)).status_code, 401)
            self.assert_handles_valid(handles, False)
            self.assertIsNone(self.store.authenticate(account['email'], self.password))
            login = self.client.post('/api/v1/auth/login', json={
                'email': account['email'], 'password': self.new_password,
            })
            self.assertEqual(login.status_code, 200)
            self.assertEqual(login.json()['role'], role)
            audit = self.store.audit_history(account['email'])
            self.assertEqual(audit[0]['action'], 'change_password')
            for secret in (self.password, self.new_password, *handles, account['access_token']):
                self.assertNotIn(secret, json.dumps(audit))
            with self.store._connection() as connection:
                self.assertEqual(connection.execute('SELECT COUNT(*) FROM browser_sessions WHERE email = ?',
                                                     (account['email'],)).fetchone()[0], 0)

    def test_revoke_all_sessions_preserves_password_and_other_accounts(self):
        handles = self.browser_handles()
        response = self.post('sessions/revoke', {'current_password': self.password})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'revoked': True})
        self.assertEqual(self.store.get_session_version(self.accounts['User']['email']), 1)
        self.assert_handles_valid(handles, False)
        self.assertEqual(self.client.get('/api/v1/account/settings', headers=self.headers()).status_code, 401)
        self.assertIsNotNone(self.store.authenticate(self.accounts['User']['email'], self.password))
        for role in ('Manager', 'Admin'):
            self.assertEqual(self.client.get('/api/v1/account/settings', headers=self.headers(role)).status_code, 200)

    def test_manager_and_admin_can_revoke_their_own_sessions(self):
        for role in ('Manager', 'Admin'):
            handles = self.browser_handles(role)
            response = self.post('sessions/revoke', {'current_password': self.password}, role)
            self.assertEqual(response.status_code, 200)
            self.assert_handles_valid(handles, False)
            self.assertEqual(self.client.get('/api/v1/account/settings', headers=self.headers(role)).status_code, 401)
            self.assertIsNotNone(self.store.authenticate(self.accounts[role]['email'], self.password))

    def test_invalid_or_unchanged_password_and_untrusted_version_are_rejected(self):
        for password in ('short', self.password, ' leading-spaces-password', 'trailing-spaces-password ', 'x' * 129):
            self.assertEqual(self.post('password', {'current_password': self.password,
                                                   'new_password': password}).status_code, 422)
        for path, payload in [('password', {'new_password': self.new_password}), ('sessions/revoke', {})]:
            self.assertEqual(self.post(path, {'current_password': self.password, 'session_version': 0,
                                              **payload}).status_code, 422)
        self.assertEqual(self.store.get_session_version(self.accounts['User']['email']), 0)

    def test_settings_failure_rolls_back_sql_identity_audit_and_json(self):
        original_json = storage.USERS_FILE.read_bytes()
        email = self.accounts['User']['email']
        with patch_api('save_users', side_effect=OSError('Fixture disk failure')):
            response = self.post('settings', self.settings)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(storage.USERS_FILE.read_bytes(), original_json)
        self.assertEqual(self.store.get_user(email)['full_name'], 'User Name')
        self.assertEqual(self.store.audit_history(email), [])

    def test_credential_audit_failure_rolls_back_password_version_and_browser_deletion(self):
        handles = self.browser_handles()
        email = self.accounts['User']['email']
        for operation in (
            lambda: self.store.change_own_password(email, self.password, self.new_password, session_version=0),
            lambda: self.store.revoke_own_sessions(email, self.password, session_version=0),
        ):
            with patch.object(self.store, '_audit', side_effect=RuntimeError('Fixture audit failure')):
                with self.assertRaisesRegex(RuntimeError, 'Fixture audit failure'):
                    operation()
            self.assertEqual(self.store.get_session_version(email), 0)
            self.assertIsNotNone(self.store.authenticate(email, self.password))
            self.assertIsNone(self.store.authenticate(email, self.new_password))
            self.assert_handles_valid(handles, True)

    def test_revocation_after_request_authentication_blocks_password_write(self):
        email = self.accounts['User']['email']
        original = self.store.change_own_password

        def revoke_then_change(*args, **kwargs):
            self.store.revoke_own_sessions(email, self.password, session_version=0)
            return original(*args, **kwargs)

        with patch.object(self.store, 'change_own_password', side_effect=revoke_then_change):
            response = self.post('password', {'current_password': self.password, 'new_password': self.new_password})
        self.assertEqual(response.status_code, 401)
        self.assertIsNotNone(self.store.authenticate(email, self.password))
        self.assertIsNone(self.store.authenticate(email, self.new_password))
        self.assertEqual([item['action'] for item in self.store.audit_history(email)], ['revoke_sessions'])

    def test_revocation_after_request_authentication_blocks_settings_write(self):
        email = self.accounts['User']['email']
        original = self.store.update_own_settings

        def revoke_then_update(*args, **kwargs):
            self.store.revoke_own_sessions(email, self.password, session_version=0)
            return original(*args, **kwargs)

        with patch.object(self.store, 'update_own_settings', side_effect=revoke_then_update):
            response = self.post('settings', self.settings)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(storage.load_users(), {})
        self.assertEqual(self.store.get_user(email)['full_name'], 'User Name')

    def test_stale_revoke_request_cannot_invalidate_a_newer_browser_session(self):
        email = self.accounts['User']['email']
        original = self.store.revoke_own_sessions
        fresh_handles = []

        def revoke_then_open_new_session(*args, **kwargs):
            original(email, self.password, session_version=0)
            fresh_handles.append(self.store.create_browser_session(
                email, 1, int(time.time()) + 300)['browser_session'])
            return original(*args, **kwargs)

        with patch.object(self.store, 'revoke_own_sessions', side_effect=revoke_then_open_new_session):
            response = self.post('sessions/revoke', {'current_password': self.password})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.store.get_session_version(email), 1)
        self.assert_handles_valid(fresh_handles, True)

    def test_two_simultaneous_password_changes_accept_only_current_session_version(self):
        email = self.accounts['User']['email']
        barrier = threading.Barrier(2)
        passwords = ['First-Replacement-Password-123', 'Second-Replacement-Password-123']

        def change(password):
            barrier.wait(timeout=3)
            try:
                self.store.change_own_password(email, self.password, password, session_version=0)
                return True
            except PermissionError:
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(change, passwords))
        self.assertEqual(sum(results), 1)
        self.assertEqual(self.store.get_session_version(email), 1)
        for password, succeeded in zip(passwords, results):
            self.assertEqual(self.store.authenticate(email, password) is not None, succeeded)


if __name__ == '__main__':
    unittest.main()
