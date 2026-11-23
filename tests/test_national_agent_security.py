"""Source-trust regressions for the private administrator price dossier."""

from copy import deepcopy
from datetime import timedelta
import unittest

from homenest.valuation.micro_location_store import property_fingerprint
from homenest.national_price.national_price_agent import micro_evidence_fingerprint, review_micro_evidence
from homenest.listings.publication_review_agent import analyze_publication
from homenest.listings.publication_service import prepare_review_snapshot
from tests.test_micro_location_engine_hardening import evidence
from tests.test_publication_price_review import NOW, market, reference, subject, land_market


def snapshot(rows, features=None):
    return {'references': rows, 'revision': 7, 'policy': {'tolerance_pct': 20},
            'verified_micro_features': evidence(features, verified_at=NOW, observed_at=NOW) if features else {},
            'micro_evidence_status': 'available' if features else 'missing'}


class SnapshotStore:
    def __init__(self, rows):
        self.rows = rows

    def verified_feature_snapshot(self):
        return deepcopy(self.rows)


class NationalAgentSourceSecurityTests(unittest.TestCase):
    def test_untrusted_record_and_snapshot_flags_cannot_override_empty_server_store(self):
        features = {'access_type': 'alley', 'alley_width_m': 3, 'alley_depth_m': 60}
        record = subject(micro_location_evidence=evidence(features))
        untrusted_snapshot = snapshot([reference()], features)
        trusted = prepare_review_snapshot(record, untrusted_snapshot, micro_store=SnapshotStore({}))
        self.assertEqual(trusted['verified_micro_features'], {})
        self.assertEqual(trusted['micro_evidence_status'], 'missing')
        report = analyze_publication(record, trusted, now=NOW)
        self.assertEqual(report['national_assessment']['evidence']['verified_micro_fields'], [])

    def test_changed_coordinates_invalidate_the_property_bound_evidence(self):
        original = subject(latitude=10.1, longitude=106.1)
        entry = {'record_fingerprint': property_fingerprint(original),
                 'features': evidence({'terrain': 'flat'}, verified_at=NOW, observed_at=NOW)}
        changed = {**original, 'latitude': 11.1}
        result = prepare_review_snapshot(changed, snapshot([]),
                                         micro_store=SnapshotStore({'10': entry}))
        self.assertEqual(result['verified_micro_features'], {})

    def test_verified_alley_replaces_a_declared_frontage_before_the_price_gate(self):
        record = subject(alley_turns=1)
        features = {'access_type': 'alley', 'alley_width_m': 3, 'alley_depth_m': 60,
                    'terrain': 'flat', 'road_surface': 'paved'}
        rows = [reference(), reference(reference_id='verified-alley', access_type='alley',
                    position_code='VT3', price_vnd_per_m2=50_000_000,
                    alley_width_min_m=2, alley_width_max_m=4,
                    road_distance_min_m=40, road_distance_max_m=100,
                    alley_turns_min=0, alley_turns_max=1)]
        rows.extend(land_market(index, access_type='alley', position_code='VT3', price_vnd_per_m2=50_000_000,
            alley_width_min_m=2, alley_width_max_m=4, road_distance_min_m=40, road_distance_max_m=100,
            alley_turns_min=0, alley_turns_max=1) for index in range(3))
        report = analyze_publication(record, snapshot(rows, features), now=NOW)
        self.assertEqual(report['benchmark']['unit_price_vnd_m2'], 50_000_000)
        self.assertEqual(report['benchmark']['kind'], 'market')
        self.assertEqual(report['government_reference']['reference_id'], 'verified-alley')
        self.assertEqual(report['publication_gate']['status'], 'blocked')

    def test_future_observation_cannot_override_a_declared_location(self):
        record = subject()
        observed = NOW + timedelta(days=1)
        forged = evidence({'access_type': 'alley'}, verified_at=NOW, observed_at=observed)
        observations, verified = review_micro_evidence(record, forged, now=NOW)
        self.assertEqual(verified, {})
        self.assertEqual(observations['access_type']['value'], 'frontage')
        self.assertEqual(observations['access_type']['status'], 'declared')

    def test_complete_apartment_subject_does_not_validate_a_same_street_cohort(self):
        record = subject(type='Căn hộ', status='Cho thuê', price=20_000_000,
                         rental_period='month', price_scope='whole_property', area_basis='floor')
        features = {'project_id': 'Project A', 'building_id': 'Tower A', 'floor': 10,
                    'view': 'river', 'noise_level': 'quiet', 'furnishing': 'full'}
        report = analyze_publication(record, snapshot([market(index) for index in range(3)], features), now=NOW)
        self.assertEqual(report['publication_gate']['status'], 'clear')
        dossier = report['national_assessment']
        self.assertEqual(dossier['recommended_action'], 'verify_before_decision')
        self.assertNotEqual(dossier['confidence'], 'supported')
        self.assertIn('apartment_cohort_unavailable', [item['code'] for item in dossier['findings']])

    def test_known_flood_risk_is_not_approved_using_a_no_risk_benchmark(self):
        features = {'access_type': 'frontage', 'car_access': False,
                    'flood_risk': 'high', 'terrain': 'flat'}
        report = analyze_publication(subject(disadvantages=[]), snapshot([reference()], features), now=NOW)
        dossier = report['national_assessment']
        self.assertEqual(dossier['recommended_action'], 'verify_before_decision')
        self.assertNotEqual(dossier['confidence'], 'supported')
        self.assertTrue(any('flood' in item['code'] or 'unsupported' in item['code']
                            or 'adverse' in item['code'] for item in dossier['findings']))

    def test_unsupported_verified_access_noise_and_amenities_require_manual_cohorts(self):
        baseline = {'access_type': 'frontage', 'car_access': True,
                    'flood_risk': 'low', 'terrain': 'flat'}
        for condition in ({'car_access': False}, {'noise_level': 'moderate'},
                          {'noise_level': 'noisy'}, {'flood_risk': 'medium'},
                          {'amenity_distance_m': 100}, {'orientation': 'e'}):
            with self.subTest(condition=condition):
                report = analyze_publication(subject(), snapshot([reference()], {**baseline, **condition}), now=NOW)
                dossier = report['national_assessment']
                self.assertEqual(dossier['recommended_action'], 'verify_before_decision')
                self.assertNotEqual(dossier['confidence'], 'supported')
                self.assertIn(next(iter(condition)), dossier['evidence']['unsupported_verified_fields'])

    def test_unsupported_conditions_never_clear_a_blocked_price_gate(self):
        baseline = {'access_type': 'frontage', 'car_access': False,
                    'flood_risk': 'high', 'terrain': 'flat'}
        report = analyze_publication(subject(price=30_000_000_000),
            snapshot([land_market(index) for index in range(3)], baseline), now=NOW)
        self.assertEqual(report['publication_gate']['status'], 'blocked')
        self.assertEqual(report['national_assessment']['recommended_action'], 'request_changes')

    def test_reference_limit_does_not_erase_an_invalid_price_block(self):
        report = analyze_publication(subject(price=0), snapshot([reference()] * 2001), now=NOW)
        self.assertEqual(report['publication_gate']['status'], 'blocked')
        self.assertEqual(report['national_assessment']['recommended_action'], 'request_changes')

    def test_revoking_one_verified_feature_changes_the_review_evidence_digest(self):
        before = snapshot([], {'access_type': 'frontage', 'terrain': 'flat'})
        after = deepcopy(before)
        after['verified_micro_features'].pop('terrain')
        self.assertNotEqual(micro_evidence_fingerprint(before), micro_evidence_fingerprint(after))


if __name__ == '__main__':
    unittest.main()
