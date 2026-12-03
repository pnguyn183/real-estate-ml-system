"""Offline, coded Vietnamese address choices and server-side validation."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
import json
import re
import unicodedata

from homenest.paths import PROJECT_ROOT

_CATALOG_PATH = PROJECT_ROOT / 'assets/data/vn_administrative_units.json'


@dataclass(frozen=True)
class AddressUnit:
    code: str
    name: str


def _token(value):
    if not isinstance(value, str):
        return ''
    value = unicodedata.normalize('NFKD', value.casefold().replace('đ', 'd'))
    value = ''.join(char for char in value if not unicodedata.combining(char))
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', value).split())


@lru_cache(maxsize=1)
def _catalog():
    payload = json.loads(_CATALOG_PATH.read_text(encoding='utf-8'))
    provinces, wards = [], {}
    seen = set()
    for entry in payload['provinces']:
        province = AddressUnit(entry['code'], entry['name'])
        if not re.fullmatch(r'\d{2}', province.code) or province.code in wards:
            raise ValueError('Danh mục tỉnh/thành chưa hợp lệ.')
        provinces.append(province)
        children = []
        for row in entry['wards']:
            unit = AddressUnit(row['code'], row['name'])
            if not re.fullmatch(r'\d{5}', unit.code) or unit.code in seen:
                raise ValueError('Danh mục phường/xã chưa hợp lệ.')
            seen.add(unit.code)
            children.append(unit)
        wards[province.code] = tuple(children)
    if len(provinces) != 34 or len(seen) != 3321:
        raise ValueError('Danh mục địa chỉ chưa đầy đủ.')
    return tuple(provinces), wards, payload['metadata']


def province_options():
    """Immutable display choices, ordered by the official provincial code."""
    return _catalog()[0]


def wards_for_province(province_code):
    """Only direct children of this province; no network request is needed."""
    return _catalog()[1].get(province_code, ()) if isinstance(province_code, str) else ()


def address_catalog_metadata():
    return dict(_catalog()[2])


def _short_name(value):
    value = _token(value)
    for prefix in ('thanh pho ', 'tinh ', 'phuong ', 'xa ', 'dac khu ', 'tp '):
        if value.startswith(prefix):
            return value[len(prefix):]
    return value


def resolve_province(value):
    if not isinstance(value, str):
        return None
    value = value.strip()
    by_code = next((unit for unit in province_options() if unit.code == value), None)
    if by_code is not None:
        return by_code
    aliases = {'tp hcm': 'ho chi minh', 'tphcm': 'ho chi minh', 'hcm': 'ho chi minh',
               'tp hn': 'ha noi', 'hanoi': 'ha noi'}
    normalized = aliases.get(_token(value), _short_name(value))
    matches = [unit for unit in province_options() if _short_name(unit.name) == normalized]
    return matches[0] if len(matches) == 1 else None


def resolve_ward(province_code, value):
    if not isinstance(value, str):
        return None
    value = value.strip()
    units = wards_for_province(province_code)
    by_code = next((unit for unit in units if unit.code == value), None)
    if by_code is not None:
        return by_code
    matches = [unit for unit in units if _short_name(unit.name) == _short_name(value)]
    return matches[0] if len(matches) == 1 else None


def _address_text(value, label, *, maximum, required=False):
    if value is None:
        value = ''
    if not isinstance(value, str) or any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError(f'{label} chưa hợp lệ.')
    value = ' '.join(value.split())
    if required and not value:
        raise ValueError(f'Vui lòng nhập {label.lower()}.')
    if len(value) > maximum:
        raise ValueError(f'{label} tối đa {maximum} ký tự.')
    return value


def compose_address(values, *, include_apartment=True):
    """Format only supplied facts; never infer a missing house, street or ward."""
    values = values if isinstance(values, Mapping) else {}
    parts = []
    if include_apartment and values.get('apartment_number'):
        parts.append('Căn ' + str(values['apartment_number']).strip())
    street_address = ' '.join(str(values.get(key) or '').strip() for key in ('house_number', 'street')).strip()
    if street_address:
        parts.append(street_address)
    for key in ('ward', 'province'):
        if value := values.get(key):
            parts.append(str(value).strip())
    return ', '.join(parts)


def validate_listing_address(values):
    """Validate membership and parentage again at the write boundary."""
    if not isinstance(values, Mapping):
        raise ValueError('Vui lòng nhập địa chỉ bất động sản.')
    province = resolve_province(values.get('province_code') or values.get('province'))
    if province is None:
        raise ValueError('Vui lòng chọn tỉnh/thành phố trong danh sách.')
    ward = resolve_ward(province.code, values.get('ward_code') or values.get('ward'))
    if ward is None:
        raise ValueError('Vui lòng chọn phường/xã thuộc tỉnh/thành phố đã chọn.')
    result = {'province_code': province.code, 'province': province.name,
              'ward_code': ward.code, 'ward': ward.name,
              'street': _address_text(values.get('street'), 'Tên đường', maximum=200, required=True),
              'house_number': _address_text(values.get('house_number'), 'Số nhà hoặc số lô/thửa', maximum=60, required=True),
              'apartment_number': _address_text(values.get('apartment_number'), 'Số căn/phòng', maximum=60)}
    from homenest.listings.property_map import validate_coordinates
    latitude, longitude = values.get('latitude'), values.get('longitude')
    point = validate_coordinates(latitude, longitude)
    if (latitude is not None or longitude is not None) and point is None:
        raise ValueError('Vị trí trên bản đồ chưa hợp lệ. Hãy xóa vị trí rồi tìm lại địa chỉ.')
    source = values.get('map_location_source')
    source = source if isinstance(source, str) and source in {'geocode', 'area', 'record'} else 'provided'
    result.update(latitude=point[0] if point is not None else None,
                  longitude=point[1] if point is not None else None,
                  map_location_source=source if point is not None else None,
                  map_location_approximate=True if point is not None else None,
                  address_catalog_version=address_catalog_metadata()['dataset_version'])
    result['location'] = result['address'] = compose_address(result)
    return result


def is_current_address_record(record):
    """True only when the record carries a matching current catalog version and code pair."""
    if not isinstance(record, Mapping):
        return False
    if record.get('address_catalog_version') != address_catalog_metadata()['dataset_version']:
        return False
    province_code, ward_code = record.get('province_code'), record.get('ward_code')
    if not isinstance(province_code, str) or not isinstance(ward_code, str):
        return False
    province = resolve_province(province_code)
    ward = resolve_ward(province.code, ward_code) if province else None
    if (province is None or ward is None or record.get('province') != province.name
            or record.get('ward') != ward.name
            or record.get('address_resolution_status') in {'unresolved', 'conflict'}):
        return False
    expected = compose_address({**record, 'province': province.name, 'ward': ward.name})
    canonical = record.get('canonical_address')
    return not canonical or canonical == expected


def primary_address(record):
    if is_current_address_record(record):
        return (record.get('canonical_address') or record.get('address')
                or record.get('location') or compose_address(record))
    if isinstance(record, Mapping) and record.get('market_reference') and record.get('location'):
        # Crawled listings show the address exactly as their source published it.
        return str(record['location'])
    return 'Chưa xác minh địa chỉ hành chính mới'


def legacy_address_value(record):
    if not isinstance(record, Mapping):
        return ''
    return (record.get('legacy_address') or record.get('address')
            or record.get('location') or compose_address(record))


def confirm_listing_address(record, values, *, confirmed_by, method='listing_editor'):
    """Apply a user's current-catalog selection while retaining unverifiable source fields."""
    if not isinstance(record, Mapping):
        raise ValueError('Hồ sơ bất động sản chưa hợp lệ.')
    if not isinstance(confirmed_by, str) or not confirmed_by.strip():
        raise ValueError('Không xác định được người xác nhận địa chỉ.')
    if method not in {'listing_editor', 'admin_manual'}:
        raise ValueError('Nguồn xác nhận địa chỉ chưa hợp lệ.')
    validated = validate_listing_address(values)
    result = dict(record)
    if not is_current_address_record(record):
        legacy = legacy_address_value(record)
        if legacy:
            result['legacy_address'] = legacy
        for field in ('province', 'ward', 'district'):
            value = record.get('legacy_' + field) or record.get(field)
            if value:
                result['legacy_' + field] = value
    result.update(validated)
    result.update(
        canonical_address=validated['address'],
        address_resolution_status='user_confirmed',
        address_resolution_method=method,
        address_confirmed_by=confirmed_by.strip(),
        address_confirmed_at=datetime.now(timezone.utc).isoformat(),
    )
    return result


def geocode_query(values):
    # Apartment numbers identify a unit inside a building and do not help locate
    # the building. Leave them out of the external search request.
    values = values if isinstance(values, Mapping) else {}
    suffix = ', '.join(str(values.get(key) or '').strip() for key in ('ward', 'province')
                       if values.get(key))
    suffix = (suffix + ', Việt Nam') if suffix else 'Việt Nam'
    street_address = ' '.join(str(values.get(key) or '').strip() for key in ('house_number', 'street')).strip()
    # Retain the province and ward even for a long street/house description;
    # silently truncating the final province could point to a different city.
    if street_address:
        return street_address[:max(1, 298 - len(suffix))].rstrip() + ', ' + suffix
    return suffix if suffix != 'Việt Nam' else ''


def is_apartment(property_type):
    return _token(property_type) in {'can ho', 'chung cu', 'can ho chung cu', 'apartment'}
