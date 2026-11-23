"""Pending price reviews stay private and cannot influence public price evidence."""

from copy import deepcopy
import unittest

from homenest.valuation.estimator import estimate
from homenest.listings.listing_review import market_assessment
from homenest.listings.publication_visibility import can_view_listing, is_public_listing, public_listings, public_listing_payload
from homenest.recommendations.recommendation_engine import recommend_properties
from tests.test_listing_review import NOW, listing as review_listing, references
from tests.test_recommendation_engine import listing, profile


class PublicationVisibilityTests(unittest.TestCase):
    def test_legacy_and_explicitly_published_records_remain_public(self):
        for changes in ({}, {'publication_status': 'published'}, {'publication_status': ' PUBLISHED '},
                        {'publication_status': 'published', 'moderation_status': 'approved'}):
            with self.subTest(changes=changes):
                self.assertTrue(is_public_listing(listing(**changes)))

    def test_pending_rejected_unknown_and_malformed_publication_status_are_closed(self):
        for status in ('pending_price_review', 'price_rejected', 'draft', 'rejected', 'pending',
                       'approved', 'future_status', '', None, True, [], {}):
            with self.subTest(status=status):
                record = listing(publication_status=status,
                                 publication_price_review={'decision': 'passed'})
                self.assertFalse(is_public_listing(record))
                self.assertFalse(can_view_listing(record))

    def test_an_owner_and_admin_can_inspect_their_private_record_without_publishing_it(self):
        record = listing(user_id='owner@example.test', publication_status='pending_price_review')
        for role in ('User', 'Manager'):
            self.assertTrue(can_view_listing(record, viewer_id='owner@example.test', role=role))
            self.assertFalse(can_view_listing(record, viewer_id='someone@example.test', role=role))
        self.assertTrue(can_view_listing(record, viewer_id='admin@example.test', role='Admin'))
        self.assertFalse(can_view_listing(record, viewer_id='owner@example.test'))
        self.assertFalse(can_view_listing(record, viewer_id='OWNER@example.test', role='User'))
        self.assertFalse(can_view_listing(record, viewer_id='', role='User'))
        self.assertFalse(is_public_listing(record))

    def test_other_visibility_controls_cannot_be_bypassed_by_a_published_flag(self):
        for changes in ({'moderation_status': 'pending'}, {'moderation_status': False},
                        {'visibility': 'private'}, {'visibility': False}, {'is_hidden': True},
                        {'is_active': False}, {'is_public': False}, {'is_deleted': 'true'}):
            with self.subTest(changes=changes):
                self.assertFalse(is_public_listing(listing(publication_status='published', **changes)))

    def test_public_projection_does_not_mutate_or_discard_private_records_from_storage(self):
        records = [listing(1), listing(2, publication_status='pending_price_review'),
                   listing(3, publication_status='published'), listing(4, publication_status='price_rejected')]
        original = deepcopy(records)
        self.assertEqual([record['id'] for record in public_listings(records)], [1, 3])
        self.assertEqual(records, original)
        for value in (None, [], True, 'listing'):
            self.assertFalse(is_public_listing(value))
            self.assertFalse(can_view_listing(value, role='Admin'))

    def test_recommendations_and_information_never_include_pending_or_rejected_ads(self):
        records = [listing(1), listing(2, publication_status='pending_price_review', price=1_000_000),
                   listing(3, publication_status='price_rejected', price=999_000_000_000),
                   listing(4, publication_status='published')]
        report = recommend_properties(records, profile())
        self.assertEqual({item['property']['id'] for item in report['items']}, {1, 4})
        self.assertEqual(report['insights']['listing_count'], 2)
        self.assertEqual(report['insights']['transactions'][0]['price_median_vnd'], 3_000_000_000)

    def test_valuation_api_engine_cannot_use_pending_ads_even_when_called_without_public_projection(self):
        records = [listing(1, price=4_000_000_000),
                   listing(2, publication_status='pending_price_review', price=1_000_000),
                   listing(3, publication_status='price_rejected', price=999_000_000_000)]
        report = estimate(records, 'Quận 1, TP.HCM', 'Nhà phố', 80)
        self.assertEqual([record['id'] for record in report['samples']], [1])
        self.assertEqual(report['price'], 4_000_000_000)

    def test_market_price_assessment_requires_public_comparables(self):
        hidden = [dict(record, publication_status='pending_price_review') for record in references()]
        report = market_assessment(review_listing(), hidden, now=NOW)
        self.assertEqual(report['sample_count'], 0)
        self.assertEqual(report['status'], 'insufficient_data')
        self.assertIsNone(report['median_unit_price'])
        published = [dict(record, publication_status='published') for record in references()]
        report = market_assessment(review_listing(), published + hidden, now=NOW)
        self.assertEqual(report['sample_count'], 3)
        self.assertEqual(report['status'], 'available')

    def test_published_comparable_does_not_expose_private_duplicate_snapshots_or_admin_audit(self):
        record = listing(1, publication_status='published', property_uid='private-uid',
            pricing_review={'internal_note': 'Admin evidence'},
            duplicate_review={'matches': [{'snapshot': {'title': 'Private rejected original'}}]},
            publication_review_job={'job_id': 'private-job'},
            publication_history=[{'reason': 'Internal review reason'}],
            admin_price_decision={'actor': 'admin@example.test'})
        report = estimate([record], record['location'], record['type'], record['area'])
        self.assertEqual(len(report['samples']), 1)
        for field in ('pricing_review', 'duplicate_review', 'publication_review_job', 'publication_history',
                      'admin_price_decision', 'property_uid'):
            self.assertNotIn(field, report['samples'][0])
        self.assertIn('duplicate_review', record)
        self.assertIsNone(public_listing_payload({**record, 'publication_status': 'pending_price_review'}))


if __name__ == '__main__':
    unittest.main()
