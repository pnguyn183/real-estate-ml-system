"""Verified, versioned publication-price evidence owned by the administrator.

Imports never fetch URLs or infer prices from text. Government land prices are
labelled land-only references; market observations retain their own units and
independent listing/owner identities. The caller must authorize the administrator
before every mutation and derive ``actor`` from that authenticated identity.
"""

from contextlib import contextmanager
from collections.abc import Mapping
import csv
from datetime import date, datetime, time, timedelta, timezone
import hashlib
import io
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import unicodedata
from urllib.parse import urlsplit, urlunsplit

from homenest.data import storage


LOCAL_TIME = timezone(timedelta(hours=7))
MAX_ROWS = 1000
MAX_BYTES = 2 * 1024 * 1024
PROPERTY_TYPES = ('Căn hộ', 'Nhà phố', 'Đất nền', 'Biệt thự', 'Khác')
DEFAULT_POLICY = {'tolerance_pct': 20.0, 'missing_reference_action': 'hold',
                  'market_max_age_days': 90, 'min_market_samples': 3,
                  # 'manual': every listing waits for an administrator.
                  # 'auto_when_clear': the review agent publishes listings with valid data,
                  # no unusual price and no duplicate suspicion; the rest still wait.
                  'publication_mode': 'manual'}
PUBLICATION_MODES = {'manual': 'Luôn chờ quản trị viên duyệt',
                     'auto_when_clear': 'Tự đăng khi tin hợp lệ và không có dấu hiệu bất thường',
                     'auto_decide': 'Hệ thống tự quyết khi đủ căn cứ: tự đăng tin hợp lý, tự trả lại tin sai giá rõ ràng'}
_TEXT_FIELDS = ('province', 'ward', 'street', 'segment_from', 'segment_to', 'land_use',
                'property_type', 'access_type', 'source_kind', 'area_basis', 'transaction',
                'price_period', 'document_number', 'source_clause', 'source_url',
                'position_code', 'terrain', 'road_surface', 'listing_id', 'owner_id',
                'independence_key')
_NUMBER_FIELDS = ('price_vnd_per_m2', 'alley_width_min_m', 'alley_width_max_m',
                  'road_distance_min_m', 'road_distance_max_m')
_INTEGER_FIELDS = ('alley_turns_min', 'alley_turns_max')
_DATE_FIELDS = ('effective_from', 'effective_to', 'observed_at')
INPUT_FIELDS = frozenset((*_TEXT_FIELDS, *_NUMBER_FIELDS, *_INTEGER_FIELDS,
                         *_DATE_FIELDS, 'reference_id', 'adverse_factors'))
_REQUIRED_TEXT = ('province', 'ward', 'street', 'segment_from', 'segment_to',
                  'land_use', 'property_type', 'access_type', 'source_kind',
                  'area_basis', 'transaction', 'price_period', 'source_url')


def _moment(value=None):
    value = datetime.now(timezone.utc) if value is None else value
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError('Thời gian kiểm tra cần có múi giờ.')
    return value.astimezone(timezone.utc)


def _text(value, label, limit=300, *, required=False):
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError(f'{label} phải là văn bản hợp lệ, tối đa {limit} ký tự.')
    value = ' '.join(value.split())
    if required and not value:
        raise ValueError(f'Thiếu trường bắt buộc: {label}.')
    return value


def _actor(value):
    return _text(value, 'Định danh quản trị viên', 512, required=True)


def _number(value, label, *, maximum=1_000_000, required=False, integer=False):
    if value is None and not required:
        return None
    if type(value) not in (int, float):
        raise ValueError(f'{label} phải là số hữu hạn hợp lệ.')
    try:
        number = float(value)
    except (ValueError, OverflowError) as error:
        raise ValueError(f'{label} phải là số hữu hạn hợp lệ.') from error
    if (not math.isfinite(number) or not 0 <= number <= maximum
            or required and number <= 0 or integer and not number.is_integer()):
        raise ValueError(f'{label} nằm ngoài phạm vi cho phép.')
    return int(number) if integer else number


def _date(value, label, *, required=False):
    if value in ('', None) and not required:
        return None
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise ValueError(f'{label} cần có định dạng YYYY-MM-DD.')
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as error:
        raise ValueError(f'{label} không phải ngày hợp lệ.') from error


def _observation(value, moment):
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError('Thời điểm quan sát thị trường chưa hợp lệ.')
    try:
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            observed = datetime.combine(date.fromisoformat(value), time.min, LOCAL_TIME)
        else:
            observed = datetime.fromisoformat(value.replace('Z', '+00:00'))
            if observed.tzinfo is None:
                raise ValueError('Observation requires timezone')
        observed = observed.astimezone(timezone.utc)
    except ValueError as error:
        raise ValueError('Thời điểm quan sát cần là ngày hoặc thời gian ISO có múi giờ.') from error
    if observed > moment:
        raise ValueError('Thời điểm quan sát thị trường không được nằm trong tương lai.')
    return observed.isoformat()


def verified_source_url(value, *, government=False):
    value = _text(value, 'Đường dẫn nguồn', 2000, required=True)
    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ''
        if (parsed.scheme != 'https' or not host or parsed.username is not None
                or parsed.password is not None or parsed.port not in (None, 443)
                or parsed.fragment and len(parsed.fragment) > 128
                or '\\' in value or any(c.isspace() for c in value)
                or not re.fullmatch(r'[A-Za-z0-9.-]+', host) or '..' in host):
            raise ValueError('Unsupported source URL')
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            if '.' not in host or host.casefold().endswith(('.localhost', '.local', '.internal')):
                raise ValueError('Private source URL')
        else:
            if not address.is_global:
                raise ValueError('Private source URL')
        host = host.casefold()
        if government and not (host.endswith('.gov.vn') or host == 'gov.vn'
                               or host == 'chinhphu.vn' or host.endswith('.chinhphu.vn')
                               or host == 'vbpl.vn' or host.endswith('.vbpl.vn')):
            raise ValueError('Official source required')
    except ValueError as error:
        raise ValueError('Nguồn cần là HTTPS công khai; bảng giá Nhà nước cần tên miền cơ quan nhà nước Việt Nam.') from error
    return urlunsplit((parsed.scheme, parsed.netloc.lower(), parsed.path, parsed.query, parsed.fragment))


def normalize_reference_row(value, *, now=None):
    """Validate an import row; verification metadata cannot come from uploads."""
    moment = _moment(now)
    if not isinstance(value, dict) or set(value) - INPUT_FIELDS:
        raise ValueError('Dòng tham chiếu chứa trường không được hỗ trợ hoặc metadata xác minh do máy chủ quản lý.')
    row = {field: _text('' if value.get(field) is None and field in ('terrain', 'road_surface') else value.get(field, ''),
                        field, 2000 if field in ('source_url', 'source_clause') else 300,
                        required=field in _REQUIRED_TEXT) for field in _TEXT_FIELDS}
    if row['source_kind'] not in ('government_land', 'market'):
        raise ValueError('Loại nguồn cần là government_land hoặc market.')
    if row['property_type'] not in PROPERTY_TYPES or row['access_type'] not in ('frontage', 'alley'):
        raise ValueError('Loại bất động sản hoặc vị trí mặt tiền/hẻm chưa hợp lệ.')
    if row['area_basis'] not in ('land', 'floor') or row['transaction'] not in ('sale', 'rent'):
        raise ValueError('Cơ sở diện tích hoặc nhóm giao dịch chưa hợp lệ.')
    if row['price_period'] not in ('total', 'month', 'day', 'year'):
        raise ValueError('Kỳ giá chưa hợp lệ.')
    if ((row['transaction'] == 'sale') != (row['price_period'] == 'total')):
        raise ValueError('Tin bán dùng tổng giá; tin thuê cần chỉ rõ kỳ tháng, ngày hoặc năm.')
    if row['terrain'] not in ('', 'flat', 'slope', 'low_lying') or row['road_surface'] not in ('', 'paved', 'unpaved'):
        raise ValueError('Địa hình hoặc bề mặt đường/hẻm chưa hợp lệ.')
    row['terrain'] = row['terrain'] or None
    row['road_surface'] = row['road_surface'] or None
    government = row['source_kind'] == 'government_land'
    row['source_url'] = verified_source_url(row['source_url'], government=government)
    for field in _NUMBER_FIELDS:
        row[field] = _number(value.get(field), field, maximum=1e15 if field == 'price_vnd_per_m2' else 1_000_000,
                             required=field == 'price_vnd_per_m2')
    for field in _INTEGER_FIELDS:
        row[field] = _number(value.get(field), field, maximum=100, integer=True)
    for prefix in ('alley_width', 'road_distance', 'alley_turns'):
        low_key, high_key = ((prefix + '_min', prefix + '_max') if prefix == 'alley_turns'
                            else (prefix + '_min_m', prefix + '_max_m'))
        low, high = row[low_key], row[high_key]
        if low is not None and high is not None and (low > high or prefix != 'alley_turns' and low == high):
            raise ValueError('Khoảng điều kiện vị trí cần có cận dưới nhỏ hơn cận trên; số ngã rẽ có thể bằng nhau.')
    if row['access_type'] == 'frontage' and any(row[field] is not None for field in (*_NUMBER_FIELDS[1:], *_INTEGER_FIELDS)):
        raise ValueError('Nguồn mặt tiền không được kèm điều kiện dành cho hẻm.')
    factors = value.get('adverse_factors', [])
    if (not isinstance(factors, list) or len(factors) > 20
            or any(not isinstance(item, str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,79}', item) for item in factors)):
        raise ValueError('Các yếu tố bất lợi cần là danh sách mã rõ ràng, tối đa 20 mục.')
    row['adverse_factors'] = list(dict.fromkeys(factors))
    row['effective_to'] = _date(value.get('effective_to'), 'Ngày hết hiệu lực')
    row['observed_at'] = _observation(value.get('observed_at'), moment) if not government else None
    if government:
        if (row['property_type'] != 'Đất nền' or row['transaction'] != 'sale'
                or row['area_basis'] != 'land' or row['price_period'] != 'total'):
            raise ValueError('Bảng giá đất Nhà nước chỉ nhập theo cơ sở giá đất/m², không phải giá nhà nguyên căn hoặc tiền thuê.')
        if not row['document_number'] or not row['source_clause']:
            raise ValueError('Bảng giá Nhà nước cần số văn bản và điều/khoản, trang hoặc dòng bảng giá đã kiểm tra.')
        if value.get('observed_at') not in ('', None):
            raise ValueError('Bảng giá Nhà nước dùng thời gian hiệu lực thay vì thời điểm quan sát thị trường.')
        row['effective_from'] = _date(value.get('effective_from'), 'Ngày hiệu lực', required=True)
    else:
        if not row['listing_id'] or not row['owner_id']:
            raise ValueError('Nguồn thị trường cần định danh tin và người đăng để kiểm tra tính độc lập.')
        observed_day = datetime.fromisoformat(row['observed_at']).astimezone(LOCAL_TIME).date().isoformat()
        row['effective_from'] = _date(value.get('effective_from'), 'Ngày bắt đầu') or observed_day
    if row['effective_to'] and row['effective_to'] < row['effective_from']:
        raise ValueError('Ngày hết hiệu lực không được trước ngày bắt đầu.')
    identifier = value.get('reference_id')
    if identifier is None or identifier == '':
        identifier = hashlib.sha256(json.dumps(row, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:24]
    if not isinstance(identifier, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', identifier):
        raise ValueError('Mã nguồn tham chiếu chỉ dùng chữ, số, dấu gạch ngang hoặc gạch dưới.')
    return {'reference_id': identifier, **row}


def normalize_policy(changes, *, current=None):
    if not isinstance(changes, dict) or set(changes) - DEFAULT_POLICY.keys():
        raise ValueError('Chính sách có trường không được hỗ trợ.')
    policy = {**DEFAULT_POLICY, **(current or {}), **changes}
    tolerance = policy['tolerance_pct']
    if type(tolerance) not in (int, float) or not math.isfinite(tolerance) or not 0 <= tolerance <= 100:
        raise ValueError('Ngưỡng chênh lệch cần từ 0 đến 100 phần trăm.')
    policy['tolerance_pct'] = float(tolerance)
    if policy['missing_reference_action'] != 'hold':
        raise ValueError('Tin thiếu cơ sở tham chiếu phải chờ duyệt, chưa công khai.')
    for field, lower, upper in (('market_max_age_days', 1, 365), ('min_market_samples', 3, 20)):
        if type(policy[field]) is not int or not lower <= policy[field] <= upper:
            raise ValueError('Khoảng thời gian hoặc số mẫu thị trường nằm ngoài phạm vi cho phép.')
    if policy['publication_mode'] not in PUBLICATION_MODES:
        raise ValueError('Chế độ đăng tin không hợp lệ.')
    return policy


def publication_mode(path=None):
    """Current publication mode; 'manual' whenever the policy cannot be read."""
    try:
        with PublicationReferenceStore(path)._connection() as connection:
            row = connection.execute('SELECT policy FROM publication_reference_meta WHERE id=1').fetchone()
        return normalize_policy(json.loads(row[0])).get('publication_mode', 'manual')
    except Exception:  # noqa: BLE001 - fail closed: listings keep waiting for an admin
        return 'manual'


def database_path():
    configured = os.environ.get('HOMENEST_DATA_DIR')
    directory = Path(configured) if configured else storage.DATA_FILE.parent
    return directory / 'publication_references.sqlite3'


def reference_locality_key(value):
    """Match the engine's exact normalized province/ward/street selectors."""
    if not isinstance(value, Mapping):
        return None

    def normalized(text):
        if not isinstance(text, str):
            return ''
        text = unicodedata.normalize('NFKD', text.casefold().replace('đ', 'd'))
        return re.sub(r'[^a-z0-9]+', ' ', ''.join(char for char in text
                       if not unicodedata.combining(char))).strip()

    province = normalized(value.get('province'))
    province = re.sub(r'^(?:tinh|thanh pho|tp)\s+', '', province)
    province = {'hcm': 'ho chi minh', 'tphcm': 'ho chi minh', 'tp hcm': 'ho chi minh',
                'ho chi minh city': 'ho chi minh', 'hanoi': 'ha noi'}.get(province, province)
    parts = [province, normalized(value.get('ward')), normalized(value.get('street'))]
    if not all(parts):
        return None
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


class PublicationReferenceStore:
    def __init__(self, path=None):
        self.path = Path(path or database_path())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            connection.executescript('''
                CREATE TABLE IF NOT EXISTS publication_references (
                    reference_id TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    source_verified INTEGER NOT NULL,
                    verified_by TEXT NOT NULL,
                    verified_at TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    version INTEGER NOT NULL DEFAULT 1,
                    locality_key TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS publication_reference_meta (
                    id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL,
                    policy TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS publication_reference_audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, actor TEXT NOT NULL,
                    action TEXT NOT NULL, created_at TEXT NOT NULL, details TEXT NOT NULL
                );
            ''')
            connection.execute('INSERT OR IGNORE INTO publication_reference_meta VALUES (1,0,?)',
                               (json.dumps(DEFAULT_POLICY),))
            # Additive migration retains evidence payloads, activation, versions
            # and audit history. Serialize API/web startup before altering it.
            connection.commit()
            connection.execute('BEGIN IMMEDIATE')
            columns = {item['name'] for item in connection.execute('PRAGMA table_info(publication_references)')}
            if 'locality_key' not in columns:
                connection.execute("ALTER TABLE publication_references ADD COLUMN locality_key TEXT NOT NULL DEFAULT ''")
            for row in connection.execute("SELECT reference_id,payload FROM publication_references WHERE locality_key='' ").fetchall():
                try:
                    locality = reference_locality_key(json.loads(row['payload']))
                except (ValueError, TypeError, RecursionError):
                    locality = None
                # A corrupt row cannot match a publication context. Admin's
                # unfiltered view still surfaces its validation error for repair.
                locality = locality or 'invalid:' + row['reference_id']
                connection.execute('UPDATE publication_references SET locality_key=? WHERE reference_id=?',
                                   (locality, row['reference_id']))
            connection.execute('CREATE INDEX IF NOT EXISTS publication_reference_locality '
                               'ON publication_references(locality_key,reference_id)')

    @contextmanager
    def _connection(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    @staticmethod
    def _audit(connection, actor, action, moment, details):
        connection.execute('INSERT INTO publication_reference_audit (actor,action,created_at,details) VALUES (?,?,?,?)',
                           (actor, action, moment.isoformat(), json.dumps(details, ensure_ascii=False)))

    @staticmethod
    def _records(connection, moment, include_inactive, *, context=None):
        day = moment.astimezone(LOCAL_TIME).date().isoformat()
        records = []
        if context is None:
            selected = connection.execute('SELECT * FROM publication_references ORDER BY reference_id')
        else:
            locality = reference_locality_key(context)
            if locality is None:
                return []
            # Street text is typed by the seller, while the chosen ward already
            # includes its administrative prefix. Accept optional text prefixes
            # without changing indexed legacy keys or crossing province/wards.
            street = context.get('street', '').strip()
            bare_street = re.sub(r'^(?:đường|duong|phố|pho)\s+', '', street, flags=re.IGNORECASE)
            streets = {street, bare_street, 'Đường ' + bare_street, 'Phố ' + bare_street}
            ward = context.get('ward', '').strip()
            bare_ward = re.sub(r'^(?:phường|phuong|xã|xa|đặc khu|dac khu)\s+', '', ward, flags=re.IGNORECASE)
            wards = {ward, bare_ward}
            if bare_ward == ward:
                wards.update({'Phường ' + ward, 'Xã ' + ward, 'Đặc khu ' + ward})
            localities = sorted({key for candidate_street in streets for candidate_ward in wards
                                 if (key := reference_locality_key({**context, 'street': candidate_street,
                                                                    'ward': candidate_ward})) is not None})
            placeholders = ','.join('?' for _ in localities)
            selected = connection.execute('SELECT * FROM publication_references WHERE locality_key IN ('
                                          + placeholders + ') ORDER BY reference_id LIMIT 2001', localities)
        for stored in selected:
            payload = json.loads(stored['payload'])
            # Do not let malformed or manually altered rows become evidence.
            canonical = normalize_reference_row(payload, now=moment)
            verified_at = datetime.fromisoformat(stored['verified_at'])
            current = (bool(stored['active']) and bool(stored['source_verified'])
                       and verified_at.tzinfo is not None and verified_at <= moment
                       and bool(stored['verified_by']) and canonical['effective_from'] <= day
                       and (canonical['effective_to'] is None or day <= canonical['effective_to']))
            if include_inactive or current:
                records.append({**canonical, 'source_verified': bool(stored['source_verified']),
                                'verified_by': stored['verified_by'], 'verified_at': stored['verified_at'],
                                'active': bool(stored['active']), 'version': stored['version'],
                                'currently_usable': current})
        return records

    def snapshot(self, now=None, *, context=None):
        moment = _moment(now)
        with self._connection() as connection:
            connection.execute('BEGIN')
            meta = connection.execute('SELECT revision,policy FROM publication_reference_meta WHERE id=1').fetchone()
            references = self._records(connection, moment, False, context=context)
            policy = normalize_policy(json.loads(meta['policy']))
            from homenest.government_land.government_land_store import government_snapshot
            government = government_snapshot(connection, moment, context)
        return {'references': references, 'policy': policy, 'revision': meta['revision'], 'government_land': government}

    @contextmanager
    def locked_snapshot(self, now=None, *, context=None):
        """Hold the reference revision stable while a publication is committed.

        Acquire the properties-file transaction first, then this context. No
        network or user interaction belongs inside the short publication lock.
        """
        moment = _moment(now)
        with self._connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            meta = connection.execute('SELECT revision,policy FROM publication_reference_meta WHERE id=1').fetchone()
            from homenest.government_land.government_land_store import government_snapshot
            yield {'references': self._records(connection, moment, False, context=context),
                   'policy': normalize_policy(json.loads(meta['policy'])), 'revision': meta['revision'],
                   'government_land': government_snapshot(connection, moment, context)}

    def list_references(self, include_inactive=True, now=None):
        if type(include_inactive) is not bool:
            raise ValueError('Điều kiện lọc nguồn chưa hợp lệ.')
        with self._connection() as connection:
            return self._records(connection, _moment(now), include_inactive)

    def import_rows(self, rows, *, actor, verify_sources, replace=False, now=None):
        return self._import_rows(rows, actor=actor, verify_sources=verify_sources,
                                 replace=replace, now=now, row_limit=MAX_ROWS)

    def import_national_rows(self, rows, *, actor, verify_sources, now=None):
        """Atomic additive import of a bounded, pre-reviewed nationwide pack."""
        return self._import_rows(rows, actor=actor, verify_sources=verify_sources,
                                 replace=False, now=now, row_limit=50000)

    def _import_rows(self, rows, *, actor, verify_sources, replace, now, row_limit):
        actor, moment = _actor(actor), _moment(now)
        if (type(verify_sources) is not bool or type(replace) is not bool
                or not isinstance(rows, list) or not 1 <= len(rows) <= row_limit):
            raise ValueError(f'Mỗi lượt nhập cần từ 1 đến {row_limit} dòng và trạng thái xác minh rõ ràng.')
        canonical = [normalize_reference_row(row, now=moment) for row in rows]
        identifiers = [row['reference_id'] for row in canonical]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError('Tệp nhập chứa mã nguồn tham chiếu bị trùng.')
        with self._connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            if replace:
                connection.execute('UPDATE publication_references SET active=0')
            for row in canonical:
                connection.execute('''INSERT INTO publication_references
                    (reference_id,payload,source_verified,verified_by,verified_at,active,version,locality_key)
                    VALUES (?,?,?,?,?,1,1,?)
                    ON CONFLICT(reference_id) DO UPDATE SET
                        payload=excluded.payload,source_verified=excluded.source_verified,
                        verified_by=excluded.verified_by,verified_at=excluded.verified_at,
                        active=1,version=publication_references.version+1,locality_key=excluded.locality_key''',
                    (row['reference_id'], json.dumps(row, ensure_ascii=False), int(verify_sources),
                     actor, moment.isoformat(), reference_locality_key(row)))
            connection.execute('UPDATE publication_reference_meta SET revision=revision+1 WHERE id=1')
            revision = connection.execute('SELECT revision FROM publication_reference_meta WHERE id=1').fetchone()[0]
            self._audit(connection, actor, 'import_references', moment,
                        {'reference_ids': identifiers, 'verified': verify_sources, 'replace': replace})
        return {'imported': len(canonical), 'revision': revision}

    def save_policy(self, changes, *, actor, now=None):
        actor, moment = _actor(actor), _moment(now)
        with self._connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            current = json.loads(connection.execute('SELECT policy FROM publication_reference_meta WHERE id=1').fetchone()[0])
            policy = normalize_policy(changes, current=current)
            connection.execute('UPDATE publication_reference_meta SET policy=?,revision=revision+1 WHERE id=1',
                               (json.dumps(policy),))
            self._audit(connection, actor, 'update_policy', moment, {'changed_fields': sorted(changes)})
        return policy

    def deactivate_reference(self, reference_id, *, actor, now=None):
        actor, moment = _actor(actor), _moment(now)
        if not isinstance(reference_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', reference_id):
            raise ValueError('Mã nguồn tham chiếu chưa hợp lệ.')
        with self._connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            updated = connection.execute('UPDATE publication_references SET active=0 WHERE reference_id=? AND active=1',
                                         (reference_id,))
            if updated.rowcount:
                connection.execute('UPDATE publication_reference_meta SET revision=revision+1 WHERE id=1')
                self._audit(connection, actor, 'deactivate_reference', moment, {'reference_id': reference_id})
        return bool(updated.rowcount)

    def audit_history(self, limit=100):
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError('Số bản ghi nhật ký cần từ 1 đến 500.')
        with self._connection() as connection:
            rows = connection.execute('SELECT * FROM publication_reference_audit ORDER BY id DESC LIMIT ?',
                                      (limit,)).fetchall()
        return [{**dict(row), 'details': json.loads(row['details'])} for row in rows]


def parse_reference_upload(content, filename):
    if not isinstance(content, bytes) or not 1 <= len(content) <= MAX_BYTES:
        raise ValueError('Tệp tham chiếu cần từ 1 byte đến 2 MB.')
    try:
        text = content.decode('utf-8-sig')
    except UnicodeError as error:
        raise ValueError('Tệp tham chiếu cần mã hóa UTF-8.') from error
    suffix = Path(str(filename)).suffix.casefold()
    if suffix == '.json':
        try:
            def unique_fields(pairs):
                result = {}
                for key, value in pairs:
                    if key in result:
                        raise ValueError('Duplicate JSON field')
                    result[key] = value
                return result
            rows = json.loads(text, object_pairs_hook=unique_fields)
        except (ValueError, RecursionError) as error:
            raise ValueError('Tệp JSON chưa hợp lệ.') from error
    elif suffix == '.csv':
        reader = csv.DictReader(io.StringIO(text, newline=''))
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError('CSV cần tên cột duy nhất.')
        if set(reader.fieldnames) - INPUT_FIELDS:
            raise ValueError('CSV có cột không được hỗ trợ hoặc metadata do máy chủ quản lý.')
        rows = []
        for raw in reader:
            if len(rows) >= MAX_ROWS or None in raw or any(value is None for value in raw.values()):
                raise ValueError('CSV vượt số dòng cho phép hoặc số cột chưa nhất quán.')
            row = {key: value for key, value in raw.items() if value != ''}
            for field in (*_NUMBER_FIELDS, *_INTEGER_FIELDS):
                if field in row:
                    try:
                        row[field] = float(row[field])
                    except ValueError as error:
                        raise ValueError(f'Cột {field} cần chứa số.') from error
            if 'adverse_factors' in row:
                try:
                    row['adverse_factors'] = json.loads(row['adverse_factors'])
                except ValueError as error:
                    raise ValueError('Cột adverse_factors cần là mảng JSON.') from error
            rows.append(row)
    else:
        raise ValueError('Chỉ hỗ trợ tệp CSV hoặc JSON.')
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS or not all(isinstance(row, dict) for row in rows):
        raise ValueError(f'Tệp cần là danh sách từ 1 đến {MAX_ROWS} dòng tham chiếu.')
    return rows


def template_reference_csv():
    buffer = io.StringIO(newline='')
    columns = ['reference_id', 'source_kind', 'province', 'ward', 'street', 'segment_from',
               'segment_to', 'land_use', 'property_type', 'access_type', 'position_code',
               'price_vnd_per_m2', 'area_basis', 'transaction', 'price_period', 'source_url',
               'document_number', 'source_clause', 'effective_from', 'effective_to',
               'observed_at', 'listing_id', 'owner_id', 'terrain', 'road_surface',
               'alley_width_min_m', 'alley_width_max_m', 'road_distance_min_m',
               'road_distance_max_m', 'alley_turns_min', 'alley_turns_max', 'adverse_factors']
    csv.writer(buffer).writerow(columns)
    return buffer.getvalue().encode('utf-8-sig')
