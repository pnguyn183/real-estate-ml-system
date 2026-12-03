"""Stage (never activate) the partial main-street tables made by extract_partial_land_prices.py.

The stored PDF is an excerpt holding only the cited pages (the original annexes exceed the 250-page
limit); every row keeps the SHA-256 and page number of the original file. An administrator must
compare the rows with the official gazette copy and check amendments before activating.

Usage: python scripts/stage_partial_land_prices.py PROVINCE_KEY runtime/gov_partial_2026 [database]
"""
import json
import sys
from pathlib import Path

import pypdfium2 as pdfium

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from homenest.government_land.government_land_store import GovernmentLandStore  # noqa: E402

META = {
    'haiphong': {'province_code': '31', 'document_number': '85/NQ-HĐND', 'issued_on': '2025-12-11',
                 'source_url': 'https://haiphong.gov.vn/', 'name': 'Hải Phòng', 'annexes': 'Phụ lục II, III'},
    'vinhlong': {'province_code': '86', 'document_number': '39/2025/NQ-HĐND', 'issued_on': '2025-12-22',
                 'source_url': 'https://vinhlong.gov.vn/', 'name': 'Vĩnh Long', 'annexes': 'Phụ lục giá đất ở đô thị và nông thôn'},
    'tayninh': {'province_code': '80', 'document_number': '49/2025/NQ-HĐND', 'issued_on': '2025-12-29',
                'source_url': 'https://tayninh.gov.vn/', 'name': 'Tây Ninh', 'annexes': 'Phụ lục II'},
}


def main(key, folder, database=None):
    meta = META[key]
    folder = Path(folder) / key
    rows = json.loads((folder / 'partial_rows.json').read_text(encoding='utf-8'))
    excerpt = pdfium.PdfDocument.new()
    for name in sorted({r['_file'] for r in rows}):
        pages = sorted({int(r['source_page']) - 1 for r in rows if r['_file'] == name})
        excerpt.import_pages(pdfium.PdfDocument(str(folder / name)), pages)
    path = folder / 'excerpt.pdf'
    excerpt.save(str(path))
    clean_rows = [{k: v for k, v in r.items() if not k.startswith('_')} for r in rows]
    streets = len({(r['ward_code'], r['street']) for r in rows})
    note = (f'BẢNG MỘT PHẦN: chỉ {len(rows)} đoạn của {streets} tuyến chính (tuyến có giá đất ở VT1 cao nhất và tuyến có '
            f'tin đăng trong HomeNest), trích từ {meta["annexes"]} NQ {meta["document_number"]}. Đường không có trong '
            f'bảng này nghĩa là CHƯA NẠP, không phải không có giá. Tệp PDF gốc lấy từ bản lưu thuviennhadat.vn; tệp '
            f'lưu ở đây chỉ gồm các trang được trích. Cần đối chiếu với bản trên Công báo/cổng tỉnh và kiểm tra văn '
            f'bản sửa đổi trước khi kích hoạt.')
    metadata = {'document_number': meta['document_number'], 'province_code': meta['province_code'],
                'title': f'Bảng giá đất ở {meta["name"]} – tuyến chính (bảng một phần)',
                'issued_on': meta['issued_on'], 'effective_from': '2026-01-01', 'source_url': meta['source_url'],
                'coverage_note': note}
    store = GovernmentLandStore(database)
    document = store.stage(path.read_bytes(), f'{key}-tuyen-chinh-excerpt.pdf', metadata, actor='system:import-partial-2026')
    document = store.replace_staged_rows(document['id'], clean_rows, expected_checksum=document['checksum'],
                                         actor='system:import-partial-2026')
    print(key, document['id'], document['status'], document['extraction']['row_count'], 'rows staged')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
