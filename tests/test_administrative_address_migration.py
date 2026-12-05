import json

import pytest

from homenest.listings.listing_address import address_catalog_metadata, validate_listing_address
from scripts.migrate_administrative_addresses import (
    apply_migration,
    dry_run,
    plan_migration,
    rollback,
)
from homenest.portal.services.catalog import DEMO_DATASET_ID


def _current_listing():
    address = validate_listing_address({
        'province_code': '01',
        'ward_code': '00004',
        'street': 'Nguyễn Thái Học',
        'house_number': '12/3A',
        'price': 9_000_000_000,
        'area': 100,
        'latitude': 21.03,
        'longitude': 105.8,
    })
    return {
        'id': 900001,
        **address,
        'price': 9_000_000_000,
        'area': 100,
        'latitude': 21.03,
        'longitude': 105.8,
        'is_synthetic': True,
        'demo_dataset_id': DEMO_DATASET_ID,
    }


def _demo_dir(tmp_path, records):
    directory = tmp_path / 'homenest_demo'
    directory.mkdir(parents=True)
    (directory / 'demo_manifest.json').write_text(json.dumps({
        'dataset_id': DEMO_DATASET_ID,
        'synthetic': True,
        'isolated': True,
        'data_dir': str(directory.resolve()),
        'listing_count': len(records),
    }), encoding='utf-8')
    (directory / 'properties.json').write_text(
        json.dumps(records, ensure_ascii=False, indent=2), encoding='utf-8')
    return directory


def test_dry_run_marks_unverified_legacy_address_without_changing_source():
    legacy = {
        'id': 900002,
        'location': 'Quận cũ, TP.HCM',
        'address': '65 Đường mô phỏng, Quận cũ, TP.HCM',
        'province': 'TP.HCM',
        'district': 'Quận cũ',
        'ward': '',
        'price': 3_125_000_000,
        'latitude': 10.7,
        'longitude': 106.7,
        'is_synthetic': True,
        'demo_dataset_id': DEMO_DATASET_ID,
    }
    planned, report = plan_migration([legacy])
    assert report['result'] == 'needs_manual_review'
    assert report['unresolved'] == 1
    assert planned[0]['address_resolution_status'] == 'unresolved'
    assert planned[0]['legacy_address'] == legacy['address']
    assert planned[0]['legacy_district'] == 'Quận cũ'
    assert planned[0]['address'] == legacy['address']
    assert planned[0]['location'] == legacy['location']
    assert planned[0]['price'] == legacy['price']
    assert (planned[0]['latitude'], planned[0]['longitude']) == (10.7, 106.7)
    assert legacy.get('address_resolution_status') is None


def test_current_catalog_codes_become_primary_and_conflicting_names_stay_unresolved():
    current = _current_listing()
    planned, report = plan_migration([current])
    assert report['canonical'] == 1
    assert planned[0]['canonical_address'] == current['address']
    assert planned[0]['location'] == current['address']
    assert planned[0]['address_resolution_status'] == 'catalog_verified'

    conflict = {**current, 'id': 900003, 'ward': 'Phường không khớp'}
    planned, report = plan_migration([conflict])
    assert report['conflict'] == 1
    assert planned[0]['address_resolution_status'] == 'conflict'
    assert planned[0]['address_resolution_reason'] == 'code_name_conflict'
    assert planned[0]['legacy_address'] == conflict['address']


def test_demo_apply_is_backed_up_idempotent_and_rollback_restores_exact_bytes(tmp_path):
    rows = [
        _current_listing(),
        {
            'id': 900002,
            'location': 'Quận cũ, TP.HCM',
            'address': '65 Đường mô phỏng, Quận cũ, TP.HCM',
            'province': 'TP.HCM',
            'district': 'Quận cũ',
            'price': 3_125_000_000,
            'area': 125,
            'latitude': 10.7,
            'longitude': 106.7,
            'is_synthetic': True,
            'demo_dataset_id': DEMO_DATASET_ID,
        },
    ]
    directory = _demo_dir(tmp_path, rows)
    properties = directory / 'properties.json'
    original = properties.read_bytes()

    preview = dry_run(directory)
    assert preview['mode'] == 'dry-run'
    assert preview['canonical'] == 1
    assert preview['unresolved'] == 1
    assert properties.read_bytes() == original

    result = apply_migration(directory)
    assert result['applied'] is True
    assert (directory / result['backup_file']).read_bytes() == original
    updated = json.loads(properties.read_text(encoding='utf-8'))
    assert updated[0]['canonical_address']
    assert updated[1]['address_resolution_status'] == 'unresolved'
    assert [row['price'] for row in updated] == [row['price'] for row in rows]
    assert [(row.get('latitude'), row.get('longitude')) for row in updated] == [
        (row.get('latitude'), row.get('longitude')) for row in rows]

    repeated_preview = dry_run(directory)
    assert repeated_preview['would_change'] is False
    assert repeated_preview['changed_records'] == 0

    second = apply_migration(directory)
    assert second['applied'] is False
    rollback_result = rollback(directory, result['run_id'])
    assert rollback_result['rolled_back'] is True
    assert properties.read_bytes() == original


def test_migration_refuses_non_demo_or_modified_data_before_rollback(tmp_path):
    directory = tmp_path / 'ordinary_data'
    directory.mkdir()
    with pytest.raises(ValueError, match='demo'):
        dry_run(directory)

    directory = _demo_dir(tmp_path / 'second', [_current_listing()])
    result = apply_migration(directory)
    path = directory / 'properties.json'
    path.write_text(path.read_text(encoding='utf-8') + '\n', encoding='utf-8')
    with pytest.raises(ValueError, match='rollback'):
        rollback(directory, result['run_id'])


def test_current_catalog_version_is_required_for_automatic_classification():
    current = _current_listing()
    current['address_catalog_version'] = 'old-version'
    _, report = plan_migration([current])
    assert report['unresolved'] == 1
    assert report['catalog_version'] == address_catalog_metadata()['dataset_version']
