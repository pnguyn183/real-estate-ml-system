"""Safely classify legacy addresses in an isolated HomeNest demo JSON store."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile

from filelock import FileLock, Timeout

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from customer_portal.services.catalog import DEMO_DATASET_ID
from homenest.listings.listing_address import (address_catalog_metadata, compose_address, is_current_address_record,
                             resolve_province, resolve_ward)


def _read_target(data_dir):
    directory = data_dir.expanduser().resolve(strict=True)
    if 'demo' not in directory.name.casefold():
        raise ValueError('Chỉ cho phép chạy migration trên thư mục có tên demo.')
    manifest_path = directory / 'demo_manifest.json'
    properties_path = directory / 'properties.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    records = json.loads(properties_path.read_text(encoding='utf-8'))
    if (not isinstance(manifest, dict) or manifest.get('dataset_id') != DEMO_DATASET_ID
            or manifest.get('synthetic') is not True or manifest.get('isolated') is not True
            or Path(manifest.get('data_dir', '')).expanduser().resolve() != directory):
        raise ValueError('Manifest không xác nhận đây là kho demo cô lập.')
    if (not isinstance(records, list) or len(records) != manifest.get('listing_count')
            or any(not isinstance(row, dict) or row.get('demo_dataset_id') != DEMO_DATASET_ID
                   or row.get('is_synthetic') is not True for row in records)):
        raise ValueError('Danh mục không phải bộ tin demo thuần tổng hợp đã được xác nhận.')
    return directory, properties_path, manifest, records


def _unresolved_reason(record):
    if record.get('address_catalog_version') != address_catalog_metadata()['dataset_version']:
        return 'missing_or_stale_catalog_version'
    province_code, ward_code = record.get('province_code'), record.get('ward_code')
    if not isinstance(province_code, str) or not isinstance(ward_code, str):
        return 'missing_administrative_codes'
    province = resolve_province(province_code)
    ward = resolve_ward(province.code, ward_code) if province else None
    if province is None or ward is None:
        return 'unknown_administrative_code'
    if record.get('province') != province.name or record.get('ward') != ward.name:
        return 'code_name_conflict'
    expected = compose_address({**record, 'province': province.name, 'ward': ward.name})
    for field in ('canonical_address', 'address', 'location'):
        value = record.get(field)
        if value and value != expected:
            return 'address_text_code_conflict'
    return None


def plan_migration(records):
    """Return additive metadata only; never infer a new unit from a legacy label."""
    catalog_version = address_catalog_metadata()['dataset_version']
    planned, counts, unresolved_ids, conflict_ids = [], Counter(), [], []
    for source in records:
        row = dict(source)
        reason = _unresolved_reason(row)
        if reason is None and is_current_address_record(row):
            canonical = row.get('canonical_address') or compose_address(row)
            user_confirmed = row.get('address_resolution_status') == 'user_confirmed'
            method_valid = (row.get('address_resolution_method') in {'listing_editor', 'admin_manual'}
                            if user_confirmed else row.get('address_resolution_method') == 'catalog_code')
            changed = (row.get('canonical_address') != canonical
                       or not user_confirmed and row.get('address_resolution_status') != 'catalog_verified'
                       or not method_valid)
            row.update(canonical_address=canonical,
                       address_resolution_status='user_confirmed' if user_confirmed else 'catalog_verified',
                       address_resolution_method=row.get('address_resolution_method') if user_confirmed else 'catalog_code',
                       address_catalog_version=catalog_version)
            row['address'] = row['location'] = canonical
            counts['canonical'] += 1
            if changed:
                counts['changed_records'] += 1
        else:
            status = ('conflict' if reason in {'address_text_code_conflict', 'code_name_conflict'}
                      or row.get('address_resolution_status') == 'conflict' else 'unresolved')
            legacy = (row.get('legacy_address') or row.get('address') or row.get('location')
                      or compose_address(row))
            if legacy:
                row['legacy_address'] = legacy
            for field in ('province', 'ward', 'district'):
                value = row.get('legacy_' + field) or row.get(field)
                if value:
                    row['legacy_' + field] = value
            changed = (row.get('address_resolution_status') != status
                       or row.get('address_resolution_reason') != reason
                       or ('legacy_address' not in source and bool(legacy)))
            row['address_resolution_status'] = status
            row['address_resolution_reason'] = reason
            counts[status] += 1
            if status == 'conflict':
                conflict_ids.append(row.get('id'))
            else:
                unresolved_ids.append(row.get('id'))
            if changed:
                counts['changed_records'] += 1
        planned.append(row)
    counts['total'] = len(planned)
    counts['needs_manual_review'] = counts['unresolved'] + counts['conflict']
    return planned, {
        **dict(counts),
        'changed_records': counts.get('changed_records', 0),
        'catalog_version': catalog_version,
        'unresolved_ids': unresolved_ids,
        'conflict_ids': conflict_ids,
        'result': 'needs_manual_review' if counts['needs_manual_review'] else 'ready',
    }


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _atomic_write(path, data):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f'.{path.name}.',
                                         suffix='.tmp', delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _json_bytes(value):
    return json.dumps(value, ensure_ascii=False, indent=2).encode('utf-8')


def dry_run(data_dir):
    directory, path, _, records = _read_target(data_dir)
    try:
        with FileLock(str(path.with_name(f'.{path.name}.lock')), timeout=10):
            original = path.read_bytes()
            current = json.loads(original)
            _, report = plan_migration(current)
            report.update(data_dir=str(directory), mode='dry-run', would_change=report['changed_records'] > 0,
                          data_sha256=_digest(original))
            return report
    except Timeout as error:
        raise RuntimeError('Kho demo đang được cập nhật; hãy thử dry-run lại.') from error


def apply_migration(data_dir):
    directory, path, _, _ = _read_target(data_dir)
    lock = FileLock(str(path.with_name(f'.{path.name}.lock')), timeout=10)
    try:
        with lock:
            original = path.read_bytes()
            records = json.loads(original)
            planned, report = plan_migration(records)
            updated = _json_bytes(planned)
            if updated == original:
                report.update(data_dir=str(directory), mode='apply', applied=False,
                              data_sha256=_digest(original))
                return report
            run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + secrets.token_hex(4)
            backup = directory / f'.properties.address-migration-{run_id}.bak'
            audit = directory / f'.address-migration-{run_id}.json'
            before_hash, after_hash = _digest(original), _digest(updated)
            audit_record = {
                'run_id': run_id, 'dataset_id': DEMO_DATASET_ID, 'data_file': path.name,
                'backup_file': backup.name, 'before_sha256': before_hash,
                'after_sha256': after_hash, 'status': 'prepared',
                'created_at': datetime.now(timezone.utc).isoformat(),
            }
            with backup.open('xb') as handle:
                handle.write(original)
                handle.flush()
                os.fsync(handle.fileno())
            _atomic_write(audit, _json_bytes(audit_record))
            try:
                _atomic_write(path, updated)
                audit_record.update(status='applied', applied_at=datetime.now(timezone.utc).isoformat())
                _atomic_write(audit, _json_bytes(audit_record))
            except OSError:
                if path.exists() and _digest(path.read_bytes()) == after_hash:
                    _atomic_write(path, original)
                raise
            report.update(data_dir=str(directory), mode='apply', applied=True, run_id=run_id,
                          backup_file=backup.name, audit_file=audit.name, data_sha256=after_hash)
            return report
    except Timeout as error:
        raise RuntimeError('Kho demo đang được cập nhật; migration chưa được áp dụng.') from error


def rollback(data_dir, run_id):
    directory, path, _, _ = _read_target(data_dir)
    if not run_id or Path(run_id).name != run_id:
        raise ValueError('Mã rollback chưa hợp lệ.')
    audit = directory / f'.address-migration-{run_id}.json'
    metadata = json.loads(audit.read_text(encoding='utf-8'))
    backup = directory / metadata.get('backup_file', '')
    if (metadata.get('run_id') != run_id or metadata.get('data_file') != path.name
            or metadata.get('status') != 'applied' or backup.parent != directory
            or not backup.is_file()):
        raise ValueError('Không tìm thấy migration đã áp dụng có thể rollback.')
    lock = FileLock(str(path.with_name(f'.{path.name}.lock')), timeout=10)
    try:
        with lock:
            current = path.read_bytes()
            original = backup.read_bytes()
            if (_digest(current) != metadata.get('after_sha256')
                    or _digest(original) != metadata.get('before_sha256')):
                raise ValueError('Dữ liệu đã thay đổi sau migration hoặc bản backup không khớp; không rollback.')
            _atomic_write(path, original)
            metadata.update(status='rolled_back', rolled_back_at=datetime.now(timezone.utc).isoformat())
            _atomic_write(audit, _json_bytes(metadata))
    except Timeout as error:
        raise RuntimeError('Kho demo đang được cập nhật; chưa thể rollback.') from error
    return {'mode': 'rollback', 'run_id': run_id, 'rolled_back': True,
            'data_sha256': _digest(original), 'backup_file': backup.name}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument('--dry-run', action='store_true')
    operation.add_argument('--apply', action='store_true')
    operation.add_argument('--rollback', metavar='RUN_ID')
    parser.add_argument('--data-dir', type=Path, default=PROJECT_ROOT / 'runtime' / 'homenest_demo')
    args = parser.parse_args(argv)
    try:
        result = (dry_run(args.data_dir) if args.dry_run else
                  apply_migration(args.data_dir) if args.apply else
                  rollback(args.data_dir, args.rollback))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2 if result.get('needs_manual_review', 0) else 0
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as error:
        print(f'Address migration failed: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
