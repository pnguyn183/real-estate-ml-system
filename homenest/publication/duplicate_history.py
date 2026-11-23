"""Owner-scoped duplicate evidence, retaining submission facts after deletion.

This module makes no publication decision and performs no network requests.
Call ``remember_submission`` only after a successful catalog save, or before
deleting a record that already exists. Every history read is limited to the
authenticated listing owner's exact physical-address key.
"""

from collections.abc import Mapping
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
import unicodedata

from homenest.data import storage


MAX_MATCHES = 50
_TEXT_FIELDS = {
    'user_id': 512, 'property_uid': 128, 'title': 200, 'type': 120,
    'status': 120, 'rental_period': 20, 'province': 200, 'province_code': 20,
    'ward': 200, 'ward_code': 20, 'street': 200, 'house_number': 60,
    'apartment_number': 60, 'unit_number': 60, 'room_number': 60,
    'location': 1000, 'address': 1000, 'contact': 100, 'description': 10000,
    'created_at': 100, 'updated_at': 100, 'publication_status': 60,
    'submission_job_id': 128, 'submission_queued_at': 100,
}
_NUMBER_FIELDS = ('price', 'area', 'bedrooms', 'bathrooms', 'latitude', 'longitude')
_KINDS = {'can ho': 'apartment', 'chung cu': 'apartment', 'apartment': 'apartment',
          'nha pho': 'house', 'nha rieng': 'house', 'house': 'house', 'townhouse': 'house',
          'dat nen': 'land', 'dat': 'land', 'land': 'land',
          'biet thu': 'villa', 'villa': 'villa', 'khac': 'other', 'other': 'other'}
_TRANSACTIONS = {'ban': 'sale', 'sell': 'sale', 'sale': 'sale', 'cho thue': 'rent', 'rent': 'rent'}


def _text(value, maximum=1000):
    if not isinstance(value, str):
        return ''
    return ' '.join(value.split())[:maximum]


def _norm(value):
    value = unicodedata.normalize('NFKD', _text(value).casefold().replace('đ', 'd'))
    value = ''.join(char for char in value if not unicodedata.combining(char))
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', value).split())


def _owner(record):
    value = _text(record.get('user_id'), 512)
    return value.casefold() if value else ''


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _hash(value):
    return hashlib.sha256(_json(value).encode('utf-8')).hexdigest()


def _identifier(value):
    if type(value) is int:
        return str(value)
    return _text(value, 128)


def _listing_identity(record):
    uid = _text(record.get('property_uid'), 128)
    if uid:
        return 'uid:' + uid
    identifier = _identifier(record.get('id'))
    created = _text(record.get('created_at'), 100)
    # The creation stamp disambiguates numeric IDs reused by a legacy catalog.
    return 'legacy:' + _hash([identifier, created]) if identifier else ''


def _same_listing(subject, other):
    left, right = _text(subject.get('property_uid'), 128), _text(other.get('property_uid'), 128)
    if left and right:
        return left == right
    # A new UUID must never be excluded because a deleted listing used its ID.
    if left or right:
        return False
    created = _text(subject.get('created_at'), 100)
    identifier = _identifier(subject.get('id'))
    return bool(identifier and created == _text(other.get('created_at'), 100)
                and identifier == _identifier(other.get('id')))


def _snapshot(record):
    result = {key: value for key, maximum in _TEXT_FIELDS.items()
              if (value := _text(record.get(key), maximum))}
    identifier = record.get('id')
    if type(identifier) is int or isinstance(identifier, str):
        result['id'] = identifier if type(identifier) is int else identifier[:128]
    for field in _NUMBER_FIELDS:
        value = record.get(field)
        if type(value) in (int, float):
            try:
                if math.isfinite(value):
                    result[field] = value
            except OverflowError:
                pass
    for field in ('images', 'image_hashes'):
        values = record.get(field)
        if isinstance(values, list):
            result[field] = [_text(item, 512) for item in values[:5] if isinstance(item, str)]
    job = record.get('publication_review_job')
    if isinstance(job, Mapping):
        for source, field in (('job_id', 'submission_job_id'), ('queued_at', 'submission_queued_at')):
            if value := _text(job.get(source), _TEXT_FIELDS[field]):
                result[field] = value
    return result


def _facts_fingerprint(snapshot):
    return _hash({key: value for key, value in snapshot.items()
                  if key not in {'publication_status', 'updated_at'}})


def _submission_stamp(record):
    job = record.get('publication_review_job')
    queued = job.get('queued_at') if isinstance(job, Mapping) else None
    value = queued or record.get('submission_queued_at') or record.get('created_at')
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        # The legacy local editor writes its creation stamp in Vietnamese time.
        return (stamp.replace(tzinfo=timezone(timedelta(hours=7))) if stamp.tzinfo is None else stamp).astimezone(timezone.utc)
    except ValueError:
        return None


def _prior_submission(subject, candidate):
    left, right = _submission_stamp(subject), _submission_stamp(candidate)
    if left is not None and right is not None:
        if left != right:
            return right < left
        first, second = subject.get('id'), candidate.get('id')
        if type(first) is int and type(second) is int and first != second:
            return second < first
    # Unknown legacy dates stay evidence for manual review, not an invented
    # chronological verdict. UUID/creation identity still excludes actual edits.
    return True


def _house(value):
    # Keep separators: 12/3, 123 and 12-3 are distinct numbered properties.
    value = unicodedata.normalize('NFKD', _text(value, 60).casefold().replace('đ', 'd'))
    value = ''.join(char for char in value if not unicodedata.combining(char))
    value = re.sub(r'^(?:so nha|so)\s+', '', value)
    value = re.sub(r'\s+', '', value)
    return value if re.fullmatch(r'[a-z0-9/-]{1,60}', value) and re.search(r'\d', value) else ''


def _unit(record):
    for key in ('apartment_number', 'unit_number', 'room_number'):
        if value := _text(record.get(key), 60):
            return re.sub(r'\s+', '', _norm(value))
    return ''


def _address_identity(record):
    """Use explicit facts, not title/phone similarity or approximate map pins."""
    from homenest.listings.listing_address import resolve_province, resolve_ward

    province = resolve_province(record.get('province_code') or record.get('province'))
    province_key = province.code if province else _norm(record.get('province'))
    ward = resolve_ward(province.code, record.get('ward_code') or record.get('ward')) if province else None
    # A supplied invalid code is not a license to substitute another locality.
    if record.get('province_code') and province is None:
        return None
    if record.get('ward_code') and ward is None:
        return None
    ward_key = ward.code if ward else _norm(record.get('ward'))
    street = re.sub(r'^(?:duong|pho)\s+', '', _norm(record.get('street')))
    house = _house(record.get('house_number'))
    # Legacy records sometimes carry the numbered address only in address.
    # Parse only its anchored number and street; never infer from advertising.
    if not house:
        address = _text(record.get('address') or record.get('location'))
        match = re.match(r'^(?:Số\s+)?(\d+[A-Za-z]?(?:\s*[/-]\s*\d+[A-Za-z]?)*)\s+([^,]+)',
                         address, flags=re.IGNORECASE)
        if match:
            house = _house(match[1])
            street = street or re.sub(r'^(?:duong|pho)\s+', '', _norm(match[2]))
    kind = _KINDS.get(_norm(record.get('type', record.get('property_type'))))
    transaction = _TRANSACTIONS.get(_norm(record.get('status', record.get('transaction'))))
    period = record.get('rental_period') if transaction == 'rent' else 'total'
    unit = _unit(record)
    if (not all((province_key, ward_key, street, house, kind, transaction))
            or kind == 'apartment' and not unit
            or transaction == 'rent' and period not in {'month', 'day', 'year'}):
        return None
    return [province_key, ward_key, street, house, unit, kind, transaction, period]


def _address_key(record):
    identity = _address_identity(record)
    return _hash(identity) if identity else None


def _path(data_path=None):
    return Path(data_path if data_path is not None else storage.DATA_FILE).resolve().parent / 'publication_submissions.sqlite3'


@contextmanager
def _connection(path, *, write=False):
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(path, timeout=5)
    else:
        connection = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=5)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def _initialize(connection):
    connection.execute('''CREATE TABLE IF NOT EXISTS publication_submission_history (
        history_id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner TEXT NOT NULL, listing_identity TEXT NOT NULL, address_key TEXT,
        record_fingerprint TEXT NOT NULL, snapshot TEXT NOT NULL, recorded_at TEXT NOT NULL,
        UNIQUE(owner, listing_identity, record_fingerprint))''')
    connection.execute('''CREATE INDEX IF NOT EXISTS publication_owner_address_history
        ON publication_submission_history(owner,address_key,listing_identity,history_id DESC)''')
    connection.execute('''CREATE TABLE IF NOT EXISTS publication_submission_owner_meta (
        owner TEXT PRIMARY KEY, revision INTEGER NOT NULL DEFAULT 0)''')


def remember_submission(record, *, data_path=None):
    """Retain one immutable facts version; idempotent for unchanged submissions."""
    if not isinstance(record, Mapping) or not _owner(record) or not _listing_identity(record):
        raise ValueError('Tin đăng cần có chủ tin và định danh hợp lệ để lưu lịch sử.')
    snapshot = _snapshot(record)
    owner, identity = _owner(record), _listing_identity(record)
    payload, fingerprint = _json(snapshot), _facts_fingerprint(snapshot)
    stamp = datetime.now(timezone.utc).isoformat()
    try:
        with _connection(_path(data_path), write=True) as connection:
            _initialize(connection)
            connection.execute('BEGIN IMMEDIATE')
            previous = connection.execute('''SELECT history_id,snapshot FROM publication_submission_history
                WHERE owner=? AND listing_identity=? AND record_fingerprint=?''',
                (owner, identity, fingerprint)).fetchone()
            changed = previous is None or previous['snapshot'] != payload
            if previous is None:
                cursor = connection.execute('''INSERT INTO publication_submission_history
                    (owner,listing_identity,address_key,record_fingerprint,snapshot,recorded_at)
                    VALUES (?,?,?,?,?,?)''', (owner, identity, _address_key(snapshot), fingerprint, payload, stamp))
                history_id = cursor.lastrowid
            else:
                history_id = previous['history_id']
                if changed:
                    connection.execute('UPDATE publication_submission_history SET snapshot=? WHERE history_id=?',
                                       (payload, history_id))
            if changed:
                connection.execute('''INSERT INTO publication_submission_owner_meta(owner,revision) VALUES (?,1)
                    ON CONFLICT(owner) DO UPDATE SET revision=revision+1''', (owner,))
            return {'history_id': history_id, 'recorded': changed, 'fingerprint': fingerprint}
    except (OSError, sqlite3.Error) as error:
        raise storage.DataStoreError('Chưa lưu được lịch sử bài đăng; cần kiểm tra lại trước khi xử lý tin trùng.') from error


def _evidence(subject, other):
    apartment = _KINDS.get(_norm(subject.get('type'))) == 'apartment'
    result = ['Cùng tài khoản đăng tin.',
              'Trùng tỉnh/thành, phường/xã, tên đường và số nhà/lô/thửa sau khi chuẩn hóa.',
              'Cùng loại bất động sản và nhu cầu bán/cho thuê.']
    if apartment or _unit(subject):
        result.append('Trùng đúng số căn/phòng đã được cung cấp; không chỉ cùng tòa nhà.')
    if _TRANSACTIONS.get(_norm(subject.get('status'))) == 'rent':
        result.append('Cùng kỳ tính tiền thuê.')
    first, second = subject.get('area'), other.get('area')
    if type(first) in (int, float) and type(second) in (int, float) and first != second:
        result.append('Diện tích khai báo đã thay đổi; admin cần đối chiếu hồ sơ gốc.')
    result.append('Giá hoặc tiêu đề mới không làm mất dấu nhận diện tài sản đã đăng.')
    return result


def review_own_history(record, current_records=(), *, data_path=None):
    """Return evidence for admin, never a duplicate verdict or deletion action."""
    subject = _snapshot(record) if isinstance(record, Mapping) else {}
    owner, address_key = _owner(subject), _address_key(subject)
    checked = datetime.now(timezone.utc).isoformat()
    report = {'status': 'clear', 'matches': [], 'candidate_count': 0, 'history_revision': 0,
              'checked_at': checked, 'truncated': False, 'history_available': True,
              'verification_needed': []}
    if not owner or address_key is None:
        report.update(status='insufficient_identity', verification_needed=[
            'Chưa đủ địa chỉ có số nhà và số căn/phòng để kết luận tin có trùng lịch sử của người đăng hay không.'])
        report['fingerprint'] = _hash({'subject': _facts_fingerprint(subject), 'status': report['status']})
        return report
    matching, total, stored_identities = {}, 0, set()
    cutoff, cutoff_stamp = 9223372036854775807, '9999-12-31T23:59:59.999999+00:00'
    path = _path(data_path)
    if path.is_file():
        try:
            with _connection(path) as connection:
                meta = connection.execute('SELECT revision FROM publication_submission_owner_meta WHERE owner=?',
                                          (owner,)).fetchone()
                report['history_revision'] = meta['revision'] if meta else 0
                # The index narrows reads to one owner and one physical address.
                # Group historical edits into one candidate per listing instance.
                excluded = _listing_identity(subject)
                own_row = connection.execute('''SELECT history_id FROM publication_submission_history
                    WHERE owner=? AND listing_identity=? AND record_fingerprint=?''',
                    (owner, _listing_identity(subject), _facts_fingerprint(subject))).fetchone()
                # Subject's committed event establishes the exact historical
                # cutoff even if two new listings share a displayed timestamp.
                cutoff = own_row['history_id'] if own_row else 9223372036854775807
                stamp = _submission_stamp(subject)
                if own_row is None and subject.get('submission_job_id') and stamp is not None:
                    # If a post-save archive is briefly delayed, later archived
                    # submissions still cannot become this post's "history".
                    cutoff_stamp = stamp.isoformat()
                total = connection.execute('''SELECT COUNT(DISTINCT listing_identity) FROM publication_submission_history
                    WHERE owner=? AND address_key=? AND listing_identity<>? AND history_id<? AND recorded_at<=?''',
                    (owner, address_key, excluded, cutoff, cutoff_stamp)).fetchone()[0]
                rows = connection.execute('''SELECT h.history_id,h.listing_identity,h.snapshot FROM publication_submission_history h
                    JOIN (SELECT MAX(history_id) latest FROM publication_submission_history
                          WHERE owner=? AND address_key=? AND listing_identity<>? AND history_id<? AND recorded_at<=?
                          GROUP BY listing_identity) grouped
                    ON h.history_id=grouped.latest ORDER BY h.history_id DESC LIMIT ?''',
                    (owner, address_key, excluded, cutoff, cutoff_stamp, MAX_MATCHES + 1))
                for row in rows:
                    snapshot = json.loads(row['snapshot'])
                    if (not isinstance(snapshot, dict) or _owner(snapshot) != owner
                            or _address_key(snapshot) != address_key):
                        raise ValueError('Invalid stored duplicate evidence')
                    if _same_listing(subject, snapshot):
                        continue
                    stored_identities.add(row['listing_identity'])
                    if len(matching) < MAX_MATCHES:
                        matching[_listing_identity(snapshot)] = (snapshot, row['history_id'])
        except (OSError, sqlite3.Error, ValueError, TypeError):
            report.update(status='needs_admin_review', history_available=False,
                          verification_needed=['Chưa đọc được toàn bộ lịch sử. Admin cần kiểm tra thủ công trước khi quyết định.'])
    for candidate in current_records:
        if (not isinstance(candidate, Mapping) or _owner(candidate) != owner
                or _same_listing(subject, candidate) or not _prior_submission(subject, candidate)
                or _address_key(candidate) != address_key):
            continue
        snapshot = _snapshot(candidate)
        identity = _listing_identity(snapshot)
        if not identity:
            continue
        if identity in matching:
            matching[identity] = (snapshot, matching[identity][1])
        else:
            in_history = identity in stored_identities
            if not in_history and path.is_file() and report['history_available']:
                try:
                    with _connection(path) as connection:
                        in_history = connection.execute('''SELECT 1 FROM publication_submission_history
                            WHERE owner=? AND address_key=? AND listing_identity=? AND history_id<? AND recorded_at<=? LIMIT 1''',
                            (owner, address_key, identity, cutoff, cutoff_stamp)).fetchone() is not None
                except (OSError, sqlite3.Error):
                    report.update(status='needs_admin_review', history_available=False)
            if not in_history:
                total += 1
            stored_identities.add(identity)
            if len(matching) < MAX_MATCHES:
                matching[identity] = (snapshot, None)
    matches = []
    for identity, (snapshot, history_id) in sorted(matching.items()):
        matches.append({'listing_id': snapshot.get('id'), 'property_uid': snapshot.get('property_uid'),
                        'history_id': history_id, 'snapshot': snapshot, 'confidence': 'high',
                        'evidence': _evidence(subject, snapshot), 'record_fingerprint': _facts_fingerprint(snapshot)})
    report.update(matches=matches, candidate_count=max(total, len(matches)), truncated=total > MAX_MATCHES)
    if matches or report['truncated']:
        report['status'] = 'needs_admin_review'
    if report['truncated']:
        report['verification_needed'].append('Có nhiều hơn 50 bài cùng dấu địa chỉ; đang hiển thị 50 ứng viên để admin kiểm tra.')
    # Ignore timestamps, unrelated owners and unrelated postings by this owner.
    # Only new/changed relevant evidence invalidates an admin confirmation.
    report['fingerprint'] = _hash({'subject': _facts_fingerprint(subject), 'status': report['status'],
        'matches': [{key: value for key, value in item.items() if key not in {'history_id'}} for item in matches],
        'candidate_count': report['candidate_count'], 'history_available': report['history_available'],
        'truncated': report['truncated']})
    return report
