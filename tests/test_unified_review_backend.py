"""The combined dossier has one decision authority and immutable evidence."""

from copy import deepcopy
from datetime import datetime, timezone
import json

import pytest

import homenest.integrity.service as service
from homenest.integrity.engine import scan_integrity
from homenest.integrity.store import IntegrityNotFoundError, IntegrityStore, StaleIntegrityError
from homenest.listings.listing_review import find_duplicate_pairs
from homenest.review.review_sample_data import write_review_sample_dataset
from homenest.review import review_service
from homenest.data import storage
from tests.test_review_service import property_pair
from homenest.review.unified_review import group_pair_dossier


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, 'DATA_FILE', tmp_path / 'properties.json')
    monkeypatch.setenv('HOMENEST_INTEGRITY_DB', str(tmp_path / 'integrity.sqlite3'))
    monkeypatch.setenv('HOMENEST_REVIEW_SAMPLE_DIR', str(tmp_path / 'samples'))
    monkeypatch.setattr(service, 'ensure_integrity_worker', lambda: None)
    storage.save_properties([])
    return tmp_path


def records_with_market():
    pair = property_pair()
    for row in pair:
        row.update(area_basis='land', publication_status='published')
    references = [dict(deepcopy(pair[0]), id=201 + index, price=price,
                       address=f'{201 + index} Hoa Lan, Quận 7, TP.HCM',
                       house_number=str(201 + index), title=f'Nhà số {201 + index} Hoa Lan',
                       contact=f'0000000{index:04d}', description='Nhà riêng có hồ sơ và địa chỉ độc lập.')
                  for index, price in enumerate((4_800_000_000, 5_000_000_000, 5_200_000_000, 5_400_000_000))]
    return pair + references


def complete(source='catalog'):
    job = service.request_integrity_scan(actor='admin-fixture', role='Admin', source=source, force=True)
    assert service.process_integrity_jobs() == 1
    current = service.integrity_job(job['job_id'])
    assert current['status'] == 'completed', current
    return service.list_integrity_groups(source=source)['items']


def decide(group, *, source='catalog', action='REQUEST_VERIFICATION', **changes):
    return service.review_integrity_group(group['group_id'], source=source,
        action=action, actor='admin-fixture', role='Admin', note='Đã đối chiếu bằng chứng trong cùng một hồ sơ.',
        expected_fingerprint=group['fingerprint'], expected_review_version=0,
        idempotency_key='unified-decision-' + source, **changes)


def test_dossier_uses_captured_pair_and_market_after_catalog_changes(isolated):
    records = records_with_market()
    records[0]['description'] = 'Căn nhà có sân riêng. Liên hệ 0912345678 hoặc owner@example.test để xem hồ sơ.'
    storage.save_properties(records)
    group = complete()[0]
    detail = service.integrity_group(group['group_id'])
    assert detail['group_id'].startswith('catalog:DG')
    assert len(detail['pair_cases']) == 1
    case = detail['pair_cases'][0]
    assert case['left_market']['sample_count'] >= 3
    assert not {'catalog:101', 'catalog:102'} & {row['key'] for row in case['left_market']['comparables']}
    assert '0912345678' not in json.dumps(detail, ensure_ascii=False)
    assert 'owner@example.test' not in json.dumps(detail, ensure_ascii=False)
    records[0]['price'] = 20_000_000_000
    storage.save_properties(records)
    captured = service.integrity_group(group['group_id'])
    assert captured['pair_cases'][0]['left']['price'] == case['left']['price']
    assert captured['stale'] is True
    with pytest.raises(StaleIntegrityError):
        decide(group)


def test_one_group_decision_never_rewrites_legacy_pair_history(isolated):
    storage.save_properties(records_with_market())
    legacy = review_service.scan_listings(storage.load_properties())
    case = legacy['cases'][0]
    review_service.save_decision(legacy, case_id=case['case_id'], fingerprint=case['fingerprint'],
                                actor='older-admin', decision='needs_verification', note='Lịch sử trước khi hợp nhất.')
    before = review_service.decision_history()
    group = complete()[0]
    detail = service.integrity_group(group['group_id'])
    assert detail['legacy_history']['read_only'] is True
    assert detail['legacy_history']['items'][0]['actor'] == 'older-admin'
    saved = decide(group)
    assert saved['review_state']['status'] == 'verification_requested'
    assert service.integrity_group(group['group_id'])['review_state']['last_action_id'] == saved['action']['action_id']
    assert service.integrity_audit(group_id=group['group_id'])['total'] == 1
    assert review_service.decision_history() == before


def test_identical_records_in_sources_cannot_share_decisions_or_reverts(isolated, monkeypatch):
    records = records_with_market()
    storage.save_properties(records)
    original = service._source_records
    monkeypatch.setattr(service, '_source_records', lambda source: (deepcopy(storage.load_properties()), {'source': source})
                        if source == 'combined' else original(source))
    catalog = complete()[0]
    combined = complete('combined')[0]
    assert catalog['engine_group_id'] == combined['engine_group_id']
    assert catalog['group_id'] != combined['group_id']
    saved = decide(catalog)
    assert service.integrity_group(combined['group_id'], 'combined')['review_state']['status'] == 'pending'
    assert service.integrity_audit(source='combined')['total'] == 0
    with pytest.raises(IntegrityNotFoundError):
        service.revert_integrity_action(saved['action']['action_id'], source='combined', actor='admin-fixture',
            role='Admin', note='Không được hoàn tác qua nguồn khác.', expected_review_version=1,
            idempotency_key='wrong-source-revert')


def test_reference_revision_reopens_decision_and_preserves_capture(isolated):
    storage.save_properties(records_with_market())
    group = complete()[0]
    decide(group)
    store = IntegrityStore()
    store.replace_references([], source='catalog', actor='admin-fixture', expected_revision=0)
    assert service.integrity_summary()['stale'] is True
    assert service.training_review_state()['groups'] == {}
    with pytest.raises(StaleIntegrityError):
        store.replace_references([], source='catalog', actor='other-admin', expected_revision=0)
    fresh = complete()[0]
    assert fresh['fingerprint'] != group['fingerprint']
    assert fresh['review_state']['status'] == 'pending'


def test_training_bridge_maps_namespaced_group_and_fails_closed_for_new_context(isolated):
    # The training guard lives in the sibling real-estate-ml-system project.
    guard = pytest.importorskip('processing.listing_integrity_guard',
                                reason='real-estate-ml-system is not on the Python path')
    filter_integrity_training_records = guard.filter_integrity_training_records
    storage.save_properties(records_with_market())
    group = complete()[0]
    codes = sorted({item['code'] for item in group['conflicts'] if item['training_critical']})
    canonical = group['member_keys'][0]
    decide(group, action='LINK_AS_DUPLICATE', canonical_key=canonical, resolved_conflict_codes=codes)
    report = scan_integrity(storage.load_properties())
    states = service.training_review_state(report)
    assert states['groups'][group['engine_group_id']]['fingerprint'] == report['groups'][0]['fingerprint']
    candidates, _ = filter_integrity_training_records(storage.load_properties(), source='catalog')
    assert int(canonical.rsplit(':', 1)[1]) in {row['id'] for row in candidates}
    current = storage.load_properties()
    current[-1]['price'] *= 2
    storage.save_properties(current)
    assert service.training_review_state(scan_integrity(current))['groups'] == {}
    candidates, _ = filter_integrity_training_records(current, source='catalog')
    assert not {101, 102} & {row['id'] for row in candidates}


def test_pre_unification_integrity_history_is_retained_as_read_only_archive(isolated):
    records = records_with_market()
    storage.save_properties(records)
    report = scan_integrity(storage.load_properties())
    old_group = report['groups'][0]
    store = IntegrityStore()
    job = store.queue_job(source='catalog', actor='older-admin', request_key='older-scan', records=records)
    store.claim_job(stale_before='2000-01-01T00:00:00+00:00')
    store.finish_job(job['job_id'], report, source_fingerprint=service.source_fingerprint(storage.load_properties()), elapsed_seconds=0)
    store.review(old_group['group_id'], action='MARK_AS_NOT_DUPLICATE', note='Kết luận trong phiên bản cũ.',
                 actor='older-admin', role='Admin', expected_fingerprint=old_group['fingerprint'], expected_review_version=0)
    fresh = complete()[0]
    detail = service.integrity_group(fresh['group_id'])
    assert fresh['review_state']['status'] == 'pending'
    assert any(item.get('action') == 'MARK_AS_NOT_DUPLICATE' and item['archived']
               for item in detail['legacy_history']['items'])
    assert store.audit(group_id=old_group['group_id'], source='catalog')['total'] == 1


def test_sample_scan_can_initialize_on_post_and_never_enables_training(isolated):
    assert service.integrity_summary('sample')['sample_dataset']['available'] is False
    assert not (isolated / 'samples').exists()
    groups = complete('sample')
    summary = service.integrity_summary('sample')
    assert summary['sample_dataset']['record_count'] >= 60
    assert summary['sample_evaluation']['basis'] == 'current_snapshot'
    assert summary['sample_evaluation']['matched_count'] == summary['sample_evaluation']['scenario_count']
    assert all(item['is_synthetic'] and item['training_excluded'] for item in summary['sample_records'])
    assert all(group['group_id'].startswith('sample:DG') for group in groups)
    decide(groups[0], source='sample', action='MARK_AS_NOT_DUPLICATE')
    exported = service.integrity_export('sample')
    assert exported['summary']['training_eligible_count'] == 0
    assert all(item['eligible'] is False and item['base_eligible'] is False
               for item in exported['training_dispositions'].values())
    assert service.training_review_state(source='sample')['groups'] == {}
    assert storage.load_properties() == []


def test_land_and_floor_price_bases_are_not_ranked_as_comparable(isolated):
    from homenest.review.review_sample_data import load_sample_records
    write_review_sample_dataset()
    groups = complete('sample')
    group = next(group for group in groups if any(item['code'] == 'different_area_basis' for item in group['conflicts']))
    case = service.integrity_group(group['group_id'], 'sample')['pair_cases'][0]
    assert case['unit_gap_pct'] is None
    assert case['more_suspicious_key'] is None
    assert 'cơ sở diện tích' in case['conclusion']
    assert all(row.get('is_synthetic') for row in load_sample_records())


@pytest.mark.parametrize('signal', ['address', 'image_context', 'precise_location'])
def test_prior_pair_signals_remain_available_in_the_group_dossier(signal):
    records = property_pair()
    if signal != 'address':
        for row in records:
            row['address'] = 'Đường Hoa Lan, Quận 7, TP.HCM'
            row['title'] = 'Nhà riêng có sân trước trên đường Hoa Lan'
            row['description'] = 'Nhà có sân trước đủ chỗ để xe, phòng khách tách riêng, bếp cuối nhà và hai phòng ngủ thông thoáng. ' * 2
    if signal == 'image_context':
        for row in records:
            row['image_hashes'] = ['a' * 64]
    if signal == 'precise_location':
        for index, row in enumerate(records):
            row.update(latitude=10.73 + index * .00001, longitude=106.72,
                       coordinate_precision='rooftop', coordinate_accuracy_m=5)
    assert find_duplicate_pairs(records), signal
    report = scan_integrity(records)
    assert report['groups'], signal
    detail = group_pair_dossier(report['groups'][0], records, generated_at=datetime.now(timezone.utc).isoformat())
    assert len(detail['pair_cases']) == 1


def test_different_apartment_units_do_not_become_a_duplicate_group_or_case():
    records = property_pair()
    for index, row in enumerate(records):
        row.update(type='Căn hộ', unit_number=f'A120{index + 1}', title='Căn hộ hai phòng ngủ cùng tòa',
                   address='12 Hoa Lan, Quận 7, TP.HCM', building_id='T1')
    assert find_duplicate_pairs(records) == []
    assert scan_integrity(records)['groups'] == []


def test_reference_import_api_checks_admin_revision_and_source(isolated):
    from tests.test_listing_integrity_api import build_client
    storage.save_properties(records_with_market()[:2])
    client = build_client()
    rows = records_with_market()[2:]
    for row in rows:
        row.update(url=f'https://market.example.test/{row["id"]}', observed_at=row['created_at'])
    payload = {'filename': 'sources.json', 'content': json.dumps(rows, ensure_ascii=False), 'expected_revision': 0}
    assert client.post('/api/v1/admin/duplicates/references', json=payload).status_code == 403
    headers = {'x-role': 'Admin'}
    response = client.post('/api/v1/admin/duplicates/references', headers=headers, json=payload)
    assert response.status_code == 200, response.text
    assert response.json()['revision'] == 1
    assert response.json()['count'] == 4
    assert response.json()['latest_job']['status'] == 'queued'
    assert client.get('/api/v1/admin/duplicates/references?source=combined', headers=headers).json()['count'] == 0
    assert client.post('/api/v1/admin/duplicates/references', headers=headers, json=payload).status_code == 409
    assert client.post('/api/v1/admin/duplicates/references?source=sample', headers=headers, json=payload).status_code == 422
    service.process_integrity_jobs()
    group = service.list_integrity_groups()['items'][0]
    case = service.integrity_group(group['group_id'])['pair_cases'][0]
    assert case['left_market']['sample_count'] == 4
    assert all(row['source'] == 'market' for row in case['left_market']['comparables'])
    assert client.delete('/api/v1/admin/duplicates/references?expected_revision=0', headers=headers).status_code == 409
    response = client.delete('/api/v1/admin/duplicates/references?expected_revision=1', headers=headers)
    assert response.status_code == 200
    assert response.json()['revision'] == 2
    assert response.json()['count'] == 0


def test_critical_internal_conflicts_are_not_price_reference_evidence(isolated):
    records = records_with_market()
    records[-1].update(title='Nhà số 204 Hoa Lan, giá 500 triệu', price=5_400_000_000)
    storage.save_properties(records)
    group = complete()[0]
    detail = service.integrity_group(group['group_id'])
    comparables = detail['pair_cases'][0]['left_market']['comparables']
    assert {row['id'] for row in comparables} == {201, 202, 203}
    assert any('mâu thuẫn nội bộ' in text for text in detail['pair_analysis']['limitations'])


def test_reference_display_limit_preserves_full_statistics_without_repeating_descriptions():
    records = records_with_market()[:2]
    for index in range(40):
        records.append(dict(deepcopy(records[0]), id=1000 + index,
            title=f'Nhà riêng số {1000 + index} Hoa Lan',
            address=f'{1000 + index} Hoa Lan, Quận 7, TP.HCM',
            house_number=str(1000 + index), contact=f'000000{index:05d}',
            description='Nội dung mô tả dài của một nguồn đối chiếu độc lập. ' * 100,
            price=5_000_000_000))
    report = scan_integrity(records)
    group = next(group for group in report['groups'] if 'catalog:101' in group['member_keys'])
    dossier = group_pair_dossier(group, records, generated_at=report['generated_at'])
    market = dossier['pair_cases'][0]['left_market']
    assert market['sample_count'] == 40
    assert market['median_unit_price'] == 50_000_000
    assert market['comparables_truncated'] is True
    assert len(market['comparables']) == market['returned_comparable_count'] == 30
    assert all('display_fields' not in item for item in market['comparables'])


def test_reference_capture_generations_never_overwrite_equal_timestamp_snapshot(isolated):
    store = IntegrityStore()
    report = scan_integrity(records_with_market())
    identifiers = []
    for price in (5_000_000_000, 6_000_000_000):
        queued = store.queue_job(source='catalog', actor='fixture-admin', request_key=str(price), records=[])
        store.claim_job(stale_before='2000-01-01T00:00:00+00:00')
        identifiers.append(store.finish_job(queued['job_id'], report, source_fingerprint='same-source',
            elapsed_seconds=0, records=[], references=[{'id': 'reference', 'price': price}]))
    assert identifiers[0] != identifiers[1]
    assert store.snapshot_inputs(identifiers[0])['references'][0]['price'] == 5_000_000_000
    assert store.snapshot_inputs(identifiers[1])['references'][0]['price'] == 6_000_000_000


def test_origin_filter_and_member_groups_first(isolated):
    member = {'source': 'catalog'}
    market = {'source': 'alonhadat'}
    assert service.member_origin(member) == 'member' and service.member_origin({}) == 'member'
    assert service.member_origin(market) == 'market'
    assert service.group_origin({'members': [member, market]}) == 'mixed'
    assert service.group_origin({'members': [market, market]}) == 'market'
    storage.save_properties(records_with_market())
    groups = complete()
    assert groups
    for origin in ('all', 'member', 'market', 'mixed'):
        listed = service.list_integrity_groups(origin=origin)['items']
        expected = {'all': {'member', 'market', 'mixed'}, 'member': {'member', 'mixed'}}.get(origin, {origin})
        assert all(service.group_origin(group) in expected for group in listed)
    assert service.list_integrity_groups(status='open')['total'] == len(groups)
    with pytest.raises(ValueError):
        service.list_integrity_groups(origin='everything')
