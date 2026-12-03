"""Stage (never activate) a PARTIAL Hà Nội table (NQ 52/2025/NQ-HĐND) read by eye from the scanned annexes.

Hà Nội prices are set per "khu vực" (a group of wards), so each street row is written once for every
ward of its area. Rows come from runtime/government_hanoi_2026/partial_manual.json, transcribed from the
page images (residential VT1, unit 1.000 đồng/m²) and double-checked against the two-engine OCR price
where available.

Usage: python scripts/stage_hanoi_partial.py runtime/government_hanoi_2026 [database]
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

AREAS = {
    'KV1': ['Tây Hồ', 'Ngọc Hà', 'Ba Đình', 'Giảng Võ', 'Ô Chợ Dừa', 'Hoàn Kiếm', 'Văn Miếu - Quốc Tử Giám', 'Cửa Nam',
            'Hai Bà Trưng'],
    'KV3': ['Phú Thượng', 'Xuân Đỉnh', 'Nghĩa Đô', 'Cầu Giấy', 'Yên Hòa', 'Thanh Xuân', 'Khương Đình', 'Phương Liệt',
            'Định Công', 'Tương Mai', 'Hoàng Mai', 'Vĩnh Hưng', 'Lĩnh Nam'],
    'KV6': ['Long Biên', 'Bồ Đề', 'Phúc Lợi', 'Việt Hưng'],
}
ANNEX = {'KV1': 'I', 'KV3': 'III', 'KV6': ''}


def fold(value):
    text = unicodedata.normalize('NFKD', str(value or '').casefold().replace('đ', 'd'))
    return re.sub(r'[^a-z0-9]+', ' ', ''.join(c for c in text if not unicodedata.combining(c))).strip()


def main(folder, database=None):
    folder = Path(folder)
    data = json.loads((folder / 'partial_manual.json').read_text(encoding='utf-8'))
    wards = {fold(w.name.replace('Phường ', '')): w for w in wards_for_province('01')}
    rows, pages = [], {}
    for item in data:
        path = folder / item['file']
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        pages.setdefault(item['file'], set()).add(item['page'] - 1)
        for name in AREAS[item['area']]:
            ward = wards[fold(name)]
            rows.append({'province_code': '01', 'ward_code': ward.code, 'street': item['street'],
                         'segment_from': item['from'], 'segment_to': item['to'], 'land_type': 'residential',
                         'position_code': 'VT1', 'price': item['vt1'], 'unit': '1000VND/m2',
                         'source_page': str(item['page']), 'source_pdf_page': str(item['page']),
                         'source_annex': ANNEX[item['area']], 'source_sha256': digest,
                         'conditions': f"Bảng một phần (tuyến chính), {item['area'].replace('KV', 'Khu vực ')}, "
                                       f"NQ 52/2025/NQ-HĐND; đọc thủ công từ bản scan"})
    excerpt = pdfium.PdfDocument.new()
    for name, wanted in sorted(pages.items()):
        excerpt.import_pages(pdfium.PdfDocument(str(folder / name)), sorted(wanted))
    out = folder / 'partial_excerpt.pdf'
    excerpt.save(str(out))
    streets = len({(d['area'], d['street']) for d in data})
    note = (f'BẢNG MỘT PHẦN: {len(data)} đoạn của {streets} tuyến (tuyến giá đất ở VT1 cao nhất khu vực 1 và tuyến có tin '
            f'đăng trong HomeNest), đọc thủ công từ bản scan Phụ lục 01, 03, 06 NQ 52/2025/NQ-HĐND; mỗi dòng được ghi cho '
            f'mọi phường của khu vực. Đường không có trong bảng này nghĩa là CHƯA NẠP. Cần đối chiếu với bản gốc và kiểm '
            f'tra văn bản sửa đổi trước khi kích hoạt.')
    metadata = {'document_number': '52/2025/NQ-HĐND', 'province_code': '01',
                'title': 'Bảng giá đất ở Hà Nội – tuyến chính (bảng một phần)', 'issued_on': '2025-11-26',
                'effective_from': '2026-01-01', 'source_url': 'https://hanoi.gov.vn/', 'coverage_note': note}
    store = GovernmentLandStore(database)
    document = store.stage(out.read_bytes(), 'hanoi-tuyen-chinh-excerpt.pdf', metadata, actor='system:import-partial-2026')
    document = store.replace_staged_rows(document['id'], rows, expected_checksum=document['checksum'],
                                         actor='system:import-partial-2026')
    print('hanoi', document['id'], document['status'], document['extraction']['row_count'], 'rows from', len(data), 'segments')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
