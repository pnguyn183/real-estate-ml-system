"""Review evidence must survive edits, concurrent decisions and serialization."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from homenest.review import review_service
from homenest.data import storage


def property_pair():
    observed = datetime.now(timezone.utc).isoformat()
    first = {
        'id': 101, 'title': 'Nhà phố số 12 đường Hoa Lan', 'type': 'Nhà phố',
        'status': 'Bán', 'location': 'Quận 7, TP.HCM',
        'address': '12 Hoa Lan, Quận 7, TP.HCM', 'street': 'Hoa Lan',
        'district': 'Quận 7', 'province': 'TP.HCM',
        'price': 5_000_000_000, 'area': 100,
        'contact': '0901234567', 'description': 'PRIVATE_DESCRIPTION_SENTINEL',
        'created_at': observed, 'user_id': 'alice@example.test', 'images': [],
        'rating': 0, 'reviews': 0,
    }
    second = {**deepcopy(first), 'id': 102, 'price': 10_000_000_000,
              'user_id': 'bob@example.test'}
    return [first, second]


class ReviewServiceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='homenest-review-service-')
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        isolation = patch.object(storage, 'DATA_FILE', self.directory / 'properties.json')
        isolation.start()
        self.addCleanup(isolation.stop)
        self.records = property_pair()
        storage.save_properties(self.records)

    def report(self):
        report = review_service.scan_listings(storage.load_properties())
        self.assertEqual(len(report['cases']), 1)
        return report

    def decision(self, report, **overrides):
        case = report['cases'][0]
        return dict(case_id=case['case_id'], fingerprint=case['fingerprint'],
                    actor='admin@example.test', decision='confirmed_duplicate',
                    note='Đã xác minh cùng địa chỉ.') | overrides

    def test_repriced_pair_reports_gap_without_leaking_raw_payload(self):
        report = self.report()
        self.assertEqual(report['cases'][0]['price_gap_pct'], 100)
        self.assertIsNone(report['cases'][0]['more_suspicious_key'])
        serialized = json.dumps(review_service.public_report(report), ensure_ascii=False)
        self.assertNotIn('PRIVATE_DESCRIPTION_SENTINEL', serialized)
        self.assertNotIn('0901234567', serialized)
        self.assertNotIn('"raw"', serialized)
        self.assertIn('100', serialized)

    def test_edit_keeps_case_identity_and_invalidates_previous_decision(self):
        original = self.report()
        review_service.save_catalog_decision(**self.decision(original))
        reviewed = review_service.attach_decisions(self.report())
        self.assertEqual(reviewed['cases'][0]['decision']['decision'], 'confirmed_duplicate')

        self.records[1]['price'] = 8_000_000_000
        storage.save_properties(self.records)
        changed = review_service.attach_decisions(self.report())
        self.assertEqual(changed['cases'][0]['case_id'], original['cases'][0]['case_id'])
        self.assertNotEqual(changed['cases'][0]['fingerprint'], original['cases'][0]['fingerprint'])
        self.assertIsNone(changed['cases'][0]['decision'])
        self.assertEqual(changed['cases'][0]['previous_decision']['actor'], 'admin@example.test')

    def test_stale_decision_rejected_before_audit_is_written(self):
        original = self.report()
        self.records[1]['area'] = 101
        storage.save_properties(self.records)
        with self.assertRaises(review_service.StaleReviewError):
            review_service.save_catalog_decision(**self.decision(original))
        self.assertEqual(review_service.decision_history(), [])

    def test_concurrent_decisions_preserve_every_audit_entry(self):
        report = self.report()
        with ThreadPoolExecutor(max_workers=4) as workers:
            entries = list(workers.map(
                lambda index: review_service.save_decision(
                    report, **self.decision(report, actor=f'admin-{index}@example.test')),
                range(8)))
        history = review_service.decision_history()
        self.assertEqual(len(history), 8)
        self.assertEqual({entry['actor'] for entry in history}, {entry['actor'] for entry in entries})
        self.assertEqual(len(json.loads((self.directory / 'listing_review_decisions.json').read_text(encoding='utf-8'))), 8)

    def test_failed_write_retains_existing_audit_history(self):
        report = self.report()
        review_service.save_decision(report, **self.decision(report))
        before = review_service.decision_history()
        with patch.object(storage, '_save_json', side_effect=OSError('simulated disk full')):
            with self.assertRaises(storage.DataStoreError):
                review_service.save_decision(report, **self.decision(report, note='second decision'))
        self.assertEqual(review_service.decision_history(), before)

    def test_new_external_batch_does_not_evict_catalog_subjects(self):
        from homenest.listings.listing_review import normalize_listing
        references = [normalize_listing(dict(self.records[0], id=index,
                                             address=f'{index} Đường khác',
                                             created_at='2099-01-01T00:00:00Z'), source='mongo')
                      for index in range(200, 203)]
        with patch.object(review_service, 'MAX_SCAN_RECORDS', 3):
            report = review_service.scan_listings(self.records, references=references)
        self.assertTrue(report['truncated'])
        self.assertEqual(report['scanned_count'], 3)
        self.assertEqual(report['total_pairs'], 1)
        self.assertEqual({report['cases'][0][side]['key'] for side in ('left', 'right')},
                         {'catalog:101', 'catalog:102'})

