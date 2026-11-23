"""A pending listing cannot bypass moderation, stale checks or the source lock."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from homenest.listings.publication_price_review import listing_price_fingerprint
from homenest.listings import publication_price_review
from homenest.listings.publication_reference_store import PublicationReferenceStore
from homenest.listings import publication_service as service
from homenest.listings.publication_visibility import is_public_listing
from homenest.data import storage
from tests.test_publication_price_review import reference, subject, land_market


NOW = datetime(2026, 11, 3, 10, tzinfo=timezone.utc)


def importable_reference(**changes):
    row = reference(**changes)
    return {key: value for key, value in row.items()
            if key not in {'source_verified', 'active', 'verified_by', 'verified_at', 'currently_usable'}}


class PublicationServiceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='publication-service-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for patcher in (patch.dict(os.environ, {'HOMENEST_DATA_DIR': str(self.root)}),
                        patch.object(storage, 'DATA_FILE', self.root / 'properties.json')):
            patcher.start()
            self.addCleanup(patcher.stop)
        storage.save_properties([])
        self.references = PublicationReferenceStore()

    def pending(self, **changes):
        record = subject(location='Phường mẫu, TP.HCM', contact='0912345678', **changes)
        report = service.assess_publication(record)
        self.assertEqual(report['decision'], 'needs_review')
        pending = service.set_publication_result(record, report)
        storage.save_properties([pending])
        return pending

    def decide(self, pending, **changes):
        arguments = {'decision': 'approve', 'reason': 'Đã đối chiếu hồ sơ và xác minh tin đăng.',
                     'actor': 'admin@example.test', 'role': 'Admin',
                     'expected_fingerprint': pending['pricing_review']['fingerprint'], **changes}
        return service.decide_pending_publication(pending['id'], **arguments)

    def add_reference(self, **changes):
        self.references.import_rows([importable_reference(**changes)], actor='admin@example.test',
                                    verify_sources=True, now=NOW)

    def add_market_references(self, **changes):
        self.references.import_rows([importable_reference(**land_market(index, **changes)) for index in range(3)],
                                    actor='admin@example.test', verify_sources=True, now=NOW)

    def test_pending_preserves_source_bound_report_and_cannot_self_approve(self):
        pending = self.pending()
        self.assertFalse(is_public_listing(pending))
        self.assertEqual(pending['publication_status'], 'pending_price_review')
        self.assertEqual(pending['pricing_review']['record_fingerprint'], listing_price_fingerprint(pending))
        before = storage.DATA_FILE.read_bytes()
        for role, actor in (('User', 'admin@example.test'), ('Manager', 'admin@example.test'), ('Admin', '')):
            with self.subTest(role=role, actor=actor), self.assertRaises(PermissionError):
                self.decide(pending, role=role, actor=actor)
        self.assertEqual(storage.DATA_FILE.read_bytes(), before)

    def test_new_publication_queue_stores_actual_submission_time(self):
        queued = service.queue_publication(subject())
        self.assertEqual(queued['submitted_at'], queued['publication_review_job']['queued_at'])
        self.assertTrue(queued['submitted_at'])

    def test_explicit_administrator_approval_keeps_unknown_assessment_honest_and_logs_real_actor(self):
        pending = self.pending()
        result = self.decide(pending)
        self.assertTrue(is_public_listing(result))
        self.assertEqual(result['pricing_review']['decision'], 'needs_review')
        self.assertEqual(result['admin_price_decision']['actor'], 'admin@example.test')
        self.assertEqual(result['admin_price_decision']['decision'], 'approve')
        self.assertEqual(result['publication_history'], [result['admin_price_decision']])
        self.assertTrue(result['published_at'])
        self.assertEqual(storage.load_properties()[0]['publication_status'], 'published')

    def test_reject_keeps_record_private_and_replay_cannot_override_decision(self):
        pending = self.pending()
        result = self.decide(pending, decision='reject')
        self.assertFalse(is_public_listing(result))
        self.assertEqual(result['publication_status'], 'price_rejected')
        self.assertNotIn('published_at', result)
        before = storage.DATA_FILE.read_bytes()
        with self.assertRaises(ValueError):
            self.decide(pending)
        self.assertEqual(storage.DATA_FILE.read_bytes(), before)

    def test_empty_reason_invalid_fingerprint_and_changed_listing_are_not_approved(self):
        pending = self.pending()
        before = storage.DATA_FILE.read_bytes()
        for changes in ({'reason': ''}, {'reason': 'short'}, {'expected_fingerprint': 'forged'},
                        {'expected_fingerprint': ''}, {'decision': 'publish'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.decide(pending, **changes)
        self.assertEqual(storage.DATA_FILE.read_bytes(), before)
        changed = {**pending, 'price': pending['price'] + 1_000_000_000}
        storage.save_properties([changed])
        with self.assertRaisesRegex(ValueError, 'thay đổi'):
            self.decide(pending)
        self.assertFalse(is_public_listing(storage.load_properties()[0]))

    def test_two_concurrent_decisions_only_commit_one_audit_event(self):
        pending = self.pending()

        def submit(_):
            try:
                return self.decide(pending)['publication_status']
            except ValueError:
                return 'stale'

        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(submit, range(2)))
        self.assertCountEqual(outcomes, ['published', 'stale'])
        self.assertEqual(len(storage.load_properties()[0]['publication_history']), 1)

    def test_policy_and_sources_are_recomputed_at_commit_instead_of_trusting_old_pending_report(self):
        pending = self.pending()
        self.add_market_references()
        self.references.save_policy({'tolerance_pct': 10}, actor='admin@example.test', now=NOW)
        with self.assertRaisesRegex(ValueError, 'Nguồn giá hoặc chính sách đã thay đổi'):
            self.decide(pending)
        refreshed = storage.load_properties()[0]
        self.assertFalse(is_public_listing(refreshed))
        self.assertEqual(refreshed['publication_status'], 'pending_price_review')
        self.assertNotIn('admin_price_decision', refreshed)
        self.assertNotIn('publication_history', refreshed)
        report = refreshed['pricing_review']
        self.assertEqual(report['decision'], 'passed')
        self.assertEqual(report['reference_revision'], 2)
        self.assertEqual(report['benchmark']['tolerance_pct'], 10)
        self.assertNotEqual(report['fingerprint'], pending['pricing_review']['fingerprint'])
        with self.assertRaises(ValueError):
            self.decide(pending)
        result = self.decide(refreshed)
        self.assertTrue(is_public_listing(result))
        self.assertEqual(result['admin_price_decision']['reference_revision'], 2)

    def test_exact_outlier_refreshes_evidence_and_cannot_be_approved_even_with_reason(self):
        pending = self.pending()
        self.add_market_references(price_vnd_per_m2=200_000_000)
        with self.assertRaises(ValueError):
            self.decide(pending)
        refreshed = storage.load_properties()[0]
        self.assertEqual(refreshed['pricing_review']['decision'], 'rejected')
        self.assertNotEqual(refreshed['pricing_review']['fingerprint'], pending['pricing_review']['fingerprint'])
        self.assertFalse(is_public_listing(refreshed))
        self.assertEqual(refreshed['publication_status'], 'pending_price_review')
        self.assertNotIn('admin_price_decision', refreshed)
        before = storage.DATA_FILE.read_bytes()
        with self.assertRaisesRegex(ValueError, 'Giá không hợp lý'):
            self.decide(refreshed)
        self.assertEqual(storage.DATA_FILE.read_bytes(), before)
        self.assertEqual(refreshed['pricing_review']['publication_gate']['status'], 'blocked')
        returned = self.decide(refreshed, decision='request_changes')
        self.assertEqual(returned['publication_status'], 'changes_requested')
        self.assertFalse(is_public_listing(returned))
        self.assertEqual(returned['admin_price_decision']['reason'], 'Đã đối chiếu hồ sơ và xác minh tin đăng.')

    def test_policy_change_requires_reconfirmation_even_when_outcome_stays_unknown(self):
        pending = self.pending()
        self.references.save_policy({'tolerance_pct': 30}, actor='other-admin', now=NOW)
        with self.assertRaisesRegex(ValueError, 'đã thay đổi'):
            self.decide(pending)
        refreshed = storage.load_properties()[0]
        self.assertFalse(is_public_listing(refreshed))
        self.assertEqual(refreshed['pricing_review']['decision'], 'needs_review')
        self.assertNotEqual(refreshed['pricing_review']['fingerprint'], pending['pricing_review']['fingerprint'])
        self.assertEqual(refreshed['pricing_review']['reference_revision'], 1)
        self.assertEqual(self.decide(refreshed)['publication_status'], 'published')

    def test_reference_deactivation_refreshes_old_report_without_automatically_publishing(self):
        pending = self.pending()
        self.add_market_references()
        with self.assertRaises(ValueError):
            self.decide(pending)
        fresh = storage.load_properties()[0]
        self.assertEqual(fresh['pricing_review']['decision'], 'passed')
        self.references.deactivate_reference('market-0', actor='other-admin', now=NOW)
        with self.assertRaisesRegex(ValueError, 'đã thay đổi'):
            self.decide(fresh)
        refreshed = storage.load_properties()[0]
        self.assertEqual(refreshed['pricing_review']['decision'], 'needs_review')
        self.assertFalse(is_public_listing(refreshed))
        self.assertNotIn('publication_history', refreshed)

    def test_calendar_day_change_refreshes_report_and_requires_new_confirmation(self):
        review = publication_price_review.review_publication_price

        def at(moment):
            return lambda record, refs, policy, **kwargs: review(record, refs, policy, now=moment)

        with patch.object(publication_price_review, 'review_publication_price', side_effect=at(NOW)):
            pending = self.pending()
        with patch.object(publication_price_review, 'review_publication_price', side_effect=at(NOW + timedelta(days=1))):
            with self.assertRaisesRegex(ValueError, 'đã thay đổi'):
                self.decide(pending)
            refreshed = storage.load_properties()[0]
            self.assertFalse(is_public_listing(refreshed))
            self.assertEqual(refreshed['pricing_review']['reference_revision'], 0)
            self.assertNotEqual(refreshed['pricing_review']['fingerprint'], pending['pricing_review']['fingerprint'])
            self.assertTrue(is_public_listing(self.decide(refreshed)))

    def test_a_stale_rejection_is_not_applied_without_reviewing_the_updated_evidence(self):
        pending = self.pending()
        self.references.save_policy({'tolerance_pct': 30}, actor='other-admin', now=NOW)
        with self.assertRaisesRegex(ValueError, 'đã thay đổi'):
            self.decide(pending, decision='reject')
        refreshed = storage.load_properties()[0]
        self.assertEqual(refreshed['publication_status'], 'pending_price_review')
        self.assertNotIn('admin_price_decision', refreshed)
        rejected = self.decide(refreshed, decision='reject')
        self.assertEqual(rejected['publication_status'], 'price_rejected')
        self.assertEqual(len(rejected['publication_history']), 1)

    def test_corrupted_pending_price_or_area_cannot_be_manually_published(self):
        for changes in ({'price': 0}, {'area': 0}, {'price': True}):
            record = subject(**changes)
            report = service.assess_publication(record)
            corrupt_pending = {**record, 'pricing_review': report, 'publication_status': 'pending_price_review'}
            storage.save_properties([corrupt_pending])
            before = storage.DATA_FILE.read_bytes()
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.decide(corrupt_pending)
            self.assertEqual(storage.DATA_FILE.read_bytes(), before)

    def test_failed_json_commit_keeps_pending_record_private_and_unchanged(self):
        pending = self.pending()
        before = storage.DATA_FILE.read_bytes()
        with patch.object(storage, 'save_properties', side_effect=OSError('simulated write failure')):
            with self.assertRaises((storage.DataStoreError, OSError)):
                self.decide(pending)
        self.assertEqual(storage.DATA_FILE.read_bytes(), before)
        self.assertFalse(is_public_listing(storage.load_properties()[0]))

    def test_reference_revision_lock_spans_the_properties_commit(self):
        record = subject()
        started = Event()

        def update_policy():
            started.set()
            return self.references.save_policy({'tolerance_pct': 25}, actor='other-admin', now=NOW)

        with ThreadPoolExecutor(max_workers=1) as executor:
            with storage.transaction('properties'):
                with service.publication_assessment(record) as report:
                    future = executor.submit(update_policy)
                    self.assertTrue(started.wait(timeout=2))
                    self.assertFalse(future.done())
                    pending = service.set_publication_result(record, report)
                    storage.save_properties([pending])
                    self.assertEqual(report['reference_revision'], 0)
            self.assertEqual(future.result(timeout=3)['tolerance_pct'], 25)
        self.assertEqual(storage.load_properties()[0]['pricing_review']['reference_revision'], 0)
        self.assertEqual(self.references.snapshot()['revision'], 1)

    def test_unavailable_store_never_returns_a_passing_report(self):
        with patch.object(service, 'PublicationReferenceStore', side_effect=OSError('private system details')):
            with self.assertRaises(storage.DataStoreError) as raised:
                service.assess_publication(subject())
        self.assertNotIn('private system details', str(raised.exception))


if __name__ == '__main__':
    unittest.main()
