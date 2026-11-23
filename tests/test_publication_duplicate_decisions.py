"""Duplicate acknowledgments and evidence versions are enforced by the service."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from homenest.data import storage
from homenest.listings import publication_service as service
from homenest.listings.publication_duplicate_history import remember_submission
from homenest.listings.publication_visibility import is_public_listing
from tests.test_publication_duplicate_history import listing


class DuplicateDecisionBoundaryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='publication-duplicate-decision-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for patcher in (patch.dict(os.environ, {'HOMENEST_DATA_DIR': str(self.root)}),
                        patch.object(storage, 'DATA_DIR', self.root),
                        patch.object(storage, 'DATA_FILE', self.root / 'properties.json')):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.original = listing()
        remember_submission(self.original)
        pending = service.queue_publication(listing(id=2, property_uid='repost-uid',
            title='Bài đăng lại của cùng người dùng', created_at='2026-11-05T10:00:00+07:00'))
        storage.save_properties([self.original, pending])
        remember_submission(pending)
        self.assertEqual(service.process_pending_publications(limit=1), 1)
        self.pending = storage.load_properties()[-1]
        self.assertEqual(self.pending['duplicate_review']['status'], 'needs_admin_review')
        self.assertEqual(self.pending['pricing_review']['publication_gate']['status'], 'review')

    def decide(self, record=None, **changes):
        current = record or self.pending
        arguments = {'decision': 'approve', 'role': 'Admin', 'actor': 'admin@example.test',
                     'reason': 'Đã đối chiếu lịch sử, hồ sơ và xác nhận lý do đăng lại hợp lệ.',
                     'expected_fingerprint': current['pricing_review']['fingerprint'], **changes}
        return service.decide_pending_publication(current['id'], **arguments)

    def test_approval_requires_strict_boolean_acknowledgment_and_cannot_be_self_approved(self):
        before = storage.DATA_FILE.read_bytes()
        with self.assertRaisesRegex(ValueError, 'Tin trùng lịch sử'):
            self.decide()
        for malformed in ('true', 'false', 1, 0, None, [], {'confirmed': True}):
            with self.subTest(value=malformed), self.assertRaises(ValueError):
                self.decide(duplicate_confirmed=malformed)
        with self.assertRaises(PermissionError):
            self.decide(role='User', actor='seller@example.test', duplicate_confirmed=True)
        self.assertEqual(storage.DATA_FILE.read_bytes(), before)
        self.assertFalse(is_public_listing(storage.load_properties()[-1]))

    def test_new_relevant_prior_evidence_refreshes_case_before_any_audit_or_publication(self):
        previous = self.pending['duplicate_review']['fingerprint']
        # Admin has recovered another older posting that was absent from the
        # original scan. Its actual posting date predates the pending repost.
        recovered = listing(id=3, property_uid='recovered-prior-post',
                            title='Bài cũ được tìm lại', created_at='2026-10-25T10:00:00+07:00')
        storage.save_properties([self.original, self.pending, recovered])
        remember_submission(recovered)
        with self.assertRaisesRegex(ValueError, 'lịch sử đăng tin có bằng chứng mới'):
            self.decide(duplicate_confirmed=True)
        refreshed = next(item for item in storage.load_properties() if item['id'] == self.pending['id'])
        self.assertFalse(is_public_listing(refreshed))
        self.assertNotIn('admin_price_decision', refreshed)
        self.assertNotIn('publication_history', refreshed)
        self.assertEqual(refreshed['duplicate_review']['candidate_count'], 2)
        self.assertNotEqual(refreshed['duplicate_review']['fingerprint'], previous)
        approved = self.decide(refreshed, duplicate_confirmed=True)
        self.assertTrue(is_public_listing(approved))
        audit = approved['admin_price_decision']
        self.assertEqual(audit['duplicate_fingerprint'], refreshed['duplicate_review']['fingerprint'])
        self.assertTrue(audit['duplicate_confirmed'])
        self.assertEqual(audit['duplicate_resolution'], 'allowed_repost')
        self.assertEqual(len(approved['publication_history']), 1)

    def test_another_owners_post_does_not_invalidate_an_already_reviewed_duplicate_case(self):
        previous = self.pending['duplicate_review']['fingerprint']
        unrelated = listing(id=3, property_uid='another-owner-post', user_id='another@example.test')
        storage.save_properties([self.original, self.pending, unrelated])
        remember_submission(unrelated)
        approved = self.decide(duplicate_confirmed=True)
        self.assertTrue(is_public_listing(approved))
        self.assertEqual(approved['admin_price_decision']['duplicate_fingerprint'], previous)
        self.assertEqual(approved['admin_price_decision']['actor'], 'admin@example.test')

    def test_admin_can_request_changes_without_confirming_a_duplicate_for_publication(self):
        updated = self.decide(decision='request_changes', duplicate_confirmed=False)
        self.assertEqual(updated['publication_status'], 'changes_requested')
        self.assertFalse(is_public_listing(updated))
        self.assertNotIn('published_at', updated)
        self.assertFalse(updated['admin_price_decision']['duplicate_confirmed'])
        self.assertEqual(updated['admin_price_decision']['duplicate_resolution'], 'request_changes')
        self.assertEqual(len(updated['publication_history']), 1)


if __name__ == '__main__':
    unittest.main()
