"""The overview opens the right unresolved evidence, even after filtered work."""

import copy
import unittest

from homenest.admin.admin_dashboard import review_workload
from homenest.review.review_service import scan_listings
from homenest.data import storage
from tests import test_app as app_suite
from tests.test_review_service import property_pair


class AgentWorkloadTests(unittest.TestCase):
    def test_needs_verification_and_changed_evidence_remain_pending(self):
        report = scan_listings(property_pair())
        case = report['cases'][0]
        self.assertEqual(len(review_workload(report)['pending']), 1)
        case['decision'] = {'decision': 'needs_verification'}
        self.assertEqual(review_workload(report)['resolved'], 0)
        case['decision'] = {'decision': 'confirmed_duplicate'}
        self.assertEqual(review_workload(report)['resolved'], 1)
        case['previous_decision'], case['decision'] = case['decision'], None
        self.assertEqual(review_workload(report)['resolved'], 0)
        self.assertEqual(review_workload(report)['reopened'], 1)

    def test_workload_does_not_change_report_order_or_evidence(self):
        report = scan_listings(property_pair())
        original = copy.deepcopy(report)
        review_workload(report)
        self.assertEqual(report, original)


class AgentShortcutTests(unittest.TestCase):
    def test_dashboard_shortcut_opens_the_authoritative_group_and_clears_filters(self):
        from homenest.listings import listing_integrity_service as integrity
        fixture = app_suite.AppInteractionTests(methodName='runTest')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        storage.save_properties(property_pair())
        fixture.scan_integrity()
        group_id = integrity.list_integrity_groups()['items'][0]['group_id']
        fixture.login_as_role('Admin')
        app = fixture.app
        for key, value in {'integrity_source': 'sample', 'integrity_query': 'không có kết quả',
                           'integrity_status': 'resolved', 'integrity_confidence': 'low',
                           'integrity_page': 9}.items():
            app.session_state[key] = value
        app.button(key='admin_review_agent_open').click().run()
        fixture.assert_no_exception()
        self.assertEqual(app.session_state.view, 'integrity')
        self.assertEqual(app.selectbox(key='integrity_source').value, 'catalog')
        self.assertEqual(app.text_input(key='integrity_query').value, '')
        self.assertEqual(app.selectbox(key='integrity_status').value, 'all')
        self.assertNotIn('nav_duplicates', {button.key for button in app.button})
        self.assertFalse(any(item.key == 'review_graph_demo_mode' for item in app.toggle))
        self.assertEqual(app.selectbox(key='integrity_selected_group').value, group_id)
        self.assertEqual(app.query_params.get('view'), ['integrity'])


if __name__ == '__main__':
    unittest.main()
