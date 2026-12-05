"""Build the HCM crosswalk "new ward (from 07/2025) -> old province + district" for the ML model.

The price model export (20/11/2026) was trained on pre-2025 addresses, so it only knows old
districts such as ``quan-1`` or ``thu-duc``. HomeNest stores the current wards. This script reads
Article 1 of Nghị quyết 1685/NQ-UBTVQH15 (saved in assets/data/sources) and writes
assets/data/legacy_districts_hcm_2025.json, used only when building the ML model's input.

The resolution names the component wards; the district of each clause below was annotated
from the resolution's own parenthesised districts and the pre-merger administrative map.
"primary" is the district of the wards merged in full ("toàn bộ"); if those come from several
districts, the one with most such wards, then the first listed. Other districts that contribute
land are kept in ``also_from`` so the UI can say the ward is mixed.

Run from gd_Streamlit:
  .venv\\Scripts\\python.exe scripts\\build_hcm_legacy_districts.py
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SOURCE = ROOT / 'assets/data/sources/nq_1685_2025_tphcm_dieu_1.txt'
TARGET = ROOT / 'assets/data/legacy_districts_hcm_2025.json'
EXPORT = ROOT.parent / 'real-estate-ml-system/model-export/real-estate-price-model-20261120_092027'

HCM, BD, VT = 'TP Hồ Chí Minh', 'Bình Dương', 'Bà Rịa - Vũng Tàu'
PROVINCE_SLUGS = {HCM: 'ho-chi-minh', BD: 'binh-duong', VT: 'ba-ria-vung-tau'}


def _span(first, last, province, primary, *also):
    return {n: (province, primary, list(also)) for n in range(first, last + 1)}


# clause -> (old province, primary old district, other contributing districts)
CLAUSES = {
    **_span(1, 4, HCM, 'Quận 1'), **_span(5, 7, HCM, 'Quận 3'), **_span(8, 10, HCM, 'Quận 4'),
    **_span(11, 13, HCM, 'Quận 5'), **_span(14, 15, HCM, 'Quận 6'),
    16: (HCM, 'Quận 6', ['Quận 8']), 17: (HCM, 'Quận 6', []),
    **_span(18, 21, HCM, 'Quận 7'), **_span(22, 23, HCM, 'Quận 8'),
    24: (HCM, 'Quận 8', ['Huyện Bình Chánh']),
    **_span(25, 27, HCM, 'Quận 10'), **_span(28, 31, HCM, 'Quận 11'), **_span(32, 36, HCM, 'Quận 12'),
    **_span(37, 38, HCM, 'Quận Bình Tân'),
    39: (HCM, 'Quận Bình Tân', ['Huyện Bình Chánh']), 40: (HCM, 'Quận Bình Tân', []),
    41: (HCM, 'Quận Bình Tân', ['Quận Tân Phú']),
    **_span(42, 46, HCM, 'Quận Bình Thạnh'), **_span(47, 52, HCM, 'Quận Gò Vấp'),
    **_span(53, 55, HCM, 'Quận Phú Nhuận'), **_span(56, 61, HCM, 'Quận Tân Bình'),
    **_span(62, 66, HCM, 'Quận Tân Phú'), **_span(67, 78, HCM, 'Thành phố Thủ Đức'),
    **_span(79, 80, BD, 'Thành phố Dĩ An'), 81: (BD, 'Thành phố Dĩ An', ['Thành phố Tân Uyên']),
    **_span(82, 86, BD, 'Thành phố Thuận An'), **_span(87, 90, BD, 'Thành phố Thủ Dầu Một'),
    91: (BD, 'Thành phố Bến Cát', []), 92: (BD, 'Thành phố Thủ Dầu Một', ['Thành phố Bến Cát']),
    93: (BD, 'Thành phố Bến Cát', ['Huyện Dầu Tiếng']), 94: (BD, 'Thành phố Bến Cát', ['Huyện Bàu Bàng']),
    95: (BD, 'Huyện Bàu Bàng', ['Thành phố Bến Cát']), 96: (BD, 'Thành phố Bến Cát', ['Huyện Bàu Bàng']),
    97: (BD, 'Thành phố Tân Uyên', ['Huyện Bắc Tân Uyên']), 98: (BD, 'Huyện Bắc Tân Uyên', ['Thành phố Tân Uyên']),
    99: (BD, 'Thành phố Tân Uyên', ['Huyện Bắc Tân Uyên']), **_span(100, 101, BD, 'Thành phố Tân Uyên'),
    **_span(102, 105, VT, 'Thành phố Vũng Tàu'), **_span(106, 108, VT, 'Thành phố Bà Rịa'),
    **_span(109, 112, VT, 'Thành phố Phú Mỹ'),
    **_span(113, 113, HCM, 'Huyện Bình Chánh'), 114: (HCM, 'Huyện Bình Chánh', ['Quận Bình Tân']),
    115: (HCM, 'Huyện Bình Chánh', []), 116: (HCM, 'Huyện Bình Chánh', ['Quận Bình Tân', 'Quận 8']),
    **_span(117, 118, HCM, 'Huyện Bình Chánh'), 119: (HCM, 'Huyện Bình Chánh', ['Quận 8']),
    **_span(120, 122, HCM, 'Huyện Cần Giờ'), **_span(123, 129, HCM, 'Huyện Củ Chi'),
    **_span(130, 133, HCM, 'Huyện Hóc Môn'), **_span(134, 135, HCM, 'Huyện Nhà Bè'),
    **_span(136, 137, BD, 'Huyện Bắc Tân Uyên'), **_span(138, 141, BD, 'Huyện Phú Giáo'),
    **_span(142, 143, BD, 'Huyện Bàu Bàng'), **_span(144, 147, BD, 'Huyện Dầu Tiếng'),
    148: (VT, 'Thành phố Phú Mỹ', []),
    # Long Điền and Đất Đỏ were merged into huyện Long Đất on 01/01/2025; the model's listings
    # predate that, so the two former districts are kept.
    **_span(149, 150, VT, 'Huyện Long Điền'), **_span(151, 152, VT, 'Huyện Đất Đỏ'),
    **_span(153, 158, VT, 'Huyện Châu Đức'), **_span(159, 162, VT, 'Huyện Xuyên Mộc'),
    163: (VT, 'Huyện Côn Đảo', []),
}
# Units the resolution keeps unchanged (khoản 164).
UNCHANGED = {'Phường Thới Hòa': (BD, 'Thành phố Bến Cát'), 'Xã Long Sơn': (VT, 'Thành phố Vũng Tàu'),
             'Xã Hòa Hiệp': (VT, 'Huyện Xuyên Mộc'), 'Xã Bình Châu': (VT, 'Huyện Xuyên Mộc'),
             'Xã Thạnh An': (HCM, 'Huyện Cần Giờ')}


def district_slug(name):
    """Same spelling as the training data: "Quận 1" -> quan-1, "Thành phố Thủ Đức" -> thu-duc."""
    name = re.sub(r'^(Thành phố|Huyện|Thị xã)\s+', '', name)
    name = re.sub(r'^Quận\s+(?=\D)', '', name)
    text = unicodedata.normalize('NFKD', name.replace('đ', 'd').replace('Đ', 'D'))
    text = ''.join(c for c in text if not unicodedata.combining(c)).lower()
    return re.sub(r'[^a-z0-9]+', '-', text).strip('-')


def _clauses():
    text = unicodedata.normalize('NFC', SOURCE.read_text(encoding='utf-8'))
    found = {}
    for match in re.finditer(r'^(\d{1,3})\.\s+(.+)$', text, flags=re.M):
        number, body = int(match.group(1)), match.group(2).strip()
        name = re.search(r'có tên gọi là\s+(phường|xã|đặc khu)\s+(.+?)\.?$', body)
        if number in CLAUSES:
            if not name:
                raise SystemExit(f'Khoản {number}: không đọc được tên đơn vị mới.')
            found[number] = (f'{name.group(1).capitalize()} {name.group(2).strip()}', body)
    missing = sorted(set(CLAUSES) - set(found))
    if missing:
        raise SystemExit(f'Thiếu khoản trong văn bản nguồn: {missing}')
    return found


def _model_categories():
    sys.path.insert(0, str(EXPORT / 'src'))
    import joblib
    model = joblib.load(EXPORT / 'model/price_model.joblib')['model']
    _, pipeline, columns = model.named_steps['preprocessor'].transformers_[1]
    encoder = pipeline.steps[-1][1]
    return {column: {str(v) for v in values} for column, values in zip(columns, encoder.categories_)}


def main():
    from homenest.listings.listing_address import resolve_province, resolve_ward, wards_for_province
    from homenest.valuation.ml.export_runtime import MODEL_SHA256, VERSION
    province = resolve_province('Hồ Chí Minh')
    known = _model_categories()
    units = [(n, name, body, *CLAUSES[n]) for n, (name, body) in sorted(_clauses().items())]
    units += [(None, name, 'Không thực hiện sắp xếp (khoản 164).', p, d, []) for name, (p, d) in UNCHANGED.items()]
    rows, problems = [], []
    for number, name, body, old_province, primary, also in units:
        # Exact name first: "Xã Thanh An" and "Xã Thạnh An" differ only by a diacritic.
        ward = next((w for w in wards_for_province(province.code) if w.name == name), None) \
            or resolve_ward(province.code, name)
        if ward is None:
            problems.append(f'{name}: không có trong danh mục phường/xã HomeNest')
            continue
        slug, province_slug = district_slug(primary), PROVINCE_SLUGS[old_province]
        rows.append({'ward_code': ward.code, 'ward_name': ward.name, 'clause': number,
                     'legacy_province': old_province, 'legacy_province_slug': province_slug,
                     'legacy_district': primary, 'legacy_district_slug': slug,
                     'also_from': also, 'model_knows_district': slug in known['district_slug']
                     and province_slug in known['province_slug'], 'resolution_text': body})
    if problems or len(rows) != 168 or len({r['ward_code'] for r in rows}) != 168:
        raise SystemExit('\n'.join(problems) or f'Cần 168 phường/xã, có {len(rows)}.')
    payload = {'metadata': {
        'purpose': 'Quy đổi phường/xã mới của TP.HCM sang tỉnh và quận/huyện cũ để làm đầu vào cho model giá.',
        'source': 'Nghị quyết số 1685/NQ-UBTVQH15 ngày 16/6/2025, Điều 1',
        'source_file': str(SOURCE.relative_to(ROOT)).replace('\\', '/'),
        'rule': 'legacy_district là quận/huyện của các phường/xã được nhập toàn bộ; also_from là quận/huyện khác góp một phần.',
        'model_version': VERSION, 'model_sha256': MODEL_SHA256,
        'province_code': province.code, 'count': len(rows)},
        'wards': sorted(rows, key=lambda r: r['ward_code'])}
    TARGET.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    unknown = sorted({r['legacy_district'] for r in rows if not r['model_knows_district']})
    print(f'Wrote {TARGET.relative_to(ROOT)}: {len(rows)} wards, '
          f"{sum(r['model_knows_district'] for r in rows)} with a district the model knows.")
    print('Districts the model never saw:', ', '.join(unknown))


if __name__ == '__main__':
    main()
