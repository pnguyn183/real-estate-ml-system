"""Bounded, explainable listing identity, conflict and data-quality analysis.

No network, persistence, deletion, ownership inference, or language-model call
belongs here. Scores describe deterministic rules, never calibrated truth.
"""

from collections.abc import Mapping
from datetime import datetime, timezone, timedelta
from difflib import SequenceMatcher
from itertools import combinations, islice
from hashlib import sha256
import json
import math
import re
from urllib.parse import urlsplit, urlunsplit

from homenest.listings.listing_review import (normalize_listing, distance_m, _norm, _number, _time,
                            _phone, _unit, _house_number, _province, _street, _url,
                            TYPE_LABELS)


ALGORITHM_VERSION = 'listing-integrity-v2'
POLICY_VERSION = 'integrity-policy-v1'
# Only listings sharing evidence are compared (see ``_blocking_keys``), so the scan
# stays fast as the crawled catalogue grows.
MAX_RECORDS = MAX_SCAN_RECORDS = 20000
MAX_INPUT_RECORDS = 25000
MAX_GROUPS = 2000
_CONTENT_FIELDS = (
    'id', 'source_listing_id', 'listing_id', '_id', 'property_uid', 'title', 'description',
    'type', 'property_type', 'status', 'transaction', 'transaction_type', 'listing_type',
    'price', 'price_vnd', 'area', 'area_m2', 'area_basis', 'land_area_m2', 'floor_area_m2',
    'usable_area_m2', 'price_scope', 'rental_period', 'rent_period', 'price_period',
    'location', 'address', 'address_raw', 'street', 'street_name', 'house_number',
    'province', 'province_slug', 'city', 'district', 'district_slug', 'ward', 'ward_slug',
    'latitude', 'longitude', 'lat', 'lon', 'lng', 'coordinate_precision',
    'coordinate_accuracy_m', 'address_precision', 'address_masked', 'map_location_approximate',
    'map_confirmed', 'unit', 'unit_number', 'apartment_number', 'building_id', 'building',
    'tower', 'project_id', 'project_hint', 'bedrooms', 'bedroom_count', 'bathrooms',
    'bathroom_count', 'floors', 'floor_count', 'floor', 'orientation', 'direction',
    'legal', 'legal_status', 'furnishing', 'furniture', 'access_type', 'micro_features',
    'images', 'image_hashes', 'image_type', 'image_labels', 'image_roles', 'contact',
    'phone', 'contact_phone', 'user_id', 'owner_id', 'publisher_id', 'publisher_role',
    'seller_role', 'full_name', 'publisher_name', 'source', 'url', 'source_url',
    'canonical_url', 'observed_at', 'updated_at', 'posted_at', 'posted_date', 'created_at',
    'crawl_timestamp', 'scraped_at', 'is_synthetic', 'source_type', 'generated_by',
    'is_demo', 'test_fixture', 'training_excluded', 'validation_errors', 'schema_version',
    'is_model_candidate', 'publication_status',
)
_ILLUSTRATIONS = {'project', 'illustration', 'stock', 'render', 'model_home', 'du_an', 'minh_hoa'}


def _json(value, depth=0):
    if depth > 8:
        return '<too-deep>'
    if isinstance(value, Mapping):
        return {str(key): _json(item, depth + 1) for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))}
    if isinstance(value, (list, tuple)):
        return [_json(item, depth + 1) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return '<nonfinite>'
    if isinstance(value, datetime):
        return value.isoformat()
    return value if isinstance(value, (str, int, float, bool, type(None))) else str(value)


def _digest(value):
    return sha256(json.dumps(_json(value), sort_keys=True, ensure_ascii=True,
                            separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _raw(record):
    if isinstance(record, Mapping) and record.get('_review_normalized') is True and isinstance(record.get('raw'), Mapping):
        return record['raw']
    return record


def integrity_listing_fingerprint(record):
    raw = _raw(record)
    if not isinstance(raw, Mapping):
        return _digest({'invalid': _json(raw)})
    return _digest({field: raw.get(field) for field in _CONTENT_FIELDS if field in raw})


def _moment(now):
    now = datetime.now(timezone.utc) if now is None else now
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError('Thời điểm rà soát cần có múi giờ.')
    return now.astimezone(timezone.utc)


def _canonical_url(value):
    url = _url(value)
    if not url:
        return ''
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ''))


def _truth(value):
    return value is True or value == 1 or isinstance(value, str) and value.casefold() in {'true', 'yes', '1'}


def _synthetic(raw):
    return (any(_truth(raw.get(field)) for field in ('is_synthetic', 'is_demo', 'test_fixture'))
            or _norm(raw.get('source_type')) in {'synthetic', 'stress agent', 'stress', 'test', 'demo', 'sample', 'fixture'}
            or raw.get('generated_by') == 'stress_agent'
            or str(raw.get('url', '')).startswith('https://synthetic.invalid/'))


def _text(value):
    return value.strip() if isinstance(value, str) else ''


def _similarity(left, right):
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    if max(len(left), len(right)) > 2048:
        return 0.0
    return SequenceMatcher(None, left, right, autojunk=False).ratio()


def _images(raw):
    if _norm(raw.get('image_type')).replace(' ', '_') in _ILLUSTRATIONS:
        return set(), 0
    labels = raw.get('image_labels') if isinstance(raw.get('image_labels'), Mapping) else {}
    values = raw.get('image_hashes') if isinstance(raw.get('image_hashes'), list) else []
    hashes = {value.casefold() for value in values if isinstance(value, str) and
              re.fullmatch(r'(?:sha256:)?[a-fA-F0-9]{64}|(?:phash:)[a-fA-F0-9]{16}', value)}
    urls = set()
    images = raw.get('images') if isinstance(raw.get('images'), list) else []
    for value in images:
        if not isinstance(value, str) or _norm(labels.get(value)).replace(' ', '_') in _ILLUSTRATIONS:
            continue
        if url := _canonical_url(value):
            urls.add(url)
    return hashes | urls, len(hashes | urls)


def _area_basis(record):
    raw = record['raw']
    basis = raw.get('area_basis')
    if basis in {'land', 'floor'}:
        return basis
    return 'floor' if record['type'] == 'Căn hộ' else 'unknown'


def _building(raw):
    supplied = raw.get('building_id') or raw.get('building') or raw.get('tower')
    if supplied:
        return _norm(supplied)
    match = re.search(r'\btoa\s+([a-z0-9]+)\b', _norm(str(raw.get('address', '')) + ' ' + str(raw.get('title', ''))))
    return match[1] if match else ''


def _precise(raw):
    precision = _norm(raw.get('coordinate_precision'))
    if raw.get('map_location_approximate') is True:
        return False
    accuracy = _number(raw.get('coordinate_accuracy_m'))
    return precision in {'exact', 'rooftop', 'parcel', 'entrance'} or accuracy is not None and accuracy <= 30


def _blurred(raw):
    return (_truth(raw.get('address_masked')) or raw.get('map_location_approximate') is True
            or _norm(raw.get('address_precision')) in {'approximate', 'blurred', 'district', 'ward', 'street', 'masked'})


_DIMENSION = re.compile(r'(\d{1,3}(?:[.,]\d{1,2})?)\s*m?\s*[x×*]\s*(\d{1,3}(?:[.,]\d{1,2})?)\s*m?\b')
_WIDTH = re.compile(r'\bngang\s*(\d{1,3}(?:[.,]\d{1,2})?)\s*m')
_LENGTH = re.compile(r'\b(?:dai|sau)\s*(\d{1,3}(?:[.,]\d{1,2})?)\s*m')
_FLOORS = re.compile(r'\b(\d{1,2})\s*tang\b')
_UPPER_FLOORS = re.compile(r'\b(\d{1,2})\s*lau\b')  # "1 trệt 2 lầu": lầu does not count the ground floor
_HOUSE_IN_TEXT = re.compile(r'\bso nha\s+(\d{1,4}[a-z]?(?:/\d{1,4}[a-z]?)*)\b')
_ALLEY = re.compile(r'\b(?:hem|hxh|ngo|kiet)\b')


def _fold(value):
    """Lower-case, no accents, but keep the separators of '4,5 x 15m'."""
    import unicodedata
    text = unicodedata.normalize('NFKD', str(value or '').casefold().replace('đ', 'd'))
    return ''.join(c for c in text if not unicodedata.combining(c))[:4000]


def _float(value):
    return float(value.replace(',', '.'))


def _text_facts(raw, title):
    """Facts a crawled listing usually states only in words: plot size, floors, access, house number.

    Each fact is taken only from an explicit pattern ("4 x 15 m", "ngang 4m dài 15m",
    "3 tầng", "hẻm xe hơi", "số nhà 45/12"); nothing is guessed.
    """
    text = _fold(str(title or '') + ' . ' + str(raw.get('description') or ''))
    facts = {}
    match = _DIMENSION.search(text)
    if match:
        width, length = _float(match[1]), _float(match[2])
        if 1 <= width <= 100 and 1 <= length <= 300:
            facts['dimensions'] = (min(width, length), max(width, length))
    else:
        width, length = _WIDTH.search(text), _LENGTH.search(text)
        if width and length:
            facts['dimensions'] = tuple(sorted((_float(width[1]), _float(length[1]))))
    floors = {int(value) for value in _FLOORS.findall(text) if 1 <= int(value) <= 60}
    floors |= {int(value) + 1 for value in _UPPER_FLOORS.findall(text) if 1 <= int(value) <= 60}
    if len(floors) == 1:
        facts['floors'] = floors.pop()
    if 'mat tien' in text and not _ALLEY.search(text):
        facts['access'] = 'mặt tiền'
    elif _ALLEY.search(text) and 'mat tien' not in text:
        facts['access'] = 'hẻm/ngõ'
    house = _HOUSE_IN_TEXT.search(_norm(text))
    if house:
        facts['house'] = house[1]
    return facts


def _text_fact_comparison(lf, rf):
    """(conflicts, agreements) between facts read from two descriptions."""
    left, right = lf.get('text_facts') or {}, rf.get('text_facts') or {}
    conflicts, agreements = [], []
    if 'dimensions' in left and 'dimensions' in right:
        same = all(abs(a - b) / max(a, b) <= .05 for a, b in zip(left['dimensions'], right['dimensions']))
        label = '{:g} x {:g} m'
        (agreements if same else conflicts).append(
            'Cùng kích thước ' + label.format(*left['dimensions']) if same else
            'Kích thước khác nhau: ' + label.format(*left['dimensions']) + ' và ' + label.format(*right['dimensions']))
    if 'floors' in left and 'floors' in right:
        same = left['floors'] == right['floors']
        (agreements if same else conflicts).append(
            f"Cùng {left['floors']} tầng" if same else f"Số tầng khác nhau: {left['floors']} và {right['floors']}")
    if 'access' in left and 'access' in right:
        same = left['access'] == right['access']
        (agreements if same else conflicts).append(
            f"Cùng lối vào {left['access']}" if same else f"Lối vào khác nhau: {left['access']} và {right['access']}")
    if 'house' in left and 'house' in right:
        same = left['house'] == right['house']
        (agreements if same else conflicts).append(
            f"Cùng số nhà {left['house']} ghi trong mô tả" if same else f"Số nhà ghi trong mô tả khác nhau: {left['house']} và {right['house']}")
    return conflicts, agreements


def _prepare(record):
    normalized = normalize_listing(record)
    raw = normalized['raw']
    normalized['url'] = _canonical_url(normalized['url'])
    if normalized['source'] != 'catalog' and normalized['url']:
        normalized['key'] = normalized['source'] + ':' + normalized['url']
    # A rental default from a legacy editor is not explicit evidence of a period.
    if normalized['status'] == 'Cho thuê' and not any(raw.get(field) for field in ('rental_period', 'rent_period', 'price_period')):
        normalized['rental_period'] = None
    description = _norm(raw.get('description'))
    numbered = _norm(raw.get('house_number')) or _house_number(normalized['address'])
    normalized['_facts'] = {
        'fingerprint': integrity_listing_fingerprint(record), 'title': _norm(normalized['title']),
        'description': description, 'words': set(description.split()), 'phone': _phone(normalized),
        'house': numbered, 'unit': _unit(normalized), 'building': _building(raw),
        'images': _images(raw)[0], 'precise': _precise(raw), 'blurred': _blurred(raw),
        'publisher': _text(raw.get('user_id') or raw.get('publisher_id') or raw.get('owner_id')),
        'synthetic': _synthetic(raw), 'area_basis': _area_basis(normalized),
        'text_facts': _text_facts(raw, normalized['title']),
    }
    return normalized


def _normalize_records(records):
    selected, diagnostics, conflicting = {}, [], set()
    consumed = 0
    for index, raw in enumerate(islice(iter(records), MAX_INPUT_RECORDS + 1)):
        consumed += 1
        if consumed > MAX_INPUT_RECORDS:
            break
        try:
            item = _prepare(raw)
        except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
            diagnostics.append({'code': 'invalid_listing', 'input_index': index,
                                'listing_fingerprint': integrity_listing_fingerprint(raw),
                                'message': 'Tin không chuẩn hóa được; cần kiểm tra cấu trúc và độ dài dữ liệu.'})
            continue
        key = item['key']
        if key in conflicting:
            continue
        if key in selected and selected[key]['_facts']['fingerprint'] != item['_facts']['fingerprint']:
            selected.pop(key)
            conflicting.add(key)
            diagnostics.append({'code': 'identity_collision', 'listing_key': key,
                                'message': 'Một định danh có nhiều nội dung khác nhau; không tự chọn bản ghi.'})
        else:
            selected[key] = item
    keys = sorted(selected)
    truncated = consumed > MAX_INPUT_RECORDS or len(keys) > MAX_RECORDS
    return [selected[key] for key in keys[:MAX_RECORDS]], {
        'items': diagnostics, 'input_count': consumed, 'invalid_count': sum(item['code'] == 'invalid_listing' for item in diagnostics),
        'identity_collision_count': len(conflicting), 'truncated': truncated,
        'input_truncated': consumed > MAX_INPUT_RECORDS, 'scan_limit': MAX_RECORDS,
        'excluded_identity_keys': sorted(conflicting),
    }


def integrity_snapshot_fingerprint(records, *, now=None):
    rows, diagnostics = _normalize_records(records)
    return _digest([ALGORITHM_VERSION, POLICY_VERSION,
                    [(row['key'], row['_facts']['fingerprint']) for row in rows], diagnostics])


def _projection(record):
    raw, facts = record['raw'], record['_facts']
    publisher = facts['publisher']
    return {**{field: record.get(field) for field in (
        'key', 'id', 'title', 'type', 'status', 'price', 'area', 'unit_price', 'address',
        'location', 'street', 'province', 'source', 'url', 'observed_at', 'rental_period')},
        'publisher_key': 'publisher:' + _digest(publisher)[:16] if publisher else None,
        'publisher_label': 'Tài khoản ' + _digest(publisher)[:8] if publisher else 'Chưa rõ người đăng',
        'publication_status': raw.get('publication_status'), 'coordinate_precision': 'precise' if facts['precise'] else 'unknown_or_approximate',
        'area_basis': facts['area_basis'], 'listing_fingerprint': facts['fingerprint'],
        'image_evidence_count': len(facts['images']), 'house_number': facts['house'] or None,
        'unit_number': facts['unit'] or None, 'building_id': facts['building'] or None,
        'latitude': record.get('latitude'), 'longitude': record.get('longitude')}


def _pair(left, right):
    lf, rf = left['_facts'], right['_facts']
    codes, reasons, score, kind = [], [], 0.0, 'duplicate_candidate'
    same_url = bool(left['url'] and left['url'] == right['url'])
    shared = bool(lf['images'] & rf['images'])
    lp, rp = _province(left['province']), _province(right['province'])
    same_province = bool(lp and lp == rp)
    house_conflict = bool(lf['house'] and rf['house'] and lf['house'] != rf['house'] and not lf['blurred'] and not rf['blurred'])
    apartment = left['type'] == 'Căn hộ' or right['type'] == 'Căn hộ'
    unit_conflict = bool(apartment and lf['unit'] and rf['unit'] and lf['unit'] != rf['unit'])
    building_conflict = bool(apartment and lf['building'] and rf['building'] and lf['building'] != rf['building'])
    geo = distance_m(left, right) if lf['precise'] and rf['precise'] else None
    location_conflict = bool(lp and rp and lp != rp) or geo is not None and geo > 300
    physical_conflict = house_conflict or unit_conflict or building_conflict or location_conflict
    if same_url:
        score, codes, reasons = .99, ['same_canonical_url'], ['Cùng URL nguồn sau khi chuẩn hóa và bỏ mã theo dõi.']
    elif physical_conflict:
        if not shared:
            return None
        score, kind, codes = .35, 'evidence_reuse', ['shared_images_incompatible_identity']
        reasons = ['Có ảnh nguồn/mã băm dùng chung nhưng địa chỉ, mã căn hoặc tọa độ không tương thích; chưa kết luận cùng tài sản.']
    else:
        same_street = bool(_street(left['street']) and _street(left['street']) == _street(right['street']))
        same_address = bool(lf['house'] and lf['house'] == rf['house'] and same_province and
                            (_norm(left['address']) == _norm(right['address']) or same_street))
        area_close = bool(left['area'] and right['area'] and abs(left['area'] - right['area']) / max(left['area'], right['area']) <= .05)
        phone_match = bool(lf['phone'] and lf['phone'] == rf['phone'])
        same_kind = bool(left['type'] and left['type'] == right['type'])
        desc_match = len(lf['description']) >= 80 and len(rf['description']) >= 80 and lf['description'] == rf['description']
        # Broad templates are not unique physical identities. Require either
        # a precise numbered address/unit, real image + location, or independent
        # long-description/phone/precise-location corroboration.
        if not (same_address or shared or desc_match or geo is not None and geo <= 30 and phone_match):
            # Crawled listings rarely carry a house number, photos or a phone. Still flag the
            # same property posted twice: same small area, same kind, almost the same size and
            # price, and clearly similar wording. Medium confidence; an admin decides.
            similar = _similar_listing(left, right, area_close=area_close, same_kind=same_kind,
                                       same_province=same_province, same_street=same_street)
            if similar is None:
                return None
            score, codes, reasons = similar
            if geo is not None:
                reasons.append(f'Khoảng cách từ hai tọa độ được ghi chính xác: {geo:.0f} m (đường chim bay).')
            if 'matching_description_facts' in codes:
                reasons.append('Không có ảnh/điện thoại; đã đối chiếu kích thước, số tầng, lối vào hoặc số nhà ghi trong mô tả. Admin vẫn cần xem hai tin trước khi kết luận.')
            else:
                reasons.append('Không có số nhà/ảnh/điện thoại để đối chiếu; cần admin xem hai tin trước khi kết luận.')
            return {'left_key': left['key'], 'right_key': right['key'], 'score': score, 'kind': kind,
                    'codes': codes, 'reasons': reasons, 'distance_m': geo, 'physical_conflict': physical_conflict}
        title = _similarity(lf['title'], rf['title'])
        union = lf['words'] | rf['words']
        desc_similarity = len(lf['words'] & rf['words']) / len(union) if union else 0.0
        unit_match = bool(lf['unit'] and lf['unit'] == rf['unit'])
        if same_address and (not apartment or unit_match) and (area_close and same_kind or shared or title >= .65 or desc_similarity >= .8):
            score, codes = .94 if shared or phone_match or desc_match else .88, ['numbered_address_with_corroboration']
            reasons = ['Địa chỉ có số nhà trùng và có thêm bằng chứng về nội dung/thuộc tính/ảnh.']
            if apartment:
                codes.append('same_apartment_unit')
                reasons.append('Mã căn trùng; vẫn cần đối chiếu dự án/tòa nhà trước khi chọn bản đại diện.')
        elif not apartment and same_province and shared and (same_street or geo is not None and geo <= 100) and (title >= .6 or desc_similarity >= .7):
            score, codes, reasons = .86, ['shared_image_with_independent_context'], ['Ảnh nguồn dùng chung, cùng vị trí và nội dung có nhiều điểm tương đồng.']
        elif not apartment and same_province and phone_match and min(len(lf['description']), len(rf['description'])) >= 100 and desc_similarity >= .9 and title >= .7 and area_close and (same_street or geo is not None and geo <= 30):
            score, codes, reasons = .79, ['near_text_phone_and_location'], ['Mô tả dài gần giống, cùng liên hệ và có thêm dữ kiện vị trí/diện tích; cần xác minh thực tế.']
        elif shared:
            score, kind, codes, reasons = .35, 'evidence_reuse', ['shared_image_uncertain_identity'], ['Có ảnh dùng chung nhưng chưa đủ bằng chứng xác định cùng tài sản; ảnh có thể là ảnh dự án hoặc minh họa.']
        else:
            similar = _similar_listing(left, right, area_close=area_close, same_kind=same_kind,
                                       same_province=same_province, same_street=same_street)
            if similar is None:
                return None
            score, codes, reasons = similar
        if shared:
            codes.append('shared_image')
        if desc_match:
            codes.append('same_long_description')
        if phone_match:
            codes.append('same_contact_supporting_only')
    if geo is not None:
        reasons.append(f'Khoảng cách từ hai tọa độ được ghi chính xác: {geo:.0f} m (đường chim bay).')
    reasons.append('Giá không được dùng để xác định danh tính; điểm quy tắc không phải xác suất trùng.')
    return {'left_key': left['key'], 'right_key': right['key'], 'score': score, 'kind': kind,
            'codes': codes, 'reasons': reasons, 'distance_m': geo, 'physical_conflict': physical_conflict}


def _same_ward(left, right):
    lw = _norm(left['raw'].get('ward_code') or left['raw'].get('ward'))
    rw = _norm(right['raw'].get('ward_code') or right['raw'].get('ward'))
    return bool(lw and lw == rw)


def _similar_listing(left, right, *, area_close, same_kind, same_province, same_street):
    """Medium-confidence duplicate for listings without numbered address, photo or phone."""
    if not (same_province and same_kind and left['status'] and left['status'] == right['status']):
        return None
    if left['type'] == 'Căn hộ':
        # Units in one building share text, size and price; without a unit number this is
        # not evidence of the same apartment (the original rules handle numbered units).
        return None
    if not (same_street or _same_ward(left, right)):
        return None
    lp, rp = left.get('price'), right.get('price')
    la, ra = left.get('area'), right.get('area')
    if not all(type(v) in (int, float) and v > 0 for v in (lp, rp, la, ra)):
        return None
    size_close = abs(la - ra) / max(la, ra) <= .03
    price_close = abs(lp - rp) / max(lp, rp) <= .05
    if not (size_close and price_close and area_close):
        return None
    lf, rf = left['_facts'], right['_facts']
    title = _similarity(lf['title'], rf['title'])
    union = lf['words'] | rf['words']
    words = len(lf['words'] & rf['words']) / len(union) if union else 0.0
    same_text = bool(lf['description']) and lf['description'] == rf['description']
    # Brokers reuse title templates ("BÁN ĐẤT … DT 80M NGANG 5M") for different plots, so a
    # listing on another street needs near-identical wording, not just a similar title.
    named_streets_differ = bool(_street(left['street']) and _street(right['street']) and not same_street)
    if named_streets_differ and not same_text:
        return None
    title_needed, words_needed = (.6, .8) if same_street else (.85, .9)
    if not (same_text or title >= title_needed or words >= words_needed):
        return None
    # Facts stated in the two descriptions: a different plot size, floor count, access or
    # house number means two different properties, however similar the wording.
    conflicts, agreements = _text_fact_comparison(lf, rf)
    if conflicts:
        return None
    reasons = ['Cùng khu vực, cùng loại; diện tích lệch dưới 3% và giá lệch dưới 5%.']
    if same_text:
        reasons.append('Mô tả giống hệt nhau.')
    elif title >= .6:
        reasons.append(f'Tiêu đề giống nhau khoảng {title * 100:.0f}%.')
    else:
        reasons.append(f'Mô tả trùng khoảng {words * 100:.0f}% từ ngữ.')
    codes = ['similar_listing_same_area']
    if agreements:
        codes.append('matching_description_facts')
        reasons.append('Dữ kiện rút từ mô tả trùng khớp: ' + '; '.join(agreements) + '.')
    score = (.8 if same_text else .7) + min(.1, .05 * len(agreements))
    return round(score, 2), codes, reasons


def _conflict(code, field, members, values, message, *, severity='medium', critical=True, resolution=None):
    return {'code': code, 'field': field, 'severity': severity, 'member_keys': list(members),
            'values': _json(values), 'message': message, 'training_critical': critical,
            'resolution': resolution or 'Đối chiếu hồ sơ/bằng chứng độc lập trước khi chỉnh dữ liệu; không tự ghi đè.'}


def _gap(a, b):
    return abs(a - b) / max(a, b) if a and b else None


def _advertised_prices(text):
    # Explicit Vietnamese units only; a number without units is never guessed.
    folded = str(text or '').casefold()
    values = []
    for match in re.finditer(r'(?<![\w.,])(\d+(?:[.,]\d{1,3})?)\s*(tỷ|ty|triệu|trieu)(?!\w)', folded):
        suffix = folded[match.end():match.end() + 18]
        if re.match(r'\s*(?:/\s*m|m[²2]|/\s*tháng|/\s*thang|/\s*ngày|/\s*ngay)', suffix):
            continue
        number = float(match[1].replace(',', '.')) * (1e9 if match[2] in {'tỷ', 'ty'} else 1e6)
        if math.isfinite(number) and number > 0:
            values.append(number)
    return values


def _internal_conflicts(record, now):
    raw, key = record['raw'], record['key']
    conflicts = []
    for field, aliases in (('price', ('price', 'price_vnd')), ('area', ('area', 'area_m2'))):
        values = {name: _number(raw.get(name)) for name in aliases if name in raw and raw[name] not in ('', None)}
        if len(values) > 1 and (None in values.values() or len(set(values.values())) > 1):
            conflicts.append(_conflict('internal_' + field + '_aliases', field, [key], {key: values},
                f'Các trường {field} trong cùng tin không thống nhất.', severity='high'))
    if record['price']:
        for field in ('title', 'description'):
            advertised = _advertised_prices(raw.get(field))
            if advertised and all(_gap(price, record['price']) > .05 for price in advertised):
                conflicts.append(_conflict('advertised_price_mismatch', field, [key],
                    {key: {'structured_price': record['price'], 'text_prices': advertised[:5]}},
                    'Giá có đơn vị rõ trong tiêu đề/mô tả khác trường giá. Có thể là giá cũ hoặc thông tin quảng cáo; cần xác minh.', severity='high'))
    stamp = _time(record.get('observed_at'))
    if stamp and stamp > now:
        conflicts.append(_conflict('future_observation', 'observed_at', [key], {key: record['observed_at']},
                                   'Ngày quan sát nằm trong tương lai; không dùng làm bằng chứng cập nhật.'))
    for field in ('bedroom_count', 'bathroom_count', 'floor_count'):
        value = raw.get(field)
        if value is not None and (_number(value, positive=False) is None or _number(value, positive=False) < 0):
            conflicts.append(_conflict('invalid_property_attribute', field, [key], {key: value},
                                       'Thuộc tính cấu trúc không hợp lệ.'))
    return conflicts


def _pair_conflicts(left, right, pair, now):
    result, keys = [], [left['key'], right['key']]
    lf, rf = left['_facts'], right['_facts']
    def add(code, field, a, b, text, **kwargs):
        result.append(_conflict(code, field, keys, {keys[0]: a, keys[1]: b}, text, **kwargs))
    sale_compatible = bool(left['status'] and left['status'] == right['status'] and
        (left['status'] != 'Cho thuê' or left['rental_period'] and left['rental_period'] == right['rental_period']))
    if left['status'] != right['status'] or left['status'] == 'Cho thuê' and left['rental_period'] != right['rental_period']:
        add('transaction_or_period_difference', 'rental_period', left['status'] + ':' + str(left['rental_period']) if left['status'] else None,
            right['status'] + ':' + str(right['rental_period']) if right['status'] else None,
            'Nhu cầu hoặc chu kỳ giá khác nhau; không so trực tiếp đơn giá và không gộp target huấn luyện.', critical=True)
    if sale_compatible and left['price'] and right['price'] and _gap(left['price'], right['price']) > .005:
        stamps = [_time(left['observed_at']), _time(right['observed_at'])]
        same_publisher = bool(lf['publisher'] and lf['publisher'] == rf['publisher'])
        chronological = all(stamps) and abs((stamps[0] - stamps[1]).total_seconds()) >= 86400 and max(stamps) <= now
        possible_update = chronological and same_publisher
        add('possible_price_update' if possible_update else 'price_difference', 'price', left['price'], right['price'],
            'Cùng người đăng, giá quan sát ở các thời điểm khác nhau; có thể là cập nhật hợp lệ, chưa xác nhận giá hiện hành.' if possible_update else
            'Các tin đang ghi mức giá khác nhau; khác giá không chứng minh tin sai hay người đăng gian lận.',
            severity='info' if possible_update else 'high' if _gap(left['price'], right['price']) > .2 else 'medium', critical=True)
        if lf['area_basis'] == rf['area_basis'] and left['unit_price'] and right['unit_price']:
            add('unit_price_difference', 'unit_price', left['unit_price'], right['unit_price'],
                'Đơn giá/m² khác nhau trên cùng cơ sở diện tích và kỳ giá; cần xác minh target đang áp dụng.', severity='info' if possible_update else 'medium')
    if left['area'] and right['area'] and _gap(left['area'], right['area']) > .005:
        if {lf['area_basis'], rf['area_basis']} == {'land', 'floor'}:
            add('different_area_basis', 'area_basis', lf['area_basis'], rf['area_basis'],
                'Một tin dùng diện tích đất, tin còn lại dùng diện tích sàn/sử dụng; chưa coi là mâu thuẫn số đo.', severity='info', critical=False)
        else:
            add('area_difference', 'area', left['area'], right['area'],
                'Diện tích không thống nhất hoặc chưa rõ cùng cơ sở đo; cần đối chiếu hồ sơ.', severity='high')
    for field, aliases in (('bedrooms', ('bedroom_count', 'bedrooms')), ('bathrooms', ('bathroom_count', 'bathrooms')),
                           ('floors', ('floor_count', 'floors')), ('floor', ('floor',)),
                           ('orientation', ('orientation', 'direction')), ('legal', ('legal_status', 'legal')),
                           ('furnishing', ('furnishing', 'furniture')), ('access_type', ('access_type',))):
        a = next((left['raw'].get(alias) for alias in aliases if left['raw'].get(alias) not in ('', None)), None)
        b = next((right['raw'].get(alias) for alias in aliases if right['raw'].get(alias) not in ('', None)), None)
        if a is not None and b is not None and _norm(a) != _norm(b):
            add('attribute_difference', field, a, b, f'Thuộc tính {field} khác nhau giữa các tin; cần xác minh.')
    if left['type'] and right['type'] and left['type'] != right['type']:
        add('property_type_difference', 'type', left['type'], right['type'], 'Loại bất động sản không thống nhất.', severity='high')
    if lf['publisher'] and rf['publisher'] and lf['publisher'] != rf['publisher']:
        add('multiple_publishers', 'publisher_key', 'publisher:' + _digest(lf['publisher'])[:16], 'publisher:' + _digest(rf['publisher'])[:16],
            'Tài sản có thể được nhiều tài khoản hoặc môi giới đăng. Đây không phải bằng chứng gian lận hay xác nhận quyền sở hữu.', severity='info', critical=False)
    if lf['phone'] and rf['phone'] and lf['phone'] != rf['phone']:
        add('different_contacts', 'contact', 'Có liên hệ A', 'Có liên hệ B',
            'Thông tin liên hệ khác nhau; cần xác nhận vai trò/liên hệ hiện hành, không suy ra chủ sở hữu.', severity='info', critical=False)
    if pair['physical_conflict']:
        blurred = lf['blurred'] or rf['blurred']
        add('location_or_identity_conflict', 'address', left['address'], right['address'],
            'Địa chỉ có dấu hiệu làm mờ; cần kiểm tra trong phạm vi riêng tư, không kết luận mâu thuẫn vị trí.' if blurred else
            'Địa chỉ, số nhà/mã căn/tòa hoặc tọa độ chính xác không tương thích với bằng chứng dùng chung.', severity='info' if blurred else 'high', critical=not blurred)
    if pair['kind'] == 'evidence_reuse':
        add('image_reuse_uncertain_identity', 'images', len(lf['images']), len(rf['images']),
            'Ảnh nguồn/mã băm xuất hiện ở nhiều tin; có thể là ảnh minh họa/dự án. Cần xác minh ảnh thực tế và danh tính tài sản.', severity='high')
    return result


def _quality(record, now):
    raw, facts = record['raw'], record['_facts']
    conflicts = _internal_conflicts(record, now)
    present = [bool(record['title']), bool(record['type']), bool(record['status']), bool(record['price']),
               bool(record['area']), bool(record['address'] or record['province']), bool(record['street']),
               bool(facts['house'] or facts['unit']), bool(raw.get('description')), bool(facts['publisher']),
               bool(facts['phone']), bool(record['url']), bool(record['observed_at']), bool(facts['images'])]
    completeness = round(50 * sum(present) / len(present), 2)
    consistency = max(0, 30 - 10 * len(conflicts))
    stamp = _time(record['observed_at'])
    age = (now - stamp).total_seconds() / 86400 if stamp else None
    freshness = 15 if age is not None and 0 <= age <= 30 else 8 if age is not None and 30 < age <= 90 else 2 if age is not None and age > 90 else 0
    image = 5 if facts['images'] else 0
    reasons = ['Điểm phản ánh độ đầy đủ/nhất quán/cập nhật, không chứng minh nội dung hay giá là đúng.',
               'Nguồn, người đăng và quyền sở hữu chưa có bằng chứng xác minh độc lập trong phép chấm điểm này.']
    if stamp is None:
        reasons.append('Thiếu ngày quan sát hợp lệ; không chấm điểm cập nhật.')
    if facts['images']:
        reasons.append('Có tham chiếu ảnh/mã băm hợp lệ về cấu trúc; chưa xác nhận ảnh thực tế của tài sản.')
    return {'listing_key': record['key'], 'listing_fingerprint': facts['fingerprint'],
            'score': round(completeness + consistency + freshness + image, 2),
            'components': {'completeness': completeness, 'consistency': consistency, 'freshness': freshness, 'image_evidence': image},
            'formula': 'completeness 0–50 + consistency max(0,30−10×internal_conflicts) + freshness 0/2/8/15 + image_reference 0/5',
            'component_maxima': {'completeness': 50, 'consistency': 30, 'freshness': 15, 'image_evidence': 5},
            'verification_status': 'insufficient_evidence', 'source_reliability': 'unknown',
            'reasons': reasons, 'conflicts': conflicts}


def _base_disposition(record, quality):
    reasons = []
    for field in ('price', 'area', 'type', 'status'):
        if not record.get(field):
            reasons.append('missing_or_invalid_' + field)
    if record['status'] == 'Cho thuê' and not record['rental_period']:
        reasons.append('missing_rental_period')
    if record['_facts']['synthetic']:
        reasons.append('synthetic_or_demo')
    if record['raw'].get('training_excluded') is True or record['raw'].get('validation_errors'):
        reasons.append('upstream_training_exclusion')
    if any(conflict['training_critical'] for conflict in quality['conflicts']):
        reasons.append('critical_internal_conflict')
    return {'listing_fingerprint': record['_facts']['fingerprint'], 'eligible': not reasons,
            'base_eligible': not reasons, 'base_reason_codes': list(reasons),
            'reason_codes': reasons, 'group_id': None, 'group_ids': [], 'canonical_key': None,
            'eligibility_scope': 'integrity_gate_only_not_source_verification'}


def _group(records, edges, quality, now, *, kind='duplicate_candidate'):
    keys = sorted(item['key'] for item in records)
    conflicts = [conflict for key in keys for conflict in quality[key]['conflicts']]
    by_key = {record['key']: record for record in records}
    for pair in edges:
        conflicts.extend(_pair_conflicts(by_key[pair['left_key']], by_key[pair['right_key']], pair, now))
    unique = {_digest(conflict): conflict for conflict in conflicts}
    conflicts = list(unique.values())
    group_id = 'DG' + _digest([kind, keys])[:24]
    scores = sorted(((quality[key]['score'], key) for key in keys), reverse=True)
    unique_best = len(scores) > 1 and scores[0][0] - scores[1][0] >= 5
    enough_identity = kind == 'duplicate_candidate' and all(edge['score'] >= .85 for edge in edges)
    critical = any(conflict['training_critical'] for conflict in conflicts)
    candidate = scores[0][1] if unique_best and enough_identity and not critical else None
    recommendation = {'action': 'KEEP_CANONICAL' if candidate else 'NEEDS_MANUAL_REVIEW',
        'canonical_key': candidate, 'reference_keys': [key for key in keys if key != candidate] if candidate else [],
        'manual_review_keys': keys if not candidate or critical else [], 'exclude_from_training': True,
        'reason_codes': ['provisional_quality_rank'] if candidate else ['critical_conflict' if critical else 'insufficient_identity_or_quality_tie'],
        'reasons': ['Đề xuất bản đại diện tạm thời vì điểm chất lượng cao hơn ít nhất 5 điểm và chưa phát hiện mâu thuẫn trọng yếu; không xác nhận tin là đúng.'] if candidate else
                   ['Chưa đủ căn cứ chọn một tin đại diện; cần admin đối chiếu bằng chứng, đặc biệt target giá và danh tính tài sản.'],
        'next_steps': ['Kiểm tra hồ sơ tài sản, đơn vị và giá đang áp dụng.',
                       'Giữ bản gốc; chỉ liên kết hoặc cập nhật sau khi admin xác minh.',
                       'Giữ nhóm ngoài dữ liệu huấn luyện cho đến khi xử lý mâu thuẫn và chọn đúng một bản đại diện.']}
    minimum = min(edge['score'] for edge in edges)
    group = {'group_id': group_id, 'kind': kind, 'member_keys': keys,
             'members': [_projection(by_key[key]) for key in keys], 'evidence': edges, 'conflicts': conflicts,
             'duplicate_confidence': {'score': minimum, 'level': 'high' if minimum >= .9 else 'medium' if minimum >= .75 else 'low',
                                      'interpretation': 'rule_score_not_probability'},
             'recommendation': recommendation, 'status': 'pending', 'detected_at': now.isoformat(),
             'algorithm_version': ALGORITHM_VERSION, 'policy_version': POLICY_VERSION}
    if kind == 'unresolved_bridge':
        group['recommendation']['reasons'].insert(0, 'Cặp này liên kết các nhóm chưa nhất quán toàn bộ; A giống B và B giống C không chứng minh A giống C.')
    group['fingerprint'] = _digest({**{key: value for key, value in group.items() if key not in {'detected_at', 'status'}},
                                    'quality': {key: quality[key] for key in keys}})
    return group


def _comparable(left, right):
    """Two listings in different provinces cannot be the same property unless they share a URL."""
    lp, rp = _province(left['province']), _province(right['province'])
    return not (lp and rp and lp != rp) or bool(left['url'] and left['url'] == right['url'])


def _positive(value):
    return type(value) in (int, float) and value > 0


def _blocking_keys(record):
    """Every piece of evidence ``_pair`` can match on becomes a block key.

    ``_pair`` returns a result only for pairs that share a URL, an image, a numbered
    address in one province, an identical long description, a phone plus precise
    coordinates, or (``_similar_listing``) a street/ward with the same kind and status.
    Comparing only listings that share one of these keys therefore gives the same
    groups as comparing every pair, without the all-pairs cost.
    """
    facts = record['_facts']
    province = _province(record['province'])
    keys = []
    if record['url']:
        keys.append(('url', record['url']))
    keys += [('image', value) for value in sorted(facts['images'])]
    if facts['house'] and province:
        keys.append(('house', province, facts['house']))
    if len(facts['description']) >= 80:
        keys.append(('text', facts['description']))
    if facts['phone'] and facts['precise']:
        keys.append(('phone', facts['phone']))
    if (province and record['type'] and record['type'] != 'Căn hộ' and record['status']
            and _positive(record.get('price')) and _positive(record.get('area'))):
        base = (province, record['type'], record['status'])
        if street := _street(record['street']):
            keys.append(('street', *base, street))
        if ward := _norm(record['raw'].get('ward_code') or record['raw'].get('ward')):
            keys.append(('ward', *base, ward))
    return keys


def _area_window(members):
    """Pairs whose areas differ by at most 3 % (the ``_similar_listing`` size rule)."""
    members = sorted(members, key=lambda record: record['area'])
    for index, left in enumerate(members):
        for position in range(index + 1, len(members)):
            right = members[position]
            if abs(left['area'] - right['area']) / max(left['area'], right['area']) > .03:
                break
            yield left, right


def _candidate_pairs(listings):
    """Pairs worth comparing: those sharing at least one block key (see ``_blocking_keys``)."""
    blocks = {}
    for record in listings:
        for key in _blocking_keys(record):
            blocks.setdefault(key, []).append(record)
    seen = set()
    for key, members in blocks.items():
        if len(members) < 2:
            continue
        pairs = _area_window(members) if key[0] in {'street', 'ward'} else combinations(members, 2)
        yield from _new_pairs(((left, right) for left, right in pairs if _comparable(left, right)), seen)


def _new_pairs(pairs, seen):
    for left, right in pairs:
        key = tuple(sorted((left['key'], right['key'])))
        if key not in seen:
            seen.add(key)
            yield (left, right) if left['key'] <= right['key'] else (right, left)


def scan_integrity(records, *, now=None):
    """Analyze a bounded snapshot without modifying records or accepting decisions."""
    moment = _moment(now)
    listings, diagnostics = _normalize_records(records)
    quality = {record['key']: _quality(record, moment) for record in listings}
    training = {record['key']: _base_disposition(record, quality[record['key']]) for record in listings}
    by_key = {record['key']: record for record in listings}
    edges, reused = {}, []
    for left, right in _candidate_pairs(listings):
        if left['_facts']['synthetic'] or right['_facts']['synthetic']:
            continue
        if pair := _pair(left, right):
            if pair['kind'] == 'duplicate_candidate':
                edges[tuple(sorted((left['key'], right['key'])))] = pair
            else:
                reused.append(pair)
    # Deterministic complete-link clusters: each member must match every other
    # member. Remaining bridge evidence is retained as separate review groups.
    neighbours = {}
    for left_key, right_key in edges:
        neighbours.setdefault(left_key, set()).add(right_key)
        neighbours.setdefault(right_key, set()).add(left_key)
    assigned, clusters, included = set(), [], set()
    for key in sorted(by_key):
        if key in assigned:
            continue
        cluster = [key]
        candidates = sorted(candidate for candidate in neighbours.get(key, ()) if candidate not in assigned)
        for candidate in candidates:
            if all(tuple(sorted((member, candidate))) in edges for member in cluster):
                cluster.append(candidate)
        if len(cluster) > 1:
            assigned.update(cluster)
            cluster_edges = [edges[tuple(sorted(pair))] for pair in combinations(cluster, 2)]
            included.update(tuple(sorted((edge['left_key'], edge['right_key']))) for edge in cluster_edges)
            clusters.append(_group([by_key[item] for item in cluster], cluster_edges, quality, moment))
    for pair_key, pair in sorted(edges.items()):
        if pair_key not in included:
            clusters.append(_group([by_key[item] for item in pair_key], [pair], quality, moment, kind='unresolved_bridge'))
    for pair in reused:
        clusters.append(_group([by_key[pair['left_key']], by_key[pair['right_key']]], [pair], quality, moment, kind='evidence_reuse'))
    groups_truncated = len(clusters) > MAX_GROUPS
    clusters = sorted(clusters, key=lambda group: group['group_id'])[:MAX_GROUPS]
    for group in clusters:
        for key in group['member_keys']:
            disposition = training[key]
            disposition['eligible'] = False
            disposition['reason_codes'] = sorted(set(disposition['reason_codes'] + ['unresolved_integrity_group']))
            disposition['group_ids'].append(group['group_id'])
            disposition['group_id'] = disposition['group_id'] or group['group_id']
            disposition['canonical_key'] = group['recommendation']['canonical_key']
    partial = diagnostics['truncated'] or groups_truncated
    if partial:
        for disposition in training.values():
            disposition['eligible'] = False
            disposition['reason_codes'] = sorted(set(disposition['reason_codes'] + ['partial_scan_requires_review']))
    snapshot = _digest([ALGORITHM_VERSION, POLICY_VERSION,
                       [(record['key'], record['_facts']['fingerprint']) for record in listings], diagnostics])
    return {'algorithm_version': ALGORITHM_VERSION, 'policy_version': POLICY_VERSION,
            'snapshot_fingerprint': snapshot, 'generated_at': moment.isoformat(), 'groups': clusters,
            'listing_quality': quality, 'training_dispositions': training,
            'summary': {'analyzed_count': len(listings), 'suspected_listing_count': len({key for group in clusters for key in group['member_keys']}),
                'group_count': len(clusters), 'conflict_group_count': sum(bool(group['conflicts']) for group in clusters),
                'pending_group_count': len(clusters), 'resolved_group_count': 0,
                'internal_conflict_listing_count': sum(bool(item['conflicts']) for item in quality.values()),
                'training_eligible_count': sum(item['eligible'] for item in training.values()),
                'invalid_listing_count': diagnostics['invalid_count'], 'total_candidate_pairs': len(edges) + len(reused)},
            'diagnostics': {**diagnostics, 'groups_truncated': groups_truncated}, 'truncated': partial,
            'limitations': ['Điểm tương tự và chất lượng là điểm quy tắc giải thích được, không phải xác suất hay xác minh sự thật.',
                'Không tự xác nhận chủ sở hữu, kết luận gian lận, sửa giá/diện tích, ẩn tin hoặc xóa dữ liệu.',
                'Tham chiếu ảnh chưa được tải về hay kiểm chứng là ảnh thực tế; ảnh dự án/minh họa có nhãn không dùng để ghép danh tính.',
                'Giá đang xét là giá chào; các thời điểm khác nhau có thể là cập nhật hợp lệ, cần xác minh trước khi dùng làm target.',
                'Đủ điều kiện qua integrity gate không thay thế điều kiện nguồn, ngày, provenance và kiểm định dữ liệu ML.']}
