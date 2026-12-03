from datetime import datetime, timezone
from homenest.integrity.engine import MAX_INPUT_RECORDS

import pytest

from homenest.integrity.engine import scan_integrity
from processing.listing_integrity_guard import (
    filter_integrity_training_records,
    integrity_holdout_indices,
)


NOW = datetime(2026, 11, 6, 12, tzinfo=timezone.utc)


def listing(index, **changes):
    return {
        'id': f'listing-{index}',
        'property_uid': f'property-{index}',
        'title': 'Nhà phố 3 tầng tại 123 Nguyễn Văn Linh',
        'description': 'Bán nhà phố vị trí thuận tiện, pháp lý rõ ràng, liên hệ để xem nhà.',
        'type': 'Nhà phố',
        'status': 'Bán',
        'price': 6_000_000_000,
        'area': 80,
        'address': '123 Nguyễn Văn Linh, Quận 7, TP.HCM',
        'province': 'TP.HCM',
        'district': 'Quận 7',
        'url': f'https://example.test/listing/{index}',
        'observed_at': '2026-11-05T09:00:00+07:00',
        **changes,
    }


def wrapped(records):
    return [{'source': 'mongo', '_review_normalized': True, 'raw': record} for record in records]


def test_training_gate_keeps_clean_real_candidates_and_discards_claimed_integrity_metadata():
    original = listing(1, integrity_training_eligible=True,
                       integrity_canonical_key='attacker-chosen', integrity_split_group='forged')
    candidates, report = filter_integrity_training_records(
        [original], source='mongo', now=NOW, review_states={'groups': {}})

    assert report['scan_complete'] is True
    assert report['eligible_records'] == 1
    assert 'integrity_training_eligible' not in candidates[0]
    assert candidates[0]['integrity_split_group'] != 'forged'
    assert candidates[0]['integrity_listing_key']
    assert original['integrity_canonical_key'] == 'attacker-chosen'
    assert report['raw_records_modified'] is False


def test_training_gate_bounds_source_consumption_and_fails_closed():
    consumed = []

    def source_records():
        for index in range(MAX_INPUT_RECORDS + 5_000):
            consumed.append(index)
            yield None

    candidates, report = filter_integrity_training_records(
        source_records(), source='mongo', now=NOW, review_states={'groups': {}}
    )

    assert candidates == []
    assert len(consumed) == MAX_INPUT_RECORDS + 1
    assert report['input_records'] == MAX_INPUT_RECORDS + 1
    assert report['excluded_records'] == MAX_INPUT_RECORDS + 1
    assert report['scan_complete'] is False
    assert report['input_record_count_is_capped'] is True


def test_duplicate_candidates_remain_held_until_admin_resolves_all_critical_conflicts():
    records = [listing(1), listing(2, area=100)]
    report = scan_integrity(wrapped(records), now=NOW)
    assert len(report['groups']) == 1
    group = report['groups'][0]
    critical_codes = sorted({item['code'] for item in group['conflicts']
                             if item.get('training_critical') is True})
    assert 'area_difference' in critical_codes
    state = {
        'fingerprint': group['fingerprint'],
        'review_state': {
            'status': 'resolved',
            'action': 'LINK_AS_DUPLICATE',
            'duplicate_confirmed': True,
            'canonical_key': group['member_keys'][0],
            'excluded_keys': group['member_keys'][1:],
            'unresolved_critical_conflicts': critical_codes,
        },
    }

    candidates, result = filter_integrity_training_records(
        records, source='mongo', now=NOW,
        review_states={'groups': {group['group_id']: state}},
    )

    assert result['scan_complete'] is True
    assert candidates == []
    assert result['exclusion_reasons']['unresolved_critical_conflict'] == 1


def test_linked_group_releases_only_canonical_after_conflict_resolution():
    records = [listing(1), listing(2, area=100)]
    report = scan_integrity(wrapped(records), now=NOW)
    group = report['groups'][0]
    critical_codes = sorted({item['code'] for item in group['conflicts']
                             if item.get('training_critical') is True})
    canonical = group['member_keys'][0]
    state = {
        'fingerprint': group['fingerprint'],
        'review_state': {
            'status': 'resolved',
            'action': 'LINK_AS_DUPLICATE',
            'duplicate_confirmed': True,
            'canonical_key': canonical,
            'excluded_keys': [key for key in group['member_keys'] if key != canonical],
            'resolved_conflict_codes': critical_codes,
            'unresolved_critical_conflicts': [],
        },
    }

    candidates, result = filter_integrity_training_records(
        records, source='mongo', now=NOW,
        review_states={'groups': {group['group_id']: state}},
    )

    assert result['eligible_records'] == 1
    assert candidates[0]['integrity_listing_key'] == canonical


def test_not_duplicate_admin_state_releases_independent_candidates():
    records = [listing(1), listing(2, area=100)]
    report = scan_integrity(wrapped(records), now=NOW)
    group = report['groups'][0]
    state = {
        'fingerprint': group['fingerprint'],
        'review_state': {
            'status': 'not_duplicate',
            'action': 'MARK_AS_NOT_DUPLICATE',
            'unresolved_critical_conflicts': [],
        },
    }

    candidates, result = filter_integrity_training_records(
        records, source='mongo', now=NOW,
        review_states={'groups': {group['group_id']: state}},
    )

    assert result['eligible_records'] == 2
    assert {item['integrity_listing_key'] for item in candidates} == set(group['member_keys'])


def test_holdout_groups_precise_nearby_records_and_buffers_spatial_neighbors():
    records = [
        listing(index, latitude=latitude, longitude=106.0, coordinate_accuracy_m=5)
        for index, latitude in enumerate((10.00, 10.01, 10.05, 10.06, 10.10, 10.11), 1)
    ]

    train, test, report = integrity_holdout_indices(records, seed=7, test_fraction=0.34)

    assert report['spatial_validation'] is True
    assert report['buffer_m'] == 300
    assert not ({records[index]['property_uid'] for index in train}
                & {records[index]['property_uid'] for index in test})
    assert len(train) + report['buffer_removed_train_records'] <= len(records) - len(test)


def test_holdout_falls_back_to_property_groups_without_verified_coordinates():
    records = [listing(index) for index in range(1, 7)]

    train, test, report = integrity_holdout_indices(records, seed=7, test_fraction=0.34)

    assert report['spatial_validation'] is False
    assert report['method'] == 'property_group_shuffle'
    assert set(train).isdisjoint(test)


def test_model_training_refuses_incomplete_integrity_scan_before_writing_artifacts(tmp_path, monkeypatch):
    from modeling import price_model
    from processing import listing_integrity_guard

    monkeypatch.setattr(
        listing_integrity_guard,
        'filter_integrity_training_records',
        lambda *args, **kwargs: ([], {'scan_complete': False, 'input_records': 1}),
    )
    model_path = tmp_path / 'price_model.joblib'

    with pytest.raises(ValueError, match='scan was incomplete'):
        price_model.RealEstatePriceModel().train([listing(1)], str(model_path))

    assert not model_path.exists()
    assert list(tmp_path.iterdir()) == []


def test_feature_evaluation_refuses_incomplete_integrity_scan(monkeypatch):
    from modeling import price_model
    from processing import listing_integrity_guard

    monkeypatch.setattr(
        listing_integrity_guard,
        'filter_integrity_training_records',
        lambda *args, **kwargs: ([], {'scan_complete': False, 'input_records': 1}),
    )

    with pytest.raises(ValueError, match='scan was incomplete'):
        price_model.evaluate_feature_variants([listing(1)])


def test_micro_location_candidate_cli_screens_before_evaluation(tmp_path, monkeypatch, capsys):
    import json
    from scripts import evaluate_micro_location

    source = tmp_path / 'input.json'
    source.write_text(json.dumps([listing(1)]), encoding='utf-8')
    monkeypatch.setattr(
        evaluate_micro_location,
        'filter_integrity_training_records',
        lambda records, *, source: ([], {'scan_complete': False, 'eligible_records': 0}),
    )

    def evaluate(records, *, candidate_directory):
        assert records == []
        assert candidate_directory == tmp_path / 'candidate'
        return {'status': 'insufficient_data', 'variants': None, 'promotion': 'not_performed'}

    monkeypatch.setattr(evaluate_micro_location, 'evaluate_micro_location_records', evaluate)
    result = evaluate_micro_location.main([
        '--input', str(source), '--train-candidate', str(tmp_path / 'candidate')
    ])

    assert result == 2
    output = json.loads(capsys.readouterr().out)
    assert output['listing_integrity_gate']['scan_complete'] is False
    assert not (tmp_path / 'candidate').exists()
