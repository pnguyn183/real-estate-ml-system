"""Copy crawled market listings from MongoDB into the HomeNest catalogue now.

    python scripts/import_market_listings.py            # import / refresh
    python scripts/import_market_listings.py --dry-run  # only report what would change

The HomeNest API already does this every 30 minutes when MONGO_URI is set; this
script is for an immediate refresh.
"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from homenest.data import storage  # noqa: E402
from homenest.data.market_import import sync_once  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--mongo-uri', default=os.environ.get('MONGO_URI', 'mongodb://127.0.0.1:27017/'))
    parser.add_argument('--database', default=os.environ.get('MONGO_DB', 'real_estate_db'))
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args(argv)
    usable, added, updated, total = sync_once(args.mongo_uri, args.database, dry_run=args.dry_run)
    print(f'Tin hợp lệ trong Mongo: {usable} · thêm mới: {added} · cập nhật: {updated} · '
          f'tổng danh mục: {total}')
    if not args.dry_run and (added or updated):
        print('Đã lưu vào', storage.DATA_FILE)
    return 0


if __name__ == '__main__':
    sys.exit(main())
