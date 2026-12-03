"""OCR the scanned Hà Nội land price table (NQ 52/2025/NQ-HĐND, Phụ lục 01–17), two engines.

Each page is a ruled table: TT | Tên đường phố | Từ | Đến | Giá đất ở VT1–VT4 | thương mại VT1–VT4 |
sản xuất VT1–VT4 (unit 1.000 đồng/m²). The ruling lines are found with OpenCV and every cell is
read by two independent OCR engines:

* a price is accepted only when Tesseract and RapidOCR read the same digits;
* a street name is the Tesseract reading (it keeps Vietnamese accents) and is accepted only when,
  without accents, it matches what RapidOCR reads.

A segment is kept only when its residential VT1 is agreed, the agreed residential prices satisfy
VT1 ≥ VT2 ≥ VT3 ≥ VT4, and (when agreed) commercial VT1 is 25–60 % of residential VT1. Everything
else goes to a rejects list; nothing is guessed.

Usage: python scripts/extract_hanoi_land_prices.py runtime/government_hanoi_2026 [FILE:FIRST-LAST]
"""
import json
import os
import re
import sys
import unicodedata
from concurrent.futures import ProcessPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path

import cv2
import numpy as np
import pypdfium2 as pdfium
import pytesseract

ROOT = Path(__file__).resolve().parent.parent
pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'
os.environ['TESSDATA_PREFIX'] = str(ROOT / 'runtime' / 'tessdata')
SCALE = 300 / 72
FILES = ['NQPQ-52-2025-PL01-05.pdf', 'NQPQ-52-2025-PL06-10_signed.pdf', 'NQPQ-52-2025-PL11-18.pdf']
_RAPID = None


def rapid():
    global _RAPID
    if _RAPID is None:
        from rapidocr_onnxruntime import RapidOCR
        _RAPID = RapidOCR()
    return _RAPID


def clean(value):
    return ' '.join(unicodedata.normalize('NFC', str(value or '')).replace('|', ' ').split())


def fold(value):
    text = unicodedata.normalize('NFKD', str(value or '').casefold().replace('đ', 'd'))
    return re.sub(r'[^a-z0-9]+', ' ', ''.join(c for c in text if not unicodedata.combining(c))).strip()


def render(path, index):
    image = pdfium.PdfDocument(str(path))[index].render(scale=SCALE, grayscale=True).to_numpy()
    return image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def ruling(gray):
    binary = cv2.adaptiveThreshold(255 - gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 25, -12)
    h, w = binary.shape
    long_h = cv2.morphologyEx(binary, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (w // 25, 1)))
    short_h = cv2.morphologyEx(binary, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (w // 90, 1)))
    vertical = cv2.morphologyEx(binary, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, h // 40)))
    return long_h, short_h, vertical


def _groups(values, gap):
    groups = []
    for value in values:
        if groups and value - groups[-1][-1] <= gap:
            groups[-1].append(value)
        else:
            groups.append([value])
    return [int(sum(g) / len(g)) for g in groups]


def columns(vertical):
    profile = vertical.sum(axis=0) / 255
    return _groups(np.where(profile > vertical.shape[0] * 0.25)[0].tolist(), 10)


def row_lines(horizontal, x0, x1):
    profile = horizontal[:, x0:x1].sum(axis=1) / 255
    return _groups(np.where(profile > (x1 - x0) * 0.6)[0].tolist(), 6)


def has_line(horizontal, y, x0, x1):
    band = horizontal[max(0, y - 10):y + 11, x0 + 10:x1 - 10]
    return bool(band.size) and (band.max(axis=0) > 0).mean() > 0.5


def crop(gray, box):
    x0, y0, x1, y1 = box
    piece = gray[y0 + 4:y1 - 3, x0 + 5:x1 - 4]
    if piece.size == 0 or piece.min() > 140:
        return None
    return cv2.copyMakeBorder(piece, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)


def digits_only(text):
    return re.sub(r'[^0-9]', '', text or '')


def read_price(gray, box, page_boxes):
    """Digits read identically by Tesseract and by RapidOCR, formatted '123.456'; '' otherwise.

    Tesseract reads the cell twice (grey and Otsu-binarised); RapidOCR reads the cell alone and
    also contributes what its whole-page pass found inside the cell. A value needs one vote from
    each engine.
    """
    piece = crop(gray, box)
    if piece is None:
        return ''
    big = cv2.resize(piece, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    _, otsu = cv2.threshold(big, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    config = '--psm 7 -c tessedit_char_whitelist=0123456789.,'
    tess = {digits_only(pytesseract.image_to_string(image, lang='eng', config=config)) for image in (big, otsu)}
    lines, _ = rapid().text_recognizer([cv2.cvtColor(piece, cv2.COLOR_GRAY2BGR)])
    x0, y0, x1, y1 = box
    page = ''.join(text for cx, cy, text in sorted(page_boxes) if x0 <= cx <= x1 and y0 <= cy <= y1)
    other = {digits_only(lines[0][0]) if lines else '', digits_only(page)}
    agreed = sorted(value for value in (tess & other) if value and len(value) <= 6 and not value.startswith('0'))
    if len(agreed) != 1:
        return ''
    return f'{int(agreed[0]):,}'.replace(',', '.')


def read_text(gray, box, page_boxes):
    """Tesseract reads the cell; RapidOCR's text comes from its whole-page pass (boxes inside the cell)."""
    piece = crop(gray, box)
    if piece is None:
        return '', ''
    big = cv2.resize(piece, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)
    tess = clean(pytesseract.image_to_string(big, lang='vie', config='--psm 6'))
    x0, y0, x1, y1 = box
    inside = [(cy, cx, text) for cx, cy, text in page_boxes if x0 <= cx <= x1 and y0 <= cy <= y1]
    other = ' '.join(text for _, _, text in sorted(inside, key=lambda r: (r[0] // 30, r[1])))
    return tess, other


def agreed_text(tess, other):
    a, b = fold(tess), fold(other)
    if not a or not b:
        return None
    return clean(tess) if SequenceMatcher(None, a.replace(' ', ''), b.replace(' ', '')).ratio() >= 0.9 else None


def page_rows(job):
    path, index = job
    gray = render(path, index)
    long_h, short_h, vertical = ruling(gray)
    xs = columns(vertical)
    result = {'file': path.name, 'page': index + 1, 'rows': [], 'header': ''}
    if len(xs) < 17:
        result['error'] = f'{len(xs) - 1} cột'
        return result
    xs = xs[:17]
    ys = row_lines(long_h, xs[4], xs[16])
    if len(ys) < 3:
        result['error'] = 'không thấy dòng kẻ'
        return result
    result['header'] = clean(pytesseract.image_to_string(gray[:max(ys[0], 60), :], lang='vie', config='--psm 6'))
    bands = list(zip(ys, ys[1:]))
    starts = [i for i, (top, _) in enumerate(bands) if has_line(short_h, top, xs[1], xs[2])]
    detected, _ = rapid()(cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR))
    page_boxes = [(sum(p[0] for p in b) / 4, sum(p[1] for p in b) / 4, text) for b, text, _ in (detected or [])]
    for i, (top, bottom) in enumerate(bands):
        first = max([s for s in starts if s <= i], default=i)
        nxt = min([s for s in starts if s > i], default=len(bands))
        name_box = (xs[1], bands[first][0], xs[2], bands[nxt - 1][1])
        resident = [read_price(gray, (xs[4 + k], top, xs[5 + k], bottom), page_boxes) for k in range(4)]
        if not resident[0] and not any(resident):
            continue
        tess, other = read_text(gray, name_box, page_boxes)
        start_t, start_r = read_text(gray, (xs[2], top, xs[3], bottom), page_boxes)
        end_t, end_r = read_text(gray, (xs[3], top, xs[4], bottom), page_boxes)
        result['rows'].append({
            'street': agreed_text(tess, other), 'street_tess': tess, 'street_rapid': other,
            'from': agreed_text(start_t, start_r) or start_t, 'to': agreed_text(end_t, end_r) or end_t,
            'residential': resident, 'commercial_vt1': read_price(gray, (xs[8], top, xs[9], bottom), page_boxes),
            'band': [top, bottom], 'name_box': [int(v) for v in name_box],
            'segment_box': [int(xs[2]), int(top), int(xs[4]), int(bottom)]})
    return result


def number(value):
    return int(value.replace('.', '')) if value else None


def problem(row):
    values = [number(v) for v in row['residential']]
    if values[0] is None:
        return 'VT1 hai công cụ đọc không khớp'
    known = [v for v in values if v is not None]
    if any(a < b for a, b in zip(known, known[1:])):
        return 'VT1 ≥ VT2 ≥ VT3 ≥ VT4 không thỏa'
    commercial = number(row['commercial_vt1'])
    if commercial is not None and not 0.25 <= commercial / values[0] <= 0.6:
        return 'giá thương mại lệch tỉ lệ'
    if not row['street']:
        return 'tên đường hai công cụ đọc không khớp'
    return None


def main(folder, selection=None):
    folder = Path(folder)
    jobs = []
    for name in FILES:
        if selection and selection[0] != name:
            continue
        count = len(pdfium.PdfDocument(str(folder / name)))
        pages = range(selection[1] - 1, selection[2]) if selection else range(count)
        jobs += [(folder / name, i) for i in pages]
    with ProcessPoolExecutor(max_workers=max(2, (os.cpu_count() or 4) - 2)) as pool:
        results = list(pool.map(page_rows, jobs, chunksize=1))
    ok = bad = 0
    for page in results:
        for row in page['rows']:
            row['problem'] = problem(row)
            ok += row['problem'] is None
            bad += row['problem'] is not None
    out = folder / ('ocr_sample.json' if selection else 'ocr_pages.json')
    out.write_text(json.dumps(results, ensure_ascii=False), encoding='utf-8')
    print('pages', len(results), 'errors', sum('error' in p for p in results), 'ok', ok, 'rejected', bad)


if __name__ == '__main__':
    chosen = None
    if len(sys.argv) > 2:
        name, span = sys.argv[2].split(':')
        a, b = span.split('-')
        chosen = (name, int(a), int(b))
    main(sys.argv[1], chosen)
