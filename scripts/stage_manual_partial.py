"""Stage (never activate) a PARTIAL main-street table transcribed by eye from an official annex.

Input JSON: {"province_code", "province_name", "document_number", "issued_on", "source_url", "pdf",
             "annex", "rows": [{"ward", "street", "from", "to", "vt1", "page"}]}   (vt1 in 1.000 đồng/m²)
Optional keys: "annex_code" (I-V, stored per row), "unit" ('1000VND/m2' default or 'VND/m2'), "source_kind" ('bản scan' default),
"mirror_url", "extra_note" (e.g. amending resolutions), and per row "pdf" when the annex is split
into several files. When a page has a text layer, each VT1 price must appear on that page
(set "skip_text_check": true only when the text layer is unreadable, e.g. broken font encoding).

Usage: python scripts/stage_manual_partial.py runtime/gov_partial_2026/hue/partial_manual.json [database]
"""
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path

import pypdfium2 as pdfium

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from homenest.government_land.government_land_store import GovernmentLandStore  # noqa: E402
from homenest.listings.listing_address import wards_for_province  # noqa: E402


def fold(value):
    text = unicodedata.normalize('NFKD', str(value or '').casefold().replace('đ', 'd'))
    return re.sub(r'[^a-z0-9]+', ' ', ''.join(c for c in text if not unicodedata.combining(c))).strip()


def digits(value):
    return re.sub(r'\D', '', str(value))


def check_page_text(documents, rows):
    """Return rows whose price is missing from a page that has a text layer (scans are skipped)."""
    problems = []
    for item in rows:
        page = documents[item['_pdf']][int(item['page']) - 1].get_textpage().get_text_range()
        numbers = {digits(token) for token in re.findall(r'\d[\d.,]*\d|\d', page)}
        if len(page.strip()) > 200 and digits(item['vt1']) not in numbers:
            problems.append(f"{item['street']} {item['vt1']} (trang {item['page']})")
    return problems


def main(spec_path, database=None):
    spec_path = Path(spec_path)
    spec = json.loads(spec_path.read_text(encoding='utf-8'))
    unit = spec.get('unit', '1000VND/m2')
    source_kind = spec.get('source_kind', 'bản scan')
    for item in spec['rows']:
        item['_pdf'] = item.get('pdf', spec['pdf'])
    names = sorted({item['_pdf'] for item in spec['rows']})
    documents = {name: pdfium.PdfDocument(str(spec_path.parent / name)) for name in names}
    digests = {name: hashlib.sha256((spec_path.parent / name).read_bytes()).hexdigest() for name in names}
    problems = [] if spec.get('skip_text_check') else check_page_text(documents, spec['rows'])
    if problems:
        raise SystemExit('Giá không khớp lớp chữ của trang: ' + '; '.join(problems))
    wards = {fold(re.sub(r'^(Phường|Xã|Đặc khu)\s+', '', w.name)): w for w in wards_for_province(spec['province_code'])}
    rows = []
    for item in spec['rows']:
        ward = wards[fold(item['ward'])]
        file_note = f", tệp {item['_pdf']}" if len(names) > 1 else ''
        rows.append({'province_code': spec['province_code'], 'ward_code': ward.code, 'street': item['street'],
                     'segment_from': item['from'], 'segment_to': item['to'], 'land_type': 'residential',
                     'position_code': 'VT1', 'price': item['vt1'], 'unit': unit,
                     'source_page': str(item['page']) + file_note, 'source_pdf_page': str(item['page']),
                     'source_annex': spec.get('annex_code', ''), 'source_sha256': digests[item['_pdf']],
                     'conditions': f"Bảng một phần (tuyến chính), Phụ lục {spec['annex']} NQ {spec['document_number']}; "
                                   f"đọc thủ công từ {source_kind}"})
    excerpt = pdfium.PdfDocument.new()
    for name in names:
        pages = sorted({int(r['page']) - 1 for r in spec['rows'] if r['_pdf'] == name})
        excerpt.import_pages(documents[name], pages)
    out = spec_path.parent / 'partial_excerpt.pdf'
    excerpt.save(str(out))
    streets = len({(r['ward'], r['street']) for r in spec['rows']})
    mirror = spec.get('mirror_url', 'thuviennhadat.vn')
    note = (f'BẢNG MỘT PHẦN: {len(rows)} đoạn của {streets} tuyến (tuyến giá đất ở VT1 cao nhất và tuyến có tin đăng trong '
            f'HomeNest), đọc thủ công từ {source_kind} Phụ lục {spec["annex"]} NQ {spec["document_number"]} (bản lưu '
            f'{mirror}). Đường không có trong bảng này nghĩa là CHƯA NẠP. Cần đối chiếu với bản gốc và kiểm tra '
            f'văn bản sửa đổi trước khi kích hoạt.')
    if spec.get('extra_note'):
        note += ' ' + spec['extra_note']
    metadata = {'document_number': spec['document_number'], 'province_code': spec['province_code'],
                'title': f'Bảng giá đất ở {spec["province_name"]} – tuyến chính (bảng một phần)',
                'issued_on': spec['issued_on'], 'effective_from': spec.get('effective_from', '2026-01-01'),
                'source_url': spec['source_url'], 'coverage_note': note}
    store = GovernmentLandStore(database)
    document = store.stage(out.read_bytes(), f'{spec_path.parent.name}-tuyen-chinh-excerpt.pdf', metadata,
                           actor='system:import-partial-2026')
    document = store.replace_staged_rows(document['id'], rows, expected_checksum=document['checksum'],
                                         actor='system:import-partial-2026')
    print(spec['province_name'], document['id'], document['status'], document['extraction']['row_count'], 'rows')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
