"""Pure regression cases: these fixtures never touch the production catalog/stores."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import math
import unittest
from unittest.mock import patch

from homenest.valuation import micro_location_engine as engine
from homenest.portal.services.catalog import DEMO_DATASET_ID


NOW = datetime(2026, 11, 6, 8, tzinfo=timezone.utc)
ALLEY = {'access_type': 'alley', 'alley_width_m': 3.0, 'alley_depth_m': 60.0}


def evidence(features, *, verified_at=NOW, observed_at=NOW):
    return {
        key: {
            'value': value, 'provenance': 'verified', 'verified_by': 'test-admin',
            'verified_at': verified_at.isoformat(),
            'source': {'kind': 'field_inspection', 'title': 'Test evidence',
                       'reference': 'Test inspection record', 'observed_at': observed_at.isoformat()},
        }
        for key, value in features.items()
    }


def listing(identifier, *, price=10_000_000_000, area=100, features=None, **extra):
    return {
        'id': identifier, 'title': f'Independent inspected property {identifier}',
        'location': 'Test locality', 'province': 'Test province', 'ward': 'Test ward',
        'type': 'Nhà phố', 'status': 'Bán', 'area': area, 'price': price,
        'publication_status': 'published', 'created_at': NOW.isoformat(),
        'micro_location_evidence': evidence(features or ALLEY), **extra,
    }


def subject(**extra):
    return {'location': 'Test locality', 'type': 'Nhà phố', 'area': 100,
            'micro_features': dict(ALLEY), **extra}


def estimate(request, records, **kwargs):
    return engine.value_micro_location(
        request, records, now=NOW, verified_enricher=lambda record: record,
        model_predictor=lambda _: {'available': False, 'reason': 'No test model'}, **kwargs,
    )


def demo_listing(identifier, *, location='Demo locality', transaction='rent', period='month',
                 project='demo-project-a', building='demo-building-a', price=12_000_000, area=55):
    status = 'Cho thuê' if transaction == 'rent' else 'Bán'
    return {
        'id': identifier, 'property_uid': f'demo-property-{identifier}',
        'title': f'Synthetic apartment {identifier}', 'location': location,
        'province': 'Demo province', 'ward': 'Demo ward', 'type': 'Căn hộ',
        'status': status, 'transaction': transaction, 'rental_period': period if transaction == 'rent' else '',
        'price': price, 'area': area, 'publication_status': 'published',
        'created_at': NOW.isoformat(), 'is_synthetic': True, 'source_type': 'synthetic',
        'demo_dataset_id': DEMO_DATASET_ID,
        'micro_features': {'project_id': project, 'building_id': building, 'floor': 7},
    }


class MicroLocationEvidenceTests(unittest.TestCase):
    def test_future_or_naive_verification_cannot_establish_a_verified_cohort(self):
        for stamp in (NOW + timedelta(days=1), NOW.replace(tzinfo=None)):
            with self.subTest(stamp=stamp):
                records = [listing(index) for index in range(1, 4)]
                for record in records:
                    record['micro_location_evidence'] = evidence(ALLEY, verified_at=stamp)
                result = estimate(subject(), records)
                self.assertEqual(result['status'], 'baseline_fallback')
                self.assertEqual(result['confidence']['verified_micro_sample_count'], 0)

    def test_missing_source_or_observation_after_verification_is_not_verified(self):
        for invalid_source in (None, {}, {'kind': 'field_inspection'},
                               {'kind': 'field_inspection', 'title': 'Test', 'reference': 'Test',
                                'observed_at': (NOW + timedelta(days=1)).isoformat()}):
            with self.subTest(source=invalid_source):
                records = [listing(index) for index in range(1, 4)]
                for record in records:
                    for item in record['micro_location_evidence'].values():
                        item['source'] = invalid_source
                self.assertEqual(estimate(subject(), records)['status'], 'baseline_fallback')

    def test_changing_selected_address_invalidates_old_verified_observations(self):
        original = listing(99, features=ALLEY, street='Old street', house_number='10')
        request = subject(_server_record=original, street='New street', house_number='10')
        request.pop('micro_features')
        result = estimate(request, [])
        self.assertNotEqual(result['features']['access_type']['status'], 'verified')
        self.assertIn('đã thay đổi', ' '.join(result['explanations']))

    def test_new_coordinates_cannot_relocate_evidence_for_an_unmapped_listing(self):
        original = listing(99)
        request = subject(_server_record=original, latitude=10.1, longitude=106.1)
        request.pop('micro_features')
        result = estimate(request, [])
        self.assertNotEqual(result['features']['access_type']['status'], 'verified')

    def test_declared_override_remains_declared_without_mutating_server_evidence(self):
        original = listing(99)
        snapshot = deepcopy(original)
        result = estimate(subject(_server_record=original), [])
        self.assertEqual(result['features']['access_type']['status'], 'declared')
        self.assertEqual(original, snapshot)

    def test_model_receives_verified_evidence_and_declared_overrides_separately(self):
        original = listing(99)
        model_requests = []

        def predictor(request):
            model_requests.append(request)
            return {'available': False}

        request = subject(_server_record=original, micro_features={'alley_width_m': 4})
        engine.value_micro_location(request, [], now=NOW,
                                    verified_enricher=lambda record: record, model_predictor=predictor)
        provenance = model_requests[0]['feature_provenance']
        self.assertEqual(provenance['access_type']['provenance'], 'verified')
        self.assertEqual(provenance['access_type']['verified_by'], 'test-admin')
        self.assertEqual(provenance['alley_width_m'], {'status': 'declared'})

    def test_frontage_and_deep_alley_have_distinct_empirical_cohorts(self):
        frontage = {'access_type': 'frontage'}
        records = [listing(index, price=20_000_000_000, features=frontage)
                   for index in range(1, 4)]
        records += [listing(index, price=8_000_000_000) for index in range(4, 7)]
        front = estimate(subject(micro_features=frontage), records)
        deep = estimate(subject(), records)
        self.assertEqual(front['status'], 'micro_comparables')
        self.assertEqual(deep['status'], 'micro_comparables')
        self.assertEqual(front['unit_price_vnd_m2'], 200_000_000)
        self.assertEqual(deep['unit_price_vnd_m2'], 80_000_000)

    def test_same_ward_different_street_does_not_form_a_micro_cohort(self):
        records = [listing(index, street='Other street') for index in range(1, 4)]
        result = estimate(subject(street='Subject street'), records)
        self.assertEqual(result['status'], 'baseline_fallback')
        self.assertEqual(result['confidence']['verified_micro_sample_count'], 0)

    def test_optional_road_prefix_does_not_split_the_same_street(self):
        records = [listing(index, street='Đường Thử nghiệm') for index in range(1, 4)]
        result = estimate(subject(street='Thử nghiệm'), records)
        self.assertEqual(result['status'], 'micro_comparables')


class MicroLocationIdentityTests(unittest.TestCase):
    def test_reposts_with_different_uid_price_and_owner_count_once(self):
        records = [listing(index, price=index * 1_000_000_000,
                           street='Test street', house_number='10',
                           property_uid=f'new-uid-{index}', user_id=f'owner-{index}')
                   for index in range(1, 4)]
        result = estimate(subject(), records)
        self.assertEqual(result['sample_count'], 1)
        self.assertEqual(result['status'], 'baseline_fallback')
        self.assertEqual(result['excluded']['duplicates'], 2)

    def test_individual_apartments_in_the_same_building_are_not_one_property(self):
        features = {'project_id': 'Test project', 'building_id': 'Tower A', 'floor': 10}
        records = [listing(index, type='Căn hộ', street='Test street', house_number='10',
                           features=features, unit_number=f'10{index:02}')
                   for index in range(1, 4)]
        result = estimate(subject(type='Căn hộ', micro_features=features), records)
        self.assertEqual(result['status'], 'micro_comparables')
        self.assertEqual(result['sample_count'], 3)

    def test_selected_subject_repost_cannot_count_as_its_own_comparable(self):
        original = listing(99, street='Test street', house_number='10', property_uid='original')
        repost = listing(2, street='Test street', house_number='10', property_uid='repost')
        result = estimate(subject(listing_id=99, _server_record=original), [repost])
        self.assertEqual(result['status'], 'insufficient_data')
        self.assertEqual(result['excluded']['duplicates'], 1)

    def test_demo_flags_are_excluded_even_after_legacy_string_serialization(self):
        for flag in (True, 'true', 'YES', '1', 1):
            with self.subTest(flag=flag):
                result = estimate(subject(), [listing(1, is_synthetic=flag)])
                self.assertEqual(result['status'], 'insufficient_data')
                self.assertIsNone(result['price'])

    def test_real_mode_never_uses_synthetic_rows_but_demo_mode_uses_only_its_dataset(self):
        actual = [listing(index) for index in range(1, 4)]
        synthetic = [demo_listing(index + 10) for index in range(3)]
        rows = [*actual, *synthetic, dict(demo_listing(20), demo_dataset_id='other-dataset')]
        real = estimate(subject(), rows)
        demo_subject = {
            'type': 'Căn hộ', 'area': 55, 'location': 'Demo locality', 'status': 'Cho thuê',
            'transaction': 'rent', 'rental_period': 'month',
            '_server_record': demo_listing(100),
        }
        demo = estimate(demo_subject, rows, demo_dataset_id=DEMO_DATASET_ID)
        self.assertEqual(real['data_mode'], 'real')
        self.assertFalse(any(sample['id'] in {10, 11, 12, 20} for sample in real['samples']))
        self.assertEqual(demo['data_mode'], 'demo')
        self.assertEqual(demo['sample_count'], 3)
        self.assertEqual({sample['id'] for sample in demo['samples']}, {10, 11, 12})
        self.assertEqual(demo['excluded']['demo_or_synthetic'], 4)

    def test_demo_rental_uses_matching_period_and_never_uses_subject_as_sample(self):
        target = demo_listing(900001)
        rows = [target]
        rows.extend(demo_listing(identifier, price=price, area=area) for identifier, price, area in (
            (900008, 22_500_000, 90), (900015, 33_000_000, 65), (900022, 16_500_000, 100),
        ))
        rows.extend((demo_listing(900030, transaction='sale'),
                     demo_listing(900031, period='day'),
                     demo_listing(900032, location='Other demo locality')))
        result = estimate({
            'listing_id': 900001, 'type': 'Căn hộ', 'area': 55, 'location': 'Demo locality',
            'status': 'Cho thuê', 'transaction': 'rent', 'rental_period': 'month',
            '_server_record': target,
        }, rows, demo_dataset_id=DEMO_DATASET_ID)
        self.assertEqual(result['status'], 'micro_comparables')
        self.assertEqual(result['comparison_level'], 'same_building')
        self.assertEqual(result['transaction'], 'rent')
        self.assertEqual(result['price_period'], 'month')
        self.assertEqual(result['sample_count'], 3)
        self.assertNotIn(900001, {sample['id'] for sample in result['samples']})
        self.assertTrue(all(sample['transaction'] == 'rent' and sample['rental_period'] == 'month'
                            for sample in result['samples']))
        self.assertEqual(result['excluded']['self_listing'], 1)
        self.assertEqual(result['excluded']['transaction_mismatch'], 1)
        self.assertEqual(result['excluded']['rental_period_mismatch'], 1)

    def test_demo_apartment_fallback_uses_building_then_project_then_exact_area(self):
        target = demo_listing(100, project='project-a', building='building-a', transaction='sale')
        request = {'listing_id': 100, 'type': 'Căn hộ', 'area': 55, 'location': 'Demo locality',
                   'status': 'Bán', 'transaction': 'sale', '_server_record': target}
        cases = (
            ([demo_listing(i, transaction='sale', project='project-a', building='building-a')
              for i in range(1, 4)], 'same_building'),
            ([demo_listing(i, transaction='sale', project='project-a', building=f'building-{i}')
              for i in range(1, 4)], 'same_project'),
            ([demo_listing(i, transaction='sale', project=f'project-{i}', building=f'building-{i}')
              for i in range(1, 4)], 'same_area'),
        )
        for rows, expected in cases:
            with self.subTest(expected=expected):
                result = estimate(request, [target, *rows], demo_dataset_id=DEMO_DATASET_ID)
                self.assertEqual(result['comparison_level'], expected)
                self.assertEqual(result['sample_count'], 3)

    def test_demo_missing_project_ids_falls_back_without_guessing_and_requires_three_samples(self):
        target = demo_listing(100, project=None, building=None)
        target['micro_features'] = {}
        request = {'listing_id': 100, 'type': 'Căn hộ', 'area': 55, 'location': 'Demo locality',
                   'status': 'Cho thuê', 'transaction': 'rent', 'rental_period': 'month',
                   '_server_record': target}
        two = [demo_listing(i, project=f'project-{i}', building=f'building-{i}') for i in (1, 2)]
        result = estimate(request, [target, *two], demo_dataset_id=DEMO_DATASET_ID)
        self.assertEqual(result['status'], 'insufficient_data')
        self.assertIsNone(result['price'])
        self.assertEqual(result['comparison_level'], None)
        self.assertEqual(result['candidate_count'], 2)
        self.assertTrue(any('không tự suy đoán' in item for item in result['explanations']))

        enough = [*two, demo_listing(3, project='another-project', building='another-building')]
        result = estimate(request, [target, *enough], demo_dataset_id=DEMO_DATASET_ID)
        self.assertEqual(result['comparison_level'], 'same_area')
        self.assertEqual(result['sample_count'], 3)
        self.assertTrue(any('Thiếu project_id' in item for item in result['explanations']))


class MicroLocationArithmeticTests(unittest.TestCase):
    def test_even_sized_median_stays_finite_for_large_finite_prices(self):
        records = [listing(1, price=1e308, area=1), listing(2, price=1e308, area=1)]
        result = estimate(subject(area=1), records)
        self.assertEqual(result['price'], 1e308)
        json.dumps(result, allow_nan=False)

    def test_a_sample_overflowing_the_subject_total_is_excluded(self):
        result = estimate(subject(area=2), [listing(1, price=1e308, area=1)])
        self.assertEqual(result['status'], 'insufficient_data')
        self.assertIsNone(result['price'])
        self.assertEqual(result['excluded']['invalid_or_stale'], 1)

    def test_extreme_comparison_percentage_is_missing_rather_than_infinity(self):
        records = [listing(1, price=1e-300, area=1, location='Low'),
                   listing(2, price=1e308, area=1, location='High')]
        result = engine.compare_micro_locations(
            subject(location='Low', area=1), subject(location='High', area=1), records,
            now=NOW, verified_enricher=lambda row: row,
            model_predictor=lambda _: {'available': False},
        )
        self.assertIsNone(result['comparison']['pct'])
        self.assertTrue(math.isfinite(result['comparison']['unit_price_difference_vnd_m2']))
        json.dumps(result, allow_nan=False)

    def test_conflicting_transaction_aliases_fail_validation(self):
        for status, transaction in (('Bán', 'rent'), ('Cho thuê', 'sale'), ('unknown', 'sale')):
            with self.subTest(status=status, transaction=transaction), self.assertRaises(ValueError):
                engine.validate_micro_subject(subject(status=status, transaction=transaction,
                                                      rental_period='month'))

    def test_falsey_malformed_input_is_not_silently_treated_as_missing(self):
        for changed in ({'micro_features': False}, {'micro_features': []}, {'micro_features': 0},
                        {'province': False}, {'street': []}, {'transaction': False},
                        {'rental_period': False}):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                engine.validate_micro_subject(subject(**changed))

    def test_missing_optional_model_dependency_preserves_baseline_availability(self):
        with patch.object(engine.importlib, 'import_module', side_effect=ModuleNotFoundError('missing dependency')):
            model = engine._optional_model(subject())
        self.assertFalse(model['available'])


if __name__ == '__main__':
    unittest.main()
