from contextlib import nullcontext

import pytest

from homenest.listings import listing_integrity_service as service
from homenest.listings.listing_integrity_store import IntegrityNotFoundError, IntegrityStore, StaleIntegrityError


def persist_group(store, *, source='catalog', group_id='DG-test'):
    group = {
        'group_id': group_id,
        'fingerprint': 'a' * 64,
        'member_keys': [f'{source}:listing-1', f'{source}:listing-2'],
        'conflicts': [{'code': 'area_difference', 'training_critical': True}],
        'recommendation': {'canonical_key': None},
    }
    report = {
        'snapshot_fingerprint': 'b' * 64,
        'algorithm_version': 'listing-integrity-v1',
        'policy_version': 'integrity-policy-v1',
        'generated_at': '2026-11-06T12:00:00+00:00',
        'groups': [group],
        'training_dispositions': {},
        'listing_quality': {},
        'summary': {},
    }
    queued = store.queue_job(
        source=source,
        actor='fixture-admin',
        request_key=f'{source}-scan',
        source_fingerprint='c' * 64,
        records=[],
        metadata={},
    )
    store.claim_job(stale_before='2000-01-01T00:00:00+00:00')
    store.finish_job(queued['job_id'], report, source_fingerprint='c' * 64, elapsed_seconds=0)
    return group


def decision(group, **changes):
    return {
        'action': 'LINK_AS_DUPLICATE',
        'note': 'TEST ONLY: đối chiếu bằng chứng và nguồn dữ liệu.',
        'actor': 'fixture-admin',
        'role': 'Admin',
        'expected_fingerprint': group['fingerprint'],
        'expected_review_version': 0,
        'canonical_key': group['member_keys'][0],
        'idempotency_key': 'fixture-idempotency',
        'resolved_conflict_codes': ['area_difference'],
        **changes,
    }


def test_review_persists_conflict_resolution_idempotently_and_scopes_audit(tmp_path):
    store = IntegrityStore(tmp_path / 'integrity.sqlite3')
    group = persist_group(store)

    saved = store.review(group['group_id'], source='catalog', **decision(group))
    state = store.group_states([group])[group['group_id']]

    assert saved['review_state']['duplicate_confirmed'] is True
    assert state['resolved_conflict_codes'] == ['area_difference']
    assert state['unresolved_critical_conflicts'] == []
    assert store.review(group['group_id'], source='catalog', **decision(group))['reused'] is True
    with pytest.raises(IntegrityNotFoundError):
        store.review(group['group_id'], source='pipeline', **decision(group))
    assert store.audit(group_id=group['group_id'], source='catalog')['total'] == 1
    assert store.audit(group_id=group['group_id'], source='pipeline')['total'] == 0

    with pytest.raises(StaleIntegrityError):
        store.review(group['group_id'], source='catalog',
                     **decision(group, resolved_conflict_codes=[]))


def test_service_passes_selected_source_to_review_and_revert(tmp_path, monkeypatch):
    store = IntegrityStore(tmp_path / 'integrity.sqlite3')
    group = persist_group(store)
    monkeypatch.setattr(service, 'IntegrityStore', lambda: store)
    monkeypatch.setattr(service.storage, 'transaction', lambda *_args, **_kwargs: nullcontext())
    monkeypatch.setattr(service, '_validate_current', lambda *_args: None)

    with pytest.raises(IntegrityNotFoundError):
        service.review_integrity_group(
            group['group_id'], source='pipeline', **decision(group, resolved_conflict_codes=[])
        )

    result = service.review_integrity_group(group['group_id'], source='catalog', **decision(group))
    action_id = result['action']['action_id']
    assert result['review_state']['status'] == 'resolved'

    with pytest.raises(IntegrityNotFoundError):
        service.revert_integrity_action(
            action_id,
            source='pipeline',
            note='TEST ONLY: hoàn tác cần dùng đúng nguồn dữ liệu.',
            actor='fixture-admin',
            role='Admin',
            expected_review_version=1,
            idempotency_key='fixture-revert-token',
        )

    reverted = service.revert_integrity_action(
        action_id,
        source='catalog',
        note='TEST ONLY: hoàn tác sau khi kiểm tra đúng nguồn dữ liệu.',
        actor='fixture-admin',
        role='Admin',
        expected_review_version=1,
        idempotency_key='fixture-revert-token',
    )
    assert reverted['review_state']['status'] == 'pending'
    with pytest.raises(IntegrityNotFoundError):
        service.revert_integrity_action(
            action_id,
            source='pipeline',
            note='TEST ONLY: hoàn tác cần dùng đúng nguồn dữ liệu.',
            actor='fixture-admin',
            role='Admin',
            expected_review_version=1,
            idempotency_key='fixture-revert-token',
        )
