import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from joserfc import jwt
from joserfc.jwk import RSAKey

import api
from homenest.auth import google_login, google_login_view, session_auth
from homenest.auth.auth_store import AccountStore
from homenest.data import storage
from homenest.integrations.api_client import ValuationAPIError
from tests.api_patch import patch_api

CLIENT_ID = '1234-homenest.apps.googleusercontent.com'
JWKS_URI = 'https://www.googleapis.com/oauth2/v3/certs'


class GoogleTokenTests(unittest.TestCase):
    def setUp(self):
        self.key = RSAKey.generate_key(2048, parameters={'kid': 'test-key'})
        documents = {
            google_login.GOOGLE_METADATA_URL: {'jwks_uri': JWKS_URI},
            JWKS_URI: {'keys': [self.key.as_dict(private=False)]},
        }
        for patcher in (patch.object(google_login, '_get_json', side_effect=documents.__getitem__),
                        patch.dict(os.environ, {'AUTH_GOOGLE_CLIENT_ID': CLIENT_ID})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def token(self, key=None, **overrides):
        now = int(time.time())
        claims = {'iss': 'https://accounts.google.com', 'aud': CLIENT_ID, 'sub': '1098765',
                  'email': 'Member@Gmail.com', 'email_verified': True, 'name': 'Nguyễn Văn A',
                  'iat': now, 'exp': now + 3600, **overrides}
        return jwt.encode({'alg': 'RS256', 'kid': 'test-key'}, claims, key or self.key)

    def test_valid_token_returns_normalized_identity(self):
        self.assertEqual(google_login.verify_google_id_token(self.token()),
                         {'email': 'member@gmail.com', 'name': 'Nguyễn Văn A', 'sub': '1098765'})

    def test_rejects_wrong_audience_issuer_expiry_and_signature(self):
        other = RSAKey.generate_key(2048, parameters={'kid': 'test-key'})
        for token in (self.token(aud='someone-else.apps.googleusercontent.com'),
                      self.token(iss='https://evil.example'),
                      self.token(exp=int(time.time()) - 5),
                      self.token(key=other)):
            with self.subTest(token=token[:12]), self.assertRaises(HTTPException) as caught:
                google_login.verify_google_id_token(token)
            self.assertEqual(caught.exception.status_code, 401)

    def test_unverified_email_is_refused(self):
        with self.assertRaises(HTTPException) as caught:
            google_login.verify_google_id_token(self.token(email_verified=False))
        self.assertEqual(caught.exception.status_code, 403)

    def test_not_configured_is_503(self):
        with patch.dict(os.environ, {'AUTH_GOOGLE_CLIENT_ID': '',
                                     'HOMENEST_STREAMLIT_SECRETS': str(Path(tempfile.gettempdir()) / 'none.toml')}):
            with self.assertRaises(HTTPException) as caught:
                google_login.verify_google_id_token(self.token())
        self.assertEqual(caught.exception.status_code, 503)

    def test_client_id_is_read_from_google_secrets_only(self):
        with tempfile.TemporaryDirectory() as folder:
            secrets_file = Path(folder) / 'secrets.toml'
            env = {'AUTH_GOOGLE_CLIENT_ID': '', 'HOMENEST_STREAMLIT_SECRETS': str(secrets_file)}
            secrets_file.write_text(
                '[auth]\nclient_id = "%s"\nserver_metadata_url = "%s"\n' % (CLIENT_ID, google_login.GOOGLE_METADATA_URL),
                encoding='utf-8')
            with patch.dict(os.environ, env):
                self.assertEqual(google_login.google_client_id(), CLIENT_ID)
            secrets_file.write_text(
                '[auth]\nclient_id = "x"\nserver_metadata_url = "https://idp.example.test/.well-known"\n',
                encoding='utf-8')
            with patch.dict(os.environ, env):
                self.assertEqual(google_login.google_client_id(), '')


class GoogleAccountApiTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='homenest-google-test-')
        self.addCleanup(self.directory.cleanup)
        profile_store = patch.object(storage, 'USERS_FILE', Path(self.directory.name) / 'users.json')
        profile_store.start()
        self.addCleanup(profile_store.stop)
        storage.save_users({})
        self.store = AccountStore(Path(self.directory.name) / 'accounts.sqlite3')
        for patcher in (patch_api('AccountStore', return_value=self.store),
                        patch.dict(os.environ, {'AUTH_JWT_SECRET': 'test-only-signing-key-with-more-than-32-bytes'}),
                        patch.object(google_login, 'verify_google_id_token', side_effect=self.verify)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.identity = {'email': 'member@gmail.com', 'name': 'Nguyễn Văn A', 'sub': '1098765'}
        self.client = TestClient(api.app)
        self.addCleanup(self.client.close)

    def verify(self, token):
        if token != 'g' * 40:
            raise HTTPException(401, 'Phiên đăng nhập Google không hợp lệ.')
        return dict(self.identity)

    def sign_in(self, token='g' * 40):
        return self.client.post('/api/v1/auth/google', json={'id_token': token})

    def test_first_google_sign_in_creates_member_and_profile(self):
        response = self.sign_in()
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body['created'])
        self.assertEqual((body['email'], body['role']), ('member@gmail.com', 'User'))
        self.assertTrue(body['access_token'])
        self.assertEqual(storage.load_users()['member@gmail.com']['signup_method'], 'google')
        me = self.client.get('/api/v1/auth/me', headers={'Authorization': f"Bearer {body['access_token']}"})
        self.assertEqual(me.status_code, 200, me.text)
        again = self.sign_in().json()
        self.assertFalse(again['created'])
        self.assertEqual(len(self.store.list_users()), 1)

    def test_existing_password_account_is_reused_with_its_role(self):
        self.store.create_account('member@gmail.com', 'Quản trị', 'a-long-enough-password', 'Admin')
        body = self.sign_in().json()
        self.assertEqual((body['role'], body['full_name'], body['created']), ('Admin', 'Quản trị', False))

    def test_locked_account_and_bad_token_are_refused(self):
        self.store.create_account('member@gmail.com', 'Nguyễn Văn A', 'a-long-enough-password', 'User')
        self.store.set_user_status('member@gmail.com', False, 'Vi phạm', actor='admin@example.test')
        self.assertEqual(self.sign_in().status_code, 403)
        self.assertEqual(self.sign_in('x' * 40).status_code, 401)
        self.assertEqual(self.sign_in('short').status_code, 422)


class GoogleWebFlowTests(unittest.TestCase):
    def setUp(self):
        self.state = {}
        self.user = Mock()
        self.user.is_logged_in = True
        self.user.to_dict.return_value = {'sub': '1098765', 'email': 'member@gmail.com', 'exp': time.time() + 600}
        self.user.tokens = {'id': 'google-id-token'}
        self.secrets = {'auth': {
            'redirect_uri': 'http://localhost:8501/oauth2callback', 'cookie_secret': 'c' * 32,
            'client_id': CLIENT_ID, 'client_secret': 'secret',
            'server_metadata_url': google_login.GOOGLE_METADATA_URL, 'expose_tokens': ['id']}}
        for module in (session_auth, google_login_view):
            for name, value in (('session_state', self.state), ('user', self.user), ('secrets', self.secrets)):
                patcher = patch.object(module.st, name, value)
                patcher.start()
                self.addCleanup(patcher.stop)
        spinner = patch.object(google_login_view.st, 'spinner')
        spinner.start()
        self.addCleanup(spinner.stop)

    def test_google_identity_is_never_used_directly(self):
        self.assertTrue(session_auth.google_auth_enabled())
        self.assertIsNone(session_auth.current_identity())
        with self.assertRaises(RuntimeError):
            session_auth.api_bearer_token()

    def test_fresh_google_sign_in_is_exchanged_once(self):
        account = {'email': 'member@gmail.com', 'access_token': 't', 'created': True}
        signed_in = Mock()
        with patch.object(google_login_view, 'login_with_google', return_value=account) as exchange:
            google_login_view.complete_google_login(signed_in)
        exchange.assert_called_once_with('google-id-token')
        signed_in.assert_called_once_with(account)
        self.assertIn('Google', self.state['flash'])

    def test_failed_exchange_is_not_retried_and_shows_notice(self):
        with patch.object(google_login_view, 'login_with_google',
                          side_effect=ValuationAPIError('Tài khoản bị khóa')) as exchange:
            google_login_view.complete_google_login(Mock())
            google_login_view.complete_google_login(Mock())
        exchange.assert_called_once()
        self.assertEqual(self.state['auth_notice'], 'Tài khoản bị khóa')

    def test_expired_token_or_internal_session_skips_exchange(self):
        with patch.object(google_login_view, 'login_with_google') as exchange:
            self.state['auth_mode'] = 'internal'
            google_login_view.complete_google_login(Mock())
            self.state.clear()
            self.user.to_dict.return_value['exp'] = time.time() - 1
            google_login_view.complete_google_login(Mock())
        exchange.assert_not_called()

    def test_logout_waits_for_cookie_clear_then_signs_out_of_google(self):
        google_login_view.queue_google_logout()
        self.state['_browser_cookie_operation'] = {'operation': 'clear'}
        with patch.object(google_login_view, 'login_with_google') as exchange, \
                patch.object(google_login_view.st, 'logout') as logout:
            google_login_view.complete_google_login(Mock())
            google_login_view.finish_google_logout()
            logout.assert_not_called()
            self.state.pop('_browser_cookie_operation')
            google_login_view.finish_google_logout()
        exchange.assert_not_called()
        logout.assert_called_once_with()
        self.assertNotIn(google_login_view.PENDING_LOGOUT, self.state)


if __name__ == '__main__':
    unittest.main()
