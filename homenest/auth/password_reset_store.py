"""Single-use, delivered-email recovery codes in the credentials database.

The transport receives cleartext codes once; SQLite stores keyed code digests
and high-entropy grant digests only. Network work belongs to the caller.
"""

from datetime import datetime, timezone
import hashlib
import hmac
import math
import os
import re
import secrets
import time

from homenest.auth import auth_store


RESET_TTL_SECONDS = 600
REQUEST_RETRY_SECONDS = 60
CODE_ATTEMPTS = 5
MAX_EMAIL_REQUESTS = 5
MAX_CLIENT_REQUESTS = 20
MAX_CLIENT_VERIFICATIONS = 30
WINDOW_SECONDS = 3600
RETENTION_SECONDS = 86400
_HANDLE_PATTERN = re.compile(r'[A-Za-z0-9_-]{43}\Z')
_CODE_PATTERN = re.compile(r'[0-9]{6}\Z')
_INVALID_MESSAGE = 'Mã xác nhận hoặc phiên khôi phục không hợp lệ hay đã hết hạn. Vui lòng yêu cầu mã mới.'


class RecoveryInvalidError(ValueError):
    def __init__(self):
        super().__init__(_INVALID_MESSAGE)


class RecoveryRateLimitError(RuntimeError):
    def __init__(self, retry_after=REQUEST_RETRY_SECONDS):
        self.retry_after = max(1, int(retry_after))
        super().__init__('Bạn đã thực hiện quá nhiều yêu cầu khôi phục. Vui lòng đợi rồi thử lại.')


def _timestamp(now=None):
    if now is None:
        return int(time.time())
    if isinstance(now, datetime):
        now = (now.replace(tzinfo=timezone.utc) if now.tzinfo is None else now).timestamp()
    if isinstance(now, bool) or not isinstance(now, (int, float)) or not math.isfinite(now):
        raise RecoveryInvalidError()
    if not 0 <= now < 2 ** 62:
        raise RecoveryInvalidError()
    return int(now)


def _handle_digest(value):
    if not isinstance(value, str) or not _HANDLE_PATTERN.fullmatch(value):
        return None
    return hashlib.sha256(value.encode('ascii')).hexdigest()


class PasswordResetStore:
    def __init__(self, account_store):
        self.account_store = account_store
        self._secret = os.environ.get('AUTH_JWT_SECRET', '').encode('utf-8')
        if len(self._secret) < 32:
            raise RecoveryInvalidError()
        with self.account_store._connection() as connection:
            connection.execute('''CREATE TABLE IF NOT EXISTS password_reset_challenges (
                challenge_hash TEXT PRIMARY KEY,
                email TEXT,
                email_key TEXT NOT NULL,
                client_key TEXT NOT NULL,
                session_version INTEGER,
                credential_digest BLOB,
                code_digest BLOB NOT NULL,
                created_at INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                delivered INTEGER NOT NULL DEFAULT 0,
                consumed INTEGER NOT NULL DEFAULT 0
            )''')
            connection.execute('CREATE INDEX IF NOT EXISTS password_reset_challenge_email '
                               'ON password_reset_challenges (email_key)')
            connection.execute('''CREATE TABLE IF NOT EXISTS password_reset_grants (
                token_hash TEXT PRIMARY KEY,
                email TEXT NOT NULL,
                email_key TEXT NOT NULL,
                client_key TEXT NOT NULL,
                session_version INTEGER NOT NULL,
                credential_digest BLOB NOT NULL,
                created_at INTEGER NOT NULL,
                expires_at INTEGER NOT NULL
            )''')
            connection.execute('CREATE INDEX IF NOT EXISTS password_reset_grant_email '
                               'ON password_reset_grants (email_key)')
            connection.execute('''CREATE TABLE IF NOT EXISTS password_reset_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                action TEXT NOT NULL,
                identity_key TEXT NOT NULL,
                created_at INTEGER NOT NULL
            )''')
            connection.execute('CREATE INDEX IF NOT EXISTS password_reset_event_limit '
                               'ON password_reset_events (action, identity_key, created_at)')

    def _mac(self, domain, value):
        return hmac.new(self._secret, domain.encode('ascii') + b'\0' + value, hashlib.sha256).digest()

    def _identity(self, domain, value):
        return self._mac(domain, value.encode('utf-8')).hex()

    def _client(self, value):
        if not isinstance(value, str) or not 1 <= len(value) <= 512:
            raise RecoveryInvalidError()
        return self._identity('client', value)

    def _code_digest(self, challenge_hash, code):
        return self._mac('code', challenge_hash.encode('ascii') + b'\0' + code.encode('ascii'))

    def _binding(self, account):
        return self._mac('account', bytes(account['password_salt']) + bytes(account['password_hash'])
                         + str(account['role']).encode('utf-8'))

    @staticmethod
    def _active(account):
        return account is not None and bool(account['is_active']) and account['role'] in ('User', 'Manager', 'Admin')

    def _current(self, connection, row):
        if not row or not row['email']:
            return None
        account = connection.execute('SELECT * FROM accounts WHERE email = ?', (row['email'],)).fetchone()
        if (not self._active(account) or account['session_version'] != row['session_version']
                or not hmac.compare_digest(self._binding(account), row['credential_digest'])):
            return None
        return account

    @staticmethod
    def _cleanup(connection, now):
        connection.execute('DELETE FROM password_reset_events WHERE created_at <= ?', (now - RETENTION_SECONDS,))
        connection.execute('DELETE FROM password_reset_challenges WHERE expires_at <= ?', (now,))
        connection.execute('DELETE FROM password_reset_grants WHERE expires_at <= ?', (now,))

    @staticmethod
    def _limit(connection, action, identity, maximum, now):
        rows = connection.execute('SELECT created_at FROM password_reset_events '
                                  'WHERE action = ? AND identity_key = ? AND created_at > ? '
                                  'ORDER BY created_at', (action, identity, now - WINDOW_SECONDS)).fetchall()
        return max(1, rows[0]['created_at'] + WINDOW_SECONDS - now) if len(rows) >= maximum else 0

    @staticmethod
    def _event(connection, action, identity, now):
        connection.execute('INSERT INTO password_reset_events (action, identity_key, created_at) VALUES (?, ?, ?)',
                           (action, identity, now))

    def request(self, email, client_key, now=None):
        moment, client = _timestamp(now), self._client(client_key)
        if not isinstance(email, str) or not 1 <= len(email.strip()) <= 254:
            raise RecoveryInvalidError()
        normalized = email.strip().casefold()
        if not auth_store._EMAIL_PATTERN.fullmatch(normalized):
            raise RecoveryInvalidError()
        email_key = self._identity('email', normalized)
        challenge_id = secrets.token_urlsafe(32)
        challenge_hash = _handle_digest(challenge_id)
        code = f'{secrets.randbelow(1_000_000):06d}'
        code_digest = self._code_digest(challenge_hash, code)
        blocked, account = 0, None
        with self.account_store._connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            moment = _timestamp(now)
            self._cleanup(connection, moment)
            blocked = self._limit(connection, 'request_client', client, MAX_CLIENT_REQUESTS, moment)
            if not blocked:
                # Even an email cooldown consumes client quota. Persist this
                # event before raising outside the transaction below.
                self._event(connection, 'request_client', client, moment)
                blocked = self._limit(connection, 'request_email', email_key, MAX_EMAIL_REQUESTS, moment)
                latest = connection.execute('SELECT MAX(created_at) AS stamp FROM password_reset_events '
                                            'WHERE action = ? AND identity_key = ?',
                                            ('request_email', email_key)).fetchone()['stamp']
                if latest is not None:
                    blocked = max(blocked, latest + REQUEST_RETRY_SECONDS - moment)
                if not blocked:
                    self._event(connection, 'request_email', email_key, moment)
                    account = connection.execute('SELECT * FROM accounts WHERE email = ?', (normalized,)).fetchone()
                    if not self._active(account):
                        account = None
                    connection.execute('DELETE FROM password_reset_challenges WHERE email_key = ?', (email_key,))
                    connection.execute('DELETE FROM password_reset_grants WHERE email_key = ?', (email_key,))
                    connection.execute('''INSERT INTO password_reset_challenges (
                        challenge_hash, email, email_key, client_key, session_version, credential_digest,
                        code_digest, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                        (challenge_hash, account['email'] if account else None, email_key, client,
                         account['session_version'] if account else None,
                         self._binding(account) if account else None, code_digest,
                         moment, moment + RESET_TTL_SECONDS))
        if blocked:
            raise RecoveryRateLimitError(blocked)
        return {'challenge_id': challenge_id, 'code': code if account else None,
                'email': account['email'] if account else None,
                'expires_in': RESET_TTL_SECONDS, 'retry_after': REQUEST_RETRY_SECONDS}

    def mark_delivery(self, challenge_id, delivered):
        challenge_hash = _handle_digest(challenge_id)
        if challenge_hash is None or type(delivered) is not bool:
            raise RecoveryInvalidError()
        with self.account_store._connection() as connection:
            # Delayed transport completion must never revive a consumed code
            # or affect a replacement challenge for the same email.
            if delivered:
                connection.execute('UPDATE password_reset_challenges SET delivered = 1 '
                                   'WHERE challenge_hash = ? AND consumed = 0', (challenge_hash,))
            else:
                connection.execute('UPDATE password_reset_challenges SET delivered = -1, consumed = 1 '
                                   'WHERE challenge_hash = ? AND consumed = 0', (challenge_hash,))

    def verify(self, challenge_id, code, client_key, now=None):
        moment, client = _timestamp(now), self._client(client_key)
        challenge_hash = _handle_digest(challenge_id)
        safe_code = code if isinstance(code, str) and _CODE_PATTERN.fullmatch(code) else 'invalid'
        result, blocked = None, 0
        with self.account_store._connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            moment = _timestamp(now)
            self._cleanup(connection, moment)
            blocked = self._limit(connection, 'verify_client', client, MAX_CLIENT_VERIFICATIONS, moment)
            if not blocked:
                self._event(connection, 'verify_client', client, moment)
                row = connection.execute('SELECT * FROM password_reset_challenges WHERE challenge_hash = ?',
                                         (challenge_hash,)).fetchone()
                if (row and row['client_key'] == client and row['delivered'] == 1 and not row['consumed']
                        and row['attempts'] < CODE_ATTEMPTS and row['expires_at'] > moment):
                    account = self._current(connection, row)
                    valid = hmac.compare_digest(row['code_digest'], self._code_digest(challenge_hash, safe_code))
                    if not account:
                        connection.execute('UPDATE password_reset_challenges SET consumed = 1 WHERE challenge_hash = ?',
                                           (challenge_hash,))
                    elif not valid:
                        connection.execute('UPDATE password_reset_challenges SET attempts = attempts + 1, '
                                           'consumed = CASE WHEN attempts + 1 >= ? THEN 1 ELSE 0 END '
                                           'WHERE challenge_hash = ?', (CODE_ATTEMPTS, challenge_hash))
                    else:
                        reset_token = secrets.token_urlsafe(32)
                        connection.execute('UPDATE password_reset_challenges SET consumed = 1 WHERE challenge_hash = ?',
                                           (challenge_hash,))
                        connection.execute('''INSERT INTO password_reset_grants (
                            token_hash, email, email_key, client_key, session_version, credential_digest,
                            created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                            (_handle_digest(reset_token), account['email'], row['email_key'], client,
                             row['session_version'], row['credential_digest'], moment, moment + RESET_TTL_SECONDS))
                        result = {'reset_token': reset_token, 'expires_in': RESET_TTL_SECONDS}
        if blocked:
            raise RecoveryRateLimitError(blocked)
        if result is None:
            raise RecoveryInvalidError()
        return result

    def reset(self, reset_token, new_password, client_key, now=None):
        moment, client = _timestamp(now), self._client(client_key)
        token_hash = _handle_digest(reset_token)
        if token_hash is None:
            raise RecoveryInvalidError()
        if not isinstance(new_password, str):
            raise ValueError('Mật khẩu cần có từ 12 đến 128 ký tự.')
        auth_store.validate_password(new_password)
        # Read a candidate without holding a write lock during password hashing.
        # Revalidate its version and credential binding in the write transaction.
        with self.account_store._connection() as connection:
            grant = connection.execute('SELECT * FROM password_reset_grants WHERE token_hash = ?',
                                       (token_hash,)).fetchone()
            account = self._current(connection, grant) if grant and grant['client_key'] == client else None
            if not account or grant['expires_at'] <= moment:
                raise RecoveryInvalidError()
        if hmac.compare_digest(auth_store._hash_password(new_password, account['password_salt']),
                               account['password_hash']):
            raise ValueError('Mật khẩu mới phải khác mật khẩu hiện tại.')
        salt = secrets.token_bytes(16)
        password_hash = auth_store._hash_password(new_password, salt)
        with self.account_store._connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            # A slow hash or a wait for another writer must not extend a grant
            # beyond its actual expiry at the instant credentials are changed.
            moment = _timestamp(now)
            self._cleanup(connection, moment)
            grant = connection.execute('SELECT * FROM password_reset_grants WHERE token_hash = ?',
                                       (token_hash,)).fetchone()
            current = self._current(connection, grant) if grant and grant['client_key'] == client else None
            if not current or grant['expires_at'] <= moment:
                raise RecoveryInvalidError()
            connection.execute('UPDATE accounts SET password_salt = ?, password_hash = ?, updated_at = ?, '
                               'session_version = session_version + 1 WHERE email = ?',
                               (salt, password_hash, auth_store.utc_timestamp(), current['email']))
            connection.execute('DELETE FROM browser_sessions WHERE email = ?', (current['email'],))
            connection.execute('DELETE FROM password_reset_challenges WHERE email_key = ?', (grant['email_key'],))
            connection.execute('DELETE FROM password_reset_grants WHERE email_key = ?', (grant['email_key'],))
            self.account_store._audit(connection, current['email'], current['email'], 'selfservice_recovery',
                                      {'sessions_revoked': True, 'method': 'email_code'})
        return {'success': True}
