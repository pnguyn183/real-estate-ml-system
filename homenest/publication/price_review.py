"""Conservative, source-bound price screening before a listing is published.

This module does no network or model calls. A government land table is an
administrative land reference, not a legal cap on a house sale or private rent.
Only trusted, dated reference rows supplied by the server can support a gate.
"""

from collections.abc import Mapping
from datetime import date, datetime, timedelta, timezone
import hashlib
import ipaddress
import json
import math
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


MAX_REFERENCES = 2000
LOCAL_TIME = timezone(timedelta(hours=7))
DEFAULT_POLICY = {'tolerance_pct': 20, 'missing_reference_action': 'hold',
                  'market_max_age_days': 90, 'min_market_samples': 3}
_REVIEW_FIELDS = ('id', 'user_id', 'title', 'description', 'location', 'type', 'property_type',
                  'price', 'price_vnd', 'area', 'area_m2', 'land_area_m2', 'area_basis',
                  'status', 'transaction', 'transaction_type', 'listing_type', 'rental_period', 'price_scope',
                  'province', 'ward', 'street', 'segment_from', 'segment_to', 'land_use',
                  'position_code', 'access_type', 'alley_width_m', 'alley_depth_m', 'alley_turns',
                  'terrain', 'road_surface', 'disadvantages', 'adverse_factors', 'latitude', 'longitude',
                  'contact', 'house_number', 'unit_number', 'room_number', 'province_code', 'ward_code',
                  'address', 'address_source', 'map_address', 'map_confirmed', 'apartment_number',
                  'bedrooms', 'bathrooms', 'images', 'map_location_source', 'map_location_approximate', 'property_uid',
                  'micro_features', 'project_id', 'building_id', 'floor', 'orientation', 'view', 'noise_level', 'furnishing',
                  'government_context')
_TYPES = {'dat nen': 'land', 'dat': 'land', 'land': 'land', 'can ho': 'apartment',
          'apartment': 'apartment', 'chung cu': 'apartment', 'nha pho': 'house',
          'nha rieng': 'house', 'house': 'house', 'townhouse': 'house',
          'biet thu': 'villa', 'villa': 'villa', 'khac': 'other', 'other': 'other'}
_DISADVANTAGES = {'flood_risk', 'landslide_risk', 'noise', 'limited_access',
                  'unpaved_access', 'other'}
_PUBLICATION_ENUMS = {
    'land_use': {'residential', 'agricultural', 'commercial', 'industrial', 'other'},
    'price_scope': {'land_only', 'whole_property'}, 'area_basis': {'land', 'floor'},
    'access_type': {'frontage', 'alley'}, 'terrain': {'flat', 'slope', 'low_lying'},
    'road_surface': {'paved', 'unpaved'},
}
_PUBLICATION_TEXTS = {'ward': 120, 'segment_from': 200, 'segment_to': 200}
_PUBLICATION_NUMBERS = {'land_area_m2': (1e9, False), 'alley_width_m': (1000, False),
                        'alley_depth_m': (100000, True), 'alley_turns': (1000, True)}
PUBLICATION_FIELDS = frozenset((*_PUBLICATION_ENUMS, *_PUBLICATION_TEXTS,
                                *_PUBLICATION_NUMBERS, 'disadvantages'))
_FIELD_LABELS = {'province': 'Tỉnh/thành phố', 'ward': 'Phường/xã', 'street': 'Tên đường',
                 'segment_from': 'Mốc đầu đoạn đường', 'segment_to': 'Mốc cuối đoạn đường',
                 'land_use': 'Mục đích sử dụng đất', 'price_scope': 'Phạm vi giá chào',
                 'area_basis': 'Cơ sở diện tích', 'access_type': 'Vị trí tiếp cận',
                 'terrain': 'Địa hình', 'road_surface': 'Bề mặt lối vào',
                 'land_area_m2': 'Diện tích đất', 'alley_width_m': 'Bề rộng nhỏ nhất của hẻm',
                 'alley_depth_m': 'Chiều dài lối đi thực tế', 'alley_turns': 'Số lần rẽ/cấp hẻm',
                 'disadvantages': 'Các yếu tố bất lợi'}


def normalize_publication_fields(values):
    """Validate declared UI facts again on the server before storing a draft.

    Unknown values are represented by None (or an empty location label). They
    require review, while malformed metadata raises a field-specific error.
    """
    if not isinstance(values, Mapping) or set(values) - PUBLICATION_FIELDS:
        raise ValueError('Thông tin rà soát giá có trường dữ liệu không được hỗ trợ.')
    result = {}
    for field, maximum in _PUBLICATION_TEXTS.items():
        label = _FIELD_LABELS[field]
        value = values.get(field)
        if value is None:
            result[field] = ''
            continue
        if (not isinstance(value, str) or len(value) > maximum
                or any(ord(char) < 32 or ord(char) == 127 for char in value)):
            raise ValueError(f'{label} cần là văn bản hợp lệ, tối đa {maximum} ký tự.')
        result[field] = ' '.join(value.split())
    for field, allowed in _PUBLICATION_ENUMS.items():
        value = values.get(field)
        if value is not None and (not isinstance(value, str) or value not in allowed):
            raise ValueError(f'{_FIELD_LABELS[field]} cần chọn từ các giá trị được hỗ trợ hoặc để Chưa xác định.')
        result[field] = value
    for field, (maximum, zero_allowed) in _PUBLICATION_NUMBERS.items():
        label = _FIELD_LABELS[field]
        value = values.get(field)
        if value is None:
            result[field] = None
            continue
        if type(value) not in (int, float) or (field == 'alley_turns' and type(value) is not int):
            raise ValueError(f'{label} cần là số hợp lệ, không dùng giá trị văn bản hoặc đúng/sai.')
        try:
            number = float(value)
        except (ValueError, OverflowError) as error:
            raise ValueError(f'{label} cần là số hữu hạn.') from error
        if (not math.isfinite(number) or number > maximum
                or (number < 0 if zero_allowed else number <= 0)):
            raise ValueError(f'{label} nằm ngoài phạm vi cho phép.')
        result[field] = value if field == 'alley_turns' else number
    factors = values.get('disadvantages')
    if factors is None:
        result['disadvantages'] = None
    elif (not isinstance(factors, list) or len(factors) > len(_DISADVANTAGES)
          or any(not isinstance(item, str) or item not in _DISADVANTAGES for item in factors)):
        raise ValueError('Các yếu tố bất lợi cần chọn từ danh sách được hỗ trợ, tối đa 6 mục.')
    else:
        result['disadvantages'] = list(dict.fromkeys(factors))
    return result


def _text(value):
    return ' '.join(value.split()) if isinstance(value, str) else ''


def _norm(value):
    value = unicodedata.normalize('NFKD', _text(value).casefold().replace('đ', 'd'))
    return re.sub(r'[^a-z0-9]+', ' ', ''.join(c for c in value if not unicodedata.combining(c))).strip()


def _place(value, *, province=False):
    value = _norm(value)
    value = re.sub(r'^(?:tinh|thanh pho|tp)\s+', '', value) if province else value
    return {'hcm': 'ho chi minh', 'tphcm': 'ho chi minh', 'tp hcm': 'ho chi minh',
            'ho chi minh city': 'ho chi minh', 'hanoi': 'ha noi'}.get(value, value) if province else value


def _number(value, *, zero=False):
    if isinstance(value, bool) or value is None:
        return None
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return result if math.isfinite(result) and (result >= 0 if zero else result > 0) else None


def _integer(value):
    number = _number(value, zero=True)
    return int(number) if number is not None and number.is_integer() and number <= 10000 else None


def _numeric_alias(record, *fields):
    values = [_number(record[key]) for key in fields if key in record and record[key] not in (None, '')]
    return values[0] if values and all(value is not None and value == values[0] for value in values) else None


def _stamp(value):
    try:
        if isinstance(value, datetime):
            stamp = value
        elif isinstance(value, date):
            stamp = datetime.combine(value, datetime.min.time(), timezone.utc)
        elif isinstance(value, str):
            stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        else:
            return None
        return stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        return None


def _safe_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
                      default=lambda item: {'unsupported_type': type(item).__name__})


def listing_price_fingerprint(record):
    """Bind moderation to actual price/context fields, never a caller's report."""
    source = record if isinstance(record, Mapping) else {}
    return hashlib.sha256(_safe_json({key: source.get(key, [] if key == 'images' else None)
                                     for key in _REVIEW_FIELDS}).encode('utf-8')).hexdigest()


def _url(value, *, government=False):
    value = _text(value)
    if not value or len(value) > 2000 or re.search(r'[\s\\\x00-\x1f\x7f]', value):
        return None
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or '').casefold()
        if (parsed.scheme != 'https' or not host or parsed.username is not None
                or parsed.password is not None or parsed.port not in (None, 443)):
            return None
        try:
            if not ipaddress.ip_address(host).is_global:
                return None
        except ValueError:
            if not re.fullmatch(r'[a-z0-9.-]+', host) or host in {'localhost'} or host.endswith(('.local', '.internal')):
                return None
        if government and not (host.endswith('.gov.vn') or host in {'chinhphu.vn', 'vbpl.vn'}
                               or host.endswith(('.chinhphu.vn', '.vbpl.vn'))):
            return None
        query = urlencode([(key, item) for key, item in parse_qsl(parsed.query, keep_blank_values=True)
                           if not key.casefold().startswith('utm_') and key.casefold() not in {'fbclid', 'gclid'}])
        return urlunsplit((parsed.scheme, parsed.netloc.casefold(), parsed.path.rstrip('/'), query, ''))
    except (ValueError, TypeError):
        return None


def _median(values):
    ordered = sorted(values)
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else ordered[middle - 1] + (ordered[middle] - ordered[middle - 1]) / 2


def _adverse(record, *, reference=False):
    value = record.get('adverse_factors', []) if reference else record.get('disadvantages', record.get('adverse_factors', []))
    if not isinstance(value, list) or len(value) > 20 or any(not isinstance(item, str) or len(item) > 120 for item in value):
        return None
    return tuple(sorted(set(value)))


def _policy(value):
    if value is not None and not isinstance(value, Mapping):
        return None
    result = {**DEFAULT_POLICY, **(dict(value) if value else {})}
    tolerance = _number(result.get('tolerance_pct'), zero=True)
    minimum = result.get('min_market_samples')
    age = result.get('market_max_age_days')
    if (tolerance is None or tolerance > 100 or type(minimum) is not int or not 3 <= minimum <= 20
            or type(age) is not int or not 1 <= age <= 365
            or result.get('missing_reference_action') != 'hold'):
        return None
    result.update(tolerance_pct=tolerance, min_market_samples=minimum, market_max_age_days=age)
    return result


def _trusted(row, now):
    if (not isinstance(row, Mapping) or row.get('source_verified') is not True
            or row.get('active') is not True or row.get('currently_usable') is False
            or not _text(row.get('verified_by'))):
        return False
    verified = _stamp(row.get('verified_at'))
    start, end = _stamp(row.get('effective_from')), _stamp(row.get('effective_to'))
    local_day = now.astimezone(LOCAL_TIME).date()
    if (verified is None or verified > now or start is None or start.date() > local_day
            or (row.get('effective_to') not in (None, '') and (end is None or end.date() < local_day))):
        return False
    if end and end < start:
        return False
    kind = row.get('source_kind')
    if kind not in {'government_land', 'market'} or not _url(row.get('source_url'), government=kind == 'government_land'):
        return False
    if not _number(row.get('price_vnd_per_m2')) or not _text(row.get('reference_id')):
        return False
    if kind == 'government_land' and (not _text(row.get('document_number')) or not _text(row.get('source_clause'))):
        return False
    return True


def _range_matches(row, value, lower, upper, *, inclusive_upper=False):
    low_raw, high_raw = row.get(lower), row.get(upper)
    low = _number(low_raw, zero=True) if low_raw is not None else None
    high = _number(high_raw, zero=True) if high_raw is not None else None
    if (low_raw is not None and low is None) or (high_raw is not None and high is None):
        return False
    if low is not None and high is not None and (high < low or (not inclusive_upper and high == low)):
        return False
    if (low is not None or high is not None) and value is None:
        return False
    return ((low is None or value >= low)
            and (high is None or value <= high if inclusive_upper else high is None or value < high))


def _context_matches(record, row, geometry):
    for field in ('province', 'ward', 'street', 'segment_from', 'segment_to', 'land_use'):
        left = _place(record.get(field), province=field == 'province')
        right = _place(row.get(field), province=field == 'province')
        if not left or not right or left != right:
            return False
    if row.get('access_type') != record.get('access_type'):
        return False
    if record.get('position_code') and _norm(record['position_code']) != _norm(row.get('position_code')):
        return False
    if _adverse(record) != _adverse(row, reference=True):
        return False
    # Standard rows do not supply a price adjustment for unusual terrain or
    # access conditions. Such conditions require an explicitly matching row.
    for field, standard in (('terrain', 'flat'), ('road_surface', 'paved')):
        condition = row.get(field)
        actual = record.get(field)
        if condition not in (None, '') and condition != actual:
            return False
        if condition in (None, '') and actual not in (None, standard):
            return False
    if record.get('access_type') == 'alley':
        if not _range_matches(row, geometry['width'], 'alley_width_min_m', 'alley_width_max_m'):
            return False
        if not _range_matches(row, geometry['depth'], 'road_distance_min_m', 'road_distance_max_m'):
            return False
        if not _range_matches(row, geometry['turns'], 'alley_turns_min', 'alley_turns_max', inclusive_upper=True):
            return False
        if (geometry['turns'] > 1 and row.get('alley_turns_min') is None
                and row.get('alley_turns_max') is None):
            return False
        # An alley row without any position dimensions cannot establish which
        # alley class applies, even if its user-facing name sounds plausible.
        if all(row.get(key) is None for key in ('alley_width_min_m', 'alley_width_max_m',
                                               'road_distance_min_m', 'road_distance_max_m')):
            return False
    return True


def _reference_projection(row):
    return {field: row.get(field) for field in ('reference_id', 'source_kind', 'document_number',
            'source_clause', 'source_url', 'price_vnd_per_m2', 'position_code', 'effective_from',
            'effective_to', 'observed_at', 'listing_id', 'area_basis', 'price_period')}


def _independent_market(rows):
    """Collapse connected reposts/sellers before calculating any median."""
    parents = list(range(len(rows)))
    seen = {}

    def root(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    for index, row in enumerate(rows):
        markers = [('listing', _norm(row.get('listing_id'))), ('owner', _norm(row.get('owner_id'))),
                   ('url', _url(row.get('source_url')))]
        if _text(row.get('independence_key')):
            markers.append(('independence', _norm(row['independence_key'])))
        for marker in markers:
            if marker in seen:
                parents[root(index)] = root(seen[marker])
            else:
                seen[marker] = index
    groups = {}
    for index, row in enumerate(rows):
        groups.setdefault(root(index), []).append(row)
    samples = []
    for rows in groups.values():
        midpoint = _median([float(row['price_vnd_per_m2']) for row in rows])
        representative = min(rows, key=lambda row: (abs(float(row['price_vnd_per_m2']) - midpoint), _text(row.get('reference_id'))))
        samples.append({**_reference_projection(representative), 'price_vnd_per_m2': midpoint,
                        'collapsed_count': len(rows)})
    return sorted(samples, key=lambda row: _text(row.get('reference_id')))


def review_publication_price(record, references, policy=None, *, comparables=(), now=None, government_is_advisory=True):
    """Return a screening decision; missing evidence always requires review.

    ``references`` must come from the admin-owned reference store. ``comparables``
    is retained for call compatibility but unverified catalog rows never become
    authoritative by being passed in that argument.

    Government rows are advisory by default. The explicit False option retains
    the legacy helper contract for offline consumers; publication workers always
    use True and require independent market evidence for the price gate.
    """
    record = dict(record) if isinstance(record, Mapping) else {}
    moment = _stamp(now) if now is not None else datetime.now(timezone.utc)
    configuration = _policy(policy)
    result = {'decision': 'needs_review', 'message': 'Chưa đủ dữ liệu xác minh để tự động đăng tin.',
              'unit_price_vnd_m2': None, 'price_basis': {}, 'benchmark': None,
              'government_reference': {'status': 'missing'},
              'market_reference': {'status': 'insufficient_data', 'sample_count': 0, 'comparables': []},
              'reasons': [], 'warnings': [], 'checks': [],
              'record_fingerprint': listing_price_fingerprint(record)}
    rows = []
    truncated = False
    try:
        for index, row in enumerate(references):
            if index >= MAX_REFERENCES:
                truncated = True
                result['warnings'].append('Nguồn tham chiếu vượt giới hạn xử lý; cần quản trị viên rà soát.')
                break
            if isinstance(row, Mapping):
                rows.append(dict(row))
    except TypeError:
        pass
    result['fingerprint'] = hashlib.sha256(_safe_json({
        'record': result['record_fingerprint'], 'references': rows, 'policy': configuration,
        'review_date': moment.astimezone(LOCAL_TIME).date().isoformat() if moment else None}).encode('utf-8')).hexdigest()

    def check(code, status, message):
        result['checks'].append({'code': code, 'status': status, 'message': message})

    if moment is None or configuration is None:
        result['reasons'].append('Cấu hình quy tắc hoặc ngày rà soát chưa hợp lệ; cần quản trị viên kiểm tra.')
        return result
    try:
        facts = {key: record.get(key) for key in PUBLICATION_FIELDS}
        facts['disadvantages'] = record.get('disadvantages', record.get('adverse_factors'))
        record.update(normalize_publication_fields(facts))
    except ValueError as error:
        result.update(decision='rejected', message='Thông tin vị trí hoặc đơn giá chưa hợp lệ. Vui lòng kiểm tra lại.')
        result['reasons'].append(str(error))
        check('declared_fields', 'failed', str(error))
        return result
    price = _numeric_alias(record, 'price', 'price_vnd')
    area = _numeric_alias(record, 'area', 'area_m2')
    kinds = [_TYPES.get(_norm(record[field])) for field in ('type', 'property_type')
             if record.get(field) not in (None, '')]
    transactions = [{'ban': 'sale', 'sale': 'sale', 'sell': 'sale', 'cho thue': 'rent', 'rent': 'rent'}.get(
                    _norm(record[field])) for field in ('status', 'transaction', 'transaction_type', 'listing_type')
                    if record.get(field) not in (None, '')]
    kind = kinds[0] if kinds and all(value is not None and value == kinds[0] for value in kinds) else None
    transaction = transactions[0] if transactions and all(value is not None and value == transactions[0] for value in transactions) else None
    if price is None or area is None or kind is None or transaction is None:
        result.update(decision='rejected', message='Giá của bạn không hợp lệ. Hãy kiểm tra giá, diện tích và loại tin.')
        result['reasons'].append('Giá và diện tích phải là số dương hữu hạn; loại hình và nhu cầu phải được xác định.')
        check('price_input', 'failed', result['reasons'][-1])
        return result
    scope = record.get('price_scope')
    if scope == 'full_property':
        scope = 'whole_property'
    if scope not in {'land_only', 'whole_property'}:
        result['reasons'].append('Chưa xác định giá là giá đất riêng hay tổng giá bất động sản.')
        return result
    if scope == 'land_only' and (kind != 'land' or transaction != 'sale'):
        result['reasons'].append('Chỉ tin bán đất nền có thể đối chiếu trực tiếp giá đất riêng với bảng giá đất.')
        return result
    basis = record.get('area_basis')
    if basis not in {'land', 'floor'}:
        result['reasons'].append('Chưa xác định diện tích đối chiếu là diện tích đất hay diện tích sàn.')
        return result
    if scope == 'land_only':
        if basis != 'land':
            result['reasons'].append('Tin bán đất riêng phải dùng diện tích đất làm cơ sở đối chiếu.')
            return result
        land_area = _number(record.get('land_area_m2'))
        if land_area is None or not math.isclose(land_area, area, rel_tol=1e-9, abs_tol=1e-9):
            result['reasons'].append('Diện tích đất cần khớp diện tích công bố để tránh dùng hai mẫu số đơn giá khác nhau.')
            return result
    unit = price / area
    if not math.isfinite(unit) or unit <= 0:
        result.update(decision='rejected', message='Giá của bạn không hợp lệ. Đơn giá trên m² chưa tính được an toàn.')
        result['reasons'].append('Kiểm tra đơn vị tiền và diện tích; phép chia tạo đơn giá không hữu hạn hoặc bằng không.')
        return result
    period = 'total' if transaction == 'sale' else record.get('rental_period')
    if period not in ({'total'} if transaction == 'sale' else {'month', 'day', 'year'}):
        result['reasons'].append('Cần ghi rõ kỳ tính giá thuê để không trộn giá ngày, tháng hoặc năm.')
        return result
    result.update(unit_price_vnd_m2=unit,
                  price_basis={'area_basis': basis, 'price_period': period, 'transaction': transaction, 'area_m2': area})
    check('unit_price', 'passed', 'Đơn giá được tính từ giá chào và cùng diện tích công bố.')
    required = [key for key in ('province', 'ward', 'street', 'segment_from', 'segment_to', 'land_use')
                if not _text(record.get(key))]
    if record.get('access_type') not in {'frontage', 'alley'}:
        required.append('access_type')
    if record.get('terrain') not in {'flat', 'slope', 'low_lying'}:
        required.append('terrain')
    if _adverse(record) is None:
        required.append('disadvantages')
    geometry = {'width': _number(record.get('alley_width_m')), 'depth': _number(record.get('alley_depth_m'), zero=True),
                'turns': _integer(record.get('alley_turns'))}
    if record.get('access_type') == 'alley':
        required.extend(key for key, value in (('alley_width_m', geometry['width']),
                        ('alley_depth_m', geometry['depth']), ('alley_turns', geometry['turns'])) if value is None)
        if record.get('road_surface') not in {'paved', 'unpaved'}:
            required.append('road_surface')
    if required:
        result['reasons'].append('Cần bổ sung hoặc xác minh đặc điểm vị trí: '
                                 + ', '.join(_FIELD_LABELS.get(field, field) for field in required) + '.')
        check('location_context', 'needs_review', result['reasons'][-1])
        return result
    if record.get('access_type') == 'frontage' and (
            (geometry['depth'] is not None and geometry['depth'] > 0)
            or (geometry['turns'] is not None and geometry['turns'] > 0)):
        result['reasons'].append('Thông tin mặt tiền mâu thuẫn với chiều dài hoặc số lần rẽ của lối vào hẻm. '
                                 'Cần xác minh vị trí trước khi chọn giá tham chiếu.')
        check('location_context', 'needs_review', result['reasons'][-1])
        return result
    if truncated:
        result['reasons'].append('Không thể tự động quyết định khi nguồn tham chiếu bị cắt bớt do vượt giới hạn xử lý.')
        return result
    check('location_context', 'passed', 'Đã có các đặc điểm vị trí tự khai để tìm đúng nhóm tham chiếu.')
    result['warnings'].append('Địa hình, lối vào và yếu tố bất lợi là thông tin người đăng khai báo, chưa được xác minh độc lập.')
    adverse = _adverse(record)
    if adverse:
        result['warnings'].append('Tin có yếu tố bất lợi được khai báo; chỉ đối chiếu với nguồn có cùng đặc điểm, không tự đặt hệ số giảm giá.')
    trusted = [row for row in rows if _trusted(row, moment) and _context_matches(record, row, geometry)]
    government = [row for row in trusted if row.get('source_kind') == 'government_land'
                  and row.get('transaction') == 'sale' and row.get('area_basis') == 'land'
                  and row.get('price_period') == 'total' and _TYPES.get(_norm(row.get('property_type'))) == 'land']
    unique_government = {_safe_json(_reference_projection(row)): row for row in government}
    government = list(unique_government.values())
    if len(government) == 1:
        result['government_reference'] = {'status': 'matched', **_reference_projection(government[0])}
    elif len(government) > 1:
        result['government_reference'] = {'status': 'ambiguous', 'match_count': len(government)}
    if scope != 'land_only':
        result['warnings'].append('Bảng giá đất Nhà nước không phải trần/sàn giá bán nhà hoặc giá thuê tư nhân; nguồn này chỉ dùng tham khảo phần đất.')
    benchmark = None
    if scope == 'land_only' and not government_is_advisory:
        if len(government) != 1:
            result['reasons'].append('Chưa có đúng một dòng bảng giá đất đã xác minh, còn hiệu lực và khớp đoạn đường/vị trí.')
            check('government_reference', 'needs_review', result['reasons'][-1])
            return result
        benchmark = float(government[0]['price_vnd_per_m2'])
        benchmark_kind = 'government_land'
        check('government_reference', 'passed', 'Có một dòng tham chiếu đất đã xác minh và khớp đầy đủ vị trí.')
    else:
        market = []
        for row in trusted:
            if (row.get('source_kind') != 'market' or row.get('transaction') != transaction
                    or row.get('price_period') != period or row.get('area_basis') != basis
                    or _TYPES.get(_norm(row.get('property_type'))) != kind
                    or not _text(row.get('listing_id')) or not _text(row.get('owner_id'))):
                continue
            if (record.get('id') is not None and str(row['listing_id']) == str(record['id'])):
                continue
            if record.get('user_id') and _norm(row['owner_id']) == _norm(record['user_id']):
                continue
            observed = _stamp(row.get('observed_at'))
            if observed is None or not moment - timedelta(days=configuration['market_max_age_days']) <= observed <= moment:
                continue
            market.append(row)
        samples = _independent_market(market)
        result['market_reference'].update(sample_count=len(samples), comparables=samples)
        if len(samples) < configuration['min_market_samples']:
            result['reasons'].append(f'Cần ít nhất {configuration["min_market_samples"]} mẫu giá thị trường độc lập đã xác minh, cùng loại hình, vị trí, kỳ giá và diện tích đối chiếu.')
            check('market_reference', 'needs_review', result['reasons'][-1])
            return result
        benchmark = _median([sample['price_vnd_per_m2'] for sample in samples])
        result['market_reference'].update(status='available', median_unit_price_vnd_m2=benchmark)
        benchmark_kind = 'market'
        check('market_reference', 'passed', f'Có {len(samples)} mẫu giá chào độc lập, được xác minh trong thời hạn chính sách.')
    tolerance = configuration['tolerance_pct'] / 100
    lower, upper = benchmark * (1 - tolerance), benchmark * (1 + tolerance)
    deviation = (unit / benchmark - 1) * 100
    if not all(math.isfinite(value) for value in (benchmark, lower, upper, deviation)):
        result['reasons'].append('Giá trị tham chiếu quá lớn để tính chênh lệch an toàn; cần kiểm tra đơn vị dữ liệu.')
        return result
    result['benchmark'] = {'kind': benchmark_kind, 'unit_price_vnd_m2': benchmark,
                           'lower_unit_price_vnd_m2': lower, 'upper_unit_price_vnd_m2': upper,
                           'deviation_pct': deviation, 'tolerance_pct': configuration['tolerance_pct']}
    accepted = lower <= unit <= upper or math.isclose(unit, lower, rel_tol=1e-12) or math.isclose(unit, upper, rel_tol=1e-12)
    result.update(decision='passed' if accepted else 'rejected',
                  message='Đơn giá phù hợp quy tắc đăng tin của website.' if accepted else
                          'Giá của bạn không hợp lệ theo quy tắc đăng tin của website. Vui lòng kiểm tra lại hoặc gửi admin xác minh.')
    result['reasons'].append(f'Ngưỡng chênh lệch cho phép là ±{configuration["tolerance_pct"]:g}% theo chính sách website; không phải mức giá trần pháp luật.')
    check('price_tolerance', 'passed' if accepted else 'failed',
          f'Đơn giá chào chênh {deviation:+.2f}% so với nguồn tham chiếu áp dụng.')
    return result


review = review_publication_price
