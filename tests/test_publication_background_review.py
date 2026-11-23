"""Durable private submissions, bounded worker jobs and administrator control."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from homenest.listings import publication_service as service
from homenest.listings.publication_price_review import listing_price_fingerprint
from homenest.listings.publication_reference_store import PublicationReferenceStore
from homenest.listings.publication_review_agent import analyze_publication
from homenest.listings.publication_visibility import is_public_listing
from homenest.data import storage
from tests.test_publication_price_review import market, reference, subject
from tests.test_publication_service import importable_reference


NOW = datetime(2026, 11, 3, 10, tzinfo=timezone.utc)


def simple_listing(**changes):
    record = subject(house_number='12/3', contact='0912345678', **changes)
    for field in ('land_area_m2', 'area_basis', 'price_scope', 'segment_from', 'segment_to',
                  'land_use', 'access_type', 'terrain', 'road_surface', 'disadvantages'):
        record.pop(field, None)
    return record


class BackgroundPublicationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='publication-worker-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for patcher in (patch.dict(os.environ, {'HOMENEST_DATA_DIR': str(self.root)}),
                        patch.object(storage, 'DATA_FILE', self.root / 'properties.json')):
            patcher.start()
            self.addCleanup(patcher.stop)
        storage.save_properties([])
        self.references = PublicationReferenceStore()

    def queue(self, record=None):
        pending = service.queue_publication(record or simple_listing())
        storage.save_properties([pending])
        return pending

    def decide(self, record, **changes):
        return service.decide_pending_publication(record['id'], decision='approve',
            reason='Đã kiểm tra hồ sơ, vị trí và căn cứ giá trước khi duyệt.',
            actor='admin@example.test', role='Admin',
            expected_fingerprint=record['pricing_review']['fingerprint'], **changes)

    def add_reference(self, **changes):
        self.references.import_rows([importable_reference(**changes)], actor='admin@example.test',
                                    verify_sources=True, now=NOW)

    def test_submission_is_immediate_private_and_never_performs_analysis(self):
        for price in (10_000_000_000, 100_000_000_000):
            with self.subTest(price=price), patch.object(service, '_run_analysis') as analysis:
                pending = self.queue(simple_listing(price=price))
                self.assertFalse(is_public_listing(pending))
                self.assertEqual(pending['publication_review_job']['status'], 'queued')
                analysis.assert_not_called()
                with self.assertRaisesRegex(ValueError, 'đang rà soát'):
                    self.decide(pending)

    def test_real_child_worker_recovers_interrupted_job_and_keeps_it_private(self):
        self.add_reference()
        pending = self.queue()
        pending['publication_review_job']['status'] = 'reviewing'
        pending['publication_review_job']['started_at'] = '2000-01-01T00:00:00Z'
        storage.save_properties([pending])
        self.assertEqual(service.process_pending_publications(limit=1), 1)
        reviewed = storage.load_properties()[0]
        self.assertFalse(is_public_listing(reviewed))
        self.assertEqual(reviewed['publication_review_job']['status'], 'completed')
        self.assertEqual(reviewed['publication_review_job']['timeout_seconds'], 30)
        self.assertGreaterEqual(reviewed['publication_review_job']['elapsed_seconds'], 0)
        report = reviewed['pricing_review']
        self.assertEqual(report['record_fingerprint'], listing_price_fingerprint(reviewed))
        self.assertEqual(report['unit_price_vnd_m2'], reviewed['price'] / reviewed['area'])
        self.assertEqual(report['government_candidates'][0]['reference_id'], 'government-1')
        self.assertEqual(report['recommendation'], 'insufficient_data')
        self.assertTrue(report['verification_needed'])
        self.assertTrue(is_public_listing(self.decide(reviewed)))

    def test_timeout_preserves_private_submission_and_allows_explicit_manual_admin_review(self):
        self.queue()
        with patch.object(service, '_run_analysis', side_effect=subprocess.TimeoutExpired('agent', 30)):
            self.assertEqual(service.process_pending_publications(limit=1), 1)
        reviewed = storage.load_properties()[0]
        self.assertEqual(reviewed['publication_review_job']['status'], 'failed')
        self.assertFalse(is_public_listing(reviewed))
        self.assertNotIn('TimeoutExpired', reviewed['publication_review_job']['error'])
        approved = self.decide(reviewed)
        self.assertTrue(is_public_listing(approved))
        self.assertTrue(approved['admin_price_decision']['reason'])
        self.assertEqual(approved['publication_review_job']['status'], 'failed')

    def test_failed_worker_does_not_expose_internal_error_or_stop_following_jobs(self):
        self.queue()
        with patch.object(service, '_run_analysis', side_effect=ValueError('secret system error')):
            service.process_pending_publications(limit=1)
        reviewed = storage.load_properties()[0]
        self.assertEqual(reviewed['publication_review_job']['status'], 'failed')
        self.assertNotIn('secret system error', str(reviewed['pricing_review']))
        self.assertEqual(service.process_pending_publications(limit=1), 0)

    def test_edit_while_analyzing_does_not_receive_the_obsolete_result(self):
        initial = self.queue()

        def analyze_and_edit(record, snapshot, timeout):
            def edit():
                with storage.transaction('properties'):
                    changed = service.queue_publication({**record, 'title': 'Thông tin vừa được sửa'})
                    storage.save_properties([changed])
            # This independent thread must obtain the properties lock while
            # analysis is in flight; analysis cannot hold that lock.
            with ThreadPoolExecutor(max_workers=1) as executor:
                executor.submit(edit).result(timeout=3)
            return analyze_publication(record, snapshot)

        with patch.object(service, '_run_analysis', side_effect=analyze_and_edit):
            self.assertEqual(service.process_pending_publications(limit=1), 0)
        changed = storage.load_properties()[0]
        self.assertEqual(changed['publication_review_job']['status'], 'queued')
        self.assertEqual(changed['title'], 'Thông tin vừa được sửa')
        self.assertNotEqual(changed['publication_review_job']['job_id'], initial['publication_review_job']['job_id'])
        self.assertEqual(service.process_pending_publications(limit=1), 1)

    def test_two_workers_do_not_analyze_the_same_job(self):
        self.queue()
        entered, release = Event(), Event()

        def slow_analysis(record, snapshot, timeout):
            entered.set()
            self.assertTrue(release.wait(timeout=3))
            return analyze_publication(record, snapshot)

        with patch.object(service, '_run_analysis', side_effect=slow_analysis) as analysis:
            with ThreadPoolExecutor(max_workers=2) as executor:
                first = executor.submit(service.process_pending_publications, limit=1)
                self.assertTrue(entered.wait(timeout=3))
                self.assertEqual(executor.submit(service.process_pending_publications, limit=1).result(timeout=3), 0)
                release.set()
                self.assertEqual(first.result(timeout=3), 1)
            self.assertEqual(analysis.call_count, 1)

    def test_address_and_nonprice_content_edits_require_fresh_admin_review(self):
        for field, value in (('contact', '0988888888'), ('house_number', '90/5'),
                             ('apartment_number', 'A-506'), ('bedrooms', 8),
                             ('images', ['listing-media-new.jpg']), ('map_location_approximate', True)):
            with self.subTest(field=field):
                self.queue()
                service.process_pending_publications(limit=1)
                reviewed = storage.load_properties()[0]
                changed = {**reviewed, field: value}
                storage.save_properties([changed])
                with self.assertRaisesRegex(ValueError, 'đã thay đổi'):
                    self.decide(reviewed)
                self.assertFalse(is_public_listing(storage.load_properties()[0]))

    def test_invalid_core_aliases_and_numbers_cannot_be_submitted_or_approved(self):
        for changes in ({'price': 0}, {'area': 0}, {'price': True}, {'price': float('nan')},
                        {'price_vnd': 1}, {'area_m2': 1}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.queue(simple_listing(**changes))

    def test_private_legacy_pending_is_requeued_without_changing_public_legacy_rows(self):
        legacy = {**simple_listing(), 'publication_status': 'pending_price_review',
                  'pricing_review': {'record_fingerprint': 'old-schema', 'fingerprint': 'old-report'}}
        public_legacy = {**simple_listing(id=20), 'title': 'Tin công khai cũ'}
        storage.save_properties([legacy, public_legacy])
        self.assertEqual(service.process_pending_publications(limit=2), 1)
        records = storage.load_properties()
        self.assertEqual(records[0]['publication_review_job']['status'], 'completed')
        self.assertFalse(is_public_listing(records[0]))
        self.assertEqual(records[1], storage.normalize_property(public_legacy))
        self.assertTrue(is_public_listing(records[1]))

    def test_fixture_path_change_during_analysis_cannot_read_or_modify_another_store(self):
        self.queue()
        second_path = self.root / 'other-properties.json'
        second_path.write_text(json.dumps([service.queue_publication(simple_listing(title='Other fixture'))]), encoding='utf-8')
        untouched = second_path.read_bytes()
        switch = patch.object(storage, 'DATA_FILE', second_path)
        self.addCleanup(switch.stop)

        def analyze_and_switch(record, snapshot, timeout):
            switch.start()
            return analyze_publication(record, snapshot)

        with patch.object(service, '_run_analysis', side_effect=analyze_and_switch):
            self.assertEqual(service.process_pending_publications(limit=3), 0)
        self.assertEqual(second_path.read_bytes(), untouched)
        switch.stop()
        # The abandoned original claim recovers using its original source file.
        self.assertEqual(service.process_pending_publications(limit=1), 1)
        self.assertEqual(storage.load_properties()[0]['publication_review_job']['status'], 'completed')

    def test_typed_street_prefix_matches_indexed_rows_without_crossing_ward_type(self):
        self.add_reference()
        self.add_reference(reference_id='different-ward-type', ward='Xã mẫu')
        snapshot = self.references.snapshot(context=simple_listing(street='mẫu'))
        self.assertEqual([row['reference_id'] for row in snapshot['references']], ['government-1'])
        report = analyze_publication(simple_listing(street='mẫu'), snapshot, now=NOW)
        self.assertEqual([row['reference_id'] for row in report['government_candidates']], ['government-1'])

    def test_daemon_worker_is_idempotent_and_stops_without_waiting_for_poll_interval(self):
        scanned = Event()
        with patch.object(service, 'process_pending_publications', side_effect=lambda **kwargs: scanned.set()):
            handle = service.ensure_publication_worker()
            self.addCleanup(service.stop_publication_worker, handle)
            self.assertTrue(scanned.wait(timeout=2))
            self.assertIs(service.ensure_publication_worker(), handle)
            service.stop_publication_worker(handle)
            self.assertFalse(handle['thread'].is_alive())


class PublicationDossierTests(unittest.TestCase):
    def snapshot(self, rows):
        return {'references': rows, 'policy': {'tolerance_pct': 20}, 'revision': 7}

    def test_positions_are_kept_separate_and_no_alley_or_terrain_facts_are_invented(self):
        record = simple_listing(price=1_000_000_000)
        original = deepcopy(record)
        rows = [reference(price_vnd_per_m2=100_000_000),
                reference(reference_id='deep-alley', access_type='alley', position_code='VT4',
                          road_distance_min_m=150, price_vnd_per_m2=5_000_000)]
        report = analyze_publication(record, self.snapshot(rows), now=NOW)
        self.assertEqual(record, original)
        self.assertEqual(len(report['government_candidates']), 2)
        self.assertEqual(report['government_price_range']['min'], 5_000_000)
        self.assertEqual(report['government_price_range']['max'], 100_000_000)
        self.assertIsNone(report['benchmark'])
        self.assertEqual(report['recommendation'], 'insufficient_data')
        self.assertIn('không tự giả định nhà nằm mặt tiền', ' '.join(report['verification_needed']))

    def test_provisional_land_table_does_not_create_a_market_outlier(self):
        report = analyze_publication(simple_listing(price=100_000_000_000), self.snapshot([reference()]), now=NOW)
        self.assertEqual(report['recommendation'], 'insufficient_data')
        self.assertTrue(report['advisory_only'])
        self.assertEqual(report['decision'], 'needs_review')
        self.assertTrue(report['government_candidates'])
        self.assertEqual(report['publication_gate']['status'], 'review')

    def test_exact_land_table_never_sets_an_accepted_market_range(self):
        report = analyze_publication(subject(price=20_000_000_000), self.snapshot([reference()]), now=NOW)
        self.assertEqual(report['decision'], 'needs_review')
        self.assertEqual(report['publication_gate']['status'], 'review')
        self.assertTrue(report['advisory_only'])
        self.assertIsNone(report['publication_gate']['accepted_unit_price_range_vnd_m2'])

    def test_rental_gate_requires_enough_independent_compatible_market_samples(self):
        record = subject(type='Căn hộ', status='Cho thuê', price=200_000_000,
                         rental_period='month', price_scope='whole_property', area_basis='floor')
        few = analyze_publication(record, self.snapshot([market(0)]), now=NOW)
        self.assertEqual(few['publication_gate']['status'], 'review')
        enough = analyze_publication(record, self.snapshot([market(index) for index in range(3)]), now=NOW)
        self.assertEqual(enough['publication_gate']['status'], 'blocked')
        self.assertEqual(enough['publication_gate']['price_period'], 'month')
        self.assertGreaterEqual(enough['evidence_quality']['market_sample_count'], 3)

    def test_rent_and_apartment_are_not_judged_against_the_land_table(self):
        report = analyze_publication(simple_listing(type='Căn hộ', status='Cho thuê',
                    rental_period='month', price=15_000_000), self.snapshot([reference()]), now=NOW)
        self.assertEqual(report['recommendation'], 'insufficient_data')
        self.assertIsNone(report['benchmark'])
        self.assertEqual(report['unit_price_vnd_m2'], 150_000)
        self.assertIn('chỉ tham khảo phần đất', ' '.join(report['verification_needed']))

    def test_unverified_expired_or_other_address_rows_never_become_candidates(self):
        rows = [reference(reference_id='unverified', source_verified=False),
                reference(reference_id='expired', effective_to='2025-01-01'),
                reference(reference_id='other-province', province='Hà Nội'),
                reference(reference_id='other-ward', ward='Phường khác')]
        report = analyze_publication(simple_listing(), self.snapshot(rows), now=NOW)
        self.assertEqual(report['government_candidates'], [])
        self.assertIsNone(report['government_price_range'])

    def test_description_hints_are_explicitly_unverified_seller_claims(self):
        report = analyze_publication(simple_listing(description='Không ngập, nhà trong hẻm.'),
                                     self.snapshot([]), now=NOW)
        checks = ' '.join(report['verification_needed'])
        self.assertIn('thông tin tự khai cần xác minh', checks)
        self.assertIsNone(report['benchmark'])


if __name__ == '__main__':
    unittest.main()
