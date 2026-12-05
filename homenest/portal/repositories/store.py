"""Additive SQLite v1 migration. All customer reads/writes include owner identity."""
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
import hashlib
import json
import sqlite3
from uuid import uuid4

from homenest.data import storage


class PortalError(ValueError):
    def __init__(self, message, status=422):
        super().__init__(message)
        self.status = status


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(',', ':'))


class CustomerStore:
    def __init__(self, path=None):
        self.path = path or storage.DATA_DIR / 'customer_portal.sqlite3'

    @contextmanager
    def connection(self):
        connection = None
        try:
            connection = sqlite3.connect(self.path, timeout=10)
            connection.row_factory = sqlite3.Row
            connection.execute('PRAGMA foreign_keys=ON')
            connection.execute('BEGIN IMMEDIATE')
            version = connection.execute('PRAGMA user_version').fetchone()[0]
            if version > 1:
                raise PortalError('Phiên bản dữ liệu Customer Portal chưa được hỗ trợ.', 503)
            if version == 0:
                connection.execute('''CREATE TABLE IF NOT EXISTS customer_documents (
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL, kind TEXT NOT NULL,
                    payload TEXT NOT NULL, request_key TEXT, created_at TEXT NOT NULL,
                    UNIQUE(owner, kind, request_key))''')
                connection.execute('CREATE INDEX IF NOT EXISTS customer_owner ON customer_documents(owner,kind,created_at)')
                connection.execute('''CREATE TABLE IF NOT EXISTS customer_matches (
                    owner TEXT NOT NULL, search_id TEXT NOT NULL, listing_key TEXT NOT NULL,
                    listing_id INTEGER NOT NULL, created_at TEXT NOT NULL,
                    notify INTEGER NOT NULL, is_read INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(owner,search_id,listing_key),
                    FOREIGN KEY(search_id) REFERENCES customer_documents(id) ON DELETE CASCADE)''')
                connection.execute('''CREATE TABLE IF NOT EXISTS customer_rate_events (
                    owner TEXT NOT NULL, action TEXT NOT NULL, created_at TEXT NOT NULL)''')
                connection.execute('CREATE INDEX IF NOT EXISTS customer_rate ON customer_rate_events(owner,action,created_at)')
                connection.execute('PRAGMA user_version=1')
            yield connection
            connection.commit()
        except (sqlite3.Error, OSError) as error:
            raise PortalError('Chưa truy cập được dữ liệu khách hàng. Vui lòng thử lại.', 503) from error
        finally:
            if connection is not None:
                connection.close()

    @staticmethod
    def _record(row):
        return {'id': row['id'], 'created_at': row['created_at'], **json.loads(row['payload'])}

    def _get(self, connection, owner, kind, identifier):
        row = connection.execute('SELECT * FROM customer_documents WHERE id=? AND owner=? AND kind=?',
                                 (str(identifier), owner, kind)).fetchone()
        if row is None:
            raise PortalError('Không tìm thấy bản ghi thuộc tài khoản của bạn.', 404)
        return self._record(row)

    def get(self, owner, kind, identifier):
        with self.connection() as connection:
            return self._get(connection, owner, kind, identifier)

    def list(self, owner, kind):
        with self.connection() as connection:
            return [self._record(row) for row in connection.execute(
                'SELECT * FROM customer_documents WHERE owner=? AND kind=? ORDER BY created_at DESC,id DESC LIMIT 500',
                (owner, kind))]

    def count(self, owner, kind):
        with self.connection() as connection:
            return connection.execute('SELECT count(*) FROM customer_documents WHERE owner=? AND kind=?',
                                      (owner, kind)).fetchone()[0]

    @staticmethod
    def _insert(connection, owner, kind, payload, request_key=None):
        identifier, created_at = str(uuid4()), utc_now()
        connection.execute('INSERT INTO customer_documents VALUES(?,?,?,?,?,?)',
                           (identifier, owner, kind, encode(payload), request_key, created_at))
        return {'id': identifier, 'created_at': created_at, **payload}

    @staticmethod
    def _rate(connection, owner, action, limit, minutes=60):
        cutoff = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
        connection.execute('DELETE FROM customer_rate_events WHERE created_at<?',
                           ((datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),))
        count = connection.execute('SELECT count(*) FROM customer_rate_events WHERE owner=? AND action=? AND created_at>=?',
                                   (owner, action, cutoff)).fetchone()[0]
        if count >= limit:
            raise PortalError('Bạn đã gửi nhiều yêu cầu. Vui lòng thử lại sau.', 429)
        connection.execute('INSERT INTO customer_rate_events VALUES(?,?,?)', (owner, action, utc_now()))

    def check_rate(self, owner, action, limit=30):
        with self.connection() as connection:
            self._rate(connection, owner, action, limit)

    def preview(self, owner, snapshot):
        with self.connection() as connection:
            cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
            connection.execute("DELETE FROM customer_documents WHERE kind='preview' AND created_at<?", (cutoff,))
            return self._insert(connection, owner, 'preview', snapshot)

    def save_valuation(self, owner, preview_id, request_id):
        with self.connection() as connection:
            previous = connection.execute("SELECT * FROM customer_documents WHERE owner=? AND kind='valuation' AND request_key=?",
                                          (owner, str(request_id))).fetchone()
            if previous:
                record = self._record(previous)
                if record.get('preview_id') != str(preview_id):
                    raise PortalError('Mã yêu cầu đã được dùng cho kết quả khác.', 409)
                return record
            preview = self._get(connection, owner, 'preview', preview_id)
            if datetime.fromisoformat(preview['created_at']) < datetime.now(timezone.utc) - timedelta(hours=24):
                raise PortalError('Kết quả đã hết hạn lưu. Vui lòng định giá lại.', 410)
            payload = {key: value for key, value in preview.items() if key not in {'id', 'created_at'}}
            payload.update(preview_id=str(preview_id), training_allowed=False)
            return self._insert(connection, owner, 'valuation', payload, str(request_id))

    def delete(self, owner, kind, identifier):
        with self.connection() as connection:
            self._get(connection, owner, kind, identifier)
            connection.execute('DELETE FROM customer_documents WHERE id=? AND owner=? AND kind=?',
                               (str(identifier), owner, kind))

    @staticmethod
    def listing_key(record):
        identity = record.get('property_uid') or [record.get('id'), record.get('created_at')]
        return hashlib.sha256(encode(identity).encode()).hexdigest()

    def _remember_matches(self, connection, owner, search_id, records, notify):
        for record in records:
            connection.execute('INSERT OR IGNORE INTO customer_matches VALUES(?,?,?,?,?,?,0)',
                (owner, search_id, self.listing_key(record), record['id'], utc_now(), int(notify)))

    def save_search(self, owner, payload, records, identifier=None):
        with self.connection() as connection:
            if identifier:
                old = self._get(connection, owner, 'search', identifier)
                reset_baseline = old['filters'] != payload['filters']
                if reset_baseline:
                    connection.execute('DELETE FROM customer_matches WHERE owner=? AND search_id=?', (owner, str(identifier)))
                connection.execute("UPDATE customer_documents SET payload=? WHERE id=? AND owner=? AND kind='search'",
                                   (encode(payload), str(identifier), owner))
                saved = self._get(connection, owner, 'search', identifier)
            else:
                reset_baseline = True
                count = connection.execute("SELECT count(*) FROM customer_documents WHERE owner=? AND kind='search'", (owner,)).fetchone()[0]
                if count >= 50:
                    raise PortalError('Mỗi tài khoản được lưu tối đa 50 bộ lọc.')
                saved = self._insert(connection, owner, 'search', payload)
            if reset_baseline:
                self._remember_matches(connection, owner, saved['id'], records, False)
            return saved

    def refresh_notifications(self, owner, matches_by_search):
        with self.connection() as connection:
            for identifier, records in matches_by_search.items():
                # Recheck ownership under the write lock; a removed search cannot emit events.
                row = connection.execute("SELECT 1 FROM customer_documents WHERE owner=? AND id=? AND kind='search'",
                                         (owner, identifier)).fetchone()
                if row:
                    self._remember_matches(connection, owner, identifier, records, True)

    def notifications(self, owner):
        with self.connection() as connection:
            return [dict(row) for row in connection.execute(
                'SELECT search_id,listing_key,listing_id,created_at,is_read FROM customer_matches '
                'WHERE owner=? AND notify=1 ORDER BY created_at DESC LIMIT 500', (owner,))]

    def mark_read(self, owner, search_id, listing_key):
        with self.connection() as connection:
            cursor = connection.execute('UPDATE customer_matches SET is_read=1 WHERE owner=? AND search_id=? AND listing_key=? AND notify=1',
                                        (owner, str(search_id), listing_key))
            if cursor.rowcount != 1:
                raise PortalError('Không tìm thấy thông báo của tài khoản này.', 404)

    def report(self, owner, payload, request_id):
        with self.connection() as connection:
            previous = connection.execute("SELECT * FROM customer_documents WHERE owner=? AND kind='report' AND request_key=?",
                                          (owner, str(request_id))).fetchone()
            if previous:
                record = self._record(previous)
                if any(record.get(key) != value for key, value in payload.items()):
                    raise PortalError('Mã yêu cầu đã được dùng cho phản ánh khác.', 409)
                return record
            fingerprint = hashlib.sha256(encode(payload).encode()).hexdigest()
            for row in connection.execute("SELECT * FROM customer_documents WHERE owner=? AND kind='report'", (owner,)):
                if json.loads(row['payload']).get('fingerprint') == fingerprint:
                    return self._record(row)
            self._rate(connection, owner, 'report', 5)
            return self._insert(connection, owner, 'report', {**payload, 'status': 'received', 'fingerprint': fingerprint}, str(request_id))

    def activity_summary(self, days=30):
        """Counts per document kind, overall and within the last ``days`` (for the admin overview)."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        with self.connection() as connection:
            rows = connection.execute(
                'SELECT kind, count(*), coalesce(sum(created_at >= ?), 0), count(DISTINCT owner) '
                'FROM customer_documents GROUP BY kind', (cutoff,)).fetchall()
        return {row[0]: {'total': row[1], 'recent': row[2], 'people': row[3]} for row in rows}

    def admin_reports(self):
        with self.connection() as connection:
            return [{'sender': row['owner'], **self._record(row)} for row in connection.execute(
                "SELECT * FROM customer_documents WHERE kind='report' ORDER BY created_at DESC LIMIT 200")]
