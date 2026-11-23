"""Bounded structured source packs, with validation before any store mutation."""

import csv
import io
import json

from homenest.listings.listing_address import resolve_province
from homenest.listings.publication_reference_store import normalize_reference_row


MAX_NATIONAL_BYTES = 20 * 1024 * 1024
MAX_NATIONAL_ROWS = 50000


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Tên trường JSON bị lặp.')
        result[key] = value
    return result


def parse_national_pack(content, filename, *, now=None):
    """PDF/scans are deliberately not treated as machine-verified price rows."""
    if not isinstance(content, bytes) or not 0 < len(content) <= MAX_NATIONAL_BYTES:
        raise ValueError('Gói nguồn toàn quốc cần từ 1 byte đến 20 MB.')
    try:
        text = content.decode('utf-8-sig')
        suffix = str(filename).rsplit('.', 1)[-1].casefold()
        if suffix == 'json':
            def invalid(_):
                raise ValueError('Số JSON không hữu hạn.')
            rows = json.loads(text, object_pairs_hook=_pairs, parse_constant=invalid)
            if not isinstance(rows, list):
                raise ValueError('JSON phải là danh sách dòng nguồn.')
        elif suffix == 'csv':
            reader = csv.DictReader(io.StringIO(text, newline=''), strict=True)
            names = reader.fieldnames
            if not names or len(set(names)) != len(names) or not all(names):
                raise ValueError('Tên cột CSV thiếu hoặc bị lặp.')
            rows = []
            for row in reader:
                if None in row or any(value is None for value in row.values()):
                    raise ValueError('Số cột không khớp.')
                # Reuse the existing CSV importer conversions and constraints,
                # one bounded chunk at a time, without touching a database.
                rows.append(row)
                if len(rows) > MAX_NATIONAL_ROWS:
                    raise ValueError('Gói vượt 50.000 dòng.')
            from homenest.listings.publication_reference_store import parse_reference_upload
            normalized = []
            for offset in range(0, len(rows), 1000):
                output = io.StringIO(newline='')
                writer = csv.DictWriter(output, fieldnames=names)
                writer.writeheader()
                writer.writerows(rows[offset:offset + 1000])
                normalized.extend(parse_reference_upload(output.getvalue().encode('utf-8'), 'source.csv'))
            rows = normalized
        else:
            raise ValueError('Chỉ đọc gói CSV hoặc JSON UTF-8; PDF cần kiểm tra và chuyển bảng trước.')
        if not 1 <= len(rows) <= MAX_NATIONAL_ROWS:
            raise ValueError('Gói cần từ 1 đến 50.000 dòng.')
        canonical, identifiers, provinces = [], set(), set()
        for index, row in enumerate(rows, 1):
            try:
                value = normalize_reference_row(row, now=now)
                province = resolve_province(value['province'])
                if province is None:
                    raise ValueError('Tỉnh/thành chưa ánh xạ được vào danh mục; cần chuẩn hóa địa giới.')
                if value['reference_id'] in identifiers:
                    raise ValueError('Mã tham chiếu bị trùng trong cùng gói.')
                identifiers.add(value['reference_id'])
                provinces.add(province.code)
                canonical.append(value)
            except (ValueError, TypeError) as error:
                raise ValueError(f'Dòng {index}: {error}') from error
        return {'rows': canonical, 'row_count': len(canonical), 'province_codes': sorted(provinces),
                'government_rows': sum(row['source_kind'] == 'government_land' for row in canonical),
                'market_rows': sum(row['source_kind'] == 'market' for row in canonical),
                'sources_verified': False, 'nationwide_complete': False}
    except (UnicodeError, csv.Error, RecursionError) as error:
        raise ValueError('Gói CSV/JSON không đọc được; kiểm tra UTF-8, cấu trúc và kích thước.') from error
