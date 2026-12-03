"""Extract residential prices (VT1–VT5) from Đà Nẵng NQ 28/2026/NQ-HĐND, Phụ lục IIA and IIB.

Both annexes carry a native text layer, so no OCR is involved. Output: one JSON file of
rows in the government_land_import row schema, plus a CSV for human review.

* Phụ lục IIA lists streets of the former Đà Nẵng city without a ward column; its
  footnote (*) applies every row to 12 current wards, so each street row is written once
  per ward listed there.
* Phụ lục IIB is divided by ward ("1. Phường An Thắng"); a row belongs to that ward only.

Usage: python scripts/extract_danang_land_prices.py runtime/government_danang_2026
"""
import csv
import json
import re
import sys
import unicodedata
from hashlib import sha256
from pathlib import Path

import pdfplumber

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from homenest.listings.listing_address import wards_for_province  # noqa: E402

PROVINCE = '48'
IIA_WARDS = ['An Hải', 'An Khê', 'Cẩm Lệ', 'Hải Châu', 'Hải Vân', 'Hòa Cường', 'Hòa Khánh', 'Hòa Xuân',
             'Liên Chiểu', 'Ngũ Hành Sơn', 'Sơn Trà', 'Thanh Khê']
PRICE = re.compile(r'^\d{1,3}(?:\.\d{3})*$')


def fold(value):
    text = unicodedata.normalize('NFKD', str(value or '').casefold().replace('đ', 'd'))
    text = ''.join(c for c in text if not unicodedata.combining(c))
    return ' '.join(text.replace('hoa ', 'hoa ').split())


def clean(value):
    return ' '.join(unicodedata.normalize('NFC', str(value or '')).split())


WARDS = {fold(w.name.split(' ', 1)[1]): w for w in wards_for_province(PROVINCE) if w.name.startswith('Phường')}


def ward_code(name):
    ward = WARDS.get(fold(name))
    if ward is None:
        raise ValueError(f'Không tìm thấy phường "{name}" trong danh mục hành chính hiện tại.')
    return ward.code


def rows_from_table(table, state):
    """Yield (street, from, to, [vt1..vt5], ward_header) from one pdfplumber table, carrying state across pages."""
    for raw in table:
        cells = [clean(c) if c is not None else None for c in raw]
        if len(cells) < 9 or cells[0] == 'STT' or (cells[4] or '').startswith(('Vị trí', 'Giá đất')):
            continue
        first = cells[0] or ''
        header = re.match(r'^\d+\.\s*Phường\s+(.+)$', ' '.join(filter(None, cells[:2])))
        if header and not any(PRICE.match(c or '') for c in cells[4:9]):
            state['ward'] = header[1]
            state['street'] = None
            continue
        if cells[1]:
            state['street'] = cells[1]
            state['stt'] = first
        prices = [c if c and PRICE.match(c) else None for c in cells[4:9]]
        if not state.get('street') or not prices[0]:
            continue
        if len(state['street']) > 150:
            continue  # an area description ("Các đường trong khu vực dân cư còn lại …"), not a street name
        start, end = cells[2] or '', cells[3] or ''
        if start and not end:
            end = '—' if start.lower().startswith('đoạn') else end
        yield state['street'], start or 'Toàn tuyến', end or 'Toàn tuyến', prices, state.get('ward'), state.get('stt', '')


def extract(path, annex):
    state, result = {}, []
    with pdfplumber.open(path) as pdf:
        for number, page in enumerate(pdf.pages, 1):
            # Ward headings ("1. Phường An Thắng") sit above a table, outside it.
            headings = [(line['top'], clean(match[1])) for line in page.extract_text_lines()
                        if (match := re.match(r'^\d+\.\s*Phường\s+(.+?)\s*$', clean(line['text'])))]
            for found in page.find_tables():
                above = [name for top, name in headings if top < found.bbox[1]]
                if above:
                    state['ward'], state['street'] = above[-1], None
                for street, start, end, prices, ward, stt in rows_from_table(found.extract(), state):
                    result.append({'annex': annex, 'page': number, 'street': street, 'from': start, 'to': end,
                                   'prices': prices, 'ward': ward, 'stt': stt})
    return result


def main(folder):
    folder = Path(folder)
    out = []
    for name, annex in (('PL-IIA.pdf', 'IIA'), ('PL-IIB.pdf', 'IIB')):
        path = folder / name
        digest = sha256(path.read_bytes()).hexdigest()
        for item in extract(path, annex):
            wards = IIA_WARDS if annex == 'IIA' else [item['ward']]
            if annex == 'IIB' and not item['ward']:
                continue
            for ward in wards:
                for position, value in enumerate(item['prices'], 1):
                    if not value or position > 4:
                        continue
                    out.append({'province_code': PROVINCE, 'ward_code': ward_code(ward), 'street': item['street'],
                                'segment_from': item['from'], 'segment_to': item['to'], 'land_type': 'residential',
                                'position_code': f'VT{position}', 'price': value, 'unit': '1000VND/m2',
                                'source_page': str(item['page']), 'source_pdf_page': str(item['page']),
                                'source_annex': 'II', 'source_sha256': digest,
                                'conditions': f'Phụ lục {annex}, NQ 28/2026/NQ-HĐND', '_stt': item['stt']})
    # Two different roads can share a name (in different former districts). Their rows are
    # kept apart by the table's own row number (STT) instead of being merged or dropped.
    numbers = {}
    for row in out:
        numbers.setdefault(tuple(fold(row[k]) for k in ('ward_code', 'street', 'segment_from', 'segment_to')), set()).add(row['_stt'])
    seen, unique = set(), []
    for row in out:
        stt = row.pop('_stt')
        if len(numbers[tuple(fold(row[k]) for k in ('ward_code', 'street', 'segment_from', 'segment_to'))]) > 1:
            row['segment_from'] = f"{row['segment_from']} (STT {stt})"
        key = tuple(fold(row[k]) for k in ('ward_code', 'street', 'segment_from', 'segment_to', 'position_code'))
        if key not in seen:
            seen.add(key)
            unique.append(row)
    (folder / 'rows.json').write_text(json.dumps(unique, ensure_ascii=False), encoding='utf-8')
    with open(folder / 'rows_review.csv', 'w', newline='', encoding='utf-8-sig') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(unique[0]))
        writer.writeheader()
        writer.writerows(unique)
    print(len(out), 'rows,', len(unique), 'unique')


if __name__ == '__main__':
    main(sys.argv[1])
