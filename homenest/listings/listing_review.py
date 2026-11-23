"""Explainable listing review, independent of UI, network and language models.

Prices never influence identity matching. Market conclusions use independent,
recent asking-price evidence; they do not claim confirmed transaction values.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from functools import lru_cache
import hashlib
import json
import math
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from homenest.listings.publication_visibility import is_public_listing


LOCAL_TIME = timezone(timedelta(hours=7))
REVIEW_VERSION = 'listing-review-v3'
MAX_FIELD_TEXT = 2000
MAX_DESCRIPTION_TEXT = 20000
MAX_SIMILARITY_TEXT = 2048
MAX_IMAGE_EVIDENCE = 100
TYPE_LABELS = {
    'apartment': 'Căn hộ', 'can ho': 'Căn hộ', 'chung cu': 'Căn hộ',
    'house': 'Nhà phố', 'townhouse': 'Nhà phố', 'nha pho': 'Nhà phố',
    'nha rieng': 'Nhà phố', 'land': 'Đất nền', 'dat nen': 'Đất nền',
    'dat': 'Đất nền', 'villa': 'Biệt thự', 'biet thu': 'Biệt thự',
    'villa townhouse': 'Biệt thự / liền kề', 'shophouse': 'Shophouse',
    'office': 'Văn phòng', 'warehouse': 'Kho xưởng',
}


def _text(value):
    return ' '.join(str(value).split()) if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ''


def _norm(value):
    value = _text(value)
    return _norm_text(value) if len(value) <= 500 else _norm_text.__wrapped__(value)


@lru_cache(maxsize=8192)
def _norm_text(value):
    text = unicodedata.normalize('NFKD', value.casefold().replace('đ', 'd'))
    return re.sub(r'[^a-z0-9/]+', ' ', ''.join(c for c in text if not unicodedata.combining(c))).strip()


def _number(value, *, positive=True):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and (number > 0 or not positive) else None


def _url(value):
    try:
        value = _text(value)
        if len(value) > MAX_FIELD_TEXT or re.search(r'[\s\\\x00-\x1f\x7f]', value):
            return ''
        parts = urlsplit(value)
        if (parts.scheme not in {'https', 'http'} or not parts.hostname
                or parts.username is not None or parts.password is not None):
            return ''
        # Reading .port validates malformed ports before these URLs reach the UI.
        if parts.port not in {None, 80, 443}:
            return ''
        meaningful = [(key, item) for key, item in parse_qsl(parts.query, keep_blank_values=True)
                      if not (key.casefold() == 'utm' or key.casefold().startswith('utm_')
                              or key.casefold() in {'fbclid', 'gclid', 'msclkid', 'gbraid', 'wbraid'})]
        # Preserve parameter values (including listing IDs) and repeated-key
        # order. Only known tracking parameters may be discarded.
        query = urlencode(sorted(meaningful, key=lambda pair: pair[0]))
        return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip('/'), query, parts.fragment))
    except ValueError:
        return ''


def _province(value):
    value = _norm(value)
    value = re.sub(r'^(?:tinh|thanh pho|tp)\s*', '', value)
    return {'hcm': 'ho chi minh', 'ho chi minh city': 'ho chi minh',
            'tphcm': 'ho chi minh', 'ha noi city': 'ha noi', 'hanoi': 'ha noi'}.get(value, value)


def _district(value):
    value = _norm(value)
    return re.sub(r'^(?:quan|huyen|thi xa|thanh pho)\s+(?=[a-z])', '', value)


def _street(value):
    return re.sub(r'^duong\s+', '', _norm(value))


def _coordinate_pair(record):
    for lat_key, lon_key in (('latitude', 'longitude'), ('lat', 'lng'), ('lat', 'lon')):
        lat = _number(record.get(lat_key), positive=False)
        lon = _number(record.get(lon_key), positive=False)
        if lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180:
            return lat, lon
    return None, None


def _rental_period(raw, source):
    supplied = raw.get('rental_period') or raw.get('rent_period') or raw.get('price_period')
    periods = {'month': 'month', 'monthly': 'month', 'thang': 'month',
               'day': 'day', 'daily': 'day', 'ngay': 'day',
               'year': 'year', 'yearly': 'year', 'nam': 'year'}
    return periods.get(_norm(supplied)) if supplied else ('month' if source == 'catalog' else None)


def normalize_listing(record, source='catalog'):
    """Normalize explicit numeric fields only; never guess units from raw text."""
    if not isinstance(record, Mapping):
        raise ValueError('Tin đăng phải là một đối tượng có tên trường.')
    if record.get('_review_normalized') is True:
        # This flag is a serialization convenience, never permission to trust
        # derived keys, numeric values or source provenance supplied by a caller.
        if not isinstance(record.get('raw'), Mapping) or record.get('source') not in ('catalog', 'mongo', 'market'):
            raise ValueError('Tin đã chuẩn hóa có cấu trúc không hợp lệ.')
        source, record = record['source'], record['raw']
    if source not in ('catalog', 'mongo', 'market'):
        raise ValueError('Nguồn tin không hợp lệ.')
    raw = {key: value for key, value in record.items()
           if key not in {'_review_normalized', '_review_source'}}
    for field in ('title', 'location', 'address', 'address_raw', 'street', 'street_name',
                  'province', 'province_slug', 'city', 'district', 'district_slug',
                  'contact', 'phone', 'contact_phone', 'unit', 'unit_number', 'apartment_number',
                  'url', 'source_url', 'canonical_url', 'description'):
        limit = MAX_DESCRIPTION_TEXT if field == 'description' else MAX_FIELD_TEXT
        if isinstance(raw.get(field), str) and len(raw[field]) > limit:
            raise ValueError('Nội dung tin vượt giới hạn xử lý; cần rút gọn trước khi rà soát.')
    for field in ('images', 'image_hashes'):
        values = raw.get(field)
        if isinstance(values, list) and (len(values) > MAX_IMAGE_EVIDENCE
                or any(isinstance(value, str) and len(value) > MAX_FIELD_TEXT for value in values)):
            raise ValueError('Danh sách ảnh hoặc mã ảnh vượt giới hạn xử lý.')
    identifier = raw.get('id', raw.get('source_listing_id', raw.get('listing_id', raw.get('_id'))))
    if (not isinstance(identifier, (str, int, float)) or isinstance(identifier, bool)
            or (isinstance(identifier, float) and not math.isfinite(identifier))):
        identifier = None
    if isinstance(identifier, str) and len(identifier) > MAX_FIELD_TEXT:
        raise ValueError('Mã tin vượt giới hạn xử lý.')
    url = _url(raw.get('canonical_url') or raw.get('source_url') or raw.get('url'))
    identity = (_text(identifier) or url) if source == 'catalog' else (url or _text(identifier))
    if not identity:
        identity = hashlib.sha256(json.dumps(raw, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()[:24]
    price = _number(raw.get('price_vnd', raw.get('price')))
    area = _number(raw.get('area_m2', raw.get('area')))
    rate = price / area if price and area else None
    rate = rate if rate is not None and math.isfinite(rate) else None
    status = {'sell': 'Bán', 'sale': 'Bán', 'ban': 'Bán', 'rent': 'Cho thuê',
              'rental': 'Cho thuê', 'cho thue': 'Cho thuê'}.get(_norm(raw.get('transaction_type') or raw.get('status') or raw.get('listing_type')))
    kind = TYPE_LABELS.get(_norm(raw.get('property_type') or raw.get('type')))
    location = _text(raw.get('location'))
    province = _text(raw.get('province') or raw.get('province_slug') or raw.get('city'))
    district = _text(raw.get('district') or raw.get('district_slug'))
    if location:
        pieces = [piece.strip() for piece in location.split(',') if piece.strip()]
        if len(pieces) >= 2:
            province = province or pieces[-1]
            district = district or pieces[-2]
        elif not province:
            province = pieces[0] if not re.match(r'^(quan|huyen)\b', _norm(pieces[0])) else ''
            district = district or (pieces[0] if not province else '')
    # The legacy editor stored its combined "Khu vực / địa chỉ" field under
    # location. Coarse district text still cannot satisfy numbered identity.
    address = _text(raw.get('address') or raw.get('address_raw') or raw.get('location'))
    street = _text(raw.get('street') or raw.get('street_name'))
    latitude, longitude = _coordinate_pair(raw)
    return {
        '_review_normalized': True, 'key': f'{source}:{identity}', 'id': identifier,
        'title': _text(raw.get('title')), 'type': kind, 'status': status,
        'rental_period': _rental_period(raw, source) if status == 'Cho thuê' else None,
        'price': price, 'area': area, 'unit_price': rate,
        'location': location or ', '.join(part for part in (district, province) if part),
        'address': address, 'street': street, 'district': district, 'province': province,
        'latitude': latitude, 'longitude': longitude, 'source': source, 'url': url,
        'observed_at': next((value.isoformat() if isinstance(value, datetime) else (_text(value) or 'invalid-date')
                             for field in ('observed_at', 'posted_at', 'posted_date', 'created_at', 'crawl_timestamp', 'scraped_at')
                             if (value := raw.get(field)) is not None and value != ''), None),
        'raw': raw,
    }


def distance_m(left, right):
    """Great-circle distance in metres; missing coordinates remain unknown."""
    p1, p2 = _coordinate_pair(left), _coordinate_pair(right)
    if p1[0] is None or p2[0] is None:
        return None
    lat1, lon1, lat2, lon2 = map(math.radians, (*p1, *p2))
    term = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6_371_008.8 * 2 * math.asin(math.sqrt(min(1, max(0, term))))


def _same_location(left, right, radius_m=1500):
    lp, rp = _province(left['province']), _province(right['province'])
    ld, rd = _district(left['district']), _district(right['district'])
    if lp and rp and lp != rp:
        return False
    dist = distance_m(left, right)
    if dist is not None:
        return dist <= radius_m
    if ld and rd and ld != rd:
        return False
    # A named street needs an independently matching province; district alone
    # is not a globally unique locality identifier.
    same_street = bool(left['street'] and right['street'] and _norm(left['street']) == _norm(right['street']))
    return bool(lp and lp == rp and ((ld and ld == rd) or same_street))


def _similar(left, right):
    if not left or not right:
        return 0
    if left == right:
        return 1
    # Long advertising copy must not turn a 500-record scan into quadratic
    # work for every candidate. Never compare truncated prefixes as evidence.
    if max(len(left), len(right)) > MAX_SIMILARITY_TEXT:
        return 0
    return SequenceMatcher(None, _norm(left), _norm(right)).ratio()


def _phone(record):
    value = record['raw'].get('contact') or record['raw'].get('phone') or record['raw'].get('contact_phone')
    digits = re.sub(r'\D', '', _text(value))
    if digits.startswith('84') and len(digits) == 11:
        digits = '0' + digits[2:]
    return digits if len(digits) in {10, 11} else ''


def _house_number(address):
    match = re.match(r'^(?:so\s+)?(\d+[a-z]?(?:/\d+[a-z]?)*)(?:\s|$)', _norm(address))
    return match[1] if match else ''


def _unit(record):
    raw = record['raw']
    explicit = raw.get('unit_number') or raw.get('apartment_number') or raw.get('unit')
    if explicit:
        return _norm(explicit).replace(' ', '')
    match = re.search(r'\b(?:can ho|can|unit)\s+(?:so\s+|ma\s+)?([a-z]?\d+[a-z]?(?:\s+\d+[a-z]?)?)\b',
                      _norm(record['address'] + ' ' + record['title']))
    if not match:
        return ''
    remainder = _norm(record['address'] + ' ' + record['title'])[match.end():].strip()
    value = match[1].replace(' ', '')
    if re.match(r'^(?:phong|ngu|pn|tang|m2|m|ty|trieu)\b', remainder) or (value.isdigit() and len(value) < 3):
        return ''
    return value


def _images(record):
    values = record['raw'].get('image_hashes') or record['raw'].get('images') or []
    if not isinstance(values, list):
        return set()
    # Source-image URLs/hash IDs only. A generic asset reused by the application
    # is not evidence that two physical properties are identical.
    return {str(item) for item in values if isinstance(item, str) and item
            and not item.startswith(('assets/', 'assets\\', 'data:'))}


def _duplicate(left, right):
    if left['key'] == right['key']:
        return None
    if not left['status'] or left['status'] != right['status'] or not left['type'] or left['type'] != right['type']:
        return None
    if (left['status'] == 'Cho thuê' and left['rental_period'] and right['rental_period']
            and left['rental_period'] != right['rental_period']):
        return None
    if left['url'] and left['url'] == right['url']:
        return {'left': left, 'right': right, 'score': 1.0,
                'reasons': ['Cùng URL nguồn sau khi bỏ tham số theo dõi.'], 'distance_m': distance_m(left, right)}
    # Numbered addresses rule out most candidate combinations cheaply, before
    # geographic parsing, distance calculations or long description similarity.
    ln, rn = _house_number(left['address']), _house_number(right['address'])
    if ln and rn and ln != rn:
        return None
    lu, ru = _unit(left), _unit(right)
    if lu and ru and lu != ru:
        return None
    if not _same_location(left, right):
        return None
    dist = distance_m(left, right)
    if dist is not None and dist > 150:
        return None
    area_close = bool(left['area'] and right['area'] and abs(left['area'] - right['area']) / max(left['area'], right['area']) <= .05)
    if not area_close:
        return None
    la, ra = _norm(left['address']), _norm(right['address'])
    exact_address = bool(la and la == ra and ln and len(la) >= 10)
    phone_match = bool(_phone(left) and _phone(left) == _phone(right))
    shared_image = bool(_images(left) & _images(right))
    title_score = _similar(left['title'], right['title'])
    left_desc, right_desc = _text(left['raw'].get('description')), _text(right['raw'].get('description'))
    apartment = left['type'] == 'Căn hộ'
    unit_match = bool(lu and lu == ru)
    identity = exact_address and (not apartment or unit_match)
    description_match = (not identity and not apartment and phone_match
                         and min(len(left_desc), len(right_desc)) >= 80
                         and _similar(left_desc, right_desc) >= .90)
    if identity:
        score = .94 if phone_match or shared_image or title_score >= .65 else .85
        reasons = ['Cùng địa chỉ có số nhà' + (' và số căn.' if apartment else '.'), 'Diện tích chênh không quá 5%.']
    elif shared_image and (title_score >= .55 or phone_match):
        score, reasons = .86, ['Dùng chung ảnh nguồn hoặc mã băm ảnh.', 'Cùng khu vực, loại hình và diện tích gần nhau.']
    elif not apartment and phone_match and description_match and title_score >= .65:
        score, reasons = .79, ['Cùng liên hệ, mô tả dài gần như giống nhau và tiêu đề tương tự.', 'Diện tích chênh không quá 5%; cần xác minh thực tế.']
    elif not apartment and dist is not None and dist <= 30 and phone_match and title_score >= .8:
        score, reasons = .78, ['Tọa độ cách nhau không quá 30 m, cùng liên hệ và tiêu đề tương tự.', 'Diện tích chênh không quá 5%; cần xác minh số nhà.']
    else:
        return None
    if phone_match:
        reasons.append('Trùng số điện thoại liên hệ đã chuẩn hóa.')
    if dist is not None:
        reasons.append(f'Khoảng cách đường chim bay {dist:.0f} m từ tọa độ được cung cấp.')
    reasons.append('Giá không được dùng để quyết định tin trùng.')
    return {'left': left, 'right': right, 'score': score, 'reasons': reasons, 'distance_m': dist}


def find_duplicate_pairs(records):
    """Return evidence-backed candidate pairs, never a final deletion decision."""
    listings = [normalize_listing(record) for record in records if isinstance(record, Mapping)]
    listings = [record for record in listings if not _synthetic(record)]
    pairs = []
    for index, left in enumerate(listings):
        for right in listings[index + 1:]:
            if result := _duplicate(left, right):
                pairs.append(result)
    return sorted(pairs, key=lambda pair: (-pair['score'], pair['left']['key'], pair['right']['key']))


def build_market_context(records):
    """Build the physical-property graph once for a bounded review scan.

    Reuse with ``compare_pair(..., context=context)``. The context belongs to
    this exact snapshot; do not reuse it after changing source records.
    """
    listings = [normalize_listing(record) for record in records if isinstance(record, Mapping)]
    pairs = find_duplicate_pairs(listings)
    parent = {item['key']: item['key'] for item in listings}

    def root(key):
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    for pair in pairs:
        left, right = root(pair['left']['key']), root(pair['right']['key'])
        parent[right] = left
    return {'listings': listings, 'pairs': pairs,
            'component_of': {key: root(key) for key in parent}}


def _time(value):
    if value is None or value == '':
        return None
    try:
        moment = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return moment.replace(tzinfo=LOCAL_TIME).astimezone(timezone.utc) if moment.tzinfo is None else moment.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        return None


def _synthetic(record):
    raw = record['raw']
    return (
        raw.get('is_synthetic') in (True, 'true', 'True', 1)
        or _text(raw.get('source_type')) in {'synthetic', 'stress_agent', 'stress', 'test'}
        or raw.get('generated_by') == 'stress_agent'
        or record['url'].startswith('https://synthetic.invalid/')
    )


def _eligible(record):
    return is_public_listing(record['raw']) and not (_synthetic(record) or record['raw'].get('training_excluded') is True
                or bool(record['raw'].get('validation_errors')))


def _percentile(values, fraction):
    position = (len(values) - 1) * fraction
    lo, hi = math.floor(position), math.ceil(position)
    return values[lo] + (values[hi] - values[lo]) * (position - lo)


def _median(values):
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    # Positive inputs can approach float's upper bound. Adding two middle
    # prices first would overflow even though their median is representable.
    return ordered[middle - 1] + (ordered[middle] - ordered[middle - 1]) / 2


def market_assessment(subject, records, exclude_keys=(), now=None, radius_m=1500, min_samples=3, max_age_days=180, *, context=None):
    """Compare unit prices using a conservative, independent local benchmark.

    Missing dates on local catalog entries are disclosed. External observations
    require dates. Multiple ads for the same property contribute one median.
    """
    subject = normalize_listing(subject)
    context = context if context is not None else build_market_context(records)
    listings = context['listings']
    moment = _time(now) if now is not None else datetime.now(timezone.utc)
    if moment is None:
        raise ValueError('now must be a valid datetime or ISO date')
    excluded = set(exclude_keys) | {subject['key']}
    anchors = [subject] + [item for item in listings if item['key'] in excluded]
    component_of = context['component_of']
    excluded_components = {component_of[key] for key in excluded if key in component_of}
    unmatched_anchors = [anchor for anchor in anchors if anchor['key'] not in component_of]
    result = {'status': 'insufficient_data', 'sample_count': 0, 'median_unit_price': None,
              'lower_unit_price': None, 'upper_unit_price': None, 'deviation_pct': None,
              'outlier': False, 'comparables': [], 'reasons': [], 'scope': '', 'confidence': 'low',
              'has_undated_references': False}
    if not subject['unit_price'] or not subject['type'] or not subject['status'] or _synthetic(subject):
        result['reasons'] = ['Tin thiếu giá, diện tích, nhu cầu hoặc loại hình hợp lệ; chưa thể đối chiếu thị trường.']
        return result
    if subject['status'] == 'Cho thuê' and not subject['rental_period']:
        result['reasons'] = ['Tin cho thuê chưa xác định kỳ tính giá (ngày/tháng/năm).']
        return result
    candidates = []
    for item in listings:
        if (item['key'] in excluded or not _eligible(item) or not item['unit_price']
                or item['type'] != subject['type'] or item['status'] != subject['status']
                or (subject['status'] == 'Cho thuê' and item['rental_period'] != subject['rental_period'])
                or not _same_location(subject, item, radius_m)
                or not .5 <= item['area'] / subject['area'] <= 2):
            continue
        stamp = _time(item['observed_at'])
        if item['observed_at'] and stamp is None:
            continue
        if stamp is None and item['source'] != 'catalog':
            continue
        if stamp is not None and not moment - timedelta(days=max_age_days) <= stamp <= moment:
            continue
        if (component_of.get(item['key']) in excluded_components
                or any((item['url'] and item['url'] == anchor['url']) or _duplicate(anchor, item)
                       for anchor in unmatched_anchors)):
            continue
        candidates.append(item)
    street_scope = ''
    street_key = _street(subject['street'])
    if street_key:
        same_street = [item for item in candidates if _street(item['street']) == street_key]
        independent_street_count = len({component_of.get(item['key'], item['key']) for item in same_street})
        if independent_street_count >= max(3, min_samples):
            candidates = same_street
            street_scope = f'Cùng đường {subject["street"]}, trong cùng phạm vi vị trí được xác định.'
            result['reasons'].append(f'Ưu tiên {independent_street_count} bất động sản độc lập trên cùng đường {subject["street"]}; không trộn giá đường khác.')
        else:
            result['reasons'].append(f'Không đủ mẫu cùng đường {subject["street"]} ({independent_street_count}/{max(3, min_samples)}); dùng phạm vi khu vực rộng hơn và cần kiểm tra khác biệt vị trí.')
    unknown_date = any(_time(item['observed_at']) is None for item in candidates)
    # Reuse connected components calculated once for the full source snapshot.
    # An excluded target removes the entire repost family, not just direct edges.
    groups = {}
    seen_keys = set()
    for item in sorted(candidates, key=lambda candidate: candidate['key']):
        if item['key'] in seen_keys:
            continue
        seen_keys.add(item['key'])
        groups.setdefault(component_of.get(item['key'], item['key']), []).append(item)
    representatives = []
    for group in groups.values():
        midpoint = _median(item['unit_price'] for item in group)
        representative = min(group, key=lambda item: abs(item['unit_price'] - midpoint))
        representatives.append({**representative, 'benchmark_unit_price': midpoint,
                                'duplicate_observation_count': len(group)})
    representatives.sort(key=lambda item: (distance_m(subject, item) is None, distance_m(subject, item) or 0, item['key']))
    result.update(sample_count=len(representatives), comparables=representatives,
                  has_undated_references=unknown_date)
    has_coordinate = subject['latitude'] is not None and subject['longitude'] is not None
    result['scope'] = street_scope or (f'Bán kính {radius_m:g} m khi có tọa độ; cùng quận/huyện và tỉnh/thành khi thiếu tọa độ.'
                       if has_coordinate else 'Cùng quận/huyện và tỉnh/thành hoặc cùng đường đã xác định trong tỉnh/thành.')
    result['reasons'].append(f'{len(representatives)} bất động sản tham chiếu độc lập; loại tin trùng cặp đang xét, giá bán/thuê khác loại và tin quá {max_age_days} ngày.')
    if unknown_date:
        result['reasons'].append('Một số tin nội bộ chưa có ngày quan sát; độ tin cậy bị hạ thấp.')
    if len(representatives) < max(3, min_samples):
        result['reasons'].append(f'Cần ít nhất {max(3, min_samples)} bất động sản tham chiếu độc lập để nhận xét giá.')
        return result
    values = sorted(item['benchmark_unit_price'] for item in representatives)
    center = _median(values)
    q1, q3 = _percentile(values, .25), _percentile(values, .75)
    # Small/zero IQR never produces a zero-width price band. This heuristic is a
    # screening tolerance, not a calibrated confidence interval or valuation.
    lower = max(0, min(q1 - 1.5 * (q3 - q1), center * .7))
    upper = max(q3 + 1.5 * (q3 - q1), center * 1.3)
    deviation = (subject['unit_price'] / center - 1) * 100
    if not all(math.isfinite(value) for value in (center, lower, upper, deviation)):
        result['reasons'].append('Giá trị hoặc tỷ lệ quá lớn để tính dải tham chiếu an toàn; cần xác minh đơn vị giá và diện tích.')
        return result
    result.update(status='available', median_unit_price=center, lower_unit_price=lower,
                  upper_unit_price=upper, deviation_pct=deviation,
                  outlier=not lower <= subject['unit_price'] <= upper,
                  confidence='low' if unknown_date or len(values) < 5 else 'medium')
    result['reasons'].append('Dải sàng lọc dùng IQR, mở rộng tối thiểu ±30% quanh trung vị; đây là giá chào, chưa xác nhận giá giao dịch.')
    return result


def compare_pair(pair, records, now=None, *, context=None):
    left, right = normalize_listing(pair['left']), normalize_listing(pair['right'])
    records = list(records)
    context = context if context is not None else build_market_context(records)
    excluded = (left['key'], right['key'])
    lm = market_assessment(left, records, exclude_keys=excluded, now=now, context=context)
    rm = market_assessment(right, records, exclude_keys=excluded, now=now, context=context)
    def gap(a, b):
        value = (max(a, b) / min(a, b) - 1) * 100 if a and b else None
        return value if value is not None and math.isfinite(value) else None
    result = {'left_market': lm, 'right_market': rm,
              'price_gap_pct': gap(left['price'], right['price']),
              'unit_gap_pct': gap(left['unit_price'], right['unit_price']),
              'more_suspicious_key': None,
              'conclusion': 'Chưa đủ bằng chứng thị trường độc lập để xác định tin nào bất hợp lý hơn.',
              'reasons': ['Chênh lệch giữa hai tin chỉ là dấu hiệu cần rà soát; không dùng riêng chênh lệch để kết luận tin sai.']}
    if left['status'] != right['status'] or left['type'] != right['type']:
        result['conclusion'] = 'Hai tin khác nhu cầu hoặc loại hình; không thể so sánh giá trực tiếp.'
        return result
    if (left['status'] == 'Cho thuê' and (not left['rental_period']
            or left['rental_period'] != right['rental_period'])):
        result['conclusion'] = 'Hai tin thuê chưa có cùng kỳ tính giá; cần xác minh giá theo ngày, tháng hay năm.'
        return result
    if lm['status'] != 'available' or rm['status'] != 'available':
        return result
    if lm['has_undated_references'] or rm['has_undated_references']:
        result['conclusion'] = 'Đã có dải giá tham chiếu, nhưng tin thiếu ngày quan sát làm bằng chứng yếu; chưa ưu tiên một tin.'
        return result
    ld, rd = abs(lm['deviation_pct']), abs(rm['deviation_pct'])
    # Each ad can have a different independent reference group and price band.
    # A larger deviation inside a wide band must not outrank the ad that lies
    # outside its own band. Compare deviations only between eligible outliers.
    candidates = [(listing, assessment, deviation)
                  for listing, assessment, deviation in ((left, lm, ld), (right, rm, rd))
                  if assessment['outlier']]
    if len(candidates) == 1 or (len(candidates) == 2 and abs(ld - rd) >= 10):
        winner, assessment, _ = max(candidates, key=lambda candidate: candidate[2])
        result['more_suspicious_key'] = winner['key']
        result['conclusion'] = f'Tin {winner["id"] if winner["id"] is not None else winner["key"]} cần ưu tiên xác minh giá: lệch {abs(assessment["deviation_pct"]):.1f}% so với trung vị tham chiếu.'
        result['reasons'].append('Tin được ưu tiên nằm ngoài dải giá tham chiếu của chính nó; quản trị viên cần kiểm tra pháp lý, tầng, nội thất và tình trạng thực tế.')
    else:
        result['conclusion'] = 'Chưa có bằng chứng rõ để ưu tiên một tin: cả hai trong dải tham chiếu hoặc mức lệch tương đương.'
    return result
