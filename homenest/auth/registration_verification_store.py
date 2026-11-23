"""Pending public signup credentials gated by a delivered, single-use email OTP.

Pending records are never accounts. Passwords are salted before storage, codes
are keyed digests bound to a random challenge, and verification/account creation
share one SQLite transaction. No network work happens while a DB lock is held.
"""

import hashlib
import hmac
import json
import os
import re
import secrets

from homenest.auth import auth_store
from homenest.auth.password_reset_store import _timestamp, _handle_digest
from homenest.auth.password_reset_mail import _valid_email
from homenest.auth.registration_profile import validate_registration_profile


TTL_SECONDS = 600
RESEND_SECONDS = 60
CODE_ATTEMPTS = 5
MAX_EMAIL_REQUESTS = 5
MAX_CLIENT_REQUESTS = 20
MAX_CLIENT_VERIFICATIONS = 30
WINDOW_SECONDS = 3600
RETENTION_SECONDS = 86400
_CODE_PATTERN = re.compile(r'[0-9]{6}\Z')


class RegistrationInvalidError(ValueError):
    def __init__(self):
        super().__init__('Mã xác nhận hoặc phiên đăng ký không hợp lệ hay đã hết hạn. Vui lòng đăng ký lại để nhận mã mới.')


class RegistrationDuplicateError(ValueError):
    def __init__(self):
        super().__init__('Địa chỉ email này đã được đăng ký. Vui lòng đăng nhập hoặc chọn Quên tài khoản.')


class RegistrationRateLimitError(RuntimeError):
    def __init__(self, retry_after=RESEND_SECONDS):
        self.retry_after = max(1, int(retry_after))
        super().__init__('Bạn đã thực hiện quá nhiều yêu cầu xác minh đăng ký. Vui lòng đợi rồi thử lại.')


def profile_email_exists(users, email):
    """Protect canonical identity keys; editable contact fields reserve nothing."""
    normalized = email.strip().casefold()
    for key in users:
        if isinstance(key, str) and key.strip().casefold() == normalized:
            return True
    return False


class RegistrationVerificationStore:
    def __init__(self, account_store):
        self.account_store = account_store
        self._secret = os.environ.get('AUTH_JWT_SECRET', '').encode('utf-8')
        if len(self._secret) < 32:
            raise RegistrationInvalidError()
        with self.account_store._connection() as connection:
            connection.execute('''CREATE TABLE IF NOT EXISTS registration_challenges (
                challenge_hash TEXT PRIMARY KEY,
                email TEXT NOT NULL COLLATE NOCASE,
                email_key TEXT NOT NULL,
                client_key TEXT NOT NULL,
                profile_json TEXT NOT NULL,
                password_salt BLOB NOT NULL,
                password_hash BLOB NOT NULL,
                code_digest BLOB NOT NULL,
                created_at INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                delivered INTEGER NOT NULL DEFAULT 0,
                consumed INTEGER NOT NULL DEFAULT 0
            )''')
            connection.execute('CREATE INDEX IF NOT EXISTS registration_challenge_email '
                               'ON registration_challenges (email_key)')
            connection.execute('''CREATE TABLE IF NOT EXISTS registration_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                action TEXT NOT NULL,
                identity_key TEXT NOT NULL,
                created_at INTEGER NOT NULL
            )''')
            connection.execute('CREATE INDEX IF NOT EXISTS registration_event_limit '
                               'ON registration_events (action, identity_key, created_at)')

    def _mac(self, domain, value):
        return hmac.new(self._secret, b'registration\0' + domain.encode('ascii') + b'\0' + value,
                        hashlib.sha256).digest()

    def _identity(self, domain, value):
        return self._mac(domain, value.encode('utf-8')).hex()

    def _client(self, value):
        if not isinstance(value, str) or not 1 <= len(value) <= 512:
            raise RegistrationInvalidError()
        return self._identity('client', value)

    def _code_digest(self, challenge_hash, code):
        return self._mac('code', challenge_hash.encode('ascii') + b'\0' + code.encode('ascii'))

    @staticmethod
    def _cleanup(connection, now):
        connection.execute('DELETE FROM registration_events WHERE created_at <= ?', (now - RETENTION_SECONDS,))
        connection.execute('DELETE FROM registration_challenges WHERE expires_at <= ?', (now,))

    @staticmethod
    def _limit(connection, action, identity, maximum, now):
        rows = connection.execute('SELECT created_at FROM registration_events '
                                  'WHERE action = ? AND identity_key = ? AND created_at > ? '
                                  'ORDER BY created_at', (action, identity, now - WINDOW_SECONDS)).fetchall()
        return max(1, rows[0]['created_at'] + WINDOW_SECONDS - now) if len(rows) >= maximum else 0

    @staticmethod
    def _event(connection, action, identity, now):
        connection.execute('INSERT INTO registration_events (action, identity_key, created_at) VALUES (?, ?, ?)',
                           (action, identity, now))

    def _request_limit(self, connection, email_key, client, moment):
        blocked = self._limit(connection, 'request_client', client, MAX_CLIENT_REQUESTS, moment)
        if not blocked:
            # Even repeated requests during an email cooldown consume quota.
            self._event(connection, 'request_client', client, moment)
            blocked = self._limit(connection, 'request_email', email_key, MAX_EMAIL_REQUESTS, moment)
            latest = connection.execute('SELECT MAX(created_at) AS stamp FROM registration_events '
                                        'WHERE action = ? AND identity_key = ?',
                                        ('request_email', email_key)).fetchone()['stamp']
            if latest is not None:
                blocked = max(blocked, latest + RESEND_SECONDS - moment)
            if not blocked:
                self._event(connection, 'request_email', email_key, moment)
        return blocked

    @staticmethod
    def _receipt(challenge_id, email, code):
        return {'challenge_id': challenge_id, 'email': email, 'code': code,
                'expires_in': TTL_SECONDS, 'resend_after': RESEND_SECONDS}

    def request(self, payload, client_key, now=None):
        moment, client = _timestamp(now), self._client(client_key)
        if not isinstance(payload, dict):
            raise RegistrationInvalidError()
        email, name, password = (payload.get(field) for field in ('email', 'full_name', 'password'))
        if (not all(isinstance(value, str) for value in (email, name, password))
                or any(ord(char) < 32 or ord(char) == 127 for char in email)):
            raise ValueError('Vui lòng nhập địa chỉ email hợp lệ.')
        if not _valid_email(email.strip()):
            raise ValueError('Vui lòng nhập địa chỉ email hợp lệ.')
        normalized, name = auth_store.validate_registration(email, name, password)
        fields = validate_registration_profile(**{field: payload.get(field)
                                                 for field in ('phone', 'city', 'purpose', 'bio')})
        profile = {'email': normalized, 'full_name': name, **fields}
        email_key = self._identity('email', normalized)
        blocked, duplicate = 0, False
        with self.account_store._connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            moment = _timestamp(now)
            self._cleanup(connection, moment)
            blocked = self._request_limit(connection, email_key, client, moment)
            if not blocked:
                duplicate = connection.execute('SELECT 1 FROM accounts WHERE email = ?', (normalized,)).fetchone() is not None
        if blocked:
            raise RegistrationRateLimitError(blocked)
        if duplicate:
            raise RegistrationDuplicateError()
        # Rate checks precede expensive hashing, which does not hold the DB lock.
        salt = secrets.token_bytes(16)
        password_hash = auth_store._hash_password(password, salt)
        challenge_id = secrets.token_urlsafe(32)
        challenge_hash = _handle_digest(challenge_id)
        code = f'{secrets.randbelow(1_000_000):06d}'
        with self.account_store._connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            moment = _timestamp(now)
            if connection.execute('SELECT 1 FROM accounts WHERE email = ?', (normalized,)).fetchone():
                raise RegistrationDuplicateError()
            connection.execute('DELETE FROM registration_challenges WHERE email_key = ?', (email_key,))
            connection.execute('''INSERT INTO registration_challenges (
                challenge_hash, email, email_key, client_key, profile_json, password_salt, password_hash,
                code_digest, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                (challenge_hash, normalized, email_key, client, json.dumps(profile, ensure_ascii=False),
                 salt, password_hash, self._code_digest(challenge_hash, code), moment, moment + TTL_SECONDS))
        return self._receipt(challenge_id, normalized, code)

    def resend(self, challenge_id, client_key, now=None):
        client, challenge_hash = self._client(client_key), _handle_digest(challenge_id)
        blocked, result = 0, None
        with self.account_store._connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            moment = _timestamp(now)
            self._cleanup(connection, moment)
            row = connection.execute('SELECT * FROM registration_challenges WHERE challenge_hash = ?',
                                     (challenge_hash,)).fetchone()
            if row and row['client_key'] == client and row['expires_at'] > moment:
                blocked = self._request_limit(connection, row['email_key'], client, moment)
                if not blocked:
                    if connection.execute('SELECT 1 FROM accounts WHERE email = ?', (row['email'],)).fetchone():
                        connection.execute('DELETE FROM registration_challenges WHERE email_key = ?', (row['email_key'],))
                    else:
                        new_challenge = secrets.token_urlsafe(32)
                        new_hash = _handle_digest(new_challenge)
                        code = f'{secrets.randbelow(1_000_000):06d}'
                        connection.execute('UPDATE registration_challenges SET challenge_hash = ?, code_digest = ?, '
                                           'created_at = ?, expires_at = ?, attempts = 0, delivered = 0, consumed = 0 '
                                           'WHERE challenge_hash = ?',
                                           (new_hash, self._code_digest(new_hash, code), moment,
                                            moment + TTL_SECONDS, challenge_hash))
                        result = self._receipt(new_challenge, row['email'], code)
        if blocked:
            raise RegistrationRateLimitError(blocked)
        if result is None:
            raise RegistrationInvalidError()
        return result

    def mark_delivery(self, challenge_id, delivered):
        challenge_hash = _handle_digest(challenge_id)
        if challenge_hash is None or type(delivered) is not bool:
            raise RegistrationInvalidError()
        with self.account_store._connection() as connection:
            if delivered:
                connection.execute('UPDATE registration_challenges SET delivered = 1 '
                                   'WHERE challenge_hash = ? AND consumed = 0', (challenge_hash,))
            else:
                connection.execute('UPDATE registration_challenges SET delivered = -1, consumed = 1 '
                                   'WHERE challenge_hash = ? AND consumed = 0', (challenge_hash,))

    def verify(self, challenge_id, code, client_key, *, persist_profile, now=None):
        client, challenge_hash = self._client(client_key), _handle_digest(challenge_id)
        safe_code = code if isinstance(code, str) and _CODE_PATTERN.fullmatch(code) else 'invalid'
        result, blocked, duplicate = None, 0, False
        with self.account_store._connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            moment = _timestamp(now)
            self._cleanup(connection, moment)
            blocked = self._limit(connection, 'verify_client', client, MAX_CLIENT_VERIFICATIONS, moment)
            if not blocked:
                self._event(connection, 'verify_client', client, moment)
                row = connection.execute('SELECT * FROM registration_challenges WHERE challenge_hash = ?',
                                         (challenge_hash,)).fetchone()
                if (row and row['client_key'] == client and row['delivered'] == 1 and not row['consumed']
                        and row['attempts'] < CODE_ATTEMPTS and row['expires_at'] > moment):
                    valid = hmac.compare_digest(row['code_digest'], self._code_digest(challenge_hash, safe_code))
                    if not valid:
                        connection.execute('UPDATE registration_challenges SET attempts = attempts + 1, '
                                           'consumed = CASE WHEN attempts + 1 >= ? THEN 1 ELSE 0 END '
                                           'WHERE challenge_hash = ?', (CODE_ATTEMPTS, challenge_hash))
                    elif connection.execute('SELECT 1 FROM accounts WHERE email = ?', (row['email'],)).fetchone():
                        connection.execute('UPDATE registration_challenges SET consumed = 1 WHERE challenge_hash = ?',
                                           (challenge_hash,))
                        duplicate = True
                    else:
                        profile = json.loads(row['profile_json'])
                        stamp = auth_store.utc_timestamp()
                        connection.execute('SAVEPOINT verified_signup')
                        connection.execute('''INSERT INTO accounts (
                            email, full_name, password_salt, password_hash, role, created_at, updated_at,
                            email_verified_at) VALUES (?, ?, ?, ?, 'User', ?, ?, ?)''',
                            (row['email'], profile['full_name'], row['password_salt'], row['password_hash'],
                             stamp, stamp, stamp))
                        self.account_store._audit(connection, row['email'], row['email'], 'email_verified_signup',
                                                  {'method': 'email_code'})
                        # The caller owns the users-file transaction and checks
                        # identity keys again immediately before persisting this draft.
                        # Any failed write rolls back credentials and OTP together.
                        try:
                            persist_profile(profile)
                        except RegistrationDuplicateError:
                            # A profile alias appearing after the initial request
                            # must not roll back the client quota or revive this OTP.
                            connection.execute('ROLLBACK TO SAVEPOINT verified_signup')
                            connection.execute('RELEASE SAVEPOINT verified_signup')
                            connection.execute('UPDATE registration_challenges SET consumed = 1 WHERE challenge_hash = ?',
                                               (challenge_hash,))
                            duplicate = True
                        else:
                            connection.execute('RELEASE SAVEPOINT verified_signup')
                            connection.execute('DELETE FROM registration_challenges WHERE email_key = ?', (row['email_key'],))
                            result = self.account_store._public_user(connection.execute(
                                'SELECT * FROM accounts WHERE email = ?', (row['email'],)).fetchone())
        if blocked:
            raise RegistrationRateLimitError(blocked)
        if duplicate:
            raise RegistrationDuplicateError()
        if result is None:
            raise RegistrationInvalidError()
        return result
