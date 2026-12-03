"""Independent checks that personalized information stays within its evidence."""

from copy import deepcopy
import json
import math
import unittest
from unittest.mock import patch

from homenest.recommendations.recommendation_engine import recommend_properties
from tests.test_recommendation_engine import NOW, listing, profile


class PersonalizedInformationTests(unittest.TestCase):
    def recommend(self, records, member=None, **kwargs):
        return recommend_properties(records, member if member is not None else profile(), now=NOW, **kwargs)

    def test_information_preserves_unknown_distance_rows_hidden_by_the_card_limit(self):
        exact = [listing(index, latitude=10 + index / 10000, longitude=106) for index in range(1, 4)]
        area_only = [listing(index) for index in range(4, 9)]
        report = self.recommend(exact + area_only,
                                profile(latitude=10, longitude=106, radius_km=1), limit=3)
        self.assertEqual(len(report['items']), 3)
        self.assertTrue(all(item['location_basis'] == 'exact' for item in report['items']))
        self.assertEqual(report['insights']['listing_count'], 8)
        self.assertEqual(report['insights']['exact_location_count'], 3)
        self.assertEqual(report['insights']['area_only_count'], 5)

    def test_statistics_describe_filtered_asking_ads_instead_of_all_city_data(self):
        records = [listing(1, type='Căn hộ', price=2e9), listing(2, type='Căn hộ', price=3e9),
                   listing(3, type='Căn hộ', price=100e9), listing(4, type='Đất nền', price=1e9),
                   listing(5, type='Căn hộ', price=2.5e9, user_id='viewer')]
        report = self.recommend(records, profile(property_types=['Căn hộ'], budget_max=3e9), viewer_id='viewer', limit=1)
        group = report['insights']['transactions'][0]
        self.assertEqual(group['listing_count'], 2)
        self.assertEqual(group['price_median_vnd'], 2.5e9)
        self.assertEqual(group['price_max_vnd'], 3e9)
        self.assertEqual(report['insights']['property_types'], [{'label': 'Căn hộ', 'count': 2}])

    def test_reposts_with_distinct_ids_are_counted_as_listings_not_verified_unique_homes(self):
        records = [listing(1, address='12 Hoa Lan', price=2e9), listing(2, address='12 Hoa Lan', price=4e9)]
        insights = self.recommend(records)['insights']
        self.assertEqual(insights['listing_count'], 2)
        self.assertEqual(insights['transactions'][0]['price_median_vnd'], 3e9)
        self.assertNotIn('property_count', insights)
        self.assertNotIn('verified_transactions', insights)

    def test_extreme_price_area_ratios_do_not_fabricate_unit_prices_or_infinite_metrics(self):
        records = [listing(1, price=1e308, area=1e-308), listing(2, price=1.7e308, area=1e-308)]
        insights = self.recommend(records)['insights']
        group = insights['transactions'][0]
        self.assertTrue(math.isfinite(group['price_median_vnd']))
        self.assertTrue(math.isfinite(group['area_median_m2']))
        self.assertNotIn('unit_price', group)
        json.dumps(insights, allow_nan=False)

    def test_information_does_not_reinterpret_unknown_future_or_old_dates_as_local_news(self):
        records = [listing(1, created_at='2039-11-01T00:00:00Z'), listing(2, created_at=None),
                   listing(3, created_at='2019-01-01T00:00:00Z')]
        insights = self.recommend(records)['insights']
        self.assertEqual(insights['listing_count'], 3)
        for unsupported in ('recent_count', 'latest_news', 'new_last_week', 'market_growth', 'source_updated_at'):
            self.assertNotIn(unsupported, insights)

    def test_information_is_local_computation_and_contains_no_contacts_or_invented_amenities(self):
        member = {**profile(), 'phone': 'PRIVATE_MEMBER_PHONE', 'bio': 'PRIVATE_MEMBER_BIO'}
        records = [listing(contact='PRIVATE_LISTING_CONTACT', description='MALICIOUS_AMENITY_CLAIM')]
        before_profile, before_records = deepcopy(member), deepcopy(records)
        with patch('socket.create_connection', side_effect=AssertionError('No live lookup belongs in catalog insights')):
            insights = self.recommend(records, member)['insights']
        serialized = json.dumps(insights, ensure_ascii=False)
        for absent in ('PRIVATE_', 'MALICIOUS_', 'amenities', 'transit', 'legal_status', 'rental_yield', 'expected_profit'):
            self.assertNotIn(absent, serialized)
        self.assertEqual(member, before_profile)
        self.assertEqual(records, before_records)


if __name__ == '__main__':
    unittest.main()
