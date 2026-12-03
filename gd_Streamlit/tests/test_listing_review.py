"""Functional identity and independent-price evidence checks for admin review."""

from datetime import datetime, timezone
import json
import unittest
from unittest.mock import patch

from homenest.listings.listing_review import (build_market_context, compare_pair, distance_m, find_duplicate_pairs,
                            market_assessment, normalize_listing)


NOW = datetime(2026, 10, 30, 12, tzinfo=timezone.utc)


def listing(identifier=1, **changes):
    return {
        'id': identifier, 'title': 'Nhà phố 3 tầng tại Nguyễn Văn Linh',
        'type': 'Nhà phố', 'status': 'Bán', 'price': 5_000_000_000,
        'area': 100, 'address': '123 Nguyễn Văn Linh, Quận 7, TP.HCM',
        'location': 'Quận 7, TP.HCM', 'contact': '0901 234 567',
        'created_at': '2026-10-20T09:00:00+07:00', **changes,
    }


def references():
    return [listing(i, address=f'{i} Nguyễn Văn Linh, Quận 7, TP.HCM',
                    title=f'Nhà số {i} Nguyễn Văn Linh', contact=f'09000000{i:02}',
                    price=price) for i, price in [(10, 4_800_000_000), (11, 5_000_000_000), (12, 5_200_000_000)]]


class ListingReviewTests(unittest.TestCase):
    def test_large_repricing_does_not_hide_duplicate(self):
        pairs = find_duplicate_pairs([listing(), listing(2, price=15_000_000_000)])
        self.assertEqual(len(pairs), 1)
        self.assertGreaterEqual(pairs[0]['score'], .85)
        self.assertTrue(any('Giá không' in reason for reason in pairs[0]['reasons']))

    def test_legacy_full_location_supplies_numbered_address_evidence(self):
        records = [listing(i, location='12 Hoa Lan, Quận 7, TP.HCM', price=price)
                   for i, price in [(1, 5e9), (2, 15e9)]]
        for record in records:
            record.pop('address')
        self.assertEqual(len(find_duplicate_pairs(records)), 1)
        for record in records:
            record['location'] = 'Quận 7, TP.HCM'
        self.assertEqual(find_duplicate_pairs(records), [])

    def test_normalization_is_idempotent_and_pipeline_schema_supported(self):
        record = normalize_listing({
            'source_listing_id': 'abc', 'property_type': 'apartment',
            'transaction_type': 'sell', 'price_vnd': 3e9, 'area_m2': 60,
            'province_slug': 'ho-chi-minh', 'district_slug': 'quan-7',
            'address_raw': '123 Nguyễn Văn Linh', 'url': 'https://example.test/abc?utm=x',
        }, source='mongo')
        self.assertEqual(record['unit_price'], 50e6)
        self.assertEqual(record['type'], 'Căn hộ')
        self.assertEqual(record['status'], 'Bán')
        self.assertEqual(record['source'], 'mongo')
        self.assertEqual(record['url'], 'https://example.test/abc')
        self.assertEqual(normalize_listing(record), record)

    def test_invalid_numbers_are_not_interpreted_as_prices_or_coordinates(self):
        for invalid in [True, False, 'nan', 'inf', None, {}, []]:
            with self.subTest(invalid=invalid):
                record = normalize_listing(listing(price=invalid, latitude=invalid, longitude=106))
                self.assertIsNone(record['price'])
                self.assertIsNone(record['latitude'])
                self.assertIsNone(record['unit_price'])

    def test_sale_and_rent_never_match_or_share_benchmark(self):
        sale, rent = listing(), listing(2, status='Cho thuê')
        self.assertEqual(find_duplicate_pairs([sale, rent]), [])
        result = market_assessment(sale, [dict(item, status='Cho thuê') for item in references()], now=NOW)
        self.assertEqual(result['sample_count'], 0)

    def test_generic_project_or_empty_fields_are_not_duplicate_evidence(self):
        for changes in [
            {'type': 'Căn hộ', 'address': '123 Nguyễn Văn Linh', 'title': 'Căn hộ dự án Sunrise City'},
            {'address': '', 'contact': '', 'title': 'Nhà đẹp'},
            {'address': '', 'title': '', 'location': ''},
        ]:
            with self.subTest(changes=changes):
                self.assertEqual(find_duplicate_pairs([listing(**changes), listing(2, **changes)]), [])

    def test_apartment_templates_and_room_counts_are_not_unit_identity(self):
        for title in ['Căn hộ 2 phòng ngủ', 'Căn hộ 2.5 tỷ tại Quận 7', 'Căn hộ 100 triệu']:
            records = [listing(i, type='Căn hộ', title=title,
                               description='Căn hộ view đẹp, tiện ích đầy đủ, gần trung tâm thương mại. ' * 4)
                       for i in (1, 2)]
            self.assertEqual(find_duplicate_pairs(records), [])

    def test_catalog_ids_remain_distinct_when_source_url_matches(self):
        records = [listing(i, url='https://example.test/property') for i in (1, 2)]
        self.assertNotEqual(normalize_listing(records[0])['key'], normalize_listing(records[1])['key'])
        self.assertEqual(find_duplicate_pairs(records)[0]['score'], 1)

    def test_listing_query_identifiers_are_preserved_but_tracking_is_removed(self):
        one = normalize_listing(listing(url='https://market.test/listing?id=1&utm_source=ad'), source='market')
        two = normalize_listing(listing(2, url='https://market.test/listing?id=2'), source='market')
        self.assertNotEqual(one['key'], two['key'])
        self.assertEqual(one['url'], 'https://market.test/listing?id=1')
        # Remove all other identity evidence, so a mistaken URL match would
        # be the only way these distinct source listings could be paired.
        first = listing(address='', contact='', url='https://market.test/listing?id=1')
        second = listing(2, address='', contact='', url='https://market.test/listing?id=2')
        self.assertEqual(find_duplicate_pairs([first, second]), [])
        second['url'] = 'https://market.test/listing?utm=x&id=1&fbclid=abc'
        self.assertEqual(find_duplicate_pairs([first, second])[0]['score'], 1)

    def test_url_parameter_order_normalizes_without_reordering_repeated_values(self):
        one = normalize_listing(listing(url='https://market.test/listing?kind=house&id=1&id=2'), source='market')
        two = normalize_listing(listing(url='https://market.test/listing?id=1&id=2&kind=house'), source='market')
        other = normalize_listing(listing(url='https://market.test/listing?id=2&id=1&kind=house'), source='market')
        self.assertEqual(one['key'], two['key'])
        self.assertNotEqual(one['key'], other['key'])

    def test_fragment_routes_are_not_discarded_from_property_identity(self):
        one = normalize_listing(listing(url='https://market.test/#/property/1'), source='market')
        two = normalize_listing(listing(url='https://market.test/#/property/2'), source='market')
        self.assertNotEqual(one['key'], two['key'])

    def test_extreme_ratio_and_malformed_source_type_do_not_break_review(self):
        record = normalize_listing(listing(price=1e308, area=1e-100))
        self.assertIsNone(record['unit_price'])
        result = market_assessment(listing(), [dict(item, source_type=['malformed']) for item in references()], now=NOW)
        self.assertEqual(result['sample_count'], 3)
        self.assertEqual(find_duplicate_pairs([listing(), listing(2, is_synthetic=True)]), [])

    def test_extreme_finite_prices_produce_json_serializable_public_numbers(self):
        for reference_price in (1e-100, 1e308):
            with self.subTest(reference_price=reference_price):
                records = [listing(1, price=1e-100, area=1), listing(2, price=1e308, area=1)]
                records.extend(dict(item, price=reference_price, area=1) for item in references())
                result = compare_pair(find_duplicate_pairs(records)[0], records, now=NOW)
                json.dumps(result, allow_nan=False)
                self.assertIsNone(result['price_gap_pct'])
                if reference_price == 1e-100:
                    self.assertIsNone(result['more_suspicious_key'])

    def test_even_extreme_market_sample_median_does_not_overflow(self):
        rows = [dict(item, price=1e308, area=1) for item in references()]
        rows.append(listing(13, address='13 Nguyễn Văn Linh, Quận 7, TP.HCM', price=1e308, area=1))
        result = market_assessment(listing(price=1e308, area=1), rows, now=NOW)
        json.dumps(result, allow_nan=False)
        self.assertEqual(result['sample_count'], 4)
        self.assertEqual(result['status'], 'available')

    def test_unrepresentable_market_band_is_unavailable_without_infinity(self):
        rows = [dict(item, price=1.7e308, area=1) for item in references()]
        result = market_assessment(listing(price=1.7e308, area=1), rows, now=NOW)
        json.dumps(result, allow_nan=False)
        self.assertEqual(result['status'], 'insufficient_data')
        self.assertIsNone(result['upper_unit_price'])

    def test_conflicting_units_or_house_numbers_are_not_duplicate(self):
        self.assertEqual(find_duplicate_pairs([listing(), listing(2, address='125 Nguyễn Văn Linh, Quận 7, TP.HCM')]), [])
        one = listing(type='Căn hộ', unit_number='A-0102')
        two = listing(2, type='Căn hộ', unit_number='A-0103')
        self.assertEqual(find_duplicate_pairs([one, two]), [])
        two['unit_number'] = 'A-0102'
        self.assertEqual(len(find_duplicate_pairs([one, two])), 1)

    def test_distant_coordinates_and_different_cities_override_similar_text(self):
        one = listing(latitude=10.7, longitude=106.7)
        two = listing(2, latitude=21.0, longitude=105.8)
        self.assertGreater(distance_m(one, two), 1_000_000)
        self.assertEqual(find_duplicate_pairs([one, two]), [])
        self.assertEqual(find_duplicate_pairs([listing(), listing(2, location='Quận 7, Hà Nội')]), [])

    def test_market_uses_independent_unit_prices_and_ranks_outlying_ad(self):
        left, right = listing(), listing(2, price=15e9)
        pair = find_duplicate_pairs([left, right])[0]
        result = compare_pair(pair, [left, right] + references(), now=NOW)
        self.assertEqual(result['left_market']['sample_count'], 3)
        self.assertEqual(result['left_market']['median_unit_price'], 50e6)
        self.assertFalse(result['left_market']['outlier'])
        self.assertTrue(result['right_market']['outlier'])
        self.assertEqual(result['more_suspicious_key'], normalize_listing(right)['key'])
        self.assertAlmostEqual(result['unit_gap_pct'], 200)

    def test_pair_alone_cannot_decide_which_price_is_wrong(self):
        records = [listing(), listing(2, price=15e9)]
        result = compare_pair(find_duplicate_pairs(records)[0], records, now=NOW)
        self.assertIsNone(result['more_suspicious_key'])
        self.assertEqual(result['left_market']['sample_count'], 0)
        self.assertEqual(result['right_market']['status'], 'insufficient_data')

    def test_normal_ad_with_larger_deviation_never_outranks_own_band_outlier(self):
        records = [listing(), listing(2, price=7e9)]
        pair = find_duplicate_pairs(records)[0]
        normal = {'status': 'available', 'has_undated_references': False,
                  'deviation_pct': 80.0, 'outlier': False}
        outlier = {'status': 'available', 'has_undated_references': False,
                   'deviation_pct': 40.0, 'outlier': True}
        for assessments, expected in (([normal, outlier], pair['right']['key']),
                                      ([outlier, normal], pair['left']['key'])):
            with self.subTest(expected=expected), patch('homenest.listings.listing_review.market_assessment', side_effect=assessments):
                result = compare_pair(pair, records, now=NOW)
            self.assertEqual(result['more_suspicious_key'], expected)

    def test_similar_outliers_and_weak_evidence_do_not_choose_a_price_winner(self):
        records = [listing(), listing(2, price=7e9)]
        pair = find_duplicate_pairs(records)[0]
        ready = {'status': 'available', 'has_undated_references': False,
                 'deviation_pct': 80.0, 'outlier': True}
        cases = [
            [ready, dict(ready, deviation_pct=-80.0)],
            [ready, dict(ready, deviation_pct=75.0)],
            [ready, dict(ready, status='insufficient_data')],
            [ready, dict(ready, has_undated_references=True)],
        ]
        for assessments in cases:
            with self.subTest(assessments=assessments), patch('homenest.listings.listing_review.market_assessment', side_effect=assessments):
                result = compare_pair(pair, records, now=NOW)
            self.assertIsNone(result['more_suspicious_key'])

    def test_reposts_of_target_pair_do_not_become_comparables(self):
        target, other = listing(), listing(2, price=15e9)
        repost = listing(99, price=40e9)
        result = compare_pair(find_duplicate_pairs([target, other])[0], [target, other, repost] + references(), now=NOW)
        self.assertEqual(result['left_market']['sample_count'], 3)
        self.assertNotIn(99, [item['id'] for item in result['left_market']['comparables']])

    def test_reposted_references_count_once_and_use_component_median(self):
        rows = references()
        reposts = [dict(rows[0], id=100 + i, price=(4.8 + i / 10) * 1e9) for i in range(3)]
        result = market_assessment(listing(), rows + reposts, now=NOW)
        self.assertEqual(result['sample_count'], 3)
        self.assertEqual(sum(item['duplicate_observation_count'] for item in result['comparables']), 6)

    def test_synthetic_stale_invalid_future_and_wrong_type_references_are_excluded(self):
        invalid = [listing(20, is_synthetic=True), listing(21, source_type='stress_agent'),
                   listing(22, created_at='2025-01-01'), listing(23, created_at='oops'),
                   listing(24, created_at='2027-01-01'), listing(25, type='Biệt thự'),
                   listing(26, price=float('nan')), listing(27, training_excluded=True),
                   listing(28, area=400), listing(29, validation_errors=['bad_price'])]
        result = market_assessment(listing(), invalid, now=NOW)
        self.assertEqual(result['sample_count'], 0)

    def test_external_references_require_date_and_locality(self):
        rows = [normalize_listing(dict(item, created_at=None), source='market') for item in references()]
        self.assertEqual(market_assessment(listing(), rows, now=NOW)['sample_count'], 0)
        rows = [dict(item, location='Quận 7, Hà Nội') for item in references()]
        self.assertEqual(market_assessment(listing(), rows, now=NOW)['sample_count'], 0)

    def test_rental_periods_are_explicit_and_separate(self):
        subject = listing(status='Cho thuê', price=15e6)
        rows = [dict(item, status='Cho thuê', price=15e6, rental_period='day') for item in references()]
        self.assertEqual(market_assessment(subject, rows, now=NOW)['sample_count'], 0)
        rows = [normalize_listing(dict(item, status='Cho thuê', price=15e6), source='market') for item in references()]
        self.assertEqual(market_assessment(subject, rows, now=NOW)['sample_count'], 0)
        rows = [normalize_listing(dict(item, status='Cho thuê', price=15e6, rental_period='month'), source='market') for item in references()]
        self.assertEqual(market_assessment(subject, rows, now=NOW)['sample_count'], 3)

    def test_geo_distance_zero_and_unknown_are_distinct(self):
        self.assertEqual(distance_m({'latitude': 0, 'longitude': 0}, {'lat': 0, 'lng': 0}), 0)
        self.assertIsNone(distance_m({}, {'latitude': 0, 'longitude': 0}))

    def test_shared_context_reuses_duplicate_graph_and_preserves_results(self):
        records = [listing(), listing(2, price=15e9)] + references()
        context = build_market_context(records)
        pair = context['pairs'][0]
        expected = compare_pair(pair, records, now=NOW)
        with patch('homenest.listings.listing_review._duplicate', side_effect=AssertionError('graph should be reused')):
            actual = compare_pair(pair, records, now=NOW, context=context)
        self.assertEqual(actual, expected)

    def test_entire_transitive_repost_component_is_excluded(self):
        target = listing(address='', images=['https://example.test/a.jpg'])
        bridge = listing(2, address='', images=['https://example.test/a.jpg', 'https://example.test/b.jpg'])
        remote = listing(3, address='', images=['https://example.test/b.jpg'])
        self.assertEqual(find_duplicate_pairs([target, remote]), [])
        records = [target, bridge, remote] + references()
        context = build_market_context(records)
        result = market_assessment(target, records, now=NOW, context=context)
        self.assertEqual(result['sample_count'], 3)
        self.assertNotIn(3, [item['id'] for item in result['comparables']])

    def test_known_different_districts_do_not_match_by_street_without_coordinates(self):
        one = listing(street='Nguyễn Văn Linh', district='Quận 7', province='Hồ Chí Minh')
        two = listing(2, street='Nguyễn Văn Linh', district='Quận 8', province='Hồ Chí Minh')
        self.assertEqual(find_duplicate_pairs([one, two]), [])
        rows = [dict(item, street='Nguyễn Văn Linh', district='Quận 8', province='Hồ Chí Minh') for item in references()]
        self.assertEqual(market_assessment(one, rows, now=NOW)['sample_count'], 0)

    def test_sufficient_independent_same_street_references_take_priority(self):
        subject = listing(street='Hoa Lan', address='123 Hoa Lan, Quận 7, TP.HCM')
        rows = [dict(item, street='Đường Hoa Lan', address=f'{item["id"]} Hoa Lan, Quận 7, TP.HCM') for item in references()]
        rows.extend(listing(i, street='Nguyễn Văn Linh', address=f'{i} Nguyễn Văn Linh, Quận 7, TP.HCM',
                            price=20e9, contact=f'09000000{i:02}') for i in range(20, 27))
        result = market_assessment(subject, rows, now=NOW)
        self.assertEqual(result['sample_count'], 3)
        self.assertEqual(result['median_unit_price'], 50e6)
        self.assertIn('Cùng đường Hoa Lan', result['scope'])
        self.assertTrue(all(item['street'] == 'Đường Hoa Lan' for item in result['comparables']))

    def test_few_same_street_observations_use_disclosed_locality_fallback(self):
        subject = listing(street='Hoa Lan')
        rows = references()
        rows[0]['street'] = 'Hoa Lan'
        result = market_assessment(subject, rows, now=NOW)
        self.assertEqual(result['sample_count'], 3)
        self.assertTrue(any('Không đủ mẫu cùng đường' in reason for reason in result['reasons']))

    def test_quality_flagged_target_can_be_reviewed_but_not_used_as_reference(self):
        target = listing(training_excluded=True, validation_errors=['unexpected_source_metadata'])
        other = listing(2, price=15e9)
        pair = find_duplicate_pairs([target, other])[0]
        result = compare_pair(pair, [target, other] + references(), now=NOW)
        self.assertEqual(result['left_market']['status'], 'available')
        self.assertEqual(result['more_suspicious_key'], normalize_listing(other)['key'])

    def test_undated_internal_reference_band_cannot_rank_target_pair(self):
        records = [listing(), listing(2, price=15e9)] + [dict(item, created_at=None) for item in references()]
        result = compare_pair(find_duplicate_pairs(records)[0], records, now=NOW)
        self.assertEqual(result['left_market']['status'], 'available')
        self.assertTrue(result['left_market']['has_undated_references'])
        self.assertIsNone(result['more_suspicious_key'])


if __name__ == '__main__':
    unittest.main()
