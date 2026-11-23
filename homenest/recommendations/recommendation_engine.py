"""Deterministic, explainable property matching without location guesses."""

from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from itertools import islice
import math
import re
import unicodedata

from homenest.listings.listing_review import TYPE_LABELS
from homenest.recommendations.recommendation_preferences import PROPERTY_TYPES, normalize_recommendation_preferences
from homenest.listings.publication_visibility import is_public_listing


MAX_RECORDS = 10000
LOCAL_TIME = timezone(timedelta(hours=7))
_TYPES = {**TYPE_LABELS, 'khac': 'Khác', 'other': 'Khác'}
_CITY_ALIASES = {
    'hcm': 'ho chi minh', 'tp hcm': 'ho chi minh', 'tphcm': 'ho chi minh',
    'ho chi minh city': 'ho chi minh', 'saigon': 'ho chi minh', 'sai gon': 'ho chi minh',
    'sg': 'ho chi minh', 'hanoi': 'ha noi', 'hn': 'ha noi', 'ha noi city': 'ha noi',
    'danang': 'da nang', 'da nang city': 'da nang',
}
_VN_CITIES = {'ho chi minh', 'ha noi', 'da nang'}
# Recognize source address names, including older province labels still present
# in listings. This is a text vocabulary, not an administrative-boundary model.
_VN_PLACES = _VN_CITIES | set('''an giang;ba ria vung tau;bac giang;bac kan;bac lieu;bac ninh;
ben tre;binh dinh;binh duong;binh phuoc;binh thuan;ca mau;can tho;cao bang;dak lak;
dak nong;dien bien;dong nai;dong thap;gia lai;ha giang;ha nam;ha tinh;hai duong;
hai phong;hau giang;hoa binh;hung yen;khanh hoa;kien giang;kon tum;lai chau;lam dong;
lang son;lao cai;long an;nam dinh;nghe an;ninh binh;ninh thuan;phu tho;phu yen;
quang binh;quang nam;quang ngai;quang ninh;quang tri;soc trang;son la;tay ninh;
thai binh;thai nguyen;thanh hoa;thua thien hue;hue;tien giang;tra vinh;tuyen quang;
vinh long;vinh phuc;yen bai'''.replace('\n', '').split(';'))
_CLOSED = {'closed', 'hidden', 'removed', 'deleted', 'archived', 'inactive', 'sold',
           'rented', 'unavailable', 'draft', 'pending', 'rejected', 'private',
           'da ban', 'da cho thue', 'da xoa', 'da an', 'ngung hien thi', 'an'}


def _text(value):
    return ' '.join(value.split()) if isinstance(value, str) else ''


def _norm(value):
    value = unicodedata.normalize('NFKD', _text(value).casefold().replace('đ', 'd'))
    return re.sub(r'[^a-z0-9]+', ' ', ''.join(char for char in value if not unicodedata.combining(char))).strip()


def _city(value):
    value = _norm(value)
    value = re.sub(r'^(?:thanh pho|tinh|tp|province|city)\s+', '', value)
    return _CITY_ALIASES.get(value, value)


def _district(value):
    value = _norm(value)
    return re.sub(r'^(?:quan|huyen|district|thi xa|thanh pho|tx|tp|q)(?=\s|[0-9])\s*', '', value)


def _country(value):
    value = _norm(value)
    return {'vn': 'vietnam', 'vnm': 'vietnam', 'viet nam': 'vietnam',
            'us': 'usa', 'united states': 'usa', 'united states of america': 'usa'}.get(value, value)


def _parts(value):
    parts = [part.strip() for part in _text(value).split(',') if part.strip()]
    if parts and _country(parts[-1]) == 'vietnam':
        parts.pop()
    return parts


def _possible_city(value):
    value = _norm(value)
    if re.match(r'^(?:quan|huyen|district|phuong|ward|q)(?=\s|[0-9])', value):
        return ''
    return _city(value)


def _address_city(value, known_city=''):
    candidate = _possible_city(value)
    definite = (candidate in _VN_PLACES or candidate == known_city
                or re.match(r'^(?:thanh pho|tinh|tp|province|city)\s+', _norm(value)))
    return candidate if candidate and definite else ''


def _locality(record):
    explicit = [_city(record.get(field)) for field in ('province', 'province_slug', 'city') if _text(record.get(field))]
    pieces = _parts(record.get('location')) or _parts(record.get('address') or record.get('address_raw'))
    derived = _possible_city(pieces[-1]) if pieces else ''
    if explicit and derived and _address_city(pieces[-1], explicit[0]):
        explicit.append(derived)
    city = explicit[0] if explicit else derived
    conflict = len(set(explicit)) > 1
    district = _district(record.get('district') or record.get('district_slug'))
    if not district and len(pieces) > 1:
        candidate = pieces[-2]
        if not re.match(r'^(?:[0-9]|duong\b|street\b|road\b|hem\b|ngo\b)', _norm(candidate)):
            district = _district(candidate)
    return city, district, conflict


def _number(value, *, zero=False):
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if math.isfinite(value) and (value >= 0 if zero else value > 0) else None


def _numeric_alias(record, *fields):
    values = [_number(record[field]) for field in fields if field in record and record[field] not in ('', None)]
    return values[0] if values and all(value is not None and value == values[0] for value in values) else None


def _point(record):
    for lat, lon in (('latitude', 'longitude'), ('lat', 'lng'), ('lat', 'lon')):
        a, b = record.get(lat), record.get(lon)
        if isinstance(a, bool) or isinstance(b, bool):
            continue
        try:
            a, b = float(a), float(b)
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(a) and math.isfinite(b) and -90 <= a <= 90 and -180 <= b <= 180:
            return a, b
    return None


def _distance(left, right):
    a, b, c, d = map(math.radians, (*left, *right))
    haversine = math.sin((c - a) / 2) ** 2 + math.cos(a) * math.cos(c) * math.sin((d - b) / 2) ** 2
    return 6371.0088 * 2 * math.asin(math.sqrt(min(1, max(0, haversine))))


def _time(value):
    try:
        moment = value if isinstance(value, datetime) else datetime.fromisoformat(_text(value).replace('Z', '+00:00'))
        return (moment.replace(tzinfo=LOCAL_TIME) if moment.tzinfo is None else moment).astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def _truth(value):
    if type(value) is bool:
        return value
    if type(value) in (int, float) and value in (0, 1):
        return bool(value)
    text = _norm(value)
    return True if text in ('true', 'yes', '1') else False if text in ('false', 'no', '0') else None


def _available(record):
    if not is_public_listing(record):
        return False
    if any(_truth(record.get(field)) is True for field in
           ('is_synthetic', 'is_deleted', 'deleted', 'is_hidden', 'hidden', 'removed',
            'closed', 'is_closed', 'is_removed', 'is_archived', 'archived')):
        return False
    if any(_truth(record.get(field)) is False for field in
           ('is_active', 'active', 'is_available', 'available', 'is_visible', 'visible')):
        return False
    if any(_norm(record.get(field)) in _CLOSED for field in
           ('status', 'listing_status', 'availability', 'publication_status', 'moderation_status', 'state', 'visibility')):
        return False
    return (_norm(record.get('source_type')) not in ('synthetic', 'stress agent', 'stress', 'test', 'demo')
            and _norm(record.get('generated_by')) != 'stress agent'
            and not _text(record.get('url')).casefold().startswith(('https://synthetic.invalid/', 'http://synthetic.invalid/')))


def _transaction(record):
    aliases = {'ban': 'sale', 'sell': 'sale', 'sale': 'sale',
               'cho thue': 'rent', 'rent': 'rent', 'rental': 'rent'}
    values = [aliases[value] for field in ('status', 'transaction_type', 'listing_type')
              if (value := _norm(record.get(field))) in aliases]
    return values[0] if values and len(set(values)) == 1 else None


def _rental_note(record):
    period = record.get('rental_period') or record.get('rent_period') or record.get('price_period')
    if period:
        return '' if _norm(period) in ('month', 'monthly', 'thang') else None
    source = _norm(record.get('_review_source') or record.get('source'))
    return ('Tin thuê nội bộ chưa ghi kỳ giá; tạm dùng giá theo tháng, cần xác minh.'
            if source in ('', 'catalog', 'homenest', 'internal') else None)


def _empty_insights():
    return {'listing_count': 0, 'exact_location_count': 0, 'area_only_count': 0,
            'transactions': [], 'property_types': []}


def _median(values):
    ordered = sorted(values)
    middle = len(ordered) // 2
    # All inputs are finite positive values. This midpoint avoids overflowing
    # when two valid large values are summed by a conventional median.
    return ordered[middle] if len(ordered) % 2 else (
        ordered[middle - 1] + (ordered[middle] - ordered[middle - 1]) / 2)


def _catalog_insights(items):
    """Describe only the matching catalog sample, never the whole market.

    The input contains every eligible candidate, including cards beyond the
    display limit. Sale totals and monthly rents always remain separate.
    """
    result = _empty_insights()
    result['listing_count'] = len(items)
    result['exact_location_count'] = sum(item['location_basis'] == 'exact' for item in items)
    result['area_only_count'] = len(items) - result['exact_location_count']
    groups = {'sale': [], 'rent': []}
    unverified_rent_periods = {'sale': 0, 'rent': 0}
    kinds = dict.fromkeys(PROPERTY_TYPES, 0)
    for item in items:
        record = item['property']
        transaction = _transaction(record)
        price = _numeric_alias(record, 'price_vnd', 'price')
        area = _numeric_alias(record, 'area_m2', 'area')
        kind = _TYPES[_norm(record.get('property_type') or record.get('type'))]
        groups[transaction].append((price, area))
        if transaction == 'rent' and _rental_note(record):
            unverified_rent_periods['rent'] += 1
        kinds[kind] += 1
    for transaction, values in groups.items():
        if not values:
            continue
        prices, areas = zip(*values)
        result['transactions'].append({
            'transaction': transaction, 'listing_count': len(values),
            'price_min_vnd': min(prices), 'price_max_vnd': max(prices),
            'price_median_vnd': _median(prices), 'area_median_m2': _median(areas),
            'price_period': 'total' if transaction == 'sale' else 'month',
            'unverified_rent_period_count': unverified_rent_periods[transaction],
        })
    result['property_types'] = [{'label': kind, 'count': count} for kind, count in kinds.items() if count]
    return result


def recommend_properties(records, profile, *, viewer_id=None, limit=6, now=None):
    """Match hard preferences, then rank location, distance, freshness and ID.

    Text matches have no calculated distance and never outrank verified points.
    A rule score explains ordering; it is not a probability or a valuation.
    """
    profile = profile if isinstance(profile, Mapping) else {}
    context = {'transaction': 'all', 'transaction_label': 'Mua và thuê', 'location_label': '',
               'location_basis': 'missing', 'radius_km': 10.0, 'missing_fields': [], 'notes': [],
               'score_label': 'Điểm phù hợp theo quy tắc, không phải xác suất'}
    result = {'items': [], 'context': context, 'eligible_count': 0, 'scanned_count': 0,
              'excluded_count': 0, 'truncated': False, 'empty_reasons': [], 'insights': _empty_insights()}
    try:
        prefs = normalize_recommendation_preferences(profile.get('recommendation_preferences'))
    except (TypeError, ValueError) as error:
        context['missing_fields'] = ['recommendation_preferences']
        context['notes'] = ['Tùy chọn gợi ý chưa hợp lệ. Vui lòng cập nhật lại hồ sơ.']
        result['empty_reasons'] = [str(error)]
        return result
    context['radius_km'] = prefs['radius_km']
    purpose = _norm(profile.get('purpose'))
    transaction = prefs['transaction']
    if transaction == 'auto':
        transaction = 'sale' if purpose in ('buy', 'invest', 'sell') else 'rent' if purpose in ('rent', 'lease') else 'all'
        if transaction == 'all':
            context['missing_fields'].append('transaction' if purpose == 'research' else 'purpose')
            context['notes'].append('Chưa chọn riêng nhu cầu mua hoặc thuê; gợi ý có thể gồm cả hai nhóm giá.')
    context.update(transaction=transaction,
                   transaction_label={'sale': 'Mua / bán', 'rent': 'Thuê theo tháng', 'all': 'Mua và thuê'}[transaction])
    comparison = prefs['transaction'] == 'auto' and purpose in ('sell', 'lease')
    if comparison:
        context['transaction_label'] = 'Tin bán tham khảo' if purpose == 'sell' else 'Tin cho thuê tham khảo'
        context['notes'].append('Bạn đang đăng bán; các tin gần đây giúp tham khảo thị trường khu vực.' if purpose == 'sell'
                                else 'Bạn đang đăng cho thuê; các tin tương tự giúp tham khảo thị trường khu vực.')
    point = _point(prefs)
    city = _city(profile.get('city'))
    address_parts = _parts(prefs['address'])
    address_city = _address_city(address_parts[-1], city) if address_parts else ''
    if city and address_city and city != address_city:
        result['empty_reasons'] = ['Tỉnh/thành trong địa chỉ khác hồ sơ. Hãy cập nhật thống nhất trước khi nhận gợi ý.']
        return result
    city = city or address_city
    district = _district(prefs['district'])
    country = _country(profile.get('country')) or ('vietnam' if city in _VN_PLACES else '')
    if not point and not city:
        context['missing_fields'].append('location')
        result['empty_reasons'] = ['Bổ sung tỉnh/thành hoặc chọn vị trí có tọa độ trong hồ sơ để nhận gợi ý theo khu vực.']
        return result
    basis = 'exact' if point else 'district' if district else 'city'
    context.update(location_basis=basis,
                   location_label=prefs['address'] or ', '.join(filter(None, (prefs['district'], _text(profile.get('city'))))))
    if not context['location_label']:
        context['location_label'] = 'Vị trí bạn đã chọn'
    if not point:
        context['notes'].append('Đối chiếu theo khu vực; chưa có tọa độ nên không tính khoảng cách hay khẳng định tin nằm trong bán kính.')
    if transaction == 'all' and (prefs['budget_min'] is not None or prefs['budget_max'] is not None):
        context['notes'].append('Cùng giới hạn ngân sách được áp dụng riêng cho tổng giá mua và giá thuê mỗi tháng; hãy chọn một nhu cầu để so sánh rõ hơn.')
    moment = _time(now) if now is not None else datetime.now(timezone.utc)
    moment = moment or datetime.now(timezone.utc)
    limit = min(100, max(0, limit)) if type(limit) is int else 6
    candidates, seen, conflicts = {}, {}, set()
    try:
        iterator = iter(records)
    except TypeError:
        result['empty_reasons'] = ['Danh mục tin đăng chưa sẵn sàng.']
        return result
    for raw in islice(iterator, MAX_RECORDS + 1):
        if result['scanned_count'] >= MAX_RECORDS:
            result['truncated'] = True
            context['notes'].append('Danh mục vượt giới hạn xử lý; kết quả chỉ dùng phần dữ liệu đã quét.')
            break
        result['scanned_count'] += 1
        if not isinstance(raw, Mapping):
            continue
        identifier = raw.get('id')
        if type(identifier) not in (str, int) or not str(identifier).strip():
            continue
        key = str(identifier)
        if key in conflicts:
            continue
        if key in seen:
            if raw != seen[key]:
                conflicts.add(key)
                candidates.pop(key, None)
            continue
        seen[key] = raw
        if not _available(raw) or (viewer_id is not None and str(raw.get('user_id') or '') == str(viewer_id)):
            continue
        kind = _TYPES.get(_norm(raw.get('property_type') or raw.get('type')))
        item_transaction = _transaction(raw)
        price, area = _numeric_alias(raw, 'price_vnd', 'price'), _numeric_alias(raw, 'area_m2', 'area')
        if kind not in PROPERTY_TYPES or not price or not area or not item_transaction or (transaction != 'all' and item_transaction != transaction):
            continue
        if prefs['property_types'] and kind not in prefs['property_types']:
            continue
        if (prefs['budget_min'] is not None and price < prefs['budget_min']) or (prefs['budget_max'] is not None and price > prefs['budget_max']):
            continue
        rental_note = _rental_note(raw) if item_transaction == 'rent' else ''
        if rental_note is None:
            continue
        item_city, item_district, conflict = _locality(raw)
        item_country = _country(raw.get('country') or raw.get('country_code'))
        if conflict or (city and item_city and city != item_city) or (country and item_country and country != item_country):
            continue
        item_point = _point(raw)
        distance = _distance(point, item_point) if point and item_point else None
        reasons = []
        if distance is not None:
            if distance > prefs['radius_km'] + 1e-9:
                continue
            location_basis = 'exact'
            reasons.append(f'Cách vị trí bạn chọn khoảng {distance:.1f} km theo đường chim bay; trong bán kính {prefs["radius_km"]:g} km.')
        elif city and item_city == city and (not district or item_district == district):
            location_basis = 'district' if district else 'city'
            reasons.append('Cùng quận/huyện và tỉnh/thành bạn chọn; chưa có đủ tọa độ để tính khoảng cách.' if district
                           else 'Cùng tỉnh/thành trong hồ sơ; chưa có đủ tọa độ để tính khoảng cách.')
        else:
            continue
        reasons.append('Tin cùng nhu cầu để tham khảo thị trường trước khi đăng tin của bạn.' if comparison else
                       'Phù hợp nhu cầu mua / bán của bạn.' if transaction == 'sale' else
                       'Phù hợp nhu cầu thuê theo tháng của bạn.' if transaction == 'rent' else
                       ('Tin bán trong khu vực bạn chọn.' if item_transaction == 'sale' else 'Tin cho thuê theo tháng trong khu vực bạn chọn.'))
        if prefs['property_types']:
            reasons.append('Thuộc loại bất động sản bạn quan tâm: ' + kind + '.')
        if prefs['budget_min'] is not None or prefs['budget_max'] is not None:
            reasons.append('Giá chào nằm trong ngân sách bạn đặt.' + (' Giá thuê được đối chiếu theo tháng.' if item_transaction == 'rent' else ''))
        if rental_note:
            reasons.append(rental_note)
        stamp = next((_time(raw.get(field)) for field in ('created_at', 'posted_at', 'observed_at') if _time(raw.get(field))), None)
        if stamp and stamp > moment:
            stamp = None
        score = {'exact': 60, 'district': 50, 'city': 35}[location_basis]
        score += max(0, round(20 * (1 - distance / prefs['radius_km']))) if distance is not None else 0
        score += (8 if transaction != 'all' else 0) + (6 if prefs['property_types'] else 0)
        score += 6 if prefs['budget_min'] is not None or prefs['budget_max'] is not None else 0
        candidates[key] = {'property': dict(raw), 'distance_km': distance, 'location_basis': location_basis,
                           'match_score': min(100, score), 'reasons': reasons, '_stamp': stamp}
    items = list(candidates.values())
    items.sort(key=lambda item: ({'exact': 0, 'district': 1, 'city': 2}[item['location_basis']],
                                 item['distance_km'] if item['distance_km'] is not None else 0,
                                 -item['match_score'], -(item['_stamp'].toordinal() * 86400 + item['_stamp'].hour * 3600
                                 + item['_stamp'].minute * 60 + item['_stamp'].second) if item['_stamp'] else 0,
                                 str(item['property']['id'])))
    for item in items:
        item.pop('_stamp', None)
    result.update(items=items[:limit], eligible_count=len(items),
                  excluded_count=result['scanned_count'] - len(items), insights=_catalog_insights(items))
    if not items:
        result['empty_reasons'] = ['Chưa có tin phù hợp đồng thời với vị trí, nhu cầu và các bộ lọc của bạn. Không tự mở rộng sang khu vực khác.']
    return result
