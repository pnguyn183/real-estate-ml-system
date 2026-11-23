"""Fresh scan generations must replace stale metadata for unchanged evidence."""

from datetime import datetime, timedelta, timezone

from homenest.listings import listing_integrity_service as service
from homenest.listings.listing_integrity_store import IntegrityStore
from tests.test_listing_integrity_store import decision


def report(moment):
    return {
        'snapshot_fingerprint': 'b' * 64,
        'algorithm_version': 'listing-integrity-v1',
        'policy_version': 'integrity-policy-v1',
        'generated_at': moment.isoformat(),
        'groups': [{
            'group_id': 'DG-unchanged', 'fingerprint': 'a' * 64,
            'member_keys': ['catalog:1', 'catalog:2'],
            'conflicts': [{'code': 'area_difference', 'training_critical': True}],
            'recommendation': {'canonical_key': None},
        }],
        'training_dispositions': {}, 'listing_quality': {}, 'summary': {},
    }


def complete(store, payload, fingerprint):
    job = store.queue_job(source='catalog', actor='fixture-admin',
                          request_key='generation-' + payload['generated_at'] + fingerprint,
                          source_fingerprint=fingerprint, records=[], force=True)
    store.claim_job(stale_before='2000-01-01T00:00:00+00:00')
    return store.finish_job(job['job_id'], payload, source_fingerprint=fingerprint, elapsed_seconds=0)


def test_next_day_scan_refreshes_unchanged_evidence_and_retains_valid_review(tmp_path, monkeypatch):
    store = IntegrityStore(tmp_path / 'integrity.sqlite3')
    current = datetime.now(timezone.utc)
    fingerprint = service.source_fingerprint([])
    yesterday = report(current - timedelta(days=1))
    first_id = complete(store, yesterday, fingerprint)
    group = yesterday['groups'][0]
    store.review(group['group_id'], source='catalog', **decision(group))
    monkeypatch.setattr(service, '_source_records', lambda _source: ([], {}))
    assert service._is_stale(store.latest_snapshot('catalog')) is True

    today = report(current)
    second_id = complete(store, today, fingerprint)
    latest = store.latest_snapshot('catalog')
    assert second_id != first_id
    assert latest['snapshot_id'] == second_id
    assert latest['report']['generated_at'] == today['generated_at']
    assert service._is_stale(latest) is False
    assert store.group_states(today['groups'])[group['group_id']]['duplicate_confirmed'] is True
    assert store.audit(group_id=group['group_id'], source='catalog')['total'] == 1


def test_new_source_capture_with_same_engine_evidence_replaces_source_fingerprint(tmp_path, monkeypatch):
    store = IntegrityStore(tmp_path / 'integrity.sqlite3')
    current = datetime.now(timezone.utc)
    records = [{'id': 1, 'auxiliary_metadata': 'changed outside analyzed evidence'}]
    fresh_fingerprint = service.source_fingerprint(records)
    payload = report(current)
    first_id = complete(store, payload, 'old-source-fingerprint')
    monkeypatch.setattr(service, '_source_records', lambda _source: (records, {}))
    assert service._is_stale(store.latest_snapshot('catalog')) is True

    second_id = complete(store, payload, fresh_fingerprint)
    latest = store.latest_snapshot('catalog')
    assert second_id != first_id
    assert latest['snapshot_id'] == second_id
    assert latest['source_fingerprint'] == fresh_fingerprint
    assert service._is_stale(latest) is False


def test_force_refresh_in_same_day_keeps_the_new_assessment_time(tmp_path):
    store = IntegrityStore(tmp_path / 'integrity.sqlite3')
    current = datetime.now(timezone.utc).replace(hour=10, minute=0, second=0, microsecond=0)
    first_id = complete(store, report(current), 'unchanged-source')
    fresh = report(current + timedelta(minutes=1))
    second_id = complete(store, fresh, 'unchanged-source')
    assert second_id != first_id
    assert store.latest_snapshot('catalog')['report']['generated_at'] == fresh['generated_at']
