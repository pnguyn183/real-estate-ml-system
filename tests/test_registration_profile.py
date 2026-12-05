"""Public signup requires a complete profile without weakening provisioning."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import api
from homenest.auth.auth_store import AccountStore
from homenest.auth.registration_profile import PURPOSE_LABELS, validate_registration_profile
from homenest.data import storage
from homenest.auth import registration_mail
from tests.api_patch import patch_api


def signup_payload(**changes):
    return {
        'email': 'person@example.test', 'full_name': 'Nguyễn Minh Anh',
        'password': 'Signup-Password-123', 'phone': '+84 912 345 678',
        'city': '  Thành phố Hồ Chí Minh  ', 'purpose': 'buy',
        'bio': '  Tôi đang tìm một căn hộ cho gia đình.  ', **changes,
    }


class RegistrationProfileValidationTests(unittest.TestCase):
    def profile(self, **changes):
        payload = signup_payload(**changes)
        return validate_registration_profile(**{key: payload[key] for key in ('phone', 'city', 'purpose', 'bio')})

    def test_normalizes_mobile_and_landline_without_claiming_number_verification(self):
        for value, expected in (('+84 912 345 678', '0912345678'), ('0912.345.678', '0912345678'),
                                ('(028) 3822 1234', '02838221234'), ('+84-28-3822-1234', '02838221234')):
            with self.subTest(phone=value):
                self.assertEqual(self.profile(phone=value)['phone'], expected)
        self.assertEqual(self.profile()['city'], 'Thành phố Hồ Chí Minh')
        self.assertEqual(self.profile()['bio'], 'Tôi đang tìm một căn hộ cho gia đình.')
        for purpose in PURPOSE_LABELS:
            self.assertEqual(self.profile(purpose=purpose)['purpose'], purpose)

    def test_missing_invalid_or_oversized_profile_fields_are_rejected(self):
        invalid = {
            'phone': ['', '123', '+12025550123', '084912345678', '09123456789', '0912345678x',
                      '0912345678\x00', True, [], None],
            'city': ['', ' ', 'A', 'x' * 121, 'Hà Nội\nHải Phòng', None, 123],
            'purpose': ['', 'Admin', 'BUY', 'unknown', [], None],
            'bio': ['', ' ngắn ', 'x' * 2001, 'Hello\x00world', None, {}],
        }
        for field, values in invalid.items():
            for value in values:
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    self.profile(**{field: value})


class RegistrationProfileAPITests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='homenest-signup-profile-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.store = AccountStore(self.root / 'accounts.sqlite3')
        self.deliveries = {}
        for patcher in (
            patch_api('AccountStore', return_value=self.store),
            patch('homenest.auth.auth_store.PBKDF2_ITERATIONS', 1000),
            patch.dict(os.environ, {'AUTH_JWT_SECRET': 'signup-test-secret-at-least-thirty-two-characters'}),
            patch.object(registration_mail, 'registration_mail_configured', return_value=True),
            patch.object(registration_mail, 'send_registration_code', side_effect=self.deliver_code),
            patch.multiple(storage, USERS_FILE=self.root / 'users.json',
                           DATA_FILE=self.root / 'properties.json',
                           MESSAGES_FILE=self.root / 'messages.json', FORUM_FILE=self.root / 'forum.json'),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        storage.save_users({})
        storage.save_properties([])
        storage.save_messages([])
        storage.save_forum_posts([])
        self.client = TestClient(api.app)
        self.addCleanup(self.client.close)

    def register(self, payload=None):
        payload = payload or signup_payload()
        pending = self.client.post('/api/v1/auth/register', json=payload)
        if pending.status_code != 202:
            return pending
        self.assertIsNone(self.store.get_user(payload['email']))
        return self.client.post('/api/v1/auth/register/verify', json={
            'challenge_id': pending.json()['challenge_id'],
            'code': self.deliveries[payload['email'].strip().casefold()],
        })

    def deliver_code(self, email, code, **kwargs):
        self.deliveries[email] = code
        return True

    def test_signup_persists_normalized_complete_profile_and_regular_user_session(self):
        response = self.register()
        self.assertEqual(response.status_code, 201, response.text)
        account = response.json()
        self.assertEqual(account['role'], 'User')
        profile = storage.load_users()['person@example.test']
        self.assertEqual(profile, {
            'email': 'person@example.test', 'full_name': 'Nguyễn Minh Anh',
            'phone': '0912345678', 'city': 'Thành phố Hồ Chí Minh', 'purpose': 'buy',
            'bio': 'Tôi đang tìm một căn hộ cho gia đình.',
        })
        self.assertNotIn('Signup-Password-123', json.dumps(storage.load_users()))
        self.assertNotIn('password', account)
        headers = {'Authorization': f'Bearer {account["access_token"]}'}
        self.assertEqual(self.client.get('/api/v1/auth/me', headers=headers).json()['user']['email'],
                         'person@example.test')

    def test_all_profile_fields_required_and_roles_cannot_be_submitted_publicly(self):
        for field in ('phone', 'city', 'purpose', 'bio'):
            payload = signup_payload()
            payload.pop(field)
            with self.subTest(field=field):
                self.assertEqual(self.register(payload).status_code, 422)
        for extra in ({'role': 'Admin'}, {'is_active': True}, {'admin_note': 'Forged'}):
            with self.subTest(extra=extra):
                self.assertEqual(self.register(signup_payload(**extra)).status_code, 422)
        self.assertIsNone(self.store.get_user('person@example.test'))
        self.assertEqual(storage.load_users(), {})

    def test_invalid_profile_fails_before_credentials_or_profile_are_created(self):
        for changes in ({'phone': '+12025550123'}, {'city': ' '}, {'purpose': 'Admin'},
                        {'bio': 'too short'}, {'bio': ['private']}, {'phone': True}):
            with self.subTest(changes=changes):
                self.assertEqual(self.register(signup_payload(**changes)).status_code, 422)
        self.assertIsNone(self.store.get_user('person@example.test'))
        self.assertEqual(storage.load_users(), {})

    def test_profile_write_failure_rolls_back_credentials_and_preserves_users(self):
        original = {'existing@example.test': {'full_name': 'Existing', 'favorites': [1]}}
        storage.save_users(original)
        pending = self.client.post('/api/v1/auth/register', json=signup_payload())
        verification = {'challenge_id': pending.json()['challenge_id'],
                        'code': self.deliveries['person@example.test']}
        with patch_api('save_users', side_effect=OSError('simulated disk unavailable')):
            failed = self.client.post('/api/v1/auth/register/verify', json=verification)
        self.assertEqual(failed.status_code, 503)
        self.assertIsNone(self.store.get_user('person@example.test'))
        self.assertEqual(storage.load_users(), original)
        self.assertEqual(self.client.post('/api/v1/auth/register/verify', json=verification).status_code, 201)

    def test_duplicate_signup_preserves_original_profile_and_account(self):
        self.assertEqual(self.register().status_code, 201)
        original = deepcopy(storage.load_users())
        duplicate = self.register(signup_payload(email='PERSON@EXAMPLE.TEST', city='Hà Nội', purpose='rent'))
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(storage.load_users(), original)
        self.assertEqual(self.store.get_user('person@example.test')['full_name'], 'Nguyễn Minh Anh')

    def test_concurrent_signup_keeps_both_profiles_under_the_users_transaction(self):
        def create(index):
            with TestClient(api.app) as client:
                email = f'person-{index}@example.test'
                pending = client.post('/api/v1/auth/register', json=signup_payload(email=email))
                if pending.status_code != 202:
                    return pending.status_code
                return client.post('/api/v1/auth/register/verify', json={
                    'challenge_id': pending.json()['challenge_id'], 'code': self.deliveries[email]}).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(create, range(2))), [201, 201])
        self.assertEqual(set(storage.load_users()), {'person-0@example.test', 'person-1@example.test'})

    def test_direct_provisioning_and_admin_create_do_not_require_signup_profile(self):
        self.store.create_user('legacy@example.test', 'Legacy User', 'Legacy-Password-123')
        self.store.create_account('admin@example.test', 'Admin', 'Admin-Password-123', 'Admin')
        token = self.client.post('/api/v1/auth/login', json={
            'email': 'admin@example.test', 'password': 'Admin-Password-123',
        }).json()['access_token']
        headers = {'Authorization': f'Bearer {token}'}
        created = self.client.post('/api/v1/admin/users', headers=headers, json={
            'email': 'provisioned@example.test', 'full_name': 'Provisioned', 'password': 'Provisioned-Password-123',
        })
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.json()['user']['role'], 'User')
        logged_in = self.client.post('/api/v1/auth/login', json={
            'email': 'legacy@example.test', 'password': 'Legacy-Password-123',
        })
        self.assertEqual(logged_in.status_code, 200)

    def test_admin_detail_exposes_signup_city_and_purpose(self):
        self.assertEqual(self.register().status_code, 201)
        self.store.create_account('admin@example.test', 'Admin', 'Admin-Password-123', 'Admin')
        token = self.client.post('/api/v1/auth/login', json={
            'email': 'admin@example.test', 'password': 'Admin-Password-123',
        }).json()['access_token']
        detail = self.client.get('/api/v1/admin/users/person@example.test',
                                 headers={'Authorization': f'Bearer {token}'})
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()['profile']['city'], 'Thành phố Hồ Chí Minh')
        self.assertEqual(detail.json()['profile']['purpose'], 'buy')


if __name__ == '__main__':
    unittest.main()
