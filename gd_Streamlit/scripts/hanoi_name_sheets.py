"""Build labelled image sheets of the street-name cells, for a person to transcribe.

OCR loses Vietnamese accents on these scans, so the names of the rows whose prices were read
reliably are transcribed by eye. Each name cell is cut from the page, labelled "G123", and placed
on sheets; the transcription file maps each label to a name.

Usage: python scripts/hanoi_name_sheets.py runtime/government_hanoi_2026 OUTDIR
"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pypdfium2 as pdfium

SCALE = 300 / 72
PER_SHEET = 36


def main(folder, outdir):
    folder, outdir = Path(folder), Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    pages = json.loads((folder / 'ocr_pages.json').read_text(encoding='utf-8'))
    groups, index = [], {}
    for page in pages:
        for row in page['rows']:
            if not row['residential'][0]:
                continue
            key = (page['file'], page['page'], tuple(row['name_box']))
            if key not in index:
                index[key] = f'G{len(groups) + 1}'
                groups.append(key)
            row['name_label'] = index[key]
    (folder / 'ocr_pages.json').write_text(json.dumps(pages, ensure_ascii=False), encoding='utf-8')
    documents, crops = {}, []
    for file, number, box in groups:
        if file not in documents:
            documents[file] = pdfium.PdfDocument(str(folder / file))
        if (file, number) not in documents:
            documents[(file, number)] = documents[file][number - 1].render(scale=SCALE, grayscale=True).to_numpy()
        gray = documents[(file, number)]
        x0, y0, x1, y1 = box
        piece = gray[y0 + 3:y1 - 2, x0 + 4:x1 - 3]
        piece = cv2.resize(piece, None, fx=0.45, fy=0.45, interpolation=cv2.INTER_AREA)
        crops.append(piece)
    width = 260
    for start in range(0, len(crops), PER_SHEET):
        cells = []
        for offset, piece in enumerate(crops[start:start + PER_SHEET]):
            label = f'G{start + offset + 1}'
            h = max(piece.shape[0], 34)
            canvas = np.full((h + 6, width + 110), 255, np.uint8)
            canvas[3:3 + piece.shape[0], 108:108 + min(piece.shape[1], width)] = piece[:, :width]
            cv2.putText(canvas, label, (4, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.7, 0, 2)
            cv2.line(canvas, (0, h + 5), (width + 110, h + 5), 160, 1)
            cells.append(canvas)
        half = (len(cells) + 1) // 2
        left, right = np.vstack(cells[:half]), np.vstack(cells[half:]) if cells[half:] else None
        if right is None:
            right = np.full((10, left.shape[1]), 255, np.uint8)
        height = max(left.shape[0], right.shape[0])
        pad = lambda image: np.vstack([image, np.full((height - image.shape[0], image.shape[1]), 255, np.uint8)])
        sheet = np.hstack([pad(left), np.full((height, 12), 0, np.uint8), pad(right)])
        cv2.imwrite(str(outdir / f'sheet_{start // PER_SHEET + 1:03d}.png'), sheet)
    print('groups', len(groups), 'sheets', (len(crops) + PER_SHEET - 1) // PER_SHEET)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
