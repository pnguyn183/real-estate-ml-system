"""Private, additive SQLite workflow for listing-integrity review.

Original listings are never updated here. Snapshots, review state and append-only
audit events are separate from publication decisions and source verification.
"""

from collections.abc import Mapping
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import uuid

from homenest.data import storage


ACTIONS = {'KEEP_CANONICAL', 'LINK_AS_DUPLICATE', 'REQUEST_VERIFICATION',
           'EXCLUDE_FROM_TRAINING', 'MARK_AS_NOT_DUPLICATE', 'NEEDS_MANUAL_REVIEW'}
STATUSES = {'pending', 'resolved', 'verification_requested', 'manual_review', 'excluded', 'not_duplicate'}


class IntegrityStoreError(RuntimeError):
    pass


class StaleIntegrityError(ValueError):
    pass


class IntegrityNotFoundError(LookupError):
    pass


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def database_path():
    configured = os.environ.get('HOMENEST_INTEGRITY_DB')
    directory = Path(os.environ['HOMENEST_DATA_DIR']) if os.environ.get('HOMENEST_DATA_DIR') else storage.DATA_FILE.parent
    return Path(configured) if configured else directory / 'listing_integrity.sqlite3'


def safe_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def public_value(value):
    """Remove raw payloads and contacts even if a future engine includes them."""
    blocked = {'raw', 'contact', 'contact_phone', 'phone', 'email', 'description',
               'images', 'image_hashes', 'records_json', 'input_records', 'password'}
    if isinstance(value, Mapping):
        return {str(key): public_value(item) for key, item in value.items() if key not in blocked}
    if isinstance(value, (list, tuple)):
        return [public_value(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _admin(actor, role):
    if role != 'Admin' or not isinstance(actor, str) or not 1 <= len(actor.strip()) <= 512:
        raise PermissionError('Chỉ admin đã xác thực mới được xử lý kết quả rà soát.')
    return actor.strip()


def _note(note):
    if (not isinstance(note, str) or not 10 <= len(note.strip()) <= 2000
            or any(ord(char) < 32 and char not in '\n\t' for char in note)):
        raise ValueError('Nhập lý do quyết định từ 10 đến 2.000 ký tự.')
    return note.strip()


def _idempotency(value):
    if value is not None and (not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,128}', value)):
        raise ValueError('Mã chống gửi lặp chưa hợp lệ.')
    return value


def pending_state(version=0):
    return {'status': 'pending', 'canonical_key': None, 'linked_keys': [], 'excluded_keys': [],
            'verification_keys': [], 'duplicate_confirmed': False, 'unresolved_critical_conflicts': [],
            'resolved_conflict_codes': [], 'action': None,
            'review_version': version, 'last_action_id': None}


class IntegrityStore:
    def __init__(self, path=None):
        self.path = Path(path or database_path())

    @contextmanager
    def connection(self, *, write=False):
        if not write and not self.path.is_file():
            yield None
            return
        try:
            if write:
                self.path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(self.path, timeout=10)
            connection.row_factory = sqlite3.Row
            connection.execute('PRAGMA foreign_keys=ON')
            if write:
                self._schema(connection)
                connection.commit()
                connection.execute('BEGIN IMMEDIATE')
            try:
                yield connection
                if write:
                    connection.commit()
            except BaseException:
                if write:
                    connection.rollback()
                raise
            finally:
                connection.close()
        except sqlite3.Error as error:
            raise IntegrityStoreError('Chưa truy cập được kho rà soát toàn vẹn tin. Dữ liệu gốc được giữ nguyên.') from error
        except OSError as error:
            raise IntegrityStoreError('Chưa mở được kho rà soát toàn vẹn tin. Kiểm tra thư mục dữ liệu.') from error

    @staticmethod
    def _schema(connection):
        connection.executescript('''
            CREATE TABLE IF NOT EXISTS integrity_scan_jobs (
                job_id TEXT PRIMARY KEY, source TEXT NOT NULL, status TEXT NOT NULL,
                requested_by TEXT NOT NULL, created_at TEXT NOT NULL, started_at TEXT,
                finished_at TEXT, request_key TEXT NOT NULL, source_fingerprint TEXT,
                input_json TEXT, input_metadata TEXT NOT NULL DEFAULT '{}',
                snapshot_id TEXT, error TEXT, elapsed_seconds REAL
            );
            CREATE INDEX IF NOT EXISTS integrity_job_request ON integrity_scan_jobs(request_key,status);
            CREATE TABLE IF NOT EXISTS integrity_snapshots (
                snapshot_id TEXT PRIMARY KEY, source TEXT NOT NULL,
                snapshot_fingerprint TEXT NOT NULL, source_fingerprint TEXT NOT NULL,
                algorithm_version TEXT NOT NULL, policy_version TEXT NOT NULL,
                created_at TEXT NOT NULL, report_json TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS integrity_snapshot_source ON integrity_snapshots(source,created_at);
            CREATE TABLE IF NOT EXISTS integrity_snapshot_inputs (
                snapshot_id TEXT PRIMARY KEY, records_json TEXT NOT NULL,
                references_json TEXT NOT NULL DEFAULT '[]',
                FOREIGN KEY(snapshot_id) REFERENCES integrity_snapshots(snapshot_id)
            );
            CREATE TABLE IF NOT EXISTS integrity_reference_sets (
                source TEXT PRIMARY KEY, revision INTEGER NOT NULL,
                records_json TEXT NOT NULL, updated_by TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS integrity_duplicate_groups (
                snapshot_id TEXT NOT NULL, group_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
                payload_json TEXT NOT NULL, PRIMARY KEY(snapshot_id,group_id),
                FOREIGN KEY(snapshot_id) REFERENCES integrity_snapshots(snapshot_id)
            );
            CREATE TABLE IF NOT EXISTS integrity_group_members (
                snapshot_id TEXT NOT NULL, group_id TEXT NOT NULL, listing_key TEXT NOT NULL,
                listing_fingerprint TEXT, PRIMARY KEY(snapshot_id,group_id,listing_key)
            );
            CREATE TABLE IF NOT EXISTS integrity_listing_conflicts (
                snapshot_id TEXT NOT NULL, group_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
                payload_json TEXT NOT NULL, PRIMARY KEY(snapshot_id,group_id,ordinal)
            );
            CREATE TABLE IF NOT EXISTS integrity_quality_scores (
                snapshot_id TEXT NOT NULL, listing_key TEXT NOT NULL, payload_json TEXT NOT NULL,
                PRIMARY KEY(snapshot_id,listing_key)
            );
            CREATE TABLE IF NOT EXISTS integrity_recommendations (
                snapshot_id TEXT NOT NULL, group_id TEXT NOT NULL, payload_json TEXT NOT NULL,
                PRIMARY KEY(snapshot_id,group_id)
            );
            CREATE TABLE IF NOT EXISTS integrity_review_state (
                group_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, review_version INTEGER NOT NULL,
                state_json TEXT NOT NULL, last_action_id TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS integrity_admin_actions (
                action_id TEXT PRIMARY KEY, group_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
                action TEXT NOT NULL, actor TEXT NOT NULL, note TEXT NOT NULL, created_at TEXT NOT NULL,
                review_version INTEGER NOT NULL, previous_state_json TEXT NOT NULL,
                result_state_json TEXT NOT NULL, idempotency_key TEXT UNIQUE, undo_of TEXT
            );
            CREATE INDEX IF NOT EXISTS integrity_action_group ON integrity_admin_actions(group_id,review_version);
            CREATE TABLE IF NOT EXISTS integrity_verification_requests (
                action_id TEXT PRIMARY KEY, group_id TEXT NOT NULL, member_keys_json TEXT NOT NULL,
                created_at TEXT NOT NULL, status TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS integrity_audit_log (
                audit_id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT UNIQUE NOT NULL,
                actor TEXT NOT NULL, action TEXT NOT NULL, target_type TEXT NOT NULL,
                target_id TEXT NOT NULL, created_at TEXT NOT NULL, details_json TEXT NOT NULL
            );
        ''')

    @staticmethod
    def _audit(connection, actor, action, target_type, target_id, details, *, event_id=None):
        connection.execute('''INSERT INTO integrity_audit_log
            (event_id,actor,action,target_type,target_id,created_at,details_json) VALUES (?,?,?,?,?,?,?)''',
            (event_id or uuid.uuid4().hex, actor, action, target_type, target_id, utc_now(), safe_json(details)))

    def queue_job(self, *, source, actor, request_key, source_fingerprint=None, records=None,
                  metadata=None, force=False):
        with self.connection(write=True) as connection:
            if not force:
                existing = connection.execute('''SELECT * FROM integrity_scan_jobs WHERE request_key=?
                    AND status IN ('queued','running','completed') ORDER BY created_at DESC LIMIT 1''', (request_key,)).fetchone()
                if existing:
                    return {**self._job(existing), 'reused': True}
            identifier = uuid.uuid4().hex
            connection.execute('''INSERT INTO integrity_scan_jobs
                (job_id,source,status,requested_by,created_at,request_key,source_fingerprint,input_json,input_metadata)
                VALUES (?,?,'queued',?,?,?,?,?,?)''',
                (identifier, source, actor, utc_now(), request_key, source_fingerprint,
                 safe_json(records) if records is not None else None, safe_json(metadata or {})))
            self._audit(connection, actor, 'SCAN_QUEUED', 'scan', identifier, {'source': source})
            return {**self._job(connection.execute('SELECT * FROM integrity_scan_jobs WHERE job_id=?', (identifier,)).fetchone()), 'reused': False}

    @staticmethod
    def _job(row, *, private=False):
        if row is None:
            raise IntegrityNotFoundError('Không tìm thấy lượt quét.')
        value = dict(row)
        if not private:
            for field in ('input_json', 'request_key'):
                value.pop(field, None)
        return value

    def job(self, job_id, *, private=False):
        with self.connection() as connection:
            if connection is None:
                raise IntegrityNotFoundError('Không tìm thấy lượt quét.')
            return self._job(connection.execute('SELECT * FROM integrity_scan_jobs WHERE job_id=?', (job_id,)).fetchone(), private=private)

    def latest_job(self, source=None):
        with self.connection() as connection:
            if connection is None:
                return None
            query, params = 'SELECT * FROM integrity_scan_jobs', []
            if source is not None:
                query += ' WHERE source=?'
                params.append(source)
            row = connection.execute(query + ' ORDER BY created_at DESC LIMIT 1', params).fetchone()
            return self._job(row) if row else None

    def claim_job(self, *, stale_before):
        with self.connection(write=True) as connection:
            # An interrupted private scan is recoverable; it never publishes data.
            connection.execute("UPDATE integrity_scan_jobs SET status='queued',started_at=NULL WHERE status='running' AND started_at<?", (stale_before,))
            row = connection.execute("SELECT * FROM integrity_scan_jobs WHERE status='queued' ORDER BY created_at,job_id LIMIT 1").fetchone()
            if row is None:
                return None
            connection.execute("UPDATE integrity_scan_jobs SET status='running',started_at=? WHERE job_id=?", (utc_now(), row['job_id']))
            return self._job(connection.execute('SELECT * FROM integrity_scan_jobs WHERE job_id=?', (row['job_id'],)).fetchone(), private=True)

    def finish_job(self, job_id, report, *, source_fingerprint, elapsed_seconds, records=None, references=()):
        report = public_value(report)
        references = list(references)
        # Evidence can be identical while its assessment time or captured source
        # changes. Keep each generation current without changing case fingerprints
        # (and therefore without discarding still-valid administrator decisions).
        generation = sha256(safe_json([
            report['snapshot_fingerprint'], source_fingerprint, report['generated_at'],
            report.get('source_metadata', {}),
            [(group['group_id'], group['fingerprint']) for group in report.get('groups', [])],
            sha256(safe_json(list(references)).encode('utf-8')).hexdigest(),
        ]).encode('utf-8')).hexdigest()
        with self.connection(write=True) as connection:
            job = connection.execute('SELECT * FROM integrity_scan_jobs WHERE job_id=?', (job_id,)).fetchone()
            if job is None or job['status'] != 'running':
                raise StaleIntegrityError('Lượt quét đã thay đổi trạng thái.')
            # Namespace by source as identical catalog and external payloads do
            # not authorize each other's training provenance.
            identifier = job['source'] + ':' + generation
            existing = connection.execute('SELECT snapshot_id FROM integrity_snapshots WHERE snapshot_id=?', (identifier,)).fetchone()
            if not existing:
                connection.execute('INSERT INTO integrity_snapshots VALUES (?,?,?,?,?,?,?,?)',
                    (identifier, job['source'], report['snapshot_fingerprint'], source_fingerprint,
                     report['algorithm_version'], report['policy_version'], report['generated_at'], safe_json(report)))
                dispositions = report.get('training_dispositions', {})
                for group in report.get('groups', []):
                    connection.execute('INSERT INTO integrity_duplicate_groups VALUES (?,?,?,?)',
                        (identifier, group['group_id'], group['fingerprint'], safe_json(group)))
                    for key in group['member_keys']:
                        connection.execute('INSERT INTO integrity_group_members VALUES (?,?,?,?)',
                            (identifier, group['group_id'], key, dispositions.get(key, {}).get('listing_fingerprint')))
                    for ordinal, conflict in enumerate(group.get('conflicts', [])):
                        connection.execute('INSERT INTO integrity_listing_conflicts VALUES (?,?,?,?)',
                            (identifier, group['group_id'], ordinal, safe_json(conflict)))
                    connection.execute('INSERT INTO integrity_recommendations VALUES (?,?,?)',
                        (identifier, group['group_id'], safe_json(group.get('recommendation', {}))))
                for key, quality in report.get('listing_quality', {}).items():
                    connection.execute('INSERT INTO integrity_quality_scores VALUES (?,?,?)', (identifier, key, safe_json(quality)))
            if records is not None:
                connection.execute('INSERT OR IGNORE INTO integrity_snapshot_inputs VALUES (?,?,?)',
                                   (identifier, safe_json(records), safe_json(list(references))))
            connection.execute('''UPDATE integrity_scan_jobs SET status='completed',finished_at=?,snapshot_id=?,
                source_fingerprint=?,elapsed_seconds=? WHERE job_id=?''',
                (utc_now(), identifier, source_fingerprint, elapsed_seconds, job_id))
            self._audit(connection, job['requested_by'], 'SCAN_COMPLETED', 'scan', job_id,
                        {'snapshot_id': identifier, 'reused_snapshot': bool(existing)}, event_id='scan:' + job_id)
        return identifier

    def snapshot_inputs(self, snapshot_id):
        """Private immutable source capture; never returned by public reports."""
        with self.connection() as connection:
            if connection is None or not connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='integrity_snapshot_inputs'").fetchone():
                return None
            row = connection.execute('SELECT records_json,references_json FROM integrity_snapshot_inputs WHERE snapshot_id=?',
                                     (snapshot_id,)).fetchone()
            return {'records': json.loads(row['records_json']), 'references': json.loads(row['references_json'])} if row else None

    def references(self, source):
        empty = {'source': source, 'revision': 0, 'records': [], 'count': 0,
                 'updated_by': None, 'updated_at': None}
        with self.connection() as connection:
            if connection is None or not connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='integrity_reference_sets'").fetchone():
                return empty
            row = connection.execute('SELECT * FROM integrity_reference_sets WHERE source=?', (source,)).fetchone()
            if row is None:
                return empty
            records = json.loads(row['records_json'])
            return {**dict(row), 'records': records, 'count': len(records)} | {'records_json': None}

    def replace_references(self, records, *, source, actor, expected_revision):
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValueError('Phiên bản nguồn đối chứng chưa hợp lệ.')
        with self.connection(write=True) as connection:
            previous = connection.execute('SELECT revision FROM integrity_reference_sets WHERE source=?', (source,)).fetchone()
            revision = previous['revision'] if previous else 0
            if revision != expected_revision:
                raise StaleIntegrityError('Nguồn đối chứng đã được cập nhật từ phiên khác. Tải lại trước khi thay đổi.')
            updated_at = utc_now()
            connection.execute('''INSERT INTO integrity_reference_sets VALUES (?,?,?,?,?)
                ON CONFLICT(source) DO UPDATE SET revision=excluded.revision,records_json=excluded.records_json,
                updated_by=excluded.updated_by,updated_at=excluded.updated_at''',
                (source, revision + 1, safe_json(list(records)), actor, updated_at))
            self._audit(connection, actor, 'REFERENCES_UPDATED', 'reference_set', source,
                        {'source': source, 'revision': revision + 1, 'count': len(records)})
        return self.references(source)

    def fail_job(self, job_id, *, elapsed_seconds, message):
        with self.connection(write=True) as connection:
            job = connection.execute('SELECT * FROM integrity_scan_jobs WHERE job_id=?', (job_id,)).fetchone()
            if job is None:
                return
            connection.execute("UPDATE integrity_scan_jobs SET status='failed',finished_at=?,error=?,elapsed_seconds=? WHERE job_id=?",
                               (utc_now(), message, elapsed_seconds, job_id))
            self._audit(connection, job['requested_by'], 'SCAN_FAILED', 'scan', job_id, {'message': message})

    def latest_snapshot(self, source=None):
        with self.connection() as connection:
            if connection is None:
                return None
            query, params = 'SELECT * FROM integrity_snapshots', []
            if source is not None:
                query += ' WHERE source=?'
                params.append(source)
            row = connection.execute(query + ' ORDER BY created_at DESC,rowid DESC LIMIT 1', params).fetchone()
            if row is None:
                return None
            result = dict(row)
            result['report'] = json.loads(result.pop('report_json'))
            return result

    @staticmethod
    def _group(connection, group_id, source=None):
        query = '''SELECT g.*,s.source,s.created_at FROM integrity_duplicate_groups g
            JOIN integrity_snapshots s USING(snapshot_id) WHERE g.group_id=?'''
        params = [group_id]
        if source is not None:
            query += ' AND s.source=?'
            params.append(source)
        row = connection.execute(query + '''
            ORDER BY s.created_at DESC,s.rowid DESC LIMIT 1''', params).fetchone()
        if row is None:
            raise IntegrityNotFoundError('Không tìm thấy nhóm tin trong kết quả rà soát.')
        return json.loads(row['payload_json']), dict(row)

    @staticmethod
    def _state(connection, group):
        row = connection.execute('SELECT * FROM integrity_review_state WHERE group_id=?', (group['group_id'],)).fetchone()
        if row and row['fingerprint'] == group['fingerprint']:
            return json.loads(row['state_json'])
        return pending_state(row['review_version'] if row else 0)

    def group_states(self, groups):
        with self.connection() as connection:
            if connection is None:
                return {group['group_id']: pending_state() for group in groups}
            return {group['group_id']: self._state(connection, group) for group in groups}

    def review(self, group_id, *, action, note, actor, role, expected_fingerprint,
               expected_review_version, canonical_key=None, idempotency_key=None,
               validate_current=None, source=None, resolved_conflict_codes=None):
        actor, note, token = _admin(actor, role), _note(note), _idempotency(idempotency_key)
        if action not in ACTIONS or type(expected_review_version) is not int or expected_review_version < 0:
            raise ValueError('Quyết định hoặc phiên bản rà soát chưa hợp lệ.')
        if resolved_conflict_codes is None:
            resolved_conflict_codes = []
        if (not isinstance(resolved_conflict_codes, list)
                or len(resolved_conflict_codes) > 50
                or any(not isinstance(code, str) or not code or len(code) > 100
                       for code in resolved_conflict_codes)
                or len(set(resolved_conflict_codes)) != len(resolved_conflict_codes)):
            raise ValueError('Danh sách mâu thuẫn đã xác minh chưa hợp lệ.')
        with self.connection(write=True) as connection:
            group, metadata = self._group(connection, group_id, source)
            if token:
                previous = connection.execute('SELECT * FROM integrity_admin_actions WHERE idempotency_key=?', (token,)).fetchone()
                if previous:
                    response = self._action_response(previous, reused=True)
                    if (previous['actor'] != actor or previous['group_id'] != group_id or previous['action'] != action
                            or previous['fingerprint'] != expected_fingerprint or previous['note'] != note
                            or json.loads(previous['result_state_json']).get('canonical_key') != canonical_key
                            and action in {'KEEP_CANONICAL', 'LINK_AS_DUPLICATE'}
                            or json.loads(previous['result_state_json']).get('resolved_conflict_codes', [])
                            != sorted(resolved_conflict_codes)):
                        raise StaleIntegrityError('Mã chống gửi lặp đã được dùng cho một quyết định khác.')
                    return response
            state = self._state(connection, group)
            if group['fingerprint'] != expected_fingerprint or state['review_version'] != expected_review_version:
                raise StaleIntegrityError('Nhóm hoặc quyết định đã thay đổi. Tải lại hồ sơ trước khi xác nhận.')
            if validate_current is not None:
                validate_current(group, metadata)
            members = set(group['member_keys'])
            if action in {'KEEP_CANONICAL', 'LINK_AS_DUPLICATE'} and canonical_key not in members:
                raise ValueError('Chọn một tin trong nhóm làm bản ghi đại diện.')
            if canonical_key is not None and canonical_key not in members:
                raise ValueError('Tin đại diện không thuộc nhóm đang xét.')
            critical_codes = {item.get('code', 'unknown') for item in group.get('conflicts', [])
                              if item.get('training_critical') is True}
            if not set(resolved_conflict_codes).issubset(critical_codes):
                raise ValueError('Chỉ có thể xác nhận mâu thuẫn trọng yếu đang hiển thị trong nhóm.')
            if action != 'LINK_AS_DUPLICATE' and resolved_conflict_codes:
                raise ValueError('Chỉ khi liên kết trùng lặp mới có thể xác nhận mâu thuẫn cho dữ liệu huấn luyện.')
            result = pending_state(state['review_version'] + 1)
            result['action'] = action
            result['resolved_conflict_codes'] = sorted(resolved_conflict_codes)
            if action == 'KEEP_CANONICAL':
                result.update(status='resolved', canonical_key=canonical_key)
            elif action == 'LINK_AS_DUPLICATE':
                result.update(status='resolved', canonical_key=canonical_key,
                    linked_keys=sorted(members - {canonical_key}), excluded_keys=sorted(members - {canonical_key}),
                    duplicate_confirmed=True)
            elif action == 'MARK_AS_NOT_DUPLICATE':
                result.update(status='not_duplicate')
            elif action == 'EXCLUDE_FROM_TRAINING':
                result.update(status='excluded', excluded_keys=sorted(members))
            elif action == 'REQUEST_VERIFICATION':
                result.update(status='verification_requested', verification_keys=sorted(members))
            else:
                result.update(status='manual_review')
            result['unresolved_critical_conflicts'] = sorted(critical_codes - set(resolved_conflict_codes)) \
                if action == 'LINK_AS_DUPLICATE' else (
                    sorted(critical_codes) if action != 'MARK_AS_NOT_DUPLICATE' else [])
            identifier = uuid.uuid4().hex
            result['last_action_id'] = identifier
            connection.execute('''INSERT INTO integrity_admin_actions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''',
                (identifier, group_id, group['fingerprint'], action, actor, note, utc_now(), result['review_version'],
                 safe_json(state), safe_json(result), token, None))
            self._save_state(connection, group_id, group['fingerprint'], result, identifier)
            if action == 'REQUEST_VERIFICATION':
                connection.execute('INSERT INTO integrity_verification_requests VALUES (?,?,?,?,?)',
                    (identifier, group_id, safe_json(sorted(members)), utc_now(), 'open'))
            connection.execute("UPDATE integrity_verification_requests SET status='superseded' WHERE group_id=? AND action_id!=? AND status='open'",
                               (group_id, identifier))
            self._audit(connection, actor, action, 'group', group_id,
                {'action_id': identifier, 'fingerprint': group['fingerprint'], 'review_version': result['review_version']}, event_id=identifier)
            row = connection.execute('SELECT * FROM integrity_admin_actions WHERE action_id=?', (identifier,)).fetchone()
            return self._action_response(row)

    @staticmethod
    def _save_state(connection, group_id, fingerprint, state, action_id):
        connection.execute('''INSERT INTO integrity_review_state VALUES (?,?,?,?,?)
            ON CONFLICT(group_id) DO UPDATE SET fingerprint=excluded.fingerprint,
            review_version=excluded.review_version,state_json=excluded.state_json,last_action_id=excluded.last_action_id''',
            (group_id, fingerprint, state['review_version'], safe_json(state), action_id))

    @staticmethod
    def _action_response(row, *, reused=False):
        action = {key: row[key] for key in ('action_id', 'group_id', 'fingerprint', 'action', 'actor', 'note',
                                           'created_at', 'review_version', 'undo_of')}
        return {'group_id': row['group_id'], 'fingerprint': row['fingerprint'],
                'review_state': json.loads(row['result_state_json']), 'action': action, 'reused': reused}

    def revert(self, action_id, *, note, actor, role, expected_review_version,
               idempotency_key=None, validate_current=None, source=None):
        actor, note, token = _admin(actor, role), _note(note), _idempotency(idempotency_key)
        if type(expected_review_version) is not int or expected_review_version < 1:
            raise ValueError('Phiên bản quyết định chưa hợp lệ.')
        with self.connection(write=True) as connection:
            original = connection.execute('SELECT * FROM integrity_admin_actions WHERE action_id=?', (action_id,)).fetchone()
            if original is None:
                raise IntegrityNotFoundError('Không tìm thấy quyết định cần hoàn tác.')
            group, metadata = self._group(connection, original['group_id'], source)
            if token:
                repeated = connection.execute('SELECT * FROM integrity_admin_actions WHERE idempotency_key=?', (token,)).fetchone()
                if repeated:
                    if repeated['actor'] != actor or repeated['undo_of'] != action_id or repeated['note'] != note:
                        raise StaleIntegrityError('Mã chống gửi lặp đã dùng cho một thao tác khác.')
                    return self._action_response(repeated, reused=True)
            state = self._state(connection, group)
            if (original['action'] == 'REVERT_ACTION' or state['last_action_id'] != action_id
                    or state['review_version'] != expected_review_version or group['fingerprint'] != original['fingerprint']):
                raise StaleIntegrityError('Chỉ hoàn tác quyết định mới nhất trên đúng phiên bản nhóm.')
            if validate_current is not None:
                validate_current(group, metadata)
            restored = json.loads(original['previous_state_json'])
            identifier = uuid.uuid4().hex
            restored.update(review_version=state['review_version'] + 1, last_action_id=identifier)
            connection.execute('INSERT INTO integrity_admin_actions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                (identifier, original['group_id'], group['fingerprint'], 'REVERT_ACTION', actor, note, utc_now(),
                 restored['review_version'], safe_json(state), safe_json(restored), token, action_id))
            self._save_state(connection, original['group_id'], group['fingerprint'], restored, identifier)
            connection.execute("UPDATE integrity_verification_requests SET status='reverted' WHERE action_id=?", (action_id,))
            self._audit(connection, actor, 'REVERT_ACTION', 'group', original['group_id'],
                {'action_id': identifier, 'undo_of': action_id, 'review_version': restored['review_version']}, event_id=identifier)
            return self._action_response(connection.execute('SELECT * FROM integrity_admin_actions WHERE action_id=?', (identifier,)).fetchone())

    def audit(self, *, page=1, page_size=20, group_id=None, source=None):
        if type(page) is not int or page < 1 or type(page_size) is not int or not 1 <= page_size <= 100:
            raise ValueError('Phân trang lịch sử chưa hợp lệ.')
        with self.connection() as connection:
            if connection is None:
                return {'items': [], 'total': 0, 'page': page, 'page_size': page_size}
            conditions, params = [], []
            if group_id:
                conditions.append('group_id=?')
                params.append(group_id)
            if source is not None:
                conditions.append('''EXISTS (
                    SELECT 1 FROM integrity_duplicate_groups g
                    JOIN integrity_snapshots s USING(snapshot_id)
                    WHERE g.group_id=integrity_admin_actions.group_id
                      AND g.fingerprint=integrity_admin_actions.fingerprint AND s.source=?
                )''')
                params.append(source)
            where = ' WHERE ' + ' AND '.join(conditions) if conditions else ''
            total = connection.execute('SELECT count(*) FROM integrity_admin_actions' + where, params).fetchone()[0]
            rows = connection.execute('SELECT * FROM integrity_admin_actions' + where +
                ' ORDER BY created_at DESC,review_version DESC LIMIT ? OFFSET ?', (*params, page_size, (page - 1) * page_size)).fetchall()
            return {'items': [self._action_response(row)['action'] for row in rows],
                    'total': total, 'page': page, 'page_size': page_size}

    def scan_audit(self, *, limit=100):
        with self.connection() as connection:
            if connection is None:
                return []
            rows = connection.execute('SELECT * FROM integrity_audit_log ORDER BY audit_id DESC LIMIT ?', (limit,)).fetchall()
            return [{**dict(row), 'details': json.loads(row['details_json'])} for row in rows]
