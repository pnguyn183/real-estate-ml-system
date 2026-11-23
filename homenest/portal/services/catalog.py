"""Public projections and search shared by UI, API and saved-search matching."""
from collections.abc import Mapping
from datetime import datetime, timezone, timedelta
import json
import math
from functools import lru_cache

from homenest.listings.listing_address import (is_current_address_record, legacy_address_value,
                             primary_address, resolve_province, resolve_ward)
from homenest.listings.publication_visibility import public_listings
import os
from pathlib import Path


PUBLIC_FIELDS = frozenset('id title type status price area bedrooms bathrooms location province province_code '
    'ward ward_code street house_number address images description contact created_at updated_at published_at '
    'latitude longitude coordinate_accuracy location_accuracy coordinate_source rental_period legal amenities '
    'direction floors frontage road_width access_type alley_width_m alley_depth_m area_basis land_area_m2 '
    'canonical_address address_resolution_status address_catalog_version '
    'land_use price_scope disadvantages project_hint market_reference source_label source_url'.split())
DEMO_DATASET_ID = 'homenest-full-demo-v1'


@lru_cache(maxsize=1)
def _legacy_seed_signatures():
    from homenest.data.storage import default_properties
    return {tuple(row.get(key) for key in ('id', 'title', 'description', 'created_at'))
            for row in default_properties()}


def number(value):
    try:
        result = float(value)
        return result if not isinstance(value, bool) and math.isfinite(result) and result >= 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def real_listing(record):
    """Never turn labeled fixtures into real customer inventory or price evidence."""
    if not isinstance(record, Mapping):
        return False
    signature = tuple(record.get(key) for key in ('id', 'title', 'description', 'created_at'))
    if all(isinstance(v, (str, int, type(None))) for v in signature) and signature in _legacy_seed_signatures():
        return False
    from homenest.valuation.micro_location_engine import _non_real
    if _non_real(record):
        return False
    for key in ('is_synthetic', 'synthetic', 'is_demo', 'demo', 'is_fixture', 'test_fixture', 'is_stress_test'):
        if str(record.get(key, '')).strip().casefold() in {'true', '1', 'yes'}:
            return False
    for key in ('source_type', 'source', 'generated_by', 'dataset_type'):
        value = str(record.get(key, '')).strip().casefold().replace('_', ' ')
        if value in {'synthetic', 'stress agent', 'stress', 'test', 'fixture', 'review fixture', 'demo', 'generated'}:
            return False
    return not str(record.get('url', '')).startswith(('https://synthetic.invalid/', 'http://synthetic.invalid/'))


def active_demo_dataset_id():
    """Return the dataset id only when active storage is a verified demo-only store."""
    data_dir = os.environ.get('HOMENEST_DATA_DIR')
    if os.environ.get('HOMENEST_DEMO_MODE') != '1' or not data_dir:
        return None
    try:
        from homenest.data import storage
        configured_dir = Path(data_dir).expanduser().resolve(strict=True)
        active_dir = Path(storage.DATA_DIR).resolve(strict=True)
        if (configured_dir != active_dir or 'demo' not in configured_dir.name.casefold()
                or Path(storage.DATA_FILE).resolve(strict=True) != configured_dir / 'properties.json'):
            return None
        manifest = json.loads((configured_dir / 'demo_manifest.json').read_text(encoding='utf-8'))
        if (not isinstance(manifest, Mapping) or manifest.get('dataset_id') != DEMO_DATASET_ID
                or manifest.get('synthetic') is not True or manifest.get('isolated') is not True
                or Path(manifest.get('data_dir', '')).expanduser().resolve(strict=True) != configured_dir):
            return None
        records = json.loads((configured_dir / 'properties.json').read_text(encoding='utf-8'))
        if (not isinstance(records, list) or not records
                or len(records) != manifest.get('listing_count')
                or any(not isinstance(row, Mapping)
                       or type(row.get('id')) is not int or row['id'] <= 0
                       or row.get('demo_dataset_id') != DEMO_DATASET_ID
                       or row.get('is_synthetic') is not True
                       or row.get('source_type') != 'synthetic'
                       for row in records)
                or len({row['id'] for row in records}) != len(records)):
            return None
        return DEMO_DATASET_ID
    except (OSError, TypeError, ValueError):
        return None


def demo_catalog_enabled():
    return active_demo_dataset_id() is not None


def public_catalog(records, *, require_id=True):
    dataset_id = active_demo_dataset_id()
    if dataset_id:
        return [item for item in public_listings(records)
                if item.get('demo_dataset_id') == dataset_id
                and item.get('is_synthetic') is True
                and item.get('source_type') == 'synthetic'
                and (not require_id or type(item.get('id')) is int and item['id'] > 0)]
    candidates = [item for item in public_listings(records) if real_listing(item) and _public_source_allowed(item)
                  and (not require_id or type(item.get('id')) is int and item['id'] > 0)]
    if not require_id:
        return candidates
    unique, conflicts = {}, set()
    for item in candidates:
        identifier = item['id']
        if identifier in unique and unique[identifier] != item:
            conflicts.add(identifier)
        else:
            unique.setdefault(identifier, item)
    return [item for identifier, item in unique.items() if identifier not in conflicts]


def _public_source_allowed(record):
    """External/research records need explicit public reuse permission."""
    external = (record.get('source_type') in {'scraped', 'external', 'pipeline', 'training'}
                or bool(record.get('source_url') or record.get('url'))
                or 'is_model_candidate' in record
                or isinstance(record.get('source'), str)
                and record['source'].strip().casefold() not in {'', 'homenest', 'user_submitted'})
    if external:
        return (record.get('source_verification_status') == 'verified'
                and record.get('source_permission_status') == 'approved'
                and record.get('public_display_allowed') is True)
    # Keep HomeNest's existing owner/publication contract for native submissions.
    return True


def listing_payload(record):
    """Allowlist prevents newly added internal fields leaking to customers."""
    result = {}
    for key, value in record.items():
        if key not in PUBLIC_FIELDS:
            continue
        if key in {'images', 'amenities', 'disadvantages'}:
            if isinstance(value, list):
                result[key] = [item for item in value if isinstance(item, str)]
            elif isinstance(value, str):
                result[key] = value
        elif value is None or isinstance(value, (str, bool)) or type(value) in (int, float) and number(value) is not None:
            result[key] = value
    if is_current_address_record(record):
        canonical = primary_address(record)
        result.update(canonical_address=canonical, location=canonical,
                      address_resolution_status=record.get('address_resolution_status') or 'catalog_verified')
    else:
        result.update(canonical_address=None, location=primary_address(record),
                      address=primary_address(record), address_resolution_status='unresolved')
        for field in ('province', 'province_code', 'ward', 'ward_code', 'street', 'house_number'):
            result.pop(field, None)
    from homenest.data.gateway import provenance
    lineage = provenance(record)
    result['data_provenance'] = {key: lineage[key] for key in
        ('source', 'source_id', 'updated_at', 'data_type', 'verification_status', 'permission_status', 'schema_version')}
    return result


def own_listing_payload(record):
    result = listing_payload(record)
    result['publication_status'] = record.get('publication_status', 'legacy_public')
    if not is_current_address_record(record):
        result['legacy_address'] = legacy_address_value(record)
        for field in ('legacy_province', 'legacy_ward', 'legacy_district'):
            if record.get(field):
                result[field] = record[field]
    # The existing owner detail policy permits the administrator's reason.
    decision = record.get('admin_price_decision') or {}
    result['owner_message'] = decision.get('reason', '') if isinstance(decision, dict) else ''
    result['status_history'] = [
        {key: row.get(key) for key in ('decision', 'reason', 'reviewed_at')}
        for row in record.get('publication_history', []) if isinstance(row, dict)
    ]
    return result


def transaction_unit(record):
    if record.get('status') == 'Bán':
        return 'sale', ''
    if record.get('status') == 'Cho thuê':
        return 'rent', record.get('rental_period') or 'unknown'
    return 'unknown', ''


def stamp(value):
    try:
        moment = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return (moment.replace(tzinfo=timezone(timedelta(hours=7))) if moment.tzinfo is None else moment).timestamp()
    except (ValueError, TypeError, OverflowError):
        return 0


# Connecting words and vague wishes ("gần trung tâm", "giá rẻ", "đẹp") that listings rarely spell out.
_SEARCH_STOPWORDS = frozenset({'o', 'tai', 'gan', 'co', 'va', 'cua', 'mot', 'cho', 'de', 'voi', 'khu', 'vuc',
                                'tim', 'muon', 'can', 'trung', 'tam', 're', 'dep', 'gia', 'tot', 'moi'})


def fold_text(value):
    """Lower-case and strip Vietnamese accents so "can ho" matches "Căn hộ"."""
    import unicodedata
    text = unicodedata.normalize('NFD', str(value or '').casefold().replace('đ', 'd'))
    return ''.join(ch for ch in text if unicodedata.category(ch) != 'Mn')


def search_tokens(query):
    import re
    words = re.findall(r'[0-9a-z]+', fold_text(query))
    meaningful = [word for word in words if word not in _SEARCH_STOPWORDS]
    return meaningful or words


def keyword_matches(record, query):
    """Plain-language search: accents optional, word order free, small words ignored.

    Short queries need every word; longer sentences need about two thirds of them,
    so "căn hộ 2 phòng ngủ gần trung tâm" still finds a 2-bedroom apartment.
    """
    tokens = search_tokens(query)
    if not tokens:
        return True
    bedrooms = number(record.get('bedrooms'))
    haystack = fold_text(' '.join(str(record.get(key, '')) for key in (
        'title', 'location', 'description', 'type', 'status', 'ward', 'province', 'street', 'project_name')))
    if bedrooms:
        haystack += f' {int(bedrooms)} phong ngu {int(bedrooms)}pn'
    words = set(haystack.replace(',', ' ').split())
    hits = sum(1 for token in tokens if token in words or (len(token) > 3 and token in haystack))
    needed = len(tokens) if len(tokens) <= 3 else -(-len(tokens) * 2 // 3)
    return hits >= needed


def matching_listings(records, filters):
    found = []
    for record in public_catalog(records):
        transaction, period = transaction_unit(record)
        if filters.transaction != 'all' and transaction != filters.transaction:
            continue
        if transaction == 'rent' and filters.transaction == 'rent' and period != filters.rental_period:
            continue
        if filters.property_type and record.get('type') != filters.property_type:
            continue
        if not keyword_matches(record, filters.query):
            continue
        if filters.province_code:
            province = resolve_province(record.get('province_code') or record.get('province'))
            if not province or province.code != filters.province_code:
                continue
            if filters.ward_code:
                ward = resolve_ward(province.code, record.get('ward_code') or record.get('ward'))
                if not ward or ward.code != filters.ward_code:
                    continue
        matches = True
        for field, minimum, maximum in (
            ('price', filters.min_price, filters.max_price), ('area', filters.min_area, filters.max_area),
            ('bedrooms', filters.bedrooms, 0), ('bathrooms', filters.bathrooms, 0),
        ):
            value = number(record.get(field))
            if (minimum or maximum) and (value is None or value < minimum or maximum and value > maximum):
                matches = False
                break
        if matches:
            found.append(record)
    if filters.order == 'newest':
        found.sort(key=lambda r: stamp(r.get('published_at') or r.get('created_at')), reverse=True)
    else:
        field = 'price' if filters.order.startswith('price') else 'area'
        sign = -1 if filters.order.endswith('desc') else 1
        # Never rank sale and monthly/daily/yearly rent as one price scale.
        found.sort(key=lambda r: ((transaction_unit(r) if field == 'price' else ('', '')),
            number(r.get(field)) is None, sign * (number(r.get(field)) or 0)))
    return found
