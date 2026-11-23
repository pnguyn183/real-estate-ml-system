from datetime import datetime, timezone

from modeling.micro_location_features import (
    leakage_safe_split, normalize_subject, prepare_training_records,
)


def test_declared_micro_attributes_are_not_verified_for_training():
    row = normalize_subject({
        'area': 80,
        'type': 'Nhà phố',
        'transaction': 'sale',
        'province': 'Tỉnh A',
        'micro_features': {'access_type': 'alley', 'alley_width_m': 3},
        'feature_provenance': {
            'access_type': {'status': 'declared', 'source': 'seller'},
            'alley_width_m': 'verified',
        },
    })
    assert row['access_type'] == 'alley'
    assert row['feature_provenance']['access_type'] == 'declared'
    assert row['feature_provenance']['alley_width_m'] == 'declared'


def test_verified_micro_attribute_requires_source_actor_and_timestamp():
    timestamp = datetime.now(timezone.utc).isoformat()
    row = normalize_subject({
        'area': 80,
        'type': 'Nhà phố',
        'transaction': 'sale',
        'province': 'Tỉnh A',
        'micro_features': {'access_type': 'alley'},
        'feature_provenance': {
            'access_type': {
                'status': 'verified', 'source': {'title': 'Field inspection'},
                'verified_by': 'admin@example.test', 'verified_at': timestamp,
            },
        },
    })
    assert row['feature_provenance']['access_type'] == 'verified'


def test_micro_dataset_quality_rejects_records_without_verified_market_source():
    accepted, report = prepare_training_records([{
        'area': 80, 'type': 'Nhà phố', 'status': 'Bán', 'price_vnd': 3_000_000_000,
        'province': 'Tỉnh A', 'observed_at': datetime.now(timezone.utc).isoformat(),
    }])
    assert accepted == []
    assert report['rejected_records'] == 1
    assert report['production_model_evaluation']['status'] == 'not_evaluated'


def test_spatial_holdout_keeps_property_groups_disjoint():
    rows = [
        {'_property_group': f'property-{index}', 'latitude': 10 + index * 0.1,
         'longitude': 106 + index * 0.1}
        for index in range(8)
    ]
    train, test, report = leakage_safe_split(rows, seed=3, buffer_m=0)
    assert train and test
    assert not ({rows[index]['_property_group'] for index in train}
                & {rows[index]['_property_group'] for index in test})
    assert report['spatial_validation'] is True
    assert report['property_overlap'] == 0


def test_missing_coordinates_uses_property_groups_not_fake_spatial_validation():
    rows = [{'_property_group': f'property-{index}', 'latitude': None, 'longitude': None}
            for index in range(4)]
    train, test, report = leakage_safe_split(rows, seed=1)
    assert train and test
    assert report['spatial_validation'] is False
    assert report['strategy'] == 'property_group_holdout_no_coordinates'
