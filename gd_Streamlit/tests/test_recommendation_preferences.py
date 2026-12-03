"""Private matching preferences validate consistently across internal/OIDC saves."""

from copy import deepcopy
import json
import math
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from homenest.auth import account_settings
import api
from homenest.auth import auth_store
from homenest.auth.auth_store import AccountStore
from homenest.auth.internal_auth import issue_token
from homenest.recommendations.recommendation_preferences import (MAX_BUDGET_VND, default_recommendation_preferences,
                                        normalize_recommendation_preferences)
from homenest.data import storage
from tests.api_patch import patch_api


PREFERENCES = {'address': '123 Nguyễn Văn Linh', 'district': 'Quận 7',
               'latitude': 10.734, 'longitude': 106.719, 'radius_km': 8,
               'property_types': ['Căn hộ', 'Nhà phố'], 'budget_min': 2_000_000_000,
               'budget_max': 6_000_000_000, 'transaction': 'sale'}


class RecommendationPreferenceNormalizationTests(unittest.TestCase):
    def test_defaults_are_fresh_and_partial_preferences_are_canonical_without_mutation(self):
        first = normalize_recommendation_preferences(None)
        self.assertEqual(first, default_recommendation_preferences())
        first['property_types'].append('Căn hộ')
        self.assertEqual(normalize_recommendation_preferences({})['property_types'], [])
        supplied = {'address': '  123  Nguyễn Văn Linh\nQuận 7 ', 'property_types': ['Nhà phố', 'Căn hộ', 'Nhà phố']}
        before = deepcopy(supplied)
        normalized = normalize_recommendation_preferences(supplied)
        self.assertEqual(normalized['address'], '123 Nguyễn Văn Linh Quận 7')
        self.assertEqual(normalized['property_types'], ['Nhà phố', 'Căn hộ'])
        self.assertEqual(normalized['radius_km'], 10)
        self.assertEqual(supplied, before)

    def test_coordinate_budget_and_radius_boundaries_preserve_explicit_zero(self):
        normalized = normalize_recommendation_preferences({
            'latitude': 0, 'longitude': 0, 'radius_km': 1, 'budget_min': 0,
            'budget_max': MAX_BUDGET_VND, 'transaction': 'all'})
        self.assertEqual((normalized['latitude'], normalized['longitude']), (0, 0))
        self.assertEqual(normalized['budget_min'], 0)
        self.assertEqual(normalized['budget_max'], MAX_BUDGET_VND)
        self.assertEqual(normalize_recommendation_preferences({'latitude': -90, 'longitude': 180, 'radius_km': 100})['radius_km'], 100)

    def test_untrusted_shapes_numbers_ranges_and_unknown_fields_are_rejected(self):
        invalid = [[], 'preferences', True, {'owner': 'another-user'}, {'city': 'Hà Nội'},
                   {'address': None}, {'address': 'x' * 301}, {'district': 'x' * 121},
                   {'radius_km': True}, {'radius_km': '10'}, {'radius_km': 0.99}, {'radius_km': 100.01},
                   {'latitude': 10}, {'longitude': 106}, {'latitude': 91, 'longitude': 106},
                   {'latitude': True, 'longitude': 106}, {'latitude': 10, 'longitude': 181},
                   {'latitude': math.nan, 'longitude': 106}, {'radius_km': math.inf},
                   {'budget_min': -1}, {'budget_max': math.inf}, {'budget_min': True},
                   {'budget_max': MAX_BUDGET_VND + 1}, {'budget_min': 2, 'budget_max': 1},
                   {'property_types': 'Căn hộ'}, {'property_types': ['Warehouse']},
                   {'property_types': ['Căn hộ'] * 6}, {'property_types': [True]},
                   {'transaction': None}, {'transaction': 'buy'}]
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_recommendation_preferences(value)


class _Session(dict):
    def __getattr__(self, key):
        return self[key]

    def __setattr__(self, key, value):
        self[key] = value


class RecommendationPreferencePersistenceTests(unittest.TestCase):
    password = 'Original-Password-123'
    settings = {'full_name': 'Member Updated', 'phone': '0901234567',
                'contact_email': 'contact@example.test', 'bio': 'Giới thiệu',
                'default_listing_status': 'Bán', 'page_size': 9, 'header_background': 'cover'}

    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='recommendation-preferences-')
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.store = AccountStore(self.root / 'accounts.sqlite3')
        for patcher in (patch_api('AccountStore', return_value=self.store),
                        patch.object(auth_store, 'PBKDF2_ITERATIONS', 1000),
                        patch.dict(os.environ, {'AUTH_JWT_SECRET': 'preferences-test-secret-more-than-32-bytes'}),
                        patch.multiple(storage, DATA_FILE=self.root / 'properties.json',
                            USERS_FILE=self.root / 'users.json', MESSAGES_FILE=self.root / 'messages.json',
                            FORUM_FILE=self.root / 'forum.json')):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.accounts = {}
        for role in ('User', 'Manager', 'Admin'):
            user = self.store.create_account(role.lower() + '@example.test', role, self.password, role)
            self.accounts[role] = {**user, **issue_token(user)}
        storage.save_users({})
        storage.save_properties([])
        storage.save_forum_posts([])
        storage.save_messages([])
        self.client = TestClient(api.app)
        self.addCleanup(self.client.close)

    def headers(self, role='User'):
        return {'Authorization': 'Bearer ' + self.accounts[role]['access_token']}

    def post(self, payload, role='User'):
        return self.client.post('/api/v1/account/settings', json=payload, headers=self.headers(role))

    def test_own_preferences_are_canonical_and_unrelated_accounts_are_never_changed(self):
        other_email = self.accounts['Manager']['email']
        other = {'full_name': 'Manager', 'recommendation_preferences': {'district': 'Ba Đình'}}
        storage.save_users({other_email: deepcopy(other)})
        response = self.post(self.settings | {'recommendation_preferences': PREFERENCES})
        self.assertEqual(response.status_code, 200, response.text)
        expected = normalize_recommendation_preferences(PREFERENCES)
        self.assertEqual(response.json()['profile']['recommendation_preferences'], expected)
        self.assertEqual(storage.load_users()[self.accounts['User']['email']]['recommendation_preferences'], expected)
        self.assertEqual(storage.load_users()[other_email], other)
        user_response = self.client.get('/api/v1/account/settings', headers=self.headers())
        self.assertEqual(user_response.json()['profile']['recommendation_preferences'], expected)
        manager_response = self.client.get('/api/v1/account/settings', headers=self.headers('Manager'))
        self.assertEqual(manager_response.json()['profile']['recommendation_preferences']['district'], 'Ba Đình')
        self.assertNotIn('123 Nguyễn Văn Linh', manager_response.text)
        forged = self.post(self.settings | {'recommendation_preferences': PREFERENCES,
                                           'username': other_email})
        self.assertEqual(forged.status_code, 422)
        self.assertEqual(storage.load_users()[other_email], other)

    def test_omitting_preferences_preserves_them_during_profile_and_appearance_saves(self):
        email = self.accounts['User']['email']
        preferences = normalize_recommendation_preferences(PREFERENCES)
        storage.save_users({email: {'recommendation_preferences': preferences, 'favorites': [1, 4]}})
        response = self.post(self.settings | {'header_background': 'solid'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(storage.load_users()[email]['recommendation_preferences'], preferences)
        profile = self.client.post('/api/v1/auth/profile', json={
            'full_name': 'Member Renamed', 'phone': '', 'bio': '', 'contact_email': ''}, headers=self.headers())
        self.assertEqual(profile.status_code, 200, profile.text)
        self.assertEqual(storage.load_users()[email]['recommendation_preferences'], preferences)
        self.assertEqual(storage.load_users()[email]['favorites'], [1, 4])

    def test_explicit_empty_preferences_reset_to_defaults_without_changing_other_profiles(self):
        email = self.accounts['User']['email']
        storage.save_users({email: {'recommendation_preferences': PREFERENCES, 'favorites': [2]},
                            'another-user': {'recommendation_preferences': {'district': 'Ba Đình'}}})
        result = self.post(self.settings | {'recommendation_preferences': {}})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()['profile']['recommendation_preferences'], default_recommendation_preferences())
        saved = storage.load_users()
        self.assertEqual(saved[email]['favorites'], [2])
        self.assertEqual(saved['another-user']['recommendation_preferences'], {'district': 'Ba Đình'})

    def test_legacy_profiles_omit_new_field_and_invalid_saved_values_are_projected_safely(self):
        response = self.client.get('/api/v1/account/settings', headers=self.headers())
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('recommendation_preferences', response.json()['profile'])
        self.assertEqual(self.post(self.settings).status_code, 200)
        email = self.accounts['User']['email']
        self.assertNotIn('recommendation_preferences', storage.load_users()[email])
        users = storage.load_users()
        users[email]['recommendation_preferences'] = {'private_unsupported_key': 'PRIVATE_LOCATION_SENTINEL'}
        storage.save_users(users)
        safe = self.client.get('/api/v1/account/settings', headers=self.headers())
        self.assertEqual(safe.status_code, 200)
        self.assertEqual(safe.json()['profile']['recommendation_preferences'], default_recommendation_preferences())
        self.assertNotIn('PRIVATE_LOCATION_SENTINEL', safe.text)

    def test_invalid_preferences_do_not_write_profile_or_database_name(self):
        before = storage.load_users()
        previous_name = self.store.get_user(self.accounts['User']['email'])['full_name']
        invalid = [None, [], {'unknown': True}, {'radius_km': True}, {'radius_km': '5'},
                   {'budget_min': 100, 'budget_max': 99}, {'latitude': 10},
                   {'latitude': 10, 'longitude': 106, 'budget_max': -1}, {'property_types': ['Office']}]
        for preferences in invalid:
            with self.subTest(preferences=preferences):
                response = self.post(self.settings | {'recommendation_preferences': preferences})
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(storage.load_users(), before)
                self.assertEqual(self.store.get_user(self.accounts['User']['email'])['full_name'], previous_name)

    def test_city_edit_invalidates_old_coordinates_but_preserves_other_preferences(self):
        email = self.accounts['User']['email']
        preferences = normalize_recommendation_preferences(PREFERENCES)
        storage.save_users({email: {'city': 'TP.HCM', 'recommendation_preferences': preferences}})
        saved = self.post(self.settings | {'city': 'Hà Nội'})
        self.assertEqual(saved.status_code, 200, saved.text)
        changed = storage.load_users()[email]['recommendation_preferences']
        self.assertIsNone(changed['latitude'])
        self.assertIsNone(changed['longitude'])
        self.assertEqual(changed['budget_max'], preferences['budget_max'])
        self.assertEqual(changed['property_types'], preferences['property_types'])
        new_point = {**preferences, 'latitude': 21.028, 'longitude': 105.834}
        explicit = self.post(self.settings | {'city': 'Hà Nội', 'recommendation_preferences': new_point})
        self.assertEqual(explicit.status_code, 200)
        self.assertEqual(storage.load_users()[email]['recommendation_preferences']['latitude'], 21.028)

    def test_raw_non_finite_json_and_password_errors_return_422_without_echoing_input(self):
        for token in ('NaN', 'Infinity', '-Infinity'):
            content = json.dumps(self.settings)[:-1] + ',"recommendation_preferences":{"radius_km":' + token + '}}'
            with self.subTest(token=token):
                response = self.client.post('/api/v1/account/settings', content=content,
                    headers={**self.headers(), 'Content-Type': 'application/json'})
                self.assertEqual(response.status_code, 422, response.text)
                self.assertNotIn(token, response.text)
                self.assertNotIn('input', response.text)
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
        response = self.client.post('/api/v1/account/password', json={
            'current_password': 'CURRENT_PASSWORD_SECRET', 'new_password': 'TooShort'}, headers=self.headers())
        self.assertEqual(response.status_code, 422)
        self.assertNotIn('TooShort', response.text)
        self.assertNotIn('CURRENT_PASSWORD_SECRET', response.text)

    def test_admin_account_detail_does_not_disclose_private_recommendation_coordinates(self):
        email = self.accounts['User']['email']
        storage.save_users({email: {'recommendation_preferences': PREFERENCES}})
        response = self.client.get('/api/v1/admin/users/' + email, headers=self.headers('Admin'))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn('recommendation_preferences', response.text)
        self.assertNotIn('123 Nguyễn Văn Linh', response.text)
        anonymous = self.client.get('/api/v1/account/settings')
        self.assertEqual(anonymous.status_code, 401)

    def test_oidc_save_targets_verified_subject_and_preserves_preferences_and_other_profiles(self):
        preferences = normalize_recommendation_preferences(PREFERENCES)
        profile = {'full_name': 'OIDC Member', 'email': 'oidc-contact@example.test',
                   'recommendation_preferences': preferences, 'header_background': 'cover'}
        other = {'full_name': 'Other', 'recommendation_preferences': {'district': 'Ba Đình'}}
        storage.save_users({'provider:subject': {**profile, 'favorites': [7]}, 'other': deepcopy(other)})
        session = _Session(username='provider:subject', role='User', auth_mode='oidc', display_name='OIDC Member')
        with patch.object(account_settings.st, 'session_state', session), \
                patch.object(account_settings, 'current_identity', return_value={'username': 'provider:subject'}), \
                patch.object(account_settings, 'update_account_settings') as api_update:
            self.assertEqual(account_settings._payload(profile)['recommendation_preferences'], preferences)
            account_settings._save_settings(profile, header_background='solid')
            updated = normalize_recommendation_preferences({'district': 'Thủ Đức', 'radius_km': 15})
            account_settings._save_settings(profile, recommendation_preferences=updated)
            with self.assertRaises(ValueError):
                account_settings._save_settings(profile, recommendation_preferences={'latitude': True, 'longitude': 1})
            with self.assertRaises(ValueError):
                account_settings._save_settings(profile, recommendation_preferences=None)
        saved = storage.load_users()
        self.assertEqual(saved['provider:subject']['recommendation_preferences'], updated)
        self.assertEqual(saved['provider:subject']['favorites'], [7])
        self.assertEqual(saved['other'], other)
        api_update.assert_not_called()

    def test_local_city_edit_clears_carried_coordinates_for_internal_and_oidc_saves(self):
        profile = {'full_name': 'Member', 'city': 'TP.HCM', 'email': 'member@example.test',
                   'recommendation_preferences': normalize_recommendation_preferences(PREFERENCES)}
        identity = {'username': 'subject'}
        session = _Session(username='subject', role='User', auth_mode='internal', display_name='Member')
        with patch.object(account_settings.st, 'session_state', session), \
                patch.object(account_settings, 'current_identity', return_value=identity), \
                patch.object(account_settings, 'api_bearer_token', return_value='test-token'), \
                patch.object(account_settings, 'update_account_settings', return_value={'user': {'full_name': 'Member'}}) as remote:
            account_settings._save_settings(profile, city='Hà Nội')
            sent = remote.call_args.args[0]['recommendation_preferences']
            self.assertIsNone(sent['latitude'])
            self.assertIsNone(sent['longitude'])
            session['auth_mode'] = 'oidc'
            storage.save_users({'subject': profile})
            account_settings._save_settings(profile, city='Hà Nội')
            self.assertIsNone(storage.load_users()['subject']['recommendation_preferences']['latitude'])


if __name__ == '__main__':
    unittest.main()
