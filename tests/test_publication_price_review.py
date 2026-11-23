"""Publication screening uses explicit matching evidence, never an invented price."""

from copy import deepcopy
from datetime import datetime, timezone
import json
import math
import unittest

from homenest.listings.publication_price_review import (listing_price_fingerprint, normalize_publication_fields,
                                      review_publication_price)


NOW = datetime(2026, 11, 3, 10, tzinfo=timezone.utc)


def subject(**changes):
    return {'id': 10, 'user_id': 'seller@example.test', 'title': 'Đất nền', 'description': 'Thông tin thực tế.',
            'type': 'Đất nền', 'status': 'Bán', 'price': 10_000_000_000, 'area': 100,
            'land_area_m2': 100, 'area_basis': 'land', 'price_scope': 'land_only',
            'province': 'TP.HCM', 'ward': 'Phường mẫu', 'street': 'Đường mẫu',
            'segment_from': 'Trọn đường', 'segment_to': 'Trọn đường', 'land_use': 'residential',
            'access_type': 'frontage', 'terrain': 'flat', 'road_surface': 'paved',
            'disadvantages': [], **changes}


def reference(**changes):
    return {'reference_id': 'government-1', 'source_kind': 'government_land', 'source_verified': True, 'active': True,
            'verified_by': 'admin@example.test', 'verified_at': '2026-01-01T00:00:00Z',
            'province': 'Thành phố Hồ Chí Minh', 'ward': 'Phường mẫu', 'street': 'Đường mẫu',
            'segment_from': 'Trọn đường', 'segment_to': 'Trọn đường', 'land_use': 'residential',
            'property_type': 'Đất nền', 'access_type': 'frontage', 'position_code': 'VT1',
            'terrain': None, 'road_surface': None, 'adverse_factors': [],
            'price_vnd_per_m2': 100_000_000, 'area_basis': 'land', 'transaction': 'sale',
            'price_period': 'total', 'document_number': 'TEST-FIXTURE',
            'source_clause': 'Điều khoản minh họa trong kiểm thử, không phải dữ liệu giá thật.',
            'source_url': 'https://congbao.hochiminhcity.gov.vn/fixture-only',
            'effective_from': '2026-01-01', 'effective_to': None, **changes}


def market(index, **changes):
    return reference(**{'reference_id': f'market-{index}', 'source_kind': 'market', 'property_type': 'Căn hộ',
                       'transaction': 'rent', 'area_basis': 'floor', 'price_period': 'month',
                       'price_vnd_per_m2': 200_000, 'observed_at': '2026-11-01T00:00:00Z',
                       'source_url': f'https://homedy.com/fixture-{index}', 'listing_id': f'property-{index}',
                       'owner_id': f'owner-{index}', **changes})


def land_market(index, **changes):
    return market(index, **{'property_type': 'Đất nền', 'transaction': 'sale', 'area_basis': 'land',
        'price_period': 'total', 'price_vnd_per_m2': 100_000_000, **changes})


class PublicationPriceReviewTests(unittest.TestCase):
    def review(self, record=None, references=None, policy=None):
        return review_publication_price(record if record is not None else subject(),
            references if references is not None else [reference()], policy, now=NOW,
            government_is_advisory=False)  # Explicit legacy helper compatibility; never the publication agent.

    def test_frontage_cannot_ignore_a_declared_alley_depth_or_turns(self):
        for fields in ({'alley_depth_m': 150}, {'alley_turns': 2}):
            with self.subTest(fields=fields):
                result = self.review(subject(**fields))
                self.assertEqual(result['decision'], 'needs_review')
                self.assertIsNone(result['benchmark'])
                self.assertIn('mặt tiền mâu thuẫn', ' '.join(result['reasons']))

    def test_land_unit_price_and_inclusive_twenty_percent_policy(self):
        for price, expected in ((8_000_000_000, 'passed'), (12_000_000_000, 'passed'),
                                (7_900_000_000, 'rejected'), (12_100_000_000, 'rejected')):
            with self.subTest(price=price):
                report = self.review(subject(price=price))
                self.assertEqual(report['decision'], expected)
                self.assertEqual(report['benchmark']['tolerance_pct'], 20)
                self.assertEqual(report['unit_price_vnd_m2'], price / 100)
                self.assertIn('không phải mức giá trần pháp luật', ' '.join(report['reasons']))
        self.assertEqual(self.review(subject(price=12_100_000_000), policy={'tolerance_pct': 30})['decision'], 'passed')

    def test_unknown_facts_remain_unknown_and_normalization_never_mutates_inputs(self):
        result = normalize_publication_fields({})
        self.assertIsNone(result['access_type'])
        self.assertIsNone(result['land_use'])
        self.assertIsNone(result['land_area_m2'])
        self.assertIsNone(result['disadvantages'])
        self.assertEqual(result['ward'], '')
        values = {'ward': '  Phường   mẫu ', 'segment_from': 'Trọn đường', 'segment_to': 'Trọn đường',
                  'land_use': 'residential', 'price_scope': 'land_only', 'area_basis': 'land',
                  'land_area_m2': 100, 'access_type': 'alley', 'alley_width_m': 3.5,
                  'alley_depth_m': 0, 'alley_turns': 0, 'terrain': 'flat', 'road_surface': 'paved',
                  'disadvantages': ['noise', 'noise', 'other']}
        before = deepcopy(values)
        normalized = normalize_publication_fields(values)
        self.assertEqual(values, before)
        self.assertEqual(normalized['ward'], 'Phường mẫu')
        self.assertEqual(normalized['disadvantages'], ['noise', 'other'])
        self.assertIsNot(normalized['disadvantages'], values['disadvantages'])

    def test_forged_widget_choices_wrong_shapes_and_verification_flags_are_rejected(self):
        for field, invalid in (
            ('land_use', 'Admin'), ('land_use', []), ('price_scope', True),
            ('area_basis', {'approved': True}), ('access_type', 'motorway'),
            ('terrain', ['flat']), ('road_surface', 'unknown_option'),
            ('ward', {'label': 'Unsafe'}), ('segment_from', []), ('segment_to', 123),
            ('disadvantages', 'noise'), ('disadvantages', ['unapproved_code']),
            ('disadvantages', [True]), ('disadvantages', ['noise'] * 7),
        ):
            with self.subTest(field=field, invalid=invalid), self.assertRaises(ValueError):
                normalize_publication_fields({field: invalid})
        for value in (None, [], 'fields', {'source_verified': True}, {'pricing_review': {'decision': 'passed'}}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_publication_fields(value)

    def test_numeric_bounds_are_finite_strict_and_boolean_is_not_a_number(self):
        for field, values in {
            'land_area_m2': [True, '100', 0, -1, 1e9 + 1, float('nan'), float('inf'), 10 ** 1000],
            'alley_width_m': [False, '3.5', 0, 1000.1, float('nan')],
            'alley_depth_m': [True, -1, 100001, {}, float('inf')],
            'alley_turns': [False, 1.0, '1', -1, 1001, [], float('nan')],
        }.items():
            for value in values:
                with self.subTest(field=field, value=repr(value)[:100]), self.assertRaises(ValueError):
                    normalize_publication_fields({field: value})
        result = normalize_publication_fields({'land_area_m2': 1e9, 'alley_width_m': 1000,
                                                'alley_depth_m': 100000, 'alley_turns': 1000})
        self.assertEqual(result['alley_turns'], 1000)

    def test_text_controls_and_oversized_values_never_reach_a_stored_draft(self):
        for field, limit in (('ward', 120), ('segment_from', 200), ('segment_to', 200)):
            for value in ('x' * (limit + 1), 'Hello\x00there', 'Hello\nthere', 'Hello\x7fthere'):
                with self.subTest(field=field, value=value[:30]), self.assertRaises(ValueError):
                    normalize_publication_fields({field: value})

    def test_direct_engine_calls_also_reject_malformed_metadata_instead_of_pending(self):
        for changes in ({'ward': ['malformed']}, {'terrain': {'approved': True}},
                        {'alley_depth_m': float('nan')}, {'disadvantages': ['forged_safe']},
                        {'alley_turns': True}):
            with self.subTest(changes=changes):
                report = review_publication_price(subject(**changes), [reference()], now=NOW)
                self.assertEqual(report['decision'], 'rejected')
                self.assertEqual(report['checks'][0]['code'], 'declared_fields')

    def test_invalid_numbers_cannot_post_and_extreme_division_never_leaks_infinite_report(self):
        for field, value in (('price', 0), ('price', True), ('price', float('nan')),
                             ('area', -1), ('area', float('inf'))):
            with self.subTest(field=field, value=value):
                self.assertEqual(self.review(subject(**{field: value}))['decision'], 'rejected')
        report = self.review(subject(price=1e308, area=1e-308, land_area_m2=1e-308))
        self.assertEqual(report['decision'], 'rejected')
        self.assertIsNone(report['unit_price_vnd_m2'])

    def test_land_area_must_match_public_denominator_and_basis_is_explicit(self):
        for changes in ({'land_area_m2': 1000}, {'land_area_m2': None}, {'area_basis': None},
                        {'area_basis': 'floor'}):
            with self.subTest(changes=changes):
                self.assertEqual(self.review(subject(**changes))['decision'], 'needs_review')

    def test_missing_or_conflicting_context_does_not_fuzzy_match_another_location(self):
        for changes in ({'ward': ''}, {'segment_to': ''}, {'terrain': None},
                        {'province': 'Hà Nội'}, {'street': 'Đường khác'}, {'land_use': 'agricultural'},
                        {'segment_from': 'Đoạn khác'}):
            with self.subTest(changes=changes):
                self.assertEqual(self.review(subject(**changes))['decision'], 'needs_review')

    def test_reference_must_be_official_verified_active_and_unambiguous(self):
        for changes in ({'source_verified': False}, {'active': False}, {'currently_usable': False}, {'verified_by': ''},
                        {'verified_at': '2026-12-01'}, {'effective_from': '2027-01-01'},
                        {'effective_to': '2026-11-02'}, {'source_url': 'https://example.test/table'},
                        {'source_url': 'https://chinhphu.vn.evil.test/table'}, {'source_clause': ''},
                        {'document_number': ''}):
            with self.subTest(changes=changes):
                self.assertEqual(self.review(references=[reference(**changes)])['decision'], 'needs_review')
        report = self.review(references=[reference(), reference(reference_id='government-2', price_vnd_per_m2=90_000_000)])
        self.assertEqual(report['decision'], 'needs_review')
        self.assertEqual(report['government_reference']['status'], 'ambiguous')
        self.assertEqual(self.review(references=[reference(), reference()])['decision'], 'passed')

    def test_alley_width_path_depth_turns_and_surface_require_specific_evidence(self):
        alley = subject(access_type='alley', alley_width_m=4, alley_depth_m=120, alley_turns=1,
                        price=3_600_000_000)
        row = reference(access_type='alley', position_code='VT3', alley_width_min_m=3,
                        alley_width_max_m=5, road_distance_min_m=100, road_distance_max_m=None,
                        price_vnd_per_m2=36_000_000)
        report = self.review(alley, [row])
        self.assertEqual(report['decision'], 'passed')
        self.assertEqual(report['benchmark']['unit_price_vnd_m2'], 36_000_000)
        for changes in ({'alley_width_m': 5}, {'alley_depth_m': 99}, {'alley_turns': 2},
                        {'road_surface': 'unpaved'}, {'terrain': 'slope'}, {'alley_depth_m': None}):
            with self.subTest(changes=changes):
                self.assertEqual(self.review({**alley, **changes}, [row])['decision'], 'needs_review')
        explicit = {**row, 'alley_turns_min': 2, 'alley_turns_max': 2, 'terrain': 'slope', 'road_surface': 'unpaved'}
        self.assertEqual(self.review({**alley, 'alley_turns': 2, 'terrain': 'slope', 'road_surface': 'unpaved'}, [explicit])['decision'], 'passed')

    def test_adverse_factors_never_receive_an_invented_discount(self):
        record = subject(disadvantages=['flood_risk'], price=1_000_000_000)
        report = self.review(record)
        self.assertEqual(report['decision'], 'needs_review')
        self.assertIsNone(report['benchmark'])
        self.assertIn('không tự đặt hệ số giảm giá', ' '.join(report['warnings']))
        row = reference(adverse_factors=['flood_risk'], price_vnd_per_m2=10_000_000)
        self.assertEqual(self.review(record, [row])['decision'], 'passed')

    def test_government_price_never_automatically_rejects_whole_house_or_rent(self):
        for record in (subject(type='Nhà phố', price_scope='whole_property', area_basis='floor', price=100_000_000),
                       subject(type='Căn hộ', status='Cho thuê', rental_period='month', price_scope='whole_property',
                               area_basis='floor', price=20_000_000)):
            report = self.review(record)
            self.assertEqual(report['decision'], 'needs_review')
            self.assertEqual(report['government_reference']['status'], 'matched')
            self.assertIsNone(report['benchmark'])
            self.assertIn('không phải trần/sàn', ' '.join(report['warnings']))
        self.assertEqual(self.review(subject(type='Nhà phố', price_scope='land_only'))['decision'], 'needs_review')

    def test_verified_independent_monthly_market_rows_support_rental_gate(self):
        record = subject(type='Căn hộ', status='Cho thuê', rental_period='month', price_scope='whole_property',
                         area_basis='floor', price=20_000_000)
        rows = [market(index) for index in range(3)]
        report = self.review(record, rows)
        self.assertEqual(report['decision'], 'passed')
        self.assertEqual(report['market_reference']['sample_count'], 3)
        self.assertEqual(report['benchmark']['kind'], 'market')
        self.assertEqual(self.review({**record, 'price': 30_000_000}, rows)['decision'], 'rejected')
        for changes in ({'transaction': 'sale'}, {'price_period': 'day'}, {'area_basis': 'land'},
                        {'observed_at': '2026-01-01'}, {'observed_at': '2026-11-04'}, {'source_verified': False}):
            with self.subTest(changes=changes):
                altered = [rows[0], rows[1], {**rows[2], **changes}]
                self.assertEqual(self.review(record, altered)['decision'], 'needs_review')

    def test_same_owner_listing_and_repost_family_only_count_once(self):
        record = subject(type='Căn hộ', status='Cho thuê', rental_period='month', price_scope='whole_property',
                         area_basis='floor', price=20_000_000)
        for changes in ({'owner_id': 'owner-0'}, {'listing_id': 'property-0'},
                        {'source_url': 'https://homedy.com/fixture-0?utm_source=duplicate'}):
            with self.subTest(changes=changes):
                rows = [market(0), market(1), market(2, **changes)]
                self.assertEqual(self.review(record, rows)['market_reference']['sample_count'], 2)
                self.assertEqual(self.review(record, rows)['decision'], 'needs_review')
        rows = [market(0), market(1), market(2, owner_id=record['user_id'])]
        self.assertEqual(self.review(record, rows)['decision'], 'needs_review')

    def test_unverified_catalog_rows_and_forged_report_do_not_become_reference_evidence(self):
        record = subject(type='Căn hộ', status='Cho thuê', rental_period='month', price_scope='whole_property',
                         area_basis='floor', price=20_000_000, pricing_review={'decision': 'passed'})
        report = review_publication_price(record, [], comparables=[{**record, 'id': n} for n in range(5)], now=NOW)
        self.assertEqual(report['decision'], 'needs_review')
        self.assertEqual(report['market_reference']['sample_count'], 0)

    def test_fingerprints_bind_price_context_narrative_policy_and_source_without_mutation(self):
        record, rows = subject(), [reference()]
        original = deepcopy((record, rows))
        report = self.review(record, rows)
        self.assertEqual((record, rows), original)
        self.assertEqual(report['record_fingerprint'], listing_price_fingerprint(record))
        for changes in ({'price': 1}, {'ward': 'Khác'}, {'alley_turns': 2}, {'description': 'Đã đổi'},
                        {'area_basis': 'floor'}, {'disadvantages': ['noise']}):
            with self.subTest(changes=changes):
                self.assertNotEqual(listing_price_fingerprint({**record, **changes}), report['record_fingerprint'])
        self.assertEqual(listing_price_fingerprint({**record, 'pricing_review': {'decision': 'passed'}}), report['record_fingerprint'])
        self.assertNotEqual(self.review(record, rows, {'tolerance_pct': 30})['fingerprint'], report['fingerprint'])
        self.assertNotEqual(self.review(record, [reference(price_vnd_per_m2=90_000_000)])['fingerprint'], report['fingerprint'])

    def test_invalid_policy_or_time_never_silently_passes(self):
        for policy in ({'tolerance_pct': True}, {'tolerance_pct': float('inf')},
                       {'min_market_samples': 1}, {'market_max_age_days': 0}, {'missing_reference_action': 'allow'}):
            with self.subTest(policy=policy):
                self.assertEqual(self.review(policy=policy)['decision'], 'needs_review')
        self.assertEqual(review_publication_price(subject(), [reference()], now='bad')['decision'], 'needs_review')

    def test_conflicting_aliases_cannot_validate_a_different_price_than_the_public_card(self):
        for changes in ({'price': 100_000_000_000, 'price_vnd': 10_000_000_000},
                        {'area_m2': 1000}, {'area_m2': 'bad'}, {'property_type': 'Căn hộ'},
                        {'transaction_type': 'rent'}):
            with self.subTest(changes=changes):
                self.assertEqual(self.review(subject(**changes))['decision'], 'rejected')

    def test_legal_effective_dates_follow_vietnam_calendar_at_midnight(self):
        # Jan 1 in Vietnam starts on Dec 31 at 17:00 UTC.
        row = reference(verified_at='2025-12-01T00:00:00Z', effective_from='2026-01-01',
                        effective_to='2026-12-31')
        for instant, expected in (('2025-12-31T16:59:59Z', 'needs_review'),
                                  ('2025-12-31T17:00:00Z', 'passed'),
                                  ('2026-12-31T16:59:59Z', 'passed'),
                                  ('2026-12-31T17:00:00Z', 'needs_review')):
            with self.subTest(instant=instant):
                report = review_publication_price(subject(), [row], now=instant, government_is_advisory=False)
                self.assertEqual(report['decision'], expected)


if __name__ == '__main__':
    unittest.main()
