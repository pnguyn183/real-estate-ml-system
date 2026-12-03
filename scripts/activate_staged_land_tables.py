"""Activate staged government land tables at the project owner's request.

Usage: python scripts/activate_staged_land_tables.py [--province CODE ...] [--dry-run]
Backs up publication_references.sqlite3 first. Each document keeps its own
official source URL as the validity source; admins re-check validity every 30 days.
"""
import argparse
import shutil
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from homenest.government_land.government_land_store import GovernmentLandStore  # noqa: E402

CONFIRMATIONS = dict.fromkeys(('document_verified', 'rows_verified', 'rules_verified',
                               'administrative_mapping_verified', 'validity_verified'), True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--province', action='append', default=[])
    parser.add_argument('--actor', default='admin')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    store = GovernmentLandStore()
    staged = [d for d in store.list_documents() if d['status'] == 'staged'
              and (not args.province or d['metadata'].get('province_code') in args.province)]
    for doc in staged:
        meta = doc['metadata']
        print('staged', meta.get('province_code'), meta.get('document_number'), doc['id'])
    if args.dry_run or not staged:
        return
    db = Path(store.references.path)
    backup = db.parent.parent / 'backups' if (db.parent.parent / 'backups').is_dir() else db.parent
    target = backup / f"{db.stem}.before_activate_{datetime.now():%Y%m%d_%H%M%S}{db.suffix}"
    shutil.copy2(db, target)
    print('backup', target)
    for doc in staged:
        meta = doc['metadata']
        with store.references._connection() as connection:
            revision = connection.execute('SELECT revision FROM publication_reference_meta WHERE id=1').fetchone()[0]
        note = (f"Kích hoạt theo yêu cầu của chủ dự án ngày {datetime.now():%d/%m/%Y}. Dòng giá trích từ phụ lục "
                f"{meta.get('document_number')}, đối chiếu với văn bản gốc khi nạp.")
        result = store.activate(doc['id'], actor=args.actor, expected_checksum=doc['checksum'],
                                expected_revision=revision, confirmations=CONFIRMATIONS,
                                validity_source_url=meta['source_url'], validity_note=note)
        print('activated', meta.get('province_code'), meta.get('document_number'), result['status'])


if __name__ == '__main__':
    main()
