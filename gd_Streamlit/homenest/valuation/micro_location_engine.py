"""Source-bound micro-location estimates without geographic price shortcuts.

Catalog asking prices support empirical cohorts. Distances, flood conditions
and access facts are never inferred from coordinates or a common street name.
"""

from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import importlib
import math
import re
import unicodedata

from homenest.publication.visibility import is_public_listing


LOCAL_TIME = timezone(timedelta(hours=7))
MIN_MICRO_SAMPLES = 3
MAX_CATALOG_ROWS = 10000
MAX_PUBLIC_SAMPLES = 20
MAX_SAMPLE_AGE_DAYS = 90
TYPE_VALUES = ('Căn hộ', 'Nhà phố', 'Đất nền', 'Biệt thự', 'Khác')
FEATURE_SPECS = {
    'access_type': {'label': 'Loại đường tiếp cận', 'type': 'choice', 'options': ['frontage', 'alley', 'internal_road']},
    'main_road_distance_m': {'label': 'Đường đi đến đường chính (m)', 'type': 'number', 'min': 0, 'max': 100000},
    'alley_width_m': {'label': 'Bề rộng nhỏ nhất của hẻm (m)', 'type': 'number', 'min': 0, 'max': 1000},
    'alley_depth_m': {'label': 'Độ sâu hẻm theo đường đi (m)', 'type': 'number', 'min': 0, 'max': 100000},
    'car_access': {'label': 'Ô tô tiếp cận', 'type': 'boolean'},
    'flood_risk': {'label': 'Thông tin nguy cơ ngập', 'type': 'choice', 'options': ['low', 'medium', 'high']},
    'elevation_m': {'label': 'Cao độ (m)', 'type': 'number', 'min': -1000, 'max': 10000},
    'amenity_distance_m': {'label': 'Khoảng cách đến tiện ích đã xác định (m)', 'type': 'number', 'min': 0, 'max': 100000},
    'terrain': {'label': 'Địa hình', 'type': 'choice', 'options': ['flat', 'slope', 'low_lying']},
    'road_surface': {'label': 'Bề mặt lối vào', 'type': 'choice', 'options': ['paved', 'unpaved']},
    'project_id': {'label': 'Dự án', 'type': 'text', 'max_length': 120},
    'building_id': {'label': 'Tòa nhà', 'type': 'text', 'max_length': 120},
    'floor': {'label': 'Tầng', 'type': 'integer', 'min': -10, 'max': 200},
    'orientation': {'label': 'Hướng căn hộ', 'type': 'choice', 'options': ['n', 'ne', 'e', 'se', 's', 'sw', 'w', 'nw']},
    'view': {'label': 'Hướng nhìn', 'type': 'choice', 'options': ['river', 'park', 'internal', 'city', 'other']},
    'noise_level': {'label': 'Mức tiếng ồn', 'type': 'choice', 'options': ['quiet', 'moderate', 'noisy']},
    'furnishing': {'label': 'Tình trạng nội thất', 'type': 'choice', 'options': ['none', 'basic', 'full']},
    'internal_amenity_distance_m': {'label': 'Khoảng cách tiện ích nội khu (m)', 'type': 'number', 'min': 0, 'max': 100000},
}
_APARTMENT_FIELDS = {'project_id', 'building_id', 'floor', 'orientation', 'view', 'furnishing', 'internal_amenity_distance_m'}
_ALIASES = {'main_road_distance_m': ('road_distance_m',), 'floor': ('floor_number',),
            'building_id': ('building', 'tower'), 'project_id': ('project',), 'orientation': ('direction',)}


def _norm(value):
    if not isinstance(value, str):
        return ''
    value = unicodedata.normalize('NFKD', value.casefold().replace('đ', 'd'))
    return ' '.join(''.join(char for char in value if not unicodedata.combining(char)).split())


def _place(value):
    value = _norm(value)
    for prefix in ('thanh pho ', 'tinh ', 'tp. ', 'tp '):
        if value.startswith(prefix):
            value = value[len(prefix):]
            break
    return {'tp.hcm': 'ho chi minh', 'tphcm': 'ho chi minh', 'hcm': 'ho chi minh', 'hanoi': 'ha noi'}.get(value, value)


def _number(value, *, positive=False):
    if type(value) not in (int, float):
        return None
    try:
        number = float(value)
        return number if math.isfinite(number) and (not positive or number > 0) else None
    except OverflowError:
        return None


def _stamp(value, *, require_timezone=False):
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if require_timezone and stamp.tzinfo is None:
            return None
        return stamp.replace(tzinfo=LOCAL_TIME).astimezone(timezone.utc) if stamp.tzinfo is None else stamp.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def normalize_micro_features(values):
    """Validate facts independently of browser controls and Pydantic models."""
    if not isinstance(values, Mapping) or set(values) - set(FEATURE_SPECS):
        raise ValueError('Thuộc tính vị trí vi mô có trường không được hỗ trợ.')
    result = {}
    for field, value in values.items():
        if value is None or value == '':
            result[field] = None
            continue
        spec = FEATURE_SPECS[field]
        label, kind = spec['label'], spec['type']
        if kind in {'number', 'integer'}:
            number = _number(value)
            if (number is None or not spec['min'] <= number <= spec['max']
                    or kind == 'integer' and type(value) is not int):
                raise ValueError(f'{label}: cần số hữu hạn trong khoảng {spec["min"]}–{spec["max"]}.')
            result[field] = int(number) if kind == 'integer' else number
        elif kind == 'boolean':
            if type(value) is not bool:
                raise ValueError(f'{label}: cần lựa chọn có/không hoặc chưa biết.')
            result[field] = value
        elif kind == 'choice':
            if not isinstance(value, str) or value not in spec['options']:
                raise ValueError(f'{label}: lựa chọn chưa hợp lệ.')
            result[field] = value
        else:
            if (not isinstance(value, str) or len(value) > spec['max_length']
                    or any(ord(char) < 32 or ord(char) == 127 for char in value)):
                raise ValueError(f'{label}: văn bản chưa hợp lệ.')
            result[field] = ' '.join(value.split()) or None
    return result


def _verified_entry(entry, moment):
    verified_at = _stamp(entry.get('verified_at'), require_timezone=True)
    source = entry.get('source')
    source = source if isinstance(source, Mapping) else {}
    observed_at = _stamp(source.get('observed_at'), require_timezone=True)
    return bool(
        entry.get('provenance', entry.get('status')) == 'verified'
        and isinstance(entry.get('verified_by'), str) and entry['verified_by'].strip()
        and verified_at is not None and verified_at <= moment
        and isinstance(source.get('kind'), str)
        and source['kind'] in {'field_inspection', 'public_record', 'listing_document', 'other'}
        and all(isinstance(source.get(field), str) and source[field].strip()
                for field in ('title', 'reference'))
        and observed_at is not None and observed_at <= verified_at
    )


def _known_features(record, *, now=None):
    moment = now or datetime.now(timezone.utc)
    raw = record.get('micro_features')
    raw = raw if isinstance(raw, Mapping) else {}
    values, observations = {}, {}
    evidence = record.get('micro_location_evidence')
    evidence = evidence if isinstance(evidence, Mapping) else {}
    for field in FEATURE_SPECS:
        value = raw.get(field, record.get(field))
        if value is None:
            value = next((record.get(alias) for alias in _ALIASES.get(field, ()) if record.get(alias) is not None), None)
        entry = evidence.get(field)
        entry = entry if isinstance(entry, Mapping) else {}
        verified = _verified_entry(entry, moment)
        if verified:
            value = entry.get('value')
        try:
            value = normalize_micro_features({field: value}).get(field)
        except ValueError:
            value, verified = None, False
        values[field] = value
        source = entry.get('source') if verified else {'kind': 'catalog_declaration'}
        observations[field] = {'value': value, 'status': 'missing' if value is None else 'verified' if verified else 'declared',
                               'source': source if value is not None else None}
    return values, observations


def _server_record(record, enricher=None):
    if enricher is not None:
        return enricher(dict(record))
    try:
        from homenest.valuation.micro_location_store import enrich_verified_features
        return enrich_verified_features(dict(record))
    except ImportError:
        result = dict(record)
        result.pop('micro_location_evidence', None)
        return result


@lru_cache(maxsize=1)
def _sample_signatures():
    from homenest.data import storage
    fields = ('title', 'type', 'location', 'price', 'area', 'status', 'description', 'contact')
    return fields, {tuple(str(row.get(field)) for field in fields) for row in storage.default_properties()}


def _non_real(record):
    if any(record.get(field) is True or type(record.get(field)) is int and record[field] == 1
           or _norm(record.get(field)) in {'true', 'yes', '1'}
           for field in ('is_demo', 'is_synthetic', 'synthetic', 'demo', 'is_fixture', 'is_stress_test')):
        return True
    if any(_norm(record.get(field)) in {'demo', 'synthetic', 'test', 'fixture', 'stress', 'generated'}
           for field in ('data_origin', 'data_source', 'source_kind', 'origin')):
        return True
    fields, defaults = _sample_signatures()
    return tuple(str(record.get(field)) for field in fields) in defaults


def _transaction(record):
    return {'ban': 'sale', 'sale': 'sale', 'sell': 'sale', 'cho thue': 'rent', 'rent': 'rent'}.get(_norm(record.get('transaction') or record.get('status')))


def _period(record, transaction):
    return 'total' if transaction == 'sale' else record.get('rental_period')


def _same_context(subject, record):
    if record.get('type') != subject['type'] or _transaction(record) != subject['transaction']:
        return False
    if _period(record, subject['transaction']) != _period(subject, subject['transaction']):
        return False
    if subject.get('province_code') or subject.get('ward_code'):
        from homenest.listings.listing_address import is_current_address_record
        return (is_current_address_record(record)
                and record.get('province_code') == subject.get('province_code')
                and record.get('ward_code') == subject.get('ward_code'))
    if record.get('address_resolution_status') in {'unresolved', 'conflict'}:
        return False
    if subject.get('province') and subject.get('ward'):
        return _place(record.get('province')) == _place(subject['province']) and _norm(record.get('ward')) == _norm(subject['ward'])
    return bool(_norm(subject.get('location'))) and _norm(record.get('location')) == _norm(subject['location'])


def _address_label(value, field):
    normalized = _place(value) if field == 'province' else _norm(value)
    prefixes = {'ward': r'^(?:phuong|xa|dac khu)\s+', 'street': r'^(?:duong|pho)\s+'}
    return re.sub(prefixes[field], '', normalized) if field in prefixes else normalized


def _identity_markers(record):
    """Use physical identity alongside identifiers; repost UIDs may change."""
    markers = set()
    if isinstance(record.get('property_uid'), str) and record['property_uid'].strip():
        markers.add(('uid', _norm(record['property_uid'])))
    unit = _norm(record.get('apartment_number') or record.get('unit_number') or record.get('room_number'))
    if all(record.get(field) for field in ('province', 'ward', 'street', 'house_number')):
        # An apartment building address without its unit is not one property.
        if record.get('type') != 'Căn hộ' or unit:
            markers.add(('address', *(_address_label(record.get(field), field)
                                      for field in ('province', 'ward', 'street', 'house_number')),
                         unit, _norm(record.get('type'))))
    title, location = _norm(record.get('title')), _norm(record.get('location'))
    owner = _norm(record.get('contact') or record.get('user_id'))
    if title and location and owner:
        markers.add(('facts', title, location, owner, unit, _number(record.get('area'))))
    if type(record.get('id')) is int and record['id'] > 0:
        markers.add(('listing', record['id']))
    return markers


def _subject_evidence_matches(subject, record):
    """A selected listing's evidence cannot follow a changed physical subject."""
    if not record:
        return True
    for field in ('province', 'ward', 'street', 'house_number', 'type', 'location'):
        left, right = subject.get(field), record.get(field)
        if left and _address_label(left, field) != _address_label(right, field):
            return False
    for field in ('latitude', 'longitude'):
        if subject.get(field) is not None:
            if subject[field] != record.get(field):
                return False
    return True


def _micro_context_matches(subject, record):
    if subject['type'] == 'Căn hộ' or not subject.get('street'):
        return True
    return _address_label(subject['street'], 'street') == _address_label(record.get('street'), 'street')


def _median(values):
    ordered = sorted(values)
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else ordered[middle - 1] + (ordered[middle] - ordered[middle - 1]) / 2


def _safe_sample(record, values, observations):
    price, area = _number(record.get('price'), positive=True), _number(record.get('area'), positive=True)
    if price is None or area is None:
        raise ValueError('Mẫu đối chiếu cần giá và diện tích hợp lệ.')
    return {'id': record.get('id') if type(record.get('id')) is int else None,
            'title': str(record.get('title') or '')[:200], 'location': str(record.get('location') or '')[:1000],
            'type': record.get('type'), 'transaction': _transaction(record),
            'rental_period': record.get('rental_period'), 'price': price, 'area': area,
            'unit_price_vnd_m2': price / area, 'micro_features': values,
            'feature_provenance': {field: item['status'] for field, item in observations.items()},
            'observed_at': record.get('observed_at') or record.get('created_at')}


def _matches_feature(field, target, candidate):
    if candidate is None:
        return False
    if field in {'alley_width_m'}:
        return abs(target - candidate) <= .5
    if field in {'alley_depth_m', 'main_road_distance_m', 'internal_amenity_distance_m', 'amenity_distance_m'}:
        return abs(target - candidate) <= max(20, abs(target) * .2)
    if field == 'elevation_m':
        return abs(target - candidate) <= 2
    if field == 'floor':
        return abs(target - candidate) <= 2
    return _norm(target) == _norm(candidate) if isinstance(target, str) else target == candidate


def _selection_fields(subject, values):
    if subject['type'] == 'Căn hộ':
        required = ('project_id', 'building_id')
        if any(values.get(field) is None for field in required):
            return [], 'Cần xác định dự án và tòa nhà để so sánh vị trí căn hộ.'
        fields = [field for field in (*required, 'floor', 'orientation', 'view', 'noise_level', 'furnishing', 'flood_risk', 'internal_amenity_distance_m') if values.get(field) is not None]
        if not any(field in fields for field in ('floor', 'orientation', 'view', 'noise_level', 'furnishing')):
            return [], 'Cần thêm thuộc tính căn hộ, như tầng hoặc hướng nhìn, để so sánh vi mô.'
        return fields, None
    if values.get('access_type') is None:
        return [], 'Chưa xác định vị trí mặt tiền, đường nội bộ hay hẻm; tọa độ không thay thế thông tin này.'
    if values['access_type'] == 'alley' and (values.get('alley_width_m') is None or values.get('alley_depth_m') is None):
        return [], 'Cần bề rộng và chiều sâu theo đường đi thực tế của hẻm; hệ thống không suy từ khoảng cách đường chim bay.'
    return [field for field in FEATURE_SPECS if field not in _APARTMENT_FIELDS and values.get(field) is not None], None


def _demo_apartment_scope(subject_values, candidate_values):
    project = subject_values.get('project_id')
    candidate_project = candidate_values.get('project_id')
    building = subject_values.get('building_id')
    candidate_building = candidate_values.get('building_id')
    if project and candidate_project and _norm(project) == _norm(candidate_project):
        if building and candidate_building and _norm(building) == _norm(candidate_building):
            return 'same_building'
        return 'same_project'
    return 'same_area'


def _optional_model(subject):
    module_name = 'modeling.micro_location_model'
    try:
        module = importlib.import_module(module_name)
    except (ImportError, OSError):
        return {'available': False, 'reason': 'Chưa có mô hình vị trí vi mô đã được đánh giá để triển khai.'}
    predictor = getattr(module, 'predict_validated_micro_location', None)
    if not callable(predictor):
        return {'available': False, 'reason': 'Chưa có mô hình vị trí vi mô đã được đánh giá để triển khai.'}
    try:
        return predictor(subject)
    except (ImportError, OSError, ValueError, RuntimeError):
        return {'available': False, 'reason': 'Mô hình vị trí vi mô chưa khả dụng; giữ kết quả từ dữ liệu đối chiếu thực tế.'}


def validate_micro_subject(subject, *, allow_server_record=False):
    if not isinstance(subject, Mapping):
        raise ValueError('Thông tin bất động sản cần là một đối tượng.')
    result = dict(subject)
    allowed_fields = {'type', 'area', 'transaction', 'rental_period', 'location', 'province',
                      'ward', 'street', 'house_number', 'latitude', 'longitude',
                      'micro_features', 'listing_id', 'status', 'province_code', 'ward_code',
                      '_server_record'}
    server_record = result.pop('_server_record', None)
    if set(result) - (allowed_fields - {'_server_record'}) or server_record is not None and not allow_server_record:
        raise ValueError('Thông tin bất động sản có trường không được hỗ trợ.')
    if 'listing_id' in result and (type(result['listing_id']) is not int or result['listing_id'] <= 0):
        raise ValueError('Mã tin đăng cần là số nguyên dương.')
    if result.get('type') not in TYPE_VALUES or _number(result.get('area'), positive=True) is None:
        raise ValueError('Cần loại bất động sản và diện tích hợp lệ.')
    if result['area'] > 1e9:
        raise ValueError('Diện tích vượt giới hạn xử lý.')
    result['area'] = float(result['area'])
    declared_status = _transaction({'status': result['status']}) if result.get('status') not in (None, '') else None
    if result.get('status') not in (None, '') and declared_status is None:
        raise ValueError('Trạng thái giao dịch chưa hợp lệ.')
    if result.get('transaction') is not None and result['transaction'] not in ('sale', 'rent'):
        raise ValueError('Nhu cầu cần là bán hoặc cho thuê.')
    transaction = result.get('transaction') or declared_status or 'sale'
    if transaction not in {'sale', 'rent'}:
        raise ValueError('Nhu cầu cần là bán hoặc cho thuê.')
    if declared_status is not None and declared_status != transaction:
        raise ValueError('Nhu cầu và trạng thái giao dịch không khớp nhau.')
    result['transaction'] = transaction
    if result.get('rental_period') is not None and result['rental_period'] not in ('month', 'day', 'year'):
        raise ValueError('Kỳ tính giá thuê chưa hợp lệ.')
    if transaction == 'rent' and result.get('rental_period') not in {'month', 'day', 'year'}:
        raise ValueError('Cần xác định kỳ tính giá thuê.')
    for field in ('location', 'province', 'ward', 'street', 'house_number'):
        value = result.get(field)
        value = '' if value is None else value
        if not isinstance(value, str) or len(value) > (1000 if field == 'location' else 200) or any(ord(char) < 32 for char in value):
            raise ValueError('Thông tin địa chỉ chưa hợp lệ.')
        result[field] = ' '.join(value.split())
    if result.get('province_code') or result.get('ward_code'):
        from homenest.listings.listing_address import resolve_province, resolve_ward
        province = resolve_province(result.get('province_code'))
        ward = resolve_ward(province.code, result.get('ward_code')) if province else None
        if province is None or ward is None:
            raise ValueError('Mã tỉnh/thành và phường/xã chưa được xác minh trong danh mục hiện hành.')
        if (result.get('province') and result['province'] != province.name
                or result.get('ward') and result['ward'] != ward.name):
            raise ValueError('Tên tỉnh/thành hoặc phường/xã không khớp mã hành chính.')
        result.update(province=province.name, ward=ward.name,
                      province_code=province.code, ward_code=ward.code)
        from homenest.listings.listing_address import compose_address
        result['location'] = compose_address(result)
    if not result['location'] and not (result['province'] and result['ward']):
        raise ValueError('Cần khu vực hoặc tỉnh/thành và phường/xã để chọn mẫu đối chiếu.')
    lat, lon = result.get('latitude'), result.get('longitude')
    if lat is not None or lon is not None:
        latitude, longitude = _number(lat), _number(lon)
        if (latitude is None or longitude is None
                or not -90 <= latitude <= 90 or not -180 <= longitude <= 180):
            raise ValueError('Cần cặp tọa độ hợp lệ.')
    raw_features = result.get('micro_features')
    result['micro_features'] = normalize_micro_features({} if raw_features is None else raw_features)
    if server_record is not None:
        if not isinstance(server_record, Mapping):
            raise ValueError('Thông tin tin đăng đã xác minh chưa hợp lệ.')
        result['_server_record'] = dict(server_record)
    return result


def _usable_unit_price(row, subject, moment):
    """Unit price of a comparable that is priced, near the subject's size and recent; else None."""
    price, area = _number(row.get('price'), positive=True), _number(row.get('area'), positive=True)
    observed = _stamp(row.get('observed_at') or row.get('created_at'))
    unit = price / area if price is not None and area is not None else None
    if (unit is None or not math.isfinite(unit) or unit <= 0
            or not math.isfinite(unit * subject['area'])
            or not .5 <= area / subject['area'] <= 2 or observed is None
            or not timedelta(minutes=-5) <= moment - observed <= timedelta(days=MAX_SAMPLE_AGE_DAYS)):
        return None
    return unit


def _legacy_district_samples(subject, rows, district, moment, seen, verified_enricher):
    """Comparables in the subject's old district, used when its current ward has too few listings.

    Crawled listings often give only "Phường 11, Quận 11"; the subject's ward is mapped to its old
    district with the official crosswalk (homenest.valuation.ml.legacy_location)."""
    from homenest.valuation.ml.legacy_location import district_key_for_listing
    samples = []
    for row in rows:
        if district_key_for_listing(row) != district or _usable_unit_price(row, subject, moment) is None:
            continue
        markers = _identity_markers(row)
        if markers & seen:
            continue
        seen |= markers
        row_values, row_features = _known_features(_server_record(row, verified_enricher), now=moment)
        samples.append(_safe_sample(row, row_values, row_features))
    return samples


def value_micro_location(subject, catalog, *, now=None, verified_enricher=None, model_predictor=None,
                         demo_dataset_id=None):
    """Estimate from actual server data and expose every fallback explicitly."""
    subject = validate_micro_subject(subject, allow_server_record=True)
    if demo_dataset_id is not None:
        from homenest.portal.services.catalog import DEMO_DATASET_ID
        if demo_dataset_id != DEMO_DATASET_ID:
            raise ValueError('Dataset demo chưa được xác minh.')
    moment = now or datetime.now(timezone.utc)
    if not isinstance(moment, datetime) or moment.tzinfo is None:
        raise ValueError('Thời gian định giá cần có múi giờ.')
    base_record = subject.get('_server_record')
    base_record = base_record if isinstance(base_record, Mapping) else {}
    rows = list(catalog)
    input_count = len(rows)
    evidence_matches = _subject_evidence_matches(subject, base_record)
    if not evidence_matches:
        base_record = {key: value for key, value in base_record.items() if key != 'micro_location_evidence'}
    values, observations = _known_features(base_record, now=moment)
    for field, value in subject['micro_features'].items():
        values[field] = value
        observations[field] = {'value': value, 'status': 'missing' if value is None else 'declared',
                               'source': {'kind': 'user_input'} if value is not None else None}
    matching_fields, selection_issue = _selection_fields(subject, values)
    samples, micro_samples, sources, seen = [], [], [], set()
    subject_markers = _identity_markers(base_record) if base_record else set()
    excluded = {'non_public': 0, 'demo_or_synthetic': 0, 'out_of_context': 0, 'invalid_or_stale': 0,
                'duplicates': 0, 'self_listing': 0, 'type_mismatch': 0, 'transaction_mismatch': 0,
                'rental_period_mismatch': 0, 'location_mismatch': 0}
    demo_cohorts = {'same_building': [], 'same_project': [], 'same_area': []}
    from homenest.valuation.ml.legacy_location import district_key_for_ward, district_name
    subject_district = district_key_for_ward(subject.get('ward_code')) if demo_dataset_id is None else None
    district_rows = []
    for row in rows[:MAX_CATALOG_ROWS]:
        if not isinstance(row, Mapping) or not is_public_listing(row):
            excluded['non_public'] += 1
            continue
        if demo_dataset_id is not None:
            if (row.get('demo_dataset_id') != demo_dataset_id or row.get('is_synthetic') is not True
                    or row.get('source_type') != 'synthetic'):
                excluded['demo_or_synthetic'] += 1
                continue
        elif _non_real(row):
            excluded['demo_or_synthetic'] += 1
            continue
        if row.get('id') == subject.get('listing_id') and subject.get('listing_id') is not None:
            excluded['out_of_context'] += 1
            excluded['self_listing'] += 1
            continue
        if not _same_context(subject, row):
            excluded['out_of_context'] += 1
            if row.get('type') != subject['type']:
                excluded['type_mismatch'] += 1
            elif _transaction(row) != subject['transaction']:
                excluded['transaction_mismatch'] += 1
            elif _period(row, subject['transaction']) != _period(subject, subject['transaction']):
                excluded['rental_period_mismatch'] += 1
            else:
                excluded['location_mismatch'] += 1
                if subject_district:
                    district_rows.append(row)
            continue
        if _usable_unit_price(row, subject, moment) is None:
            excluded['invalid_or_stale'] += 1
            continue
        markers = _identity_markers(row)
        duplicate = bool(markers & (seen | subject_markers))
        seen.update(markers)
        if duplicate:
            excluded['duplicates'] += 1
            continue
        enriched = _server_record(row, verified_enricher)
        row_values, row_features = _known_features(enriched, now=moment)
        sample = _safe_sample(row, row_values, row_features)
        samples.append(sample)
        if demo_dataset_id is not None:
            scope = (_demo_apartment_scope(values, row_values) if subject['type'] == 'Căn hộ'
                     else 'same_area')
            demo_cohorts[scope].append(sample)
        elif (matching_fields and _micro_context_matches(subject, row)
              and all(row_features[field]['status'] == 'verified'
                      and _matches_feature(field, values[field], row_values[field])
                      for field in matching_fields)):
            micro_samples.append(sample)
    candidate_count = len(samples)
    if demo_dataset_id is not None:
        comparison_level = next((level for level in ('same_building', 'same_project')
                                 if len(demo_cohorts[level]) >= MIN_MICRO_SAMPLES), None)
        if comparison_level is None and len(demo_cohorts['same_area']) >= MIN_MICRO_SAMPLES:
            comparison_level = 'same_area'
        chosen = demo_cohorts[comparison_level] if comparison_level else []
        micro_ready = comparison_level in {'same_building', 'same_project'}
        if comparison_level == 'same_building':
            features_used = ['project_id', 'building_id']
        elif comparison_level == 'same_project':
            features_used = ['project_id']
        else:
            features_used = []
    else:
        comparison_level = None
        micro_ready = len(micro_samples) >= MIN_MICRO_SAMPLES
        chosen = micro_samples if micro_ready else samples
        features_used = []
        if not micro_ready and len(samples) < MIN_MICRO_SAMPLES and district_rows:
            wider = _legacy_district_samples(subject, district_rows, subject_district, moment,
                                             set(seen) | subject_markers, verified_enricher)
            if len(samples) + len(wider) >= MIN_MICRO_SAMPLES:
                chosen, comparison_level = samples + wider, 'legacy_district'
                district_label = district_name(subject_district)
    rates = [sample['unit_price_vnd_m2'] for sample in chosen]
    unit_price = _median(rates) if rates else None
    model_subject = {key: value for key, value in subject.items() if not key.startswith('_')}
    model_subject['micro_features'] = values
    evidence = base_record.get('micro_location_evidence')
    evidence = evidence if isinstance(evidence, Mapping) else {}
    model_subject['feature_provenance'] = {
        field: dict(evidence[field]) if item['status'] == 'verified' else {'status': item['status']}
        for field, item in observations.items()
    }
    model = ({'available': False, 'reason': 'Mô hình production không được chạy trong DEMO MODE.'}
             if demo_dataset_id is not None else (model_predictor or _optional_model)(model_subject))
    model = model if isinstance(model, dict) else {'available': False, 'reason': 'Mô hình chưa trả kết quả hợp lệ.'}
    model_price = _number(model.get('predicted_price_vnd'), positive=True)
    model_unit = _number(model.get('price_per_m2_vnd'), positive=True)
    model_used = bool(model.get('available') is True and model_price is not None and model_unit is not None
                      and math.isclose(model_price / subject['area'], model_unit, rel_tol=1e-6))
    if demo_dataset_id is None:
        features_used = list(model.get('features_used') or []) if model_used else matching_fields if micro_ready else []
    features_used = [field for field in features_used if field in FEATURE_SPECS and values.get(field) is not None]
    unsupported = [field for field, value in values.items() if value is not None and field not in features_used]
    explanations = []
    comparison_key = comparison_level or ''
    if not evidence_matches:
        explanations.append('Địa chỉ, tọa độ hoặc loại tài sản đã thay đổi; dữ kiện xác minh của tin gốc không áp dụng cho tài sản đang nhập.')
    if demo_dataset_id is not None and chosen:
        scope_names = {'same_building': 'cùng tòa nhà', 'same_project': 'cùng dự án', 'same_area': 'cùng khu vực'}
        scope_name = scope_names.get(comparison_key)
        if scope_name is None:
            raise RuntimeError('Không xác định được phạm vi so sánh demo.')
        explanations.append(f'Kết quả mô phỏng từ {len(chosen)} mẫu cùng giao dịch và kỳ giá, phạm vi {scope_name}.')
        if subject['type'] == 'Căn hộ' and (not values.get('project_id') or not values.get('building_id')):
            explanations.append('Thiếu project_id hoặc building_id; không suy đoán dự án/tòa nhà và chỉ dùng phạm vi khu vực khớp chính xác.')
    elif demo_dataset_id is not None:
        explanations.append(f'Có {candidate_count} mẫu còn lại sau lọc; cần tối thiểu {MIN_MICRO_SAMPLES} mẫu tương đồng để trả giá.')
        if subject['type'] == 'Căn hộ' and (not values.get('project_id') or not values.get('building_id')):
            explanations.append('Thiếu project_id hoặc building_id; hệ thống không tự suy đoán quan hệ dự án/tòa nhà.')
        if excluded['rental_period_mismatch']:
            explanations.append('Một số mẫu bị loại vì khác kỳ thuê; không quy đổi ngày, tháng và năm.')
        if excluded['transaction_mismatch']:
            explanations.append('Một số mẫu bị loại vì khác giao dịch; không trộn tin bán và tin cho thuê.')
        if excluded['location_mismatch']:
            explanations.append('Một số mẫu bị loại vì không khớp chính xác khu vực đã khai báo.')
        if excluded['invalid_or_stale']:
            explanations.append('Một số mẫu bị loại vì thiếu giá/diện tích hợp lệ, ngoài biên diện tích hoặc quá cũ.')
        if excluded['duplicates']:
            explanations.append('Một số mẫu bị loại vì trùng tin hoặc trùng tài sản.')
    elif micro_ready:
        explanations.append(f'Ước tính từ trung vị đơn giá của {len(chosen)} tài sản độc lập, có thuộc tính đối chiếu được xác minh; không áp hệ số giảm giá cố định.')
    elif comparison_key == 'legacy_district':
        explanations.append(f'Phường/xã này chưa đủ {MIN_MICRO_SAMPLES} tin cùng loại; dùng trung vị đơn giá của {len(chosen)} tin '
                            f'cùng loại trong {district_label} cũ ({len(samples)} tin cùng phường/xã). Quận/huyện cũ của phường/xã '
                            'lấy theo nghị quyết sắp xếp đơn vị hành chính; của tin rao lấy từ địa chỉ trong tin.')
    elif chosen:
        explanations.append('Giữ phương pháp trung vị đơn giá theo khu vực và loại hình; chưa điều chỉnh giá theo thuộc tính vi mô do thiếu mẫu xác minh tương thích.')
    else:
        explanations.append('Chưa có mẫu thực tế, công khai, còn đủ mới và tương thích. Dữ liệu mẫu của ứng dụng không được dùng làm giá thực tế.')
    if selection_issue and demo_dataset_id is None:
        explanations.append(selection_issue)
    if matching_fields and not micro_ready and demo_dataset_id is None:
        explanations.append(f'Có {len(micro_samples)} mẫu vi mô phù hợp; cần ít nhất {MIN_MICRO_SAMPLES} mẫu độc lập đã xác minh.')
    if model_used:
        explanations.append('Sử dụng mô hình vị trí vi mô đã qua cổng đánh giá; mức đóng góp chỉ là quan hệ mô hình học, không chứng minh quan hệ nhân quả.')
    limitations = ['Kết quả dựa trên giá chào, không phải chứng thư thẩm định hoặc giao dịch đã xác nhận.',
                   'Khoảng thấp–cao là dải đơn giá quan sát của các mẫu; không phải khoảng tin cậy thống kê.',
                   'Tọa độ gần nhau không chứng minh cùng đường đi, khả năng tiếp cận, nguy cơ ngập hoặc đơn giá.',
                   'Chưa kết nối bộ dữ liệu GIS khảo sát thực địa hoặc dịch vụ bản đồ trả phí.']
    if subject['type'] != 'Căn hộ' and not subject.get('street'):
        limitations.append('Chưa có tên đường để xác nhận các mẫu thuộc cùng tuyến; kết quả còn phụ thuộc phạm vi khu vực đã khai báo.')
    if len(rows) > MAX_CATALOG_ROWS:
        limitations.append(f'Đã giới hạn xử lý {MAX_CATALOG_ROWS} bản ghi; cần thu hẹp dữ liệu để đánh giá đầy đủ.')
    source_kind = 'demo_catalog_synthetic' if demo_dataset_id is not None else 'catalog_asking_price'
    sources = [{'kind': source_kind, 'listing_id': sample['id'], 'observed_at': sample['observed_at'],
                'micro_features_verified': sample in micro_samples,
                **({'demo_dataset_id': demo_dataset_id} if demo_dataset_id is not None else {})}
               for sample in chosen[:MAX_PUBLIC_SAMPLES]]
    price = model_price if model_used else unit_price * subject['area'] if unit_price is not None else None
    status = ('insufficient_data' if demo_dataset_id is not None and not chosen else
              'validated_model' if model_used else 'micro_comparables' if micro_ready else 'baseline_fallback' if chosen else 'insufficient_data')
    if demo_dataset_id is not None:
        method = {'same_building': 'demo-building-median-v1',
                  'same_project': 'demo-project-median-v1',
                  'same_area': 'demo-area-median-v1'}.get(comparison_key, 'demo-insufficient-data')
    else:
        method = model.get('method', 'validated-micro-model') if model_used else 'micro-cohort-median-v1' if micro_ready else 'comparable-median-v1'
    return {'status': status, 'method': method,
            'price': price, 'unit_price_vnd_m2': model_unit if model_used else unit_price,
            'low': min(rates) * subject['area'] if rates else None, 'high': max(rates) * subject['area'] if rates else None,
            'area': subject['area'], 'transaction': subject['transaction'], 'price_period': _period(subject, subject['transaction']),
            'features': observations, 'features_used': features_used, 'unsupported_features': unsupported,
            'data_mode': 'demo' if demo_dataset_id is not None else 'real',
            'demo_dataset_id': demo_dataset_id,
            'input_count': input_count,
            'candidate_count': candidate_count,
            'comparison_level': comparison_level,
            'comparison_scope': {'same_building': 'Cùng dự án và tòa nhà',
                                 'same_project': 'Cùng dự án, khác hoặc chưa xác định tòa nhà',
                                 'same_area': 'Cùng khu vực chính xác; không suy đoán dự án/tòa nhà',
                                 'legacy_district': 'Cùng quận/huyện cũ (trước 07/2025)'}.get(comparison_key),
            'excluded': excluded,
            'confidence': {'level': 'validated_model' if model_used else 'conditional' if micro_ready else 'low' if chosen else 'unavailable',
                           'reason': ('Kết quả mô phỏng trên dữ liệu synthetic.' if demo_dataset_id is not None and price is not None else
                                      'Mức độ tin cậy có điều kiện theo dữ liệu đầu vào; chưa có xác nhận giá giao dịch.' if price is not None else
                                      'Thiếu mẫu phù hợp.'),
                           'sample_count': len(chosen), 'verified_micro_sample_count': len(micro_samples)},
            'sources': sources, 'samples': chosen[:MAX_PUBLIC_SAMPLES], 'sample_count': len(chosen),
            'excluded': excluded, 'limitations': limitations, 'explanations': explanations,
            'model': {key: value for key, value in {**model, 'used': model_used}.items()
                      if key in {'available', 'used', 'reason', 'model_version', 'validation_metrics', 'comparison', 'missing_features', 'unsupported_features'}}}


def compare_micro_locations(left, right, catalog, **kwargs):
    rows = list(catalog)
    first, second = value_micro_location(left, rows, **kwargs), value_micro_location(right, rows, **kwargs)
    comparable = first['transaction'] == second['transaction'] and first['price_period'] == second['price_period'] and left.get('type') == right.get('type')
    a, b = first['unit_price_vnd_m2'], second['unit_price_vnd_m2']
    difference = b - a if comparable and a is not None and b is not None else None
    percent = difference / a * 100 if difference is not None and a else None
    if percent is not None and not math.isfinite(percent):
        percent = None
    changes = []
    for field, spec in FEATURE_SPECS.items():
        one, two = first['features'][field], second['features'][field]
        if one['value'] != two['value']:
            changes.append({'feature': field, 'label': spec['label'], 'left': one['value'], 'right': two['value'],
                            'left_status': one['status'], 'right_status': two['status']})
    reasons = ['Chênh lệch phản ánh hai kết quả tham khảo và khác biệt dữ liệu, không phải bằng chứng nhân quả.',
               'Chưa phân rã đóng góp tiền của từng thuộc tính nếu không có mô hình đã đánh giá hỗ trợ.']
    if not comparable:
        reasons.insert(0, 'Hai tài sản khác loại hình, giao dịch hoặc kỳ giá; không tính chênh lệch đơn giá trực tiếp.')
    if difference is None and comparable:
        reasons.insert(0, 'Chưa đủ dữ liệu thực tế cho ít nhất một tài sản để tính chênh lệch giá.')
    return {'left': first, 'right': second, 'comparison': {'comparable': comparable,
        'unit_price_difference_vnd_m2': difference, 'pct': percent,
        'feature_differences': changes, 'explanations': reasons, 'causal': False, 'model_contributions': None}}


def location_feature_catalog():
    return {'features': [{'key': key, **value, 'input_provenance': 'declared',
                          'applicable_to': 'apartment' if key in _APARTMENT_FIELDS else 'all'} for key, value in FEATURE_SPECS.items()],
            'coordinate_fields': ['latitude', 'longitude'], 'minimum_micro_samples': MIN_MICRO_SAMPLES,
            'matching_rules': {'alley_width_tolerance_m': .5, 'distance_tolerance_min_m': 20,
                               'distance_tolerance_ratio': .2, 'floor_tolerance': 2,
                               'area_ratio': [.5, 2], 'max_sample_age_days': MAX_SAMPLE_AGE_DAYS},
            'gis': {'coordinate_distance_used_for_price': False, 'road_network': 'requires_verified_dataset',
                    'flood_inferred_from_coordinates': False, 'paid_api_used': False},
            'limitations': ['Không có hệ số điều chỉnh giá cố định theo độ sâu hẻm hoặc tọa độ.',
                            'Chỉ dữ kiện có chứng cứ quản trị còn khớp tài sản được đánh dấu đã xác minh.']}
