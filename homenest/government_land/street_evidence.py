"""Street-level evidence from the activated official land price table.

Users rarely know the exact road segment or position code the strict lookup in
``government_land_price`` needs, so that lookup usually ends in
``insufficient_data``. This module answers a simpler, still verifiable question
for the reviewer: "what does the official table say for residential land on
this street in this ward, and how does the asking price per m² compare?"

Every number returned points back to the document, its page and its SHA-256,
so the administrator can open the original. The result only adds advice; it
never blocks, approves or rejects a listing.
"""
from __future__ import annotations

import math

from homenest.government_land.government_land_import import normalized_text, street_matches

# Position 4 (narrowest alley) is 0.32 × position 1 under NQ 87/2025 (Điều 6).
# A sale priced below that per m² of the *whole* listing is below even the
# cheapest official land position on the street, which deserves a question.
LOWEST_POSITION_FACTOR = 0.32
# Official prices are not a ceiling, but asking several times the frontage land
# price usually means a typing error (an extra zero) or a mismatched street.
HIGH_RATIO = 4.0
MAX_SEGMENTS = 12


def _number(value):
    return float(value) if type(value) in (int, float) and math.isfinite(value) and value > 0 else None


def _same_street(a, b):
    # Exact, with a ward suffix after a comma, or equal without accents (see street_matches).
    return street_matches(a, b)


def street_land_evidence(record, snapshot):
    """Return official residential land prices for the listing's street, or a reason why not."""
    result = {'status': 'no_data', 'rows': [], 'flags': [], 'comparison': None}
    if record.get('status') != 'Bán':
        result.update(status='not_applicable', explanation='Bảng giá đất chỉ dùng để tham chiếu tin bán, không dùng cho tiền thuê.')
        return result
    if record.get('type') == 'Căn hộ':
        result.update(status='not_applicable', explanation='Căn hộ chung cư không đối chiếu trực tiếp với giá đất ở mặt đường.')
        return result
    government = (snapshot or {}).get('government_land') or {}
    documents = {row['id']: row for row in government.get('documents', []) if row.get('usable') is True}
    if not documents:
        result['explanation'] = 'Chưa có bảng giá đất Nhà nước được kích hoạt và còn hiệu lực cho tỉnh/thành này.'
        return result
    ward_code, street = str(record.get('ward_code') or ''), record.get('street')
    if not ward_code or not normalized_text(street):
        result['explanation'] = 'Tin chưa có phường/xã hoặc tên đường theo danh mục hành chính, nên chưa tra được bảng giá đất.'
        return result
    rows = [row for row in government.get('rows', [])
            if row.get('document_id') in documents and str(row.get('ward_code')) == ward_code
            and row.get('land_type') == 'residential' and row.get('position_code') == 'VT1'
            and _same_street(street, row.get('street')) and _number(row.get('price_vnd_per_m2'))]
    if not rows:
        result['explanation'] = 'Bảng giá đất đã kích hoạt không có dòng đất ở cho đường này trong phường/xã đã chọn.'
        return result
    rows.sort(key=lambda row: row['price_vnd_per_m2'])
    document = documents[rows[0]['document_id']]
    meta = document['metadata']
    low, high = rows[0]['price_vnd_per_m2'], rows[-1]['price_vnd_per_m2']
    result.update(status='matched', low_vnd_m2=low, high_vnd_m2=high, segment_count=len(rows),
                  legal_document=meta.get('document_number'), source_url=meta.get('source_url'),
                  effective_from=meta.get('effective_from'), document_sha256=document.get('sha256'),
                  rows=[{'street': row.get('street'), 'segment_from': row.get('segment_from'),
                         'segment_to': row.get('segment_to'), 'price_vnd_per_m2': row['price_vnd_per_m2'],
                         'source_page': row.get('source_page'), 'source_pdf_page': row.get('source_pdf_page')}
                        for row in rows[:MAX_SEGMENTS]],
                  explanation='Giá đất ở vị trí 1 (mặt tiền) theo bảng giá đất Nhà nước đang có hiệu lực. '
                              'Đây là giá hành chính, không phải giá thị trường; giá nhà gồm cả công trình nên thường cao hơn.')
    price, area = _number(record.get('price')), _number(record.get('area'))
    if price is None or area is None:
        return result
    unit = price / area
    # Tables that list every position (Đà Nẵng, Hà Nội) give the street's own lowest price;
    # otherwise use the HCMC rule that position 4 is 0.32 × position 1.
    lowest = [row['price_vnd_per_m2'] for row in government.get('rows', [])
              if row.get('document_id') in documents and str(row.get('ward_code')) == ward_code
              and row.get('land_type') == 'residential' and row.get('position_code') == 'VT4'
              and _same_street(street, row.get('street')) and _number(row.get('price_vnd_per_m2'))]
    floor = min(lowest) if lowest else low * LOWEST_POSITION_FACTOR
    ratio_low, ratio_high = unit / high, unit / low
    result['comparison'] = {'asking_unit_vnd_m2': unit, 'ratio_to_low': ratio_low if low == high else None,
                            'ratio_range': [ratio_low, ratio_high], 'lowest_position_vnd_m2': floor}
    if unit < floor:
        result['flags'].append(
            f'Đơn giá chào thấp hơn cả giá đất ở vị trí thấp nhất (vị trí 4) trên đường này theo '
            f'{result["legal_document"]}; nên hỏi lại người đăng về giá hoặc đơn vị.')
    elif unit > high * HIGH_RATIO:
        result['flags'].append(
            f'Đơn giá chào cao gấp hơn {HIGH_RATIO:g} lần giá đất ở mặt tiền trên đường này theo '
            f'{result["legal_document"]}; có thể nhập thừa số 0 hoặc sai tên đường.')
    return result
