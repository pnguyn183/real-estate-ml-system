"""Old province + district for a current ward, so the ML model export can read the location.

The model (export 20/11/2026) learned pre-2025 districts such as ``quan-1``; it does not know any
ward created on 01/07/2025 and silently ignores them, so every ward used to get the same price.
HCM uses the official merger resolution (scripts/build_hcm_legacy_districts.py); the other 33
provinces use the old unit whose code the new ward inherited (scripts/build_legacy_units_by_code.py).
Both are used only for the model's input; addresses shown and stored in HomeNest stay current.
"""
from __future__ import annotations

from functools import lru_cache
import json
import re
import unicodedata

from homenest.paths import PROJECT_ROOT

# Later files win, so the resolution-based HCM table overrides the code-based one.
_CROSSWALKS = ('assets/data/legacy_units_by_code_2025.json', 'assets/data/legacy_districts_hcm_2025.json')


@lru_cache(maxsize=1)
def _wards():
    rows = {}
    for relative in _CROSSWALKS:
        path = PROJECT_ROOT / relative
        if not path.is_file():
            continue
        payload = json.loads(path.read_text(encoding='utf-8'))
        source = payload['metadata']['source']
        province_code = payload['metadata'].get('province_code')
        for row in payload['wards']:
            rows[row['ward_code']] = {'province_code': province_code, **row, 'source': source}
    return rows


def legacy_location(ward_code):
    """The crosswalk row for a current ward code, or None when no official mapping is loaded."""
    row = _wards().get(ward_code) if isinstance(ward_code, str) else None
    return dict(row) if row else None


def _plain(value):
    text = unicodedata.normalize('NFKD', str(value).replace('đ', 'd').replace('Đ', 'D'))
    text = ''.join(c for c in text if not unicodedata.combining(c)).lower()
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', text).split())


# Districts merged before 2025 that listings still name. Quận 2, Quận 9 and Quận Thủ Đức became
# Thành phố Thủ Đức (Nghị quyết 1111/NQ-UBTVQH14, 09/12/2020). "Quận Thủ Đức" already matches the
# named pattern of Thủ Đức; the numbered districts need an alias.
_EARLIER_NAMES = {('ho-chi-minh', 'thu-duc'): ('Quận 2', 'Quận 9')}


def _district_pattern(name):
    number = re.fullmatch(r'Quận\s+(\d+)', name)
    if number:
        return rf'\b(?:quan|q)\s*0?{number.group(1)}\b'
    core = _plain(re.sub(r'^(Quận|Huyện|Thành phố|Thị xã)\s+', '', name))
    return rf'\b(?:quan|huyen|thanh pho|tp|thi xa|tx|q)\s+{re.escape(core)}\b'


@lru_cache(maxsize=64)
def _district_patterns(province_code):
    """Old district names of one current province as (regex, key) pairs, e.g. "Quận 11", "Q.11",
    "Quận Bình Thạnh", "TP Thủ Đức". A bare name is not enough: streets share district names."""
    districts = {}
    for row in _wards().values():
        if row.get('province_code') == province_code:
            districts[(row['legacy_province_slug'], row['legacy_district_slug'])] = row['legacy_district']
    patterns = []
    for key, name in districts.items():
        for alias in (name, *_EARLIER_NAMES.get(key, ())):
            patterns.append((re.compile(_district_pattern(alias)), key))
    return tuple(patterns)


@lru_cache(maxsize=1)
def _current_province_by_legacy_slug():
    found = {}
    for row in _wards().values():
        found.setdefault(row['legacy_province_slug'], set()).add(row['province_code'])
    # In 07/2025 every old province merged whole into one new province; keep only unique answers.
    return {slug: next(iter(codes)) for slug, codes in found.items() if len(codes) == 1}


def current_province_code(legacy_province_slug):
    """Current province code of a pre-07/2025 province slug ('binh-duong' -> '79'), or None."""
    return _current_province_by_legacy_slug().get(legacy_province_slug)


def district_key_for_ward(ward_code):
    """(old province slug, old district slug) of a current ward, or None."""
    row = legacy_location(ward_code)
    return (row['legacy_province_slug'], row['legacy_district_slug']) if row else None


def district_key_for_listing(record):
    """Old district of a listing: from its current ward, else from the old district written in
    its address (crawled listings often have "Phường 11, Quận 11" but no current ward). None when
    the address names no old district of its province, or names more than one."""
    if not isinstance(record, dict) and not hasattr(record, 'get'):
        return None
    key = district_key_for_ward(record.get('ward_code'))
    if key or not isinstance(record.get('province_code'), str):
        return key
    patterns = _district_patterns(record['province_code'])
    for field in ('location', 'address', 'title'):
        text = record.get(field)
        if not isinstance(text, str) or not text.strip():
            continue
        plain = _plain(text)
        found = {key for pattern, key in patterns if pattern.search(plain)}
        if len(found) == 1:
            return found.pop()
        if found:
            return None
    return None


def district_name(key):
    for row in _wards().values():
        if (row['legacy_province_slug'], row['legacy_district_slug']) == key:
            return f"{row['legacy_district']} ({row['legacy_province']})"
    return None


def mapping_summary(row, ward_name=None):
    """Plain-language description stored with the prediction and shown to the member."""
    if row is None:
        return {'status': 'unmapped', 'recognized': False,
                'note': (f'Model chưa nhận ra vị trí {ward_name or "này"}: chưa có bảng quy đổi sang quận/huyện cũ, '
                         'nên giá chưa phân biệt theo khu vực trong tỉnh/thành.')}
    summary = {'status': 'mapped' if row['model_knows_district'] else 'district_unknown_to_model',
               'recognized': bool(row['model_knows_district']),
               'ward': row['ward_name'], 'legacy_province': row['legacy_province'],
               'legacy_district': row['legacy_district'], 'also_from': list(row['also_from']),
               'source': row['source']}
    if row['model_knows_district']:
        note = (f"{row['ward_name']} được quy đổi sang {row['legacy_district']} ({row['legacy_province']}) "
                f"theo {row['source']} để model đọc được vị trí.")
        if row['also_from']:
            note += f" Phường/xã này còn gồm một phần đất của {', '.join(row['also_from'])}."
    elif row.get('model_knows_province', True):
        note = (f"{row['ward_name']} thuộc {row['legacy_district']} ({row['legacy_province']}) cũ, nhưng dữ liệu huấn luyện "
                'của model không có quận/huyện này; giá chỉ phân biệt theo tỉnh cũ, chưa theo khu vực.')
    else:
        note = (f"{row['ward_name']} thuộc {row['legacy_district']} ({row['legacy_province']}) cũ; dữ liệu huấn luyện của "
                'model không có tỉnh/thành và quận/huyện này, nên giá chưa phân biệt theo khu vực.')
    summary['note'] = note
    return summary
