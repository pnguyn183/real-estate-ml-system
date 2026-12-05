"""Publication mode: every listing waits for an admin, or clear listings go live automatically."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import homenest.publication.service as service
from homenest.data import storage
from homenest.publication.reference_store import PublicationReferenceStore, publication_mode
from homenest.publication.visibility import is_public_listing, public_listing_payload
from tests.test_publication_background_review import simple_listing


class AutoPublicationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='publication-mode-test-')
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        for patcher in (patch.dict(os.environ, {'HOMENEST_DATA_DIR': str(root)}),
                        patch.object(storage, 'DATA_FILE', root / 'properties.json')):
            patcher.start()
            self.addCleanup(patcher.stop)
        storage.save_properties([])
        self.store = PublicationReferenceStore()

    def review(self, record, *, flag=None):
        storage.save_properties([service.queue_publication(record)])
        real = service._run_analysis

        def analysis(*args, **kwargs):
            report = real(*args, **kwargs)
            if flag:
                report.update(price_flag='unusual', market_check={'status': 'unusual', 'flags': [flag]})
            return report
        with patch.object(service, '_run_analysis', side_effect=analysis):
            self.assertEqual(service.process_pending_publications(limit=1), 1)
        return storage.load_properties()[0]

    def test_default_mode_keeps_every_listing_waiting(self):
        self.assertEqual(publication_mode(), 'manual')
        reviewed = self.review(simple_listing())
        self.assertEqual(reviewed['publication_status'], 'pending_price_review')
        self.assertFalse(is_public_listing(reviewed))
        self.assertNotIn('auto_publication', reviewed)

    def test_auto_mode_publishes_a_clear_listing_with_an_audit_entry(self):
        self.store.save_policy({'publication_mode': 'auto_when_clear'}, actor='admin@example.test')
        self.assertEqual(publication_mode(), 'auto_when_clear')
        reviewed = self.review(simple_listing())
        self.assertEqual(reviewed['publication_status'], 'published')
        self.assertTrue(is_public_listing(reviewed))
        self.assertEqual(reviewed['admin_price_decision']['actor'], 'system:auto-publish')
        self.assertTrue(reviewed['publication_history'][-1]['automatic'])
        self.assertNotIn('auto_publication', public_listing_payload(reviewed))

    def test_auto_mode_holds_unusual_price_for_the_admin(self):
        self.store.save_policy({'publication_mode': 'auto_when_clear'}, actor='admin@example.test')
        reviewed = self.review(simple_listing(), flag='Đơn giá cao hơn 300% so với 8 tin cùng phường.')
        self.assertEqual(reviewed['publication_status'], 'pending_price_review')
        self.assertFalse(is_public_listing(reviewed))
        self.assertEqual(reviewed['auto_publication']['status'], 'held')
        self.assertIn('khác thường', ' '.join(reviewed['auto_publication']['reasons']))

    def test_blockers_cover_duplicates_and_resubmission_clears_the_old_result(self):
        record = {**simple_listing(), 'duplicate_review': {'status': 'needs_admin_review'}}
        self.assertTrue(any('đăng lại' in reason for reason in service.auto_publication_blockers(record)))
        requeued = service.queue_publication({**simple_listing(), 'auto_publication': {'status': 'published'}})
        self.assertNotIn('auto_publication', requeued)

    def test_unknown_mode_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Chế độ đăng tin'):
            self.store.save_policy({'publication_mode': 'always'}, actor='admin@example.test')


class AgentDecidesTests(AutoPublicationTests):
    """'auto_decide': the agent publishes or sends back by itself only when the evidence is clear."""

    def decide(self, *, unit_ratio=None, land_ratio=None, scope='phường/xã', flags=('Đơn giá lệch.',)):
        self.store.save_policy({'publication_mode': 'auto_decide'}, actor='admin@example.test')
        storage.save_properties([service.queue_publication(simple_listing())])
        real = service._run_analysis

        def analysis(record, *args, **kwargs):
            report = real(record, *args, **kwargs)
            unit = record['price'] / record['area']
            check = {'status': 'ok', 'flags': [], 'unit_price_vnd_m2': unit}
            if unit_ratio is not None:
                check['catalog'] = {'unit_price_vnd_m2': unit / unit_ratio, 'sample_count': 8, 'scope': scope}
                if unit_ratio >= 1.4 or unit_ratio <= 0.6:
                    check.update(status='unusual', flags=list(flags))
            report['market_check'] = check
            report['price_flag'] = 'unusual' if check['status'] == 'unusual' else None
            report['government_evidence'] = ({'status': 'matched', 'low_vnd_m2': unit / land_ratio, 'high_vnd_m2': unit / land_ratio,
                                              'comparison': {'lowest_position_vnd_m2': unit / land_ratio * 0.32}}
                                             if land_ratio else {'status': 'no_data'})
            return report
        with patch.object(service, '_run_analysis', side_effect=analysis):
            self.assertEqual(service.process_pending_publications(limit=1), 1)
        return storage.load_properties()[0]

    def test_publishes_when_price_matches_local_listings(self):
        reviewed = self.decide(unit_ratio=1.1)
        self.assertEqual(reviewed['publication_status'], 'published')

    def test_waits_without_any_reference(self):
        reviewed = self.decide()
        self.assertEqual(reviewed['publication_status'], 'pending_price_review')
        self.assertIn('Chưa có đủ', ' '.join(reviewed['auto_publication']['reasons']))

    def test_sends_back_a_tenfold_typo(self):
        reviewed = self.decide(unit_ratio=12, flags=('Đơn giá cao hơn 1100% so với 8 tin cùng loại trong phường/xã.',))
        self.assertEqual(reviewed['publication_status'], 'changes_requested')
        self.assertTrue(reviewed['admin_price_decision']['automatic'])
        self.assertIn('1100%', reviewed['admin_price_decision']['reason'])
        self.assertFalse(is_public_listing(reviewed))

    def test_sends_back_when_catalogue_and_land_table_agree(self):
        reviewed = self.decide(unit_ratio=5, land_ratio=6)
        self.assertEqual(reviewed['publication_status'], 'changes_requested')

    def test_waits_when_only_one_source_disagrees(self):
        reviewed = self.decide(unit_ratio=5, land_ratio=1.5)
        self.assertEqual(reviewed['publication_status'], 'pending_price_review')
        self.assertEqual(reviewed['auto_publication']['status'], 'held')
