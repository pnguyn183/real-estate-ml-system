"""Audited storage for administrator-verified property micro-location facts."""

from collections.abc import Mapping
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3

from homenest.valuation.micro_location_engine import FEATURE_SPECS, normalize_micro_features
from homenest.listings.publication_reference_store import verified_source_url
from homenest.data import storage


class MicroLocationStoreError(RuntimeError):
    """Raised when verified micro-location evidence cannot be read or saved."""


def _moment(value=None):
    value = datetime.now(timezone.utc) if value is None else value
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError('Thời điểm xác minh cần có múi giờ.')
    return value.astimezone(timezone.utc)


def _listing_key(listing_id):
    if type(listing_id) is not int or listing_id <= 0:
        raise ValueError('Mã tin đăng cần là số nguyên dương.')
    return str(listing_id)


def property_fingerprint(record):
    if not isinstance(record, Mapping) or type(record.get('id')) is not int:
        raise ValueError('Không thể gắn dữ kiện xác minh với tin đăng chưa ổn định.')
    fields = ('id', 'property_uid', 'user_id', 'created_at', 'province', 'ward', 'street', 'house_number',
              'apartment_number', 'unit_number', 'project_id', 'building_id',
              'type', 'area', 'location', 'title', 'latitude', 'longitude',
              'micro_features', 'floor', 'orientation', 'view', 'noise_level', 'furnishing')
    identity = []
    for field in fields:
        value = record.get(field)
        if isinstance(value, str):
            value = ' '.join(value.casefold().split())
        identity.append(value)
    encoded = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(',', ':'), default=str)
    return hashlib.sha256(encoded.encode('utf-8')).hexdigest()


def _source(value, *, moment):
    if not isinstance(value, Mapping) or set(value) - {'kind', 'title', 'reference', 'observed_at', 'url'}:
        raise ValueError('Nguồn xác minh có trường không được hỗ trợ.')
    kind = value.get('kind')
    if not isinstance(kind, str) or kind not in {'field_inspection', 'public_record', 'listing_document', 'other'}:
        raise ValueError('Loại nguồn xác minh chưa hợp lệ.')
    normalized = {}
    for field, limit in (('title', 200), ('reference', 1000)):
        text = value.get(field)
        if (not isinstance(text, str) or not text.strip() or len(text) > limit
                or any(ord(char) < 32 or ord(char) == 127 for char in text)):
            raise ValueError(f'Thiếu thông tin nguồn xác minh: {field}.')
        normalized[field] = ' '.join(text.split())
    observed_at = value.get('observed_at')
    if not isinstance(observed_at, str) or len(observed_at) > 64:
        raise ValueError('Thời điểm quan sát cần là thời gian ISO có múi giờ.')
    try:
        observed = datetime.fromisoformat(observed_at.replace('Z', '+00:00'))
        if observed.tzinfo is None or observed.astimezone(timezone.utc) > moment:
            raise ValueError('Thời điểm quan sát cần có múi giờ và không ở tương lai.')
    except (ValueError, OverflowError) as error:
        raise ValueError('Thời điểm quan sát cần là thời gian ISO có múi giờ.') from error
    normalized.update(kind=kind, observed_at=observed.astimezone(timezone.utc).isoformat())
    url = value.get('url')
    if url not in (None, ''):
        if not isinstance(url, str):
            raise ValueError('Đường dẫn nguồn chưa hợp lệ.')
        normalized['url'] = verified_source_url(url)
    return normalized


class MicroLocationStore:
    def __init__(self, path=None):
        configured = os.environ.get('HOMENEST_MICRO_LOCATION_DB')
        directory = Path(os.environ['HOMENEST_DATA_DIR']) if os.environ.get('HOMENEST_DATA_DIR') else storage.DATA_FILE.parent
        self.path = Path(path or configured or directory / 'micro_location.sqlite3')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            connection.executescript('''
                CREATE TABLE IF NOT EXISTS verified_micro_location_features (
                    listing_id TEXT NOT NULL,
                    feature_key TEXT NOT NULL,
                    value_json TEXT NOT NULL,
                    source_json TEXT NOT NULL,
                    verified_by TEXT NOT NULL,
                    verified_at TEXT NOT NULL,
                    record_fingerprint TEXT NOT NULL DEFAULT '',
                    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
                    PRIMARY KEY (listing_id, feature_key)
                );
                CREATE TABLE IF NOT EXISTS micro_location_evidence_audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    listing_id TEXT NOT NULL,
                    feature_key TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    action TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    details TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS micro_location_audit_listing
                    ON micro_location_evidence_audit (listing_id, id);
            ''')
            columns = {row['name'] for row in connection.execute(
                'PRAGMA table_info(verified_micro_location_features)'
            )}
            if 'record_fingerprint' not in columns:
                connection.execute(
                    "ALTER TABLE verified_micro_location_features "
                    "ADD COLUMN record_fingerprint TEXT NOT NULL DEFAULT ''"
                )
                connection.execute(
                    "UPDATE verified_micro_location_features SET active=0 "
                    "WHERE record_fingerprint=''"
                )

    @contextmanager
    def _connection(self):
        try:
            connection = sqlite3.connect(self.path, timeout=10)
        except sqlite3.Error as error:
            raise MicroLocationStoreError(
                'Không thể truy cập dữ liệu xác minh vị trí vi mô.'
            ) from error
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        except sqlite3.Error as error:
            raise MicroLocationStoreError(
                'Không thể truy cập dữ liệu xác minh vị trí vi mô.'
            ) from error
        finally:
            connection.close()

    def save_verified_features(self, listing_id, features, sources, *,
                               property_record, actor, now=None):
        listing = _listing_key(listing_id)
        fingerprint = property_fingerprint(property_record)
        if str(property_record['id']) != listing:
            raise ValueError('Tin đăng không khớp mã xác minh.')
        moment = _moment(now)
        if not isinstance(actor, str) or not actor.strip() or len(actor) > 512:
            raise ValueError('Định danh quản trị viên chưa hợp lệ.')
        values = normalize_micro_features(features)
        if not values or any(value is None for value in values.values()):
            raise ValueError('Cần ít nhất một dữ kiện có giá trị để xác minh.')
        if not isinstance(sources, Mapping) or set(sources) != set(values):
            raise ValueError('Mỗi dữ kiện cần đúng một nguồn xác minh.')
        canonical_sources = {
            field: _source(sources[field], moment=moment) for field in values
        }
        verified_at = moment.isoformat()
        with self._connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            stale_rows = connection.execute('''
                SELECT feature_key,record_fingerprint
                FROM verified_micro_location_features
                WHERE listing_id=? AND active=1 AND record_fingerprint!=?
            ''', (listing, fingerprint)).fetchall()
            for stale in stale_rows:
                connection.execute('''
                    INSERT INTO micro_location_evidence_audit
                        (listing_id,feature_key,actor,action,created_at,details)
                    VALUES (?,?,?,?,?,?)
                ''', (listing, stale['feature_key'], actor.strip(), 'identity_changed',
                      verified_at, json.dumps({
                          'previous_record_fingerprint': stale['record_fingerprint'],
                          'record_fingerprint': fingerprint,
                      })))
            if stale_rows:
                connection.execute('''
                    UPDATE verified_micro_location_features SET active=0
                    WHERE listing_id=? AND active=1 AND record_fingerprint!=?
                ''', (listing, fingerprint))
            for field, value in values.items():
                connection.execute('''
                    INSERT INTO verified_micro_location_features
                        (listing_id,feature_key,value_json,source_json,verified_by,verified_at,
                         record_fingerprint,active)
                    VALUES (?,?,?,?,?,?,?,1)
                    ON CONFLICT(listing_id,feature_key) DO UPDATE SET
                        value_json=excluded.value_json,source_json=excluded.source_json,
                        verified_by=excluded.verified_by,verified_at=excluded.verified_at,
                        record_fingerprint=excluded.record_fingerprint,active=1
                ''', (listing, field, json.dumps(value, ensure_ascii=False),
                      json.dumps(canonical_sources[field], ensure_ascii=False),
                      actor.strip(), verified_at, fingerprint))
                connection.execute('''
                    INSERT INTO micro_location_evidence_audit
                        (listing_id,feature_key,actor,action,created_at,details)
                    VALUES (?,?,?,?,?,?)
                ''', (listing, field, actor.strip(), 'verify', verified_at,
                      json.dumps({'value': value, 'source': canonical_sources[field]},
                                 ensure_ascii=False)))
        return {'listing_id': listing_id, 'features': values,
                'verified_by': actor.strip(), 'verified_at': verified_at}

    def deactivate_feature(self, listing_id, feature, *, actor, now=None):
        listing = _listing_key(listing_id)
        moment = _moment(now)
        if not isinstance(actor, str) or not actor.strip() or len(actor) > 512:
            raise ValueError('Định danh quản trị viên chưa hợp lệ.')
        if not isinstance(feature, str) or feature not in FEATURE_SPECS:
            raise ValueError('Thuộc tính vị trí vi mô chưa hợp lệ.')
        with self._connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            result = connection.execute('''
                UPDATE verified_micro_location_features SET active=0
                WHERE listing_id=? AND feature_key=? AND active=1
            ''', (listing, feature))
            if result.rowcount:
                connection.execute('''
                    INSERT INTO micro_location_evidence_audit
                        (listing_id,feature_key,actor,action,created_at,details)
                    VALUES (?,?,?,?,?,?)
                ''', (listing, feature, actor.strip(), 'revoke', moment.isoformat(), '{}'))
        return bool(result.rowcount)

    def verified_feature_snapshot(self, now=None):
        moment = _moment(now)
        snapshot = {}
        with self._connection() as connection:
            rows = connection.execute('''
                SELECT listing_id,feature_key,value_json,source_json,verified_by,verified_at,
                       record_fingerprint
                FROM verified_micro_location_features WHERE active=1
                ORDER BY listing_id,feature_key
            ''').fetchall()
        for row in rows:
            field = row['feature_key']
            if field not in FEATURE_SPECS:
                raise MicroLocationStoreError('Dữ liệu xác minh chứa thuộc tính không được hỗ trợ.')
            try:
                value = json.loads(row['value_json'])
                source = json.loads(row['source_json'])
                verified_at = datetime.fromisoformat(row['verified_at'])
                normalized = normalize_micro_features({field: value})[field]
                canonical_source = _source(source, moment=moment)
            except (TypeError, ValueError, UnicodeError, RecursionError, OverflowError) as error:
                raise MicroLocationStoreError('Dữ liệu xác minh vị trí vi mô bị lỗi hoặc không hợp lệ.') from error
            if (normalized is None or verified_at.tzinfo is None
                    or verified_at.astimezone(timezone.utc) > moment
                    or not isinstance(row['verified_by'], str) or not row['verified_by'].strip()):
                raise MicroLocationStoreError('Metadata xác minh vị trí vi mô không hợp lệ.')
            entry = snapshot.setdefault(row['listing_id'], {
                'record_fingerprint': row['record_fingerprint'], 'features': {},
            })
            if entry['record_fingerprint'] != row['record_fingerprint']:
                raise MicroLocationStoreError('Dữ kiện xác minh gắn với nhiều bản dạng tin đăng.')
            entry['features'][field] = {
                'value': normalized, 'provenance': 'verified',
                'verified_by': row['verified_by'], 'verified_at': row['verified_at'],
                'source': canonical_source,
            }
        return snapshot

    def audit_history(self, listing_id, limit=100):
        listing = _listing_key(listing_id)
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError('Số bản ghi nhật ký cần từ 1 đến 500.')
        with self._connection() as connection:
            rows = connection.execute('''
                SELECT * FROM micro_location_evidence_audit
                WHERE listing_id=? ORDER BY id DESC LIMIT ?
            ''', (listing, limit)).fetchall()
        return [{**dict(row), 'details': json.loads(row['details'])} for row in rows]


def enrich_verified_features(record):
    """Attach only server-managed evidence; declarations remain declarations."""
    if not isinstance(record, Mapping):
        raise ValueError('Tin đăng chưa hợp lệ.')
    listing_id = record.get('id')
    if type(listing_id) is not int or listing_id <= 0:
        result = dict(record)
        result.pop('micro_location_evidence', None)
        return result
    snapshot = MicroLocationStore().verified_feature_snapshot().get(str(listing_id), {})
    evidence = snapshot.get('features', {}) if (
        snapshot and snapshot.get('record_fingerprint') == property_fingerprint(record)
    ) else {}
    return {**record, 'micro_location_evidence': evidence}
