"""Stage (not activate) the Đà Nẵng NQ 28/2026 residential rows produced by extract_danang_land_prices.py.

Staged documents are never used by the review agent. An administrator activates them from
the admin page after checking that the table is still in force: Nghị quyết 112/2026/NQ-HĐND
(06/10/2026) amended parts of the NQ 28 regulation, so the amended rows must be confirmed first.

One document per group of wards keeps each version under the 20.000-row limit.

Usage: python scripts/stage_danang_land_prices.py runtime/government_danang_2026 [path/to/publication_references.sqlite3]
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from homenest.government_land.government_land_store import GovernmentLandStore  # noqa: E402
from homenest.listings.listing_address import wards_for_province  # noqa: E402

SOURCE = 'https://danang.gov.vn/vi/w/quy-dinh-ve-gia-dat-va-bang-gia-cac-loai-dat-tren-dia-ban-thanh-pho'
CAVEAT = ('Chỉ giá đất ở (VT1–VT4) trích từ Phụ lục {annex}. Nghị quyết 112/2026/NQ-HĐND ngày 06/10/2026 đã sửa đổi, '
          'bổ sung một phần quy định kèm NQ 28/2026; cần đối chiếu phần sửa đổi trước khi kích hoạt.')


def main(folder, database=None):
    folder = Path(folder)
    rows = json.loads((folder / 'rows.json').read_text(encoding='utf-8'))
    names = {w.code: w.name for w in wards_for_province('48')}
    groups = {}
    for row in rows:
        annex = 'IIA' if 'IIA' in row['conditions'] else 'IIB'
        groups.setdefault(annex, {}).setdefault(row['ward_code'], []).append(row)
    store = GovernmentLandStore(database)
    plan = []
    wards_a = sorted(groups['IIA'])
    for start in range(0, len(wards_a), 3):
        chosen = wards_a[start:start + 3]
        plan.append(('IIA', chosen, [r for code in chosen for r in groups['IIA'][code]]))
    plan.append(('IIB', sorted(groups['IIB']), [r for rs in groups['IIB'].values() for r in rs]))
    for annex, wards, selected in plan:
        label = ', '.join(names[code] for code in wards)
        metadata = {'document_number': '28/2026/NQ-HĐND', 'province_code': '48',
                    'title': f'Bảng giá đất ở Đà Nẵng, Phụ lục {annex} ({label})'[:300],
                    'issued_on': '2026-05-29', 'effective_from': '2026-06-10', 'source_url': SOURCE,
                    'coverage_note': CAVEAT.format(annex=annex)}
        pdf = folder / f'PL-{annex}.pdf'
        document = store.stage(pdf.read_bytes(), pdf.name, metadata, actor='system:import-danang-nq28')
        document = store.replace_staged_rows(document['id'], selected, expected_checksum=document['checksum'],
                                             actor='system:import-danang-nq28')
        print(document['id'], annex, len(selected), 'rows', label)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
