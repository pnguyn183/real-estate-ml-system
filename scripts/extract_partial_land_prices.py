"""Extract the main streets ("tuyến nổi bật") of a provincial land price table, for a PARTIAL table.

For each province the residential-price tables of the signed resolution are read with pdfplumber.
Selected rows are:
  * the TOP streets by residential VT1 price (one row per street, its most expensive segment);
  * every segment of a street that already appears in HomeNest listings of that province.

Each selected row is cross-checked against the page's own text layer (street name and price must
both be on that page). Rows that fail are dropped, never guessed.

Usage: python scripts/extract_partial_land_prices.py PROVINCE_KEY runtime/gov_partial_2026 [TOP=30]
"""
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path

import pdfplumber
import pypdfium2 as pdfium

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from homenest.listings.listing_address import wards_for_province  # noqa: E402

CONFIG = {
    'haiphong': {'code': '31', 'files': ['pl2.pdf', 'pl3.pdf'], 'unit_factor': 1, 'layout': 'vt4',
                 'number': '85/NQ-HĐND', 'annex': {'pl2.pdf': 'II', 'pl3.pdf': 'III'}},
    'vinhlong': {'code': '86', 'files': ['dat-o-do-thi.pdf', 'dat-o.pdf'], 'unit_factor': 1, 'layout': 'single',
                 'number': '39/2025/NQ-HĐND', 'annex': {'dat-o-do-thi.pdf': 'V', 'dat-o.pdf': ''}},
    'tayninh': {'code': '80', 'files': ['pl2.pdf'], 'unit_factor': 1000, 'layout': 'single',
                'number': '49/2025/NQ-HĐND', 'annex': {'pl2.pdf': 'II'}},
    'lamdong': {'code': '68', 'files': ['pl-nq82-2025.pdf'], 'unit_factor': 1, 'layout': 'single',
                'number': '82/2025/NQ-HĐND', 'annex': {'pl-nq82-2025.pdf': ''}, 'pages': (1, 311),
                'ward_re': r'BẢNG GIÁ ĐẤT\s+((?:PHƯỜNG|XÃ|ĐẶC KHU)\s+.+?)\s*$',
                'section_on': r'^\s*1\.\s*Đất ở', 'section_off': r'^\s*2\.\s*Đất thương mại'},
}
WARD_RE = re.compile(r'^\s*(?:\d+\s*[.)]?\s*)?((?:PHƯỜNG|XÃ|ĐẶC KHU|Phường|Xã|Đặc khu)\s+.+?)\s*$')
NUMBER_RE = re.compile(r'^\d{1,3}(?:[.\s]\s*\d{3})*$')


def fold(value):
    text = unicodedata.normalize('NFKD', str(value or '').casefold().replace('đ', 'd'))
    return re.sub(r'[^a-z0-9]+', ' ', ''.join(c for c in text if not unicodedata.combining(c))).strip()


def clean(value):
    return ' '.join(unicodedata.normalize('NFC', str(value or '')).split())


def price_value(text):
    raw = re.sub(r'\s+', '', str(text or ''))
    if not raw or not NUMBER_RE.match(str(text).strip().replace(' ', '')) and not re.fullmatch(r'\d{1,3}(\.\d{3})*', raw):
        return None
    return int(raw.replace('.', ''))


def ward_index(code):
    index = {}
    for ward in wards_for_province(code):
        index[fold(re.sub(r'^(Phường|Xã|Đặc khu)\s+', '', ward.name)).replace(' ', '')] = ward
    return index


def rows_of(path, layout, factor, cfg=None):
    """Yield dicts: ward_name, street, from, to, vt1 (1000 VND), raw, page."""
    cfg = cfg or {}
    ward, street = None, None
    ward_re = re.compile(cfg['ward_re']) if cfg.get('ward_re') else WARD_RE
    active = not cfg.get('section_on')
    first, last = cfg.get('pages', (1, 10 ** 6))
    with pdfplumber.open(str(path)) as pdf:
        for number, page in enumerate(pdf.pages, start=1):
            if not first <= number <= last:
                continue
            events = []
            for line in (page.extract_text_lines() or []):
                m = ward_re.search(line['text']) if cfg.get('ward_re') else ward_re.match(line['text'])
                if m and len(line['text']) < 70:
                    events.append((line['top'], 'ward', clean(m.group(1))))
                if cfg.get('section_on') and re.search(cfg['section_on'], line['text']):
                    events.append((line['top'], 'on', None))
                if cfg.get('section_off') and re.search(cfg['section_off'], line['text']):
                    events.append((line['top'], 'off', None))
            for table in page.find_tables():
                for row, values in zip(table.rows, table.extract()):
                    cells = [clean(c) if c else '' for c in values]
                    events.append((row.bbox[1], 'row', cells))
            for _, kind, value in sorted(events, key=lambda e: (e[0], e[1] != 'ward')):
                if kind == 'ward':
                    ward = value
                    active = not cfg.get('section_on')
                    continue
                if kind in ('on', 'off'):
                    active = kind == 'on'
                    continue
                if not active:
                    continue
                cells = [c for c in value]
                nonempty = [c for c in cells if c]
                if not nonempty:
                    continue
                joined = ' '.join(nonempty)
                if len(nonempty) <= 2 and WARD_RE.match(nonempty[-1]) and not any(price_value(c) for c in nonempty):
                    ward = WARD_RE.match(nonempty[-1]).group(1)
                    continue
                if layout == 'vt4':
                    if len(cells) < 8:
                        continue
                    vt1 = price_value(cells[4])
                    if vt1 is None:
                        continue
                    name = cells[1] or street
                    seg_from, seg_to, raw = cells[2], cells[3], cells[4]
                else:
                    prices = [(i, c) for i, c in enumerate(cells) if price_value(c) is not None and i > 0]
                    if not prices:
                        continue
                    pos, raw = prices[-1]
                    texts = [c for i, c in enumerate(cells[:pos]) if c and not re.fullmatch(r'\d+|[A-Z]|[IVX]+', c)]
                    if not texts:
                        continue
                    # rows that only carry a segment inherit the street of the row above
                    has_stt = any(re.fullmatch(r'\d+', c) for c in cells[:pos] if c)
                    if has_stt or street is None:
                        name, rest = texts[0], texts[1:]
                    else:
                        name, rest = street, texts
                    seg_from = rest[0] if rest else ''
                    seg_to = rest[1] if len(rest) > 1 else ''
                    vt1 = price_value(raw)
                if not name or re.search(r'TÊN ĐƯỜNG|Tên đường', name):
                    continue
                street = name
                value = round(vt1 / factor) if factor != 1 else vt1
                if value <= 0:
                    continue
                yield {'ward_name': ward, 'street': name, 'from': seg_from or 'Toàn tuyến', 'to': seg_to or 'Toàn tuyến',
                       'vt1': value, 'raw': raw, 'page': number}


def main(key, folder, top=30):
    cfg = CONFIG[key]
    folder = Path(folder) / key
    wards = ward_index(cfg['code'])
    listings = json.loads((ROOT / 'properties.json').read_text(encoding='utf-8'))
    listing_streets = {fold(re.sub(r'^(Đường|Đ\.)\s+', '', i.get('street') or '', flags=re.I))
                       for i in listings if i.get('province_code') == cfg['code'] and i.get('street')}
    listing_streets.discard('')
    rows, unmapped = [], 0
    for name in cfg['files']:
        path = folder / name
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        text_pages = pdfium.PdfDocument(str(path))
        for row in rows_of(path, cfg['layout'], cfg['unit_factor'], cfg):
            key_name = fold(re.sub(r'^(Phường|Xã|Đặc khu|PHƯỜNG|XÃ|ĐẶC KHU)\s+', '', row['ward_name'] or ''))
            ward = wards.get(key_name.replace(' ', ''))
            if not ward:
                unmapped += 1
                continue
            page_text = fold(text_pages[row['page'] - 1].get_textpage().get_text_range())
            ok = fold(row['street'])[:25] in page_text and re.sub(r'\D', '', row['raw']) in re.sub(r'\D', '', page_text)
            rows.append({**row, 'ward_code': ward.code, 'ward': ward.name, 'file': name, 'sha256': digest, 'checked': ok})
    # selection
    best = {}
    for r in rows:
        k = (r['ward_code'], fold(r['street']))
        if r['checked'] and (k not in best or r['vt1'] > best[k]['vt1']):
            best[k] = r
    chosen = sorted(best.values(), key=lambda r: -r['vt1'])[:top]
    keys = {(r['ward_code'], fold(r['street']), r['from'], r['to']) for r in chosen}
    for r in rows:
        if r['checked'] and fold(re.sub(r'^(Đường|Đ\.)\s+', '', r['street'], flags=re.I)) in listing_streets:
            keys.add((r['ward_code'], fold(r['street']), r['from'], r['to']))
    selected, seen = [], set()
    for r in rows:
        k = (r['ward_code'], fold(r['street']), r['from'], r['to'])
        if k in keys and r['checked'] and k not in seen:
            seen.add(k)
            selected.append(r)
    out = []
    for r in selected:
        out.append({'province_code': cfg['code'], 'ward_code': r['ward_code'], 'street': r['street'][:300],
                    'segment_from': r['from'][:300], 'segment_to': r['to'][:300], 'land_type': 'residential',
                    'position_code': 'VT1', 'price': f"{r['vt1']:,}".replace(',', '.'), 'unit': '1000VND/m2',
                    'source_page': str(r['page']), 'source_pdf_page': str(r['page']),
                    'source_annex': cfg['annex'][r['file']], 'source_sha256': r['sha256'],
                    'conditions': f"Bảng một phần (tuyến chính), {cfg['annex'][r['file']]}, NQ {cfg['number']}",
                    '_file': r['file'], '_ward': r['ward']})
    (folder / 'partial_rows.json').write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print(key, 'parsed', len(rows), 'checked', sum(r['checked'] for r in rows), 'unmapped-ward rows', unmapped,
          'selected', len(out), 'listing streets', len(listing_streets))
    for r in sorted(out, key=lambda r: -int(r['price'].replace('.', '')))[:8]:
        print('  ', r['_ward'], '|', r['street'], '|', r['segment_from'][:30], '->', r['segment_to'][:30], '|', r['price'],
              'p', r['source_page'])


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 30)
