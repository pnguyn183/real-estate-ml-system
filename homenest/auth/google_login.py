"""Sign in with Google: exchange a verified Google ID token for a HomeNest session.

The browser half uses Streamlit's built-in OIDC (``st.login``) configured in
``.streamlit/secrets.toml``. Right after Google redirects back, the web sends the
Google ID token to ``POST /api/v1/auth/google``. The API checks the token's
signature, issuer, audience and expiry against Google's published keys, then:

* finds the HomeNest account with the same (Google-verified) email, or
* creates a new ``User`` account with an unusable random password.

From then on the member uses an ordinary HomeNest session, so favourites,
listings and profiles stay keyed by email exactly like password accounts.
"""
import os
import secrets
import time
import tomllib
from pathlib import Path

from fastapi import HTTPException
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet

from homenest.auth.oidc import _get_json
from homenest.paths import PROJECT_ROOT

GOOGLE_METADATA_URL = 'https://accounts.google.com/.well-known/openid-configuration'
GOOGLE_ISSUERS = {'https://accounts.google.com', 'accounts.google.com'}


def google_client_id():
    """The OAuth client id: AUTH_GOOGLE_CLIENT_ID, else the web's secrets.toml [auth] client_id."""
    configured = os.environ.get('AUTH_GOOGLE_CLIENT_ID', '').strip()
    if configured:
        return configured
    try:
        secrets_file = Path(os.environ.get('HOMENEST_STREAMLIT_SECRETS', PROJECT_ROOT / '.streamlit' / 'secrets.toml'))
        auth = tomllib.loads(secrets_file.read_text(encoding='utf-8')).get('auth', {})
    except (OSError, tomllib.TOMLDecodeError):
        return ''
    if not str(auth.get('server_metadata_url', '')).startswith('https://accounts.google.com/'):
        return ''
    client_id = str(auth.get('client_id', '')).strip()
    return client_id if client_id.endswith('.apps.googleusercontent.com') else ''


def verify_google_id_token(token, *, now=None):
    client_id = google_client_id()
    if not client_id:
        raise HTTPException(503, 'Đăng nhập bằng Google chưa được cấu hình.')
    if not isinstance(token, str) or not 20 <= len(token) <= 8192:
        raise HTTPException(401, 'Phiên đăng nhập Google không hợp lệ.')
    metadata = _get_json(GOOGLE_METADATA_URL)
    jwks_uri = metadata.get('jwks_uri')
    if not isinstance(jwks_uri, str) or not jwks_uri.startswith('https://'):
        raise HTTPException(503, 'Không đọc được khóa xác thực của Google.')
    try:
        claims = jwt.decode(token, KeySet.import_key_set(_get_json(jwks_uri)), algorithms=['RS256']).claims
    except (JoseError, ValueError) as error:
        raise HTTPException(401, 'Phiên đăng nhập Google không hợp lệ hoặc đã hết hạn.') from error
    moment = time.time() if now is None else now
    audiences = claims.get('aud')
    audiences = [audiences] if isinstance(audiences, str) else audiences
    try:
        expired = float(claims['exp']) <= moment or float(claims['iat']) > moment + 60
    except (KeyError, TypeError, ValueError):
        expired = True
    if (expired or str(claims.get('iss', '')) not in GOOGLE_ISSUERS
            or not isinstance(audiences, list) or client_id not in audiences or not claims.get('sub')):
        raise HTTPException(401, 'Phiên đăng nhập Google không dành cho HomeNest hoặc đã hết hạn.')
    email = str(claims.get('email', '')).strip().casefold()
    if not email or claims.get('email_verified') is not True:
        raise HTTPException(403, 'Tài khoản Google chưa xác minh email nên không dùng để đăng nhập HomeNest được.')
    return {'email': email, 'name': str(claims.get('name') or email.split('@')[0]).strip()[:120] or email,
            'sub': str(claims['sub'])}


def google_account(identity, *, store, users_transaction, load_profiles, persist_profiles):
    """Return (public user, session_version, created) for the Google identity, creating a User account if needed."""
    email, name = identity['email'], identity['name']
    user = store.get_user(email)
    created = False
    if user is None:
        with users_transaction('users'):
            user = store.get_user(email)
            if user is None:
                profiles = load_profiles()
                if not any(isinstance(key, str) and key.casefold() == email for key in profiles):
                    profiles[email] = {'full_name': name, 'email': email, 'phone': '', 'bio': '',
                                       'signup_method': 'google'}
                # Random and never shown: this account signs in with Google, or sets a password
                # later through "Quên tài khoản". The profile commits together with the account.
                store.create_account(email, name, secrets.token_urlsafe(32), 'User',
                                     persist_profile=lambda: persist_profiles(profiles))
                user = store.get_user(email)
                created = True
    if user is None or not user.get('is_active'):
        raise HTTPException(403, 'Tài khoản HomeNest này đang bị khóa. Vui lòng liên hệ quản trị viên.')
    return user, store.get_session_version(email), created
