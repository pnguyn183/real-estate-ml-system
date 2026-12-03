"""Old province + district for every current ward outside HCM, from the ward code it inherited.

Each ward created on 01/07/2025 kept the GSO code of one of the wards merged into it, so the
pre-reform catalog gives that ward's old province and district. Checked against the
hand-built HCM table from Nghị quyết 1685/NQ-UBTVQH15: 161 of 168 wards agree, and the 7 others
are wards made from several districts (the code points to another contributing district) or the
short-lived Huyện Long Đất. HCM keeps its resolution-based table (build_hcm_legacy_districts.py).

Input: the pre-reform catalog vn_only_simplified_json_generated_data_vn_units.json, tag v2.4.1 of
https://github.com/thanglequoc/vietnamese-provinces-database (MIT; the source of HomeNest's
current address catalog). Only the derived crosswalk is kept in the repository.

  .venv\\Scripts\\python.exe scripts\\build_legacy_units_by_code.py <path to old catalog json>
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))
from build_hcm_legacy_districts import _model_categories, district_slug  # noqa: E402

TARGET = ROOT / 'assets/data/legacy_units_by_code_2025.json'
SOURCE_URL = ('https://github.com/thanglequoc/vietnamese-provinces-database/blob/v2.4.1/json/'
              'vn_only_simplified_json_generated_data_vn_units.json')
# Special zones whose code is new: same island district before the reform.
NEW_CODES = {'11948': ('31', 'Huyện Bạch Long Vĩ'), '19742': ('45', 'Huyện Cồn Cỏ'),
             '20333': ('48', 'Huyện Hoàng Sa'), '21548': ('51', 'Huyện Lý Sơn')}
HCM = '79'
# Huế city was split into these two districts on 01/01/2025; the model learned the city as "hue".
ALIASES = {('hue', 'phu-xuan'): 'hue', ('hue', 'thuan-hoa'): 'hue'}
# District names used in several old provinces: the model's one-hot ignores the province, and the
# crawled data (Mongo training_features) has each of these in one province only.
OWNERS = {'tan-phu': 'ho-chi-minh', 'binh-tan': 'ho-chi-minh', 'hoang-mai': 'ha-noi', 'chau-thanh': 'long-an'}


def province_slug(name):
    return district_slug(re.sub(r'^Tỉnh\s+', '', name))


def main(path):
    raw = Path(path).read_bytes()
    old = json.loads(raw.decode('utf-8'))
    if len(old) != 63:
        raise SystemExit('Cần danh mục 63 tỉnh/thành trước sắp xếp 2025.')
    by_ward, provinces = {}, {}
    for province in old:
        provinces[province['Code']] = province['FullName']
        for district in province.get('District') or []:
            for ward in district.get('Ward') or []:
                by_ward[ward['Code']] = (province['FullName'], district['FullName'], ward['FullName'])
    known = _model_categories()
    current = json.loads((ROOT / 'assets/data/vn_administrative_units.json').read_text(encoding='utf-8'))
    rows = []
    for province in current['provinces']:
        if province['code'] == HCM:
            continue
        for ward in province['wards']:
            if ward['code'] in by_ward:
                old_province, old_district, old_ward = by_ward[ward['code']]
            elif ward['code'] in NEW_CODES:
                code, old_district = NEW_CODES[ward['code']]
                old_province, old_ward = provinces[code], None
            else:
                raise SystemExit(f"{ward['name']} ({ward['code']}): không tìm thấy đơn vị cũ.")
            p_slug, d_slug = province_slug(old_province), district_slug(old_district)
            # The training data sometimes kept "Thị xã" in the slug (thi-xa-long-khanh).
            d_slug = ALIASES.get((p_slug, d_slug), d_slug)
            if d_slug not in known['district_slug'] and f'thi-xa-{d_slug}' in known['district_slug']:
                d_slug = f'thi-xa-{d_slug}'
            same_name_elsewhere = d_slug in OWNERS and OWNERS[d_slug] != p_slug
            rows.append({'ward_code': ward['code'], 'ward_name': ward['name'], 'province_code': province['code'],
                         'legacy_province': re.sub(r'^Tỉnh\s+', '', old_province), 'legacy_province_slug': p_slug,
                         'legacy_district': old_district, 'legacy_district_slug': d_slug,
                         'inherited_from_ward': old_ward, 'also_from': [],
                         'model_knows_province': p_slug in known['province_slug'],
                         'model_knows_district': d_slug in known['district_slug'] and p_slug in known['province_slug']
                         and not same_name_elsewhere})
    from homenest.valuation.ml.export_runtime import MODEL_SHA256, VERSION
    payload = {'metadata': {
        'purpose': 'Quy đổi phường/xã mới (ngoài TP.HCM) sang tỉnh và quận/huyện cũ để làm đầu vào cho model giá.',
        'source': 'mã đơn vị hành chính mà phường/xã mới kế thừa (danh mục trước 07/2025)',
        'source_catalog': SOURCE_URL, 'source_sha256': hashlib.sha256(raw).hexdigest(),
        'rule': ('Phường/xã mới giữ mã của một đơn vị cũ được sáp nhập; quận/huyện của đơn vị đó được dùng. '
                 'Phường/xã ghép từ nhiều quận/huyện có thể còn gồm đất của quận/huyện khác.'),
        'model_version': VERSION, 'model_sha256': MODEL_SHA256, 'count': len(rows)},
        'wards': rows}
    TARGET.write_text(json.dumps(payload, ensure_ascii=False, indent=0) + '\n', encoding='utf-8')
    print(f'Wrote {TARGET.relative_to(ROOT)}: {len(rows)} wards, '
          f"{sum(r['model_knows_province'] for r in rows)} with a province the model knows, "
          f"{sum(r['model_knows_district'] for r in rows)} with a district it knows.")
    for code in sorted({r['province_code'] for r in rows}):
        part = [r for r in rows if r['province_code'] == code]
        districts = sorted({r['legacy_district'] for r in part if r['model_knows_district']})
        print(f"{code} {len(part):3d} wards | province known {sum(r['model_knows_province'] for r in part):3d} | "
              f"district known {sum(r['model_knows_district'] for r in part):3d} {', '.join(districts)}")


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
