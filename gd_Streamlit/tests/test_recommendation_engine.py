"""Personalization stays local, explicit, deterministic and conservative."""

from copy import deepcopy
from datetime import datetime, timezone
import json
import math
import unittest
from unittest.mock import patch

from homenest.recommendations.recommendation_engine import recommend_properties


NOW = datetime(2026, 11, 3, 9, tzinfo=timezone.utc)


def listing(identifier=1, **changes):
    return {'id': identifier, 'title': f'Nhà phù hợp {identifier}', 'type': 'Nhà phố',
            'status': 'Bán', 'price': 3_000_000_000, 'area': 80,
            'location': 'Quận 1, TP.HCM', 'created_at': '2026-11-01T09:00:00+07:00',
            'images': [], 'user_id': 'owner@example.test', **changes}


def profile(**preferences):
    return {'city': 'Thành phố Hồ Chí Minh', 'purpose': 'buy',
            'recommendation_preferences': preferences}


class RecommendationEngineTests(unittest.TestCase):
    def recommend(self, records, member=None, **kwargs):
        return recommend_properties(records, member or profile(), now=NOW, **kwargs)

    def ids(self, result):
        return [item['property']['id'] for item in result['items']]

    def test_city_aliases_are_accent_insensitive_exact_places(self):
        for alias in ('Hồ Chí Minh', 'TP.HCM', 'TPHCM', 'Ho Chi Minh City', 'Sài Gòn', 'Saigon'):
            with self.subTest(alias=alias):
                member = {**profile(), 'city': alias}
                result = self.recommend([listing(), listing(2, location='Quận 1, Hà Nội')], member)
                self.assertEqual(self.ids(result), [1])
                self.assertEqual(result['items'][0]['location_basis'], 'city')
                self.assertIsNone(result['items'][0]['distance_km'])
        for city, alias in (('Hà Nội', 'Hanoi'), ('Đà Nẵng', 'Danang')):
            with self.subTest(city=city):
                result = self.recommend([listing(location=f'Quận Hải Châu, {alias}')], {**profile(), 'city': city})
                self.assertEqual(self.ids(result), [1])

    def test_district_one_does_not_match_district_ten_or_other_provinces(self):
        records = [listing(1), listing(2, location='Quận 10, TP.HCM'),
                   listing(3, location='Quận 1, Hà Nội'), listing(4, location='Quận 1, Long An')]
        for district in ('Quận 1', 'Q.1', 'quan1', 'District 1'):
            with self.subTest(district=district):
                result = self.recommend(records, profile(district=district))
                self.assertEqual(self.ids(result), [1])
                self.assertEqual(result['items'][0]['location_basis'], 'district')

    def test_city_name_substrings_and_conflicting_city_metadata_are_not_matches(self):
        records = [listing(1, location='Quận 1, New Ho Chi Minh Village'),
                   listing(2, province='Hà Nội', location='Quận 1, TP.HCM'),
                   listing(3, province='TP.HCM', city='Hà Nội')]
        self.assertEqual(self.ids(self.recommend(records)), [])

    def test_explicit_foreign_country_is_not_silently_recommended_as_hcm(self):
        records = [listing(1, country='USA'), listing(2, country_code='VN')]
        self.assertEqual(self.ids(self.recommend(records)), [2])
        result = self.recommend([listing(3, province='Bình Dương', location='', country='USA')],
                                {**profile(), 'city': 'Bình Dương'})
        self.assertEqual(result['items'], [])

    def test_exact_radius_filters_outside_points_without_text_fallback(self):
        records = [listing(1, latitude=10, longitude=106),
                   listing(2, latitude=10.005, longitude=106),
                   listing(3, latitude=11, longitude=106), listing(4)]
        result = self.recommend(records, profile(latitude=10, longitude=106, radius_km=1, district='Quận 1'))
        self.assertEqual(self.ids(result), [1, 2, 4])
        self.assertEqual(result['items'][0]['distance_km'], 0)
        self.assertGreater(result['items'][1]['distance_km'], 0)
        self.assertIsNone(result['items'][2]['distance_km'])
        self.assertEqual(result['items'][2]['location_basis'], 'district')
        self.assertTrue(any('chưa có đủ tọa độ' in reason for reason in result['items'][2]['reasons']))

    def test_antimeridian_and_zero_coordinates_are_real_locations(self):
        member = {'purpose': 'buy', 'recommendation_preferences':
                  {'latitude': 0, 'longitude': 179.99, 'radius_km': 5}}
        records = [listing(1, location='', latitude=0, longitude=-179.99),
                   listing(2, location='', latitude=0, longitude=179), listing(3, location='')]
        result = self.recommend(records, member)
        self.assertEqual(self.ids(result), [1])
        self.assertAlmostEqual(result['items'][0]['distance_km'], 2.2239, places=3)
        zero = {'purpose': 'buy', 'recommendation_preferences': {'latitude': 0, 'longitude': 0}}
        result = self.recommend([listing(4, location='', latitude=0, longitude=0)], zero)
        self.assertEqual(result['items'][0]['distance_km'], 0)

    def test_radius_boundary_is_inclusive_and_does_not_expand(self):
        latitude = math.degrees(1 / 6371.0088)
        records = [listing(1, latitude=latitude, longitude=0),
                   listing(2, latitude=latitude * 1.001, longitude=0)]
        member = {'purpose': 'buy', 'recommendation_preferences': {'latitude': 0, 'longitude': 0, 'radius_km': 1}}
        result = self.recommend(records, member)
        self.assertEqual(self.ids(result), [1])
        self.assertAlmostEqual(result['items'][0]['distance_km'], 1)

    def test_missing_coordinates_never_turn_into_phantom_distances(self):
        records = [listing(1), listing(2, latitude=float('nan'), longitude=106),
                   listing(3, latitude=True, longitude=106), listing(4, latitude=10)]
        result = self.recommend(records)
        self.assertEqual(len(result['items']), 4)
        self.assertTrue(all(item['distance_km'] is None for item in result['items']))
        self.assertTrue(all(item['location_basis'] == 'city' for item in result['items']))

    def test_no_location_means_no_global_personalization(self):
        member = {'purpose': 'buy', 'recommendation_preferences': {'district': 'Quận 1'}}
        result = self.recommend([listing()], member)
        self.assertEqual(result['items'], [])
        self.assertIn('location', result['context']['missing_fields'])
        self.assertTrue(result['empty_reasons'])

    def test_address_with_city_can_supply_context_but_partial_district_is_not_a_city(self):
        member = {'purpose': 'buy', 'recommendation_preferences': {'address': '12 Hoa Lan, Quận 1, TP.HCM'}}
        self.assertEqual(self.ids(self.recommend([listing()], member)), [1])
        partial = profile(address='12 Hoa Lan, Quận 1')
        self.assertEqual(self.ids(self.recommend([listing()], partial)), [1])
        conflict = profile(address='12 Hoa Lan, Hà Nội')
        self.assertEqual(self.recommend([listing()], conflict)['items'], [])
        for address in ('123 Nguyễn Văn Linh, Bình Thạnh', 'Số 1, Đường Hoa Lan'):
            with self.subTest(address=address):
                self.assertEqual(self.ids(self.recommend([listing()], profile(address=address))), [1])
        records = [listing(2, province='TP.HCM', location='', address='123 Hoa Lan, Bình Thạnh')]
        self.assertEqual(self.ids(self.recommend(records)), [2])

    def test_malformed_json_field_shapes_do_not_crash_or_create_precise_locations(self):
        values = (None, [], {}, ['x'], {'x': 'y'}, True, False, float('nan'), float('inf'), -float('inf'), 1e308)
        fields = ('id', 'title', 'type', 'status', 'transaction_type', 'location', 'province', 'district',
                  'city', 'country', 'latitude', 'longitude', 'price', 'price_vnd', 'area', 'area_m2',
                  'is_synthetic', 'source_type', 'created_at', 'rental_period', 'is_active', 'hidden')
        for field in fields:
            for value in values:
                with self.subTest(field=field, value=value):
                    result = self.recommend([listing(**{field: value})])
                    self.assertTrue(all(item['distance_km'] is None for item in result['items']))

    def test_purpose_inference_and_explicit_transaction_override(self):
        records = [listing(1), listing(2, status='Cho thuê', price=15_000_000, rental_period='month')]
        for purpose in ('buy', 'sell', 'invest'):
            with self.subTest(purpose=purpose):
                self.assertEqual(self.ids(self.recommend(records, {**profile(), 'purpose': purpose})), [1])
        for purpose in ('rent', 'lease'):
            with self.subTest(purpose=purpose):
                self.assertEqual(self.ids(self.recommend(records, {**profile(), 'purpose': purpose})), [2])
        for purpose in ('research', 'unknown', None):
            with self.subTest(purpose=purpose):
                result = self.recommend(records, {**profile(), 'purpose': purpose})
                self.assertEqual(set(self.ids(result)), {1, 2})
                self.assertEqual(result['context']['transaction'], 'all')
                self.assertTrue(result['context']['missing_fields'])
        self.assertEqual(self.ids(self.recommend(records, profile(transaction='rent'))), [2])

    def test_sellers_and_landlords_get_market_comparison_explanations(self):
        for purpose, status in (('sell', 'Bán'), ('lease', 'Cho thuê')):
            with self.subTest(purpose=purpose):
                member = {**profile(), 'purpose': purpose}
                result = self.recommend([listing(status=status, rental_period='month')], member)
                self.assertIn('tham khảo', result['context']['transaction_label'])
                self.assertTrue(any('tham khảo thị trường' in note for note in result['context']['notes']))
                self.assertTrue(any('tham khảo thị trường' in reason for reason in result['items'][0]['reasons']))

    def test_budget_is_inclusive_full_price_not_price_per_square_metre(self):
        records = [listing(1, price=2e9), listing(2, price=3e9), listing(3, price=4e9), listing(4, price=5e9)]
        result = self.recommend(records, profile(budget_min=3e9, budget_max=4e9))
        self.assertEqual(self.ids(result), [2, 3])
        self.assertTrue(all(any('ngân sách' in reason for reason in item['reasons']) for item in result['items']))

    def test_monthly_rental_comparison_does_not_mix_daily_yearly_or_unknown_external_prices(self):
        records = [listing(1, status='Cho thuê', price=15e6, rental_period='month'),
                   listing(2, status='Cho thuê', price=15e6, rental_period='day'),
                   listing(3, status='Cho thuê', price=15e6, rental_period='year'),
                   listing(4, status='Cho thuê', price=15e6),
                   listing(5, status='Cho thuê', price=15e6, source='mongo')]
        member = {**profile(budget_min=15e6, budget_max=15e6), 'purpose': 'rent'}
        result = self.recommend(records, member)
        self.assertEqual(self.ids(result), [1, 4])
        self.assertTrue(any('tạm dùng giá theo tháng' in reason for reason in result['items'][1]['reasons']))

    def test_property_type_filter_is_hard_and_infers_known_pipeline_aliases(self):
        records = [listing(1, type='Nhà phố'), listing(2, type='apartment'), listing(3, type='Đất nền')]
        result = self.recommend(records, profile(property_types=['Căn hộ']))
        self.assertEqual(self.ids(result), [2])

    def test_own_synthetic_closed_hidden_removed_and_malformed_records_are_excluded(self):
        records = [listing(1), listing(2, user_id='viewer'), listing(3, is_synthetic=True),
                   listing(4, source_type='synthetic'), listing(5, listing_status='closed'),
                   listing(6, hidden=True), listing(7, is_active=False), listing(8, state='removed'),
                   listing(9, status='Đã bán', transaction_type='sale'), listing(10, price=float('inf')),
                   listing(11, area=0), listing(12, type='Unknown'), None, []]
        result = self.recommend(records, viewer_id='viewer')
        self.assertEqual(self.ids(result), [1])
        self.assertEqual(result['excluded_count'], 13)

    def test_conflicting_numeric_aliases_and_transaction_metadata_are_excluded(self):
        records = [listing(1, price_vnd=1), listing(2, area_m2=120),
                   listing(3, transaction_type='rent'), listing(4, price_vnd=3e9, area_m2=80)]
        self.assertEqual(self.ids(self.recommend(records)), [4])

    def test_invalid_legacy_preferences_fail_visibly_without_dropping_filters(self):
        for changes in ({'budget_min': -1}, {'budget_max': float('nan')}, {'budget_min': 10, 'budget_max': 1},
                        {'radius_km': float('inf')}, {'latitude': 10}, {'latitude': True, 'longitude': 1},
                        {'property_types': ['mystery']}, {'transaction': 'mystery'}):
            with self.subTest(changes=changes):
                result = self.recommend([listing()], profile(**changes))
                self.assertEqual(result['items'], [])
                self.assertIn('recommendation_preferences', result['context']['missing_fields'])
                self.assertTrue(result['empty_reasons'])

    def test_freshness_breaks_ties_then_stable_ids_independent_of_input_order(self):
        records = [listing(2), listing(1), listing(3, created_at='2026-11-02T00:00:00Z'),
                   listing(4, created_at='2099-01-01T00:00:00Z')]
        result = self.recommend(records)
        self.assertEqual(self.ids(result), [3, 1, 2, 4])
        self.assertEqual(result, self.recommend(list(reversed(records))))

    def test_scores_are_explained_rules_and_profile_is_not_leaked_or_mutated(self):
        member = {**profile(latitude=10, longitude=106, property_types=['Nhà phố'], budget_max=4e9),
                  'phone': 'PRIVATE_PROFILE_CONTACT', 'bio': 'PRIVATE_PROFILE_BIO'}
        records = [listing(latitude=10, longitude=106)]
        original_profile, original_records = deepcopy(member), deepcopy(records)
        result = self.recommend(records, member)
        self.assertEqual(member, original_profile)
        self.assertEqual(records, original_records)
        self.assertEqual(result['items'][0]['match_score'], 100)
        self.assertIn('không phải xác suất', result['context']['score_label'])
        self.assertNotIn('PRIVATE_PROFILE', json.dumps(result))
        json.dumps(result, allow_nan=False)

    def test_duplicate_ids_are_deduplicated_or_quarantined_in_either_order(self):
        identical = listing(1)
        self.assertEqual(self.ids(self.recommend([identical, deepcopy(identical)])), [1])
        conflict = listing(1, price=1e9)
        for records in ([identical, conflict], [conflict, identical]):
            with self.subTest(records=records):
                self.assertEqual(self.recommend(records)['items'], [])

    def test_bounded_input_and_limit_do_not_expand_the_geographic_scope(self):
        with patch('homenest.recommendations.recommendation_engine.MAX_RECORDS', 2):
            result = self.recommend((listing(index) for index in range(20)), limit=1)
        self.assertEqual(result['scanned_count'], 2)
        self.assertEqual(result['eligible_count'], 2)
        self.assertEqual(len(result['items']), 1)
        self.assertTrue(result['truncated'])
        self.assertEqual(self.recommend([listing(location='Quận 1, Hà Nội')])['items'], [])


if __name__ == '__main__':
    unittest.main()
