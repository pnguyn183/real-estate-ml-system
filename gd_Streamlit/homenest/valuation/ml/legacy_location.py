"""Old province + district for a current ward, so the ML model export can read the location.

The model (export 20/11/2026) learned pre-2025 districts such as ``quan-1``; it does not know any
ward created on 01/07/2025 and silently ignores them, so every ward used to get the same price.
The crosswalk comes from the official merger resolution (see scripts/build_hcm_legacy_districts.py)
and is used only for the model's input; addresses shown and stored in HomeNest stay current.
"""
from __future__ import annotations

from functools import lru_cache
import json

from homenest.paths import PROJECT_ROOT

_CROSSWALKS = ('assets/data/legacy_districts_hcm_2025.json',)


@lru_cache(maxsize=1)
def _wards():
    rows = {}
    for relative in _CROSSWALKS:
        path = PROJECT_ROOT / relative
        if not path.is_file():
            continue
        payload = json.loads(path.read_text(encoding='utf-8'))
        source = payload['metadata']['source']
        for row in payload['wards']:
            rows[row['ward_code']] = {**row, 'source': source}
    return rows


def legacy_location(ward_code):
    """The crosswalk row for a current ward code, or None when no official mapping is loaded."""
    row = _wards().get(ward_code) if isinstance(ward_code, str) else None
    return dict(row) if row else None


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
    else:
        note = (f"{row['ward_name']} thuộc {row['legacy_district']} cũ, nhưng dữ liệu huấn luyện của model không có "
                'quận/huyện này; giá chỉ phân biệt theo tỉnh cũ, chưa theo khu vực.')
    summary['note'] = note
    return summary
