"""Validate a source pack; persist only with --apply and no implicit fetching."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from homenest.national_price.national_price_import import MAX_NATIONAL_BYTES, parse_national_pack
from homenest.listings.publication_reference_store import PublicationReferenceStore


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--file', required=True, type=Path)
    parser.add_argument('--apply', action='store_true', help='Ghi additive, không xóa nguồn cũ.')
    parser.add_argument('--actor', help='Định danh quản trị viên thực hiện nhập.')
    parser.add_argument('--verify-sources', action='store_true', help='Xác nhận đã kiểm tra từng nguồn trước khi sử dụng giá.')
    parser.add_argument('--database', type=Path, help='Kho SQLite đích; mặc định theo cấu hình HomeNest.')
    args = parser.parse_args()
    try:
        with args.file.open('rb') as source:
            pack = parse_national_pack(source.read(MAX_NATIONAL_BYTES + 1), args.file.name)
        result = {key: value for key, value in pack.items() if key != 'rows'}
        if args.apply:
            if not args.actor:
                parser.error('--apply yêu cầu --actor; chỉ chạy từ môi trường quản trị có quyền ghi kho nguồn.')
            result['import_result'] = PublicationReferenceStore(args.database).import_national_rows(
                pack['rows'], actor=args.actor, verify_sources=args.verify_sources)
            result['sources_verified'] = args.verify_sources
        result['mode'] = 'applied' if args.apply else 'dry_run'
        print(json.dumps(result, ensure_ascii=True, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError) as error:
        print('Khong nhap duoc goi nguon: ' + str(error), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
