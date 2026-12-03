"""Admin queue navigation, refresh, and decision drafts use the current evidence."""

from copy import deepcopy
import unittest
from unittest.mock import patch

from homenest.review import review_service
from homenest.review import review_view
from homenest.data import storage
from tests import test_app as app_suite
from tests.test_review_service import property_pair
from tests.review_widget_harness import evidence_widget_app


class ReviewWorkspaceUpgradeTests(unittest.TestCase):
    def setUp(self):
        self.fixture = app_suite.AppInteractionTests(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.app = self.fixture.app

    def open_workspace(self, records):
        storage.save_properties(records)
        self.app = evidence_widget_app(self.fixture)
        self.fixture.assert_no_exception()

    def queue(self):
        return next(frame.value for frame in self.app.dataframe if 'Vấn đề chính' in frame.value.columns)

    def test_queue_paginates_and_next_case_changes_both_listing_contexts(self):
        first = property_pair()[0]
        records = [dict(deepcopy(first), id=101 + index, price=(5 + index) * 1_000_000_000)
                   for index in range(8)]
        self.open_workspace(records)
        self.assertEqual(len(self.queue()), 20)
        original = self.app.selectbox(key='review_case_selected').value
        self.app.button(key='review_case_next').click().run()
        self.fixture.assert_no_exception()
        selected = self.app.selectbox(key='review_case_selected').value
        self.assertNotEqual(selected, original)
        self.assertFalse(self.app.button(key='review_case_previous').disabled)
        self.app.selectbox(key='review_queue_page').select(2).run()
        self.fixture.assert_no_exception()
        self.assertEqual(len(self.queue()), 8)
        self.assertNotEqual(self.app.selectbox(key='review_case_selected').value, selected)

    def test_empty_search_retains_reset_action_and_restores_queue(self):
        self.open_workspace(property_pair())
        self.app.text_input(key='admin_duplicate_search').set_value('NO_MATCH_97831').run()
        self.fixture.assert_no_exception()
        self.assertFalse(any(widget.key == 'review_case_selected' for widget in self.app.selectbox))
        self.app.button(key='review_reset_filters').click().run()
        self.fixture.assert_no_exception()
        self.assertEqual(self.app.text_input(key='admin_duplicate_search').value, '')
        self.assertEqual(len(self.queue()), 1)

    def test_source_edit_clears_unsaved_conclusion_and_note(self):
        records = property_pair()
        self.open_workspace(records)
        selected = self.app.selectbox(key='review_case_selected').value
        self.app.selectbox(key=f'review_decision_{selected}').select('confirmed_duplicate')
        self.app.text_area(key=f'review_note_{selected}').set_value('Nháp theo bằng chứng cũ.').run()
        records[1]['price'] = 8_000_000_000
        storage.save_properties(records)
        self.app.run()
        self.fixture.assert_no_exception()
        self.assertEqual(self.app.selectbox(key=f'review_decision_{selected}').value, 'needs_verification')
        self.assertEqual(self.app.text_area(key=f'review_note_{selected}').value, '')
        self.assertEqual(review_service.decision_history(), [])

    def test_refresh_recomputes_current_sources_without_writing_history(self):
        self.open_workspace(property_pair())
        with patch.object(review_view, 'scan_listings', wraps=review_service.scan_listings) as compute:
            self.app.button(key='review_refresh_scan').click().run()
            self.fixture.assert_no_exception()
            self.assertTrue(compute.called)
        self.assertEqual(review_service.decision_history(), [])
        self.assertEqual(len(self.queue()), 1)

    def test_history_keeps_prior_decisions_visible_after_evidence_changes(self):
        records = property_pair()
        self.open_workspace(records)
        case = review_service.scan_listings(records)['cases'][0]
        review_service.save_catalog_decision(
            case_id=case['case_id'], fingerprint=case['fingerprint'], actor='admin@example.test',
            decision='confirmed_duplicate', note='Đã đối chiếu lần đầu.')
        records[1]['price'] = 8_000_000_000
        storage.save_properties(records)
        self.app.run()
        self.fixture.assert_no_exception()
        self.assertTrue(any(item.value == 'Đã đối chiếu lần đầu.' for item in self.app.text))
        self.assertTrue(any('Bằng chứng phiên bản trước' in str(item.value) for item in self.app.markdown))
        self.assertTrue(any('Dữ liệu nguồn đã thay đổi' in item.value for item in self.app.warning))


if __name__ == '__main__':
    unittest.main()
