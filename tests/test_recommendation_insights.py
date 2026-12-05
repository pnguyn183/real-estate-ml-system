"""Personalized area information describes the eligible sample with explicit units."""

from copy import deepcopy
import json
import math
import unittest

from homenest.recommendations.recommendation_engine import MAX_RECORDS, recommend_properties
from tests.test_recommendation_engine import NOW, listing, profile


class RecommendationInsightsTests(unittest.TestCase):
    def recommend(self, records, member=None, **kwargs):
        return recommend_properties(records, member if member is not None else profile(), now=NOW, **kwargs)

    def test_statistics_cover_all_eligible_records_before_the_card_limit(self):
        records = [listing(index, price=price, area=area) for index, price, area in
                   ((1, 2_000_000_000, 40), (2, 3_000_000_000, 60),
                    (3, 4_000_000_000, 80), (4, 9_000_000_000, 100))]
        report = self.recommend(records, limit=1)
        self.assertEqual(len(report['items']), 1)
        self.assertEqual(report['eligible_count'], 4)
        self.assertEqual(report['insights'], {
            'listing_count': 4, 'exact_location_count': 0, 'area_only_count': 4,
            'transactions': [{'transaction': 'sale', 'listing_count': 4,
                'price_min_vnd': 2_000_000_000, 'price_max_vnd': 9_000_000_000,
                'price_median_vnd': 3_500_000_000, 'area_median_m2': 70, 'price_period': 'total',
                'unverified_rent_period_count': 0}],
            'property_types': [{'label': 'Nhà phố', 'count': 4}],
        })
        self.assertEqual(self.recommend(records, limit=0)['insights'], report['insights'])
        self.assertEqual(self.recommend(list(reversed(records)), limit=4)['insights'], report['insights'])

    def test_sales_and_monthly_rents_are_never_combined(self):
        records = [listing(1, type='Căn hộ', price=2_000_000_000, area=60),
                   listing(2, type='Nhà phố', price=4_000_000_000, area=100),
                   listing(3, type='Căn hộ', status='Cho thuê', rental_period='month', price=10_000_000, area=45),
                   listing(4, type='Đất nền', status='Cho thuê', rental_period='tháng', price=30_000_000, area=95),
                   listing(5, status='Cho thuê', rental_period='day', price=1_000_000)]
        report = self.recommend(records, {**profile(transaction='all'), 'purpose': 'research'}, limit=1)
        insights = report['insights']
        self.assertEqual(insights['listing_count'], 4)
        sale, rent = insights['transactions']
        self.assertEqual((sale['transaction'], sale['price_period'], sale['listing_count']), ('sale', 'total', 2))
        self.assertEqual((rent['transaction'], rent['price_period'], rent['listing_count']), ('rent', 'month', 2))
        self.assertEqual(sale['price_median_vnd'], 3_000_000_000)
        self.assertEqual(rent['price_median_vnd'], 20_000_000)
        self.assertEqual(sale['area_median_m2'], 80)
        self.assertEqual(rent['area_median_m2'], 70)
        self.assertEqual(sale['unverified_rent_period_count'], 0)
        self.assertEqual(rent['unverified_rent_period_count'], 0)
        self.assertEqual(insights['property_types'], [
            {'label': 'Căn hộ', 'count': 2}, {'label': 'Nhà phố', 'count': 1}, {'label': 'Đất nền', 'count': 1}])

    def test_missing_rental_periods_are_disclosed_even_when_their_cards_are_hidden(self):
        records = [listing(1, status='Cho thuê', rental_period='month', price=10_000_000),
                   listing(2, status='Cho thuê', price=12_000_000),
                   listing(3, status='Cho thuê', rental_period='', price=14_000_000),
                   listing(4, status='Cho thuê', rental_period='day', price=1_000_000),
                   listing(5, status='Cho thuê', source='external', price=20_000_000)]
        report = self.recommend(records, {**profile(), 'purpose': 'rent'}, limit=1)
        self.assertEqual([item['property']['id'] for item in report['items']], [1])
        group = report['insights']['transactions'][0]
        self.assertEqual(group['listing_count'], 3)
        self.assertEqual(group['price_period'], 'month')
        self.assertEqual(group['unverified_rent_period_count'], 2)

    def test_insights_obey_budget_type_status_ownership_location_and_duplicate_filters(self):
        records = [listing(1, type='Căn hộ', price=2_000_000_000),
                   listing(2, type='Căn hộ', price=4_000_000_000),
                   listing(3, type='Đất nền', price=2_000_000_000),
                   listing(4, type='Căn hộ', price=2_000_000_000, location='Quận 1, Hà Nội'),
                   listing(5, type='Căn hộ', price=2_000_000_000, user_id='viewer@example.test'),
                   listing(6, type='Căn hộ', price=2_000_000_000, is_hidden=True),
                   listing(7, type='Căn hộ', price=2_000_000_000, is_synthetic=True),
                   listing(8, type='Căn hộ', price=2_000_000_000),
                   listing(8, type='Căn hộ', price=2_100_000_000),
                   listing(9, type='Căn hộ', price=2_000_000_000, status='Cho thuê')]
        report = self.recommend(records, profile(property_types=['Căn hộ'], budget_max=3_000_000_000),
                                viewer_id='viewer@example.test')
        self.assertEqual(report['insights']['listing_count'], 1)
        self.assertEqual(report['insights']['property_types'], [{'label': 'Căn hộ', 'count': 1}])
        self.assertEqual(report['insights']['transactions'][0]['price_min_vnd'], 2_000_000_000)

    def test_unknown_points_remain_separate_from_within_radius_counts(self):
        records = [listing(1, latitude=10, longitude=106), listing(2),
                   listing(3, latitude=11, longitude=106),
                   listing(4, location='Quận 10, TP.HCM')]
        report = self.recommend(records, profile(latitude=10, longitude=106, radius_km=1, district='Quận 1'), limit=1)
        self.assertEqual(report['insights']['listing_count'], 2)
        self.assertEqual(report['insights']['exact_location_count'], 1)
        self.assertEqual(report['insights']['area_only_count'], 1)

    def test_empty_and_failure_reports_always_have_fresh_empty_insights(self):
        empty = {'listing_count': 0, 'exact_location_count': 0, 'area_only_count': 0,
                 'transactions': [], 'property_types': []}
        for records, member in (([], profile()), ([listing()], {}),
                                ([listing()], profile(transaction='invalid')),
                                (None, profile()), ([listing(price='bad')], profile())):
            with self.subTest(records=records, member=member):
                self.assertEqual(self.recommend(records, member)['insights'], empty)
        left = self.recommend([])['insights']
        left['transactions'].append('changed')
        self.assertEqual(self.recommend([])['insights'], empty)

    def test_metrics_use_normalized_aliases_without_mutating_or_disclosing_private_data(self):
        records = [listing(1, price='', price_vnd='2000000000', area='', area_m2='70',
                           type='', property_type='apartment', user_id='private-owner@example.test',
                           address='Private listing address', latitude=10, longitude=106),
                   listing(2, price=4_000_000_000, area=90, type='Căn hộ')]
        member = profile(address='Private home address', latitude=10, longitude=106)
        original_records, original_member = deepcopy(records), deepcopy(member)
        insights = self.recommend(records, member)['insights']
        group = insights['transactions'][0]
        self.assertEqual((group['price_median_vnd'], group['area_median_m2']), (3_000_000_000, 80))
        self.assertEqual(insights['property_types'], [{'label': 'Căn hộ', 'count': 2}])
        serialized = json.dumps(insights)
        for private in ('Private home address', 'Private listing address', 'private-owner', 'latitude', 'longitude'):
            self.assertNotIn(private, serialized)
        self.assertEqual(records, original_records)
        self.assertEqual(member, original_member)

    def test_medians_stay_finite_for_accepted_large_numbers(self):
        report = self.recommend([listing(1, price=1e308, area=1e308), listing(2, price=1.7e308, area=1.7e308)])
        group = report['insights']['transactions'][0]
        self.assertTrue(math.isfinite(group['price_median_vnd']))
        self.assertTrue(math.isfinite(group['area_median_m2']))
        self.assertEqual(group['price_median_vnd'], 1.35e308)

    def test_scan_boundary_also_bounds_personalized_statistics(self):
        records = (listing(index) for index in range(MAX_RECORDS + 1))
        report = self.recommend(records, limit=1)
        self.assertTrue(report['truncated'])
        self.assertEqual(report['scanned_count'], MAX_RECORDS)
        self.assertEqual(report['insights']['listing_count'], MAX_RECORDS)
        self.assertEqual(report['insights']['transactions'][0]['listing_count'], MAX_RECORDS)


if __name__ == '__main__':
    unittest.main()
