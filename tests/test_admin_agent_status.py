"""Live agent status remains accurate and its shortcuts open admin work directly."""

from copy import deepcopy
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from homenest.admin import admin_agent_view as view
from tests import test_app as app_suite


STATUS_HARNESS = '''
import streamlit as st
from homenest.admin.admin_agent_view import render_agent_status
def navigate(route):
    st.session_state.fixture_route = route
render_agent_status(navigate)
'''

HUB_HARNESS = '''
import streamlit as st
from homenest.admin.admin_dashboard import render_ai_operations
def navigate(route):
    st.session_state.fixture_route = route
render_ai_operations(st.session_state.get('fixture_records', []), navigate)
'''


class AgentStatusTests(unittest.TestCase):
    def setUp(self):
        self.report = {'automation': {'enabled': True, 'interval_seconds': 15},
                       'latest_job': {'status': 'completed'}, 'stale': False,
                       'generated_at': '2026-11-10T02:20:00+00:00',
                       'summary': {'groups_pending': 4}}
        self.failure = None
        self.role = 'Admin'
        identity = patch.object(view, 'current_identity', side_effect=lambda: {'role': self.role})
        identity.start()
        self.addCleanup(identity.stop)
        token = patch.object(view, 'api_bearer_token', return_value='isolated-status-token')
        self.token = token.start()
        self.addCleanup(token.stop)
        summary = patch.object(view, 'integrity_summary', side_effect=self.read_summary)
        self.summary = summary.start()
        self.addCleanup(summary.stop)
        self.app = AppTest.from_string(STATUS_HARNESS, default_timeout=10)

    def read_summary(self, token):
        self.assertEqual(token, 'isolated-status-token')
        if self.failure:
            raise self.failure
        return deepcopy(self.report)

    def run_app(self):
        self.app.run()
        self.assertEqual(list(self.app.exception), [])

    def rendered(self):
        return '\n'.join(str(item.value) for kind in ('markdown', 'caption', 'error', 'warning')
                         for item in self.app.get(kind))

    def test_current_report_shows_pending_groups_and_vietnam_time(self):
        self.run_app()
        visible = self.rendered()
        self.assertIn('Tự động rà soát đang bật', visible)
        self.assertIn('4 nhóm cần xem', visible)
        self.assertIn('10/11/2026 · 09:20', visible)
        self.assertEqual(len(self.app.toggle), 0)
        self.assertFalse(any('tắt' in item.label.lower() for item in self.app.button))

    def test_queued_and_running_jobs_show_live_progress(self):
        for status in ('queued', 'running'):
            with self.subTest(status=status):
                self.report['latest_job']['status'] = status
                self.run_app()
                self.assertIn('Đang kiểm tra tin đăng', self.rendered())
                self.assertIn('kết quả sẽ tự cập nhật', self.rendered())
                self.assertNotIn('4 nhóm cần xem', self.rendered())

    def test_failed_job_reports_recovery_without_claiming_success(self):
        self.report['latest_job']['status'] = 'failed'
        self.run_app()
        self.assertIn('Đang khôi phục kiểm tra tự động', self.rendered())
        self.assertIn('Hệ thống sẽ tự thử lại', self.rendered())
        self.assertNotIn('Tự động rà soát đang bật', self.rendered())
        self.assertNotIn('4 nhóm cần xem', self.rendered())

    def test_stale_and_initial_reports_do_not_present_old_counts_as_current(self):
        self.report['stale'] = True
        self.run_app()
        self.assertIn('Có tin mới', self.rendered())
        self.assertNotIn('4 nhóm cần xem', self.rendered())
        self.report.update(stale=False, latest_job=None, generated_at=None)
        self.run_app()
        self.assertIn('Tự động kiểm tra tin mới', self.rendered())
        self.assertNotIn('4 nhóm cần xem', self.rendered())

    def test_api_failure_replaces_previous_healthy_status_without_exposing_raw_error(self):
        self.run_app()
        for failure in (view.ValuationAPIError('PRIVATE_CONNECTION_SENTINEL'), RuntimeError('PRIVATE_TOKEN_SENTINEL')):
            with self.subTest(failure=type(failure).__name__):
                self.failure = failure
                self.run_app()
                self.assertIn('Chưa kết nối kiểm tra tự động', self.rendered())
                self.assertNotIn('Tự động rà soát đang bật', self.rendered())
                self.assertNotIn('PRIVATE_', self.rendered())
                self.assertNotIn('4 nhóm cần xem', self.rendered())
                self.assertFalse(self.app.button(key='sidebar_agent_open').disabled)

    def test_disabled_or_unconfirmed_automation_is_never_labelled_always_on(self):
        for automation in (None, {}, {'enabled': False}):
            with self.subTest(automation=automation):
                self.report['automation'] = automation
                self.run_app()
                self.assertIn('Chưa xác nhận bật rà soát tự động', self.rendered())
                self.assertNotIn('Tự động rà soát đang bật', self.rendered())
        self.report['latest_job']['status'] = 'failed'
        self.run_app()
        self.assertNotIn('Hệ thống sẽ tự thử lại', self.rendered())
        self.assertIn('Mở rà soát tin để kiểm tra lại', self.rendered())

    def test_revoked_role_stops_fragment_reads_and_requests_full_auth_refresh(self):
        self.role = 'User'
        with patch.object(view.st, 'rerun') as rerun, patch.object(view.st, 'button') as button:
            view.render_agent_status.__wrapped__(lambda route: None)
        rerun.assert_called_once_with()
        self.summary.assert_not_called()
        self.token.assert_not_called()
        button.assert_not_called()

    def test_sidebar_shortcut_opens_integrity_directly(self):
        self.run_app()
        self.app.button(key='sidebar_agent_open').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(self.app.session_state.fixture_route, 'integrity')


class AgentOperationsHubTests(unittest.TestCase):
    def test_hub_counts_pending_publications_and_links_directly_to_workspaces(self):
        app = AppTest.from_string(HUB_HARNESS, default_timeout=10)
        app.session_state.fixture_records = [
            {'publication_status': 'pending_price_review', 'publication_review_job': {'status': 'queued'}},
            {'publication_status': 'pending_price_review', 'publication_review_job': {'status': 'reviewing'},
             'duplicate_review': {'status': 'needs_admin_review'}},
            {'publication_status': 'published', 'duplicate_review': {'status': 'needs_admin_review'}},
        ]
        app.session_state.integrity_source = 'sample'
        app.run()
        self.assertEqual(list(app.exception), [])
        visible = '\n'.join(str(item.value) for kind in ('caption', 'markdown') for item in app.get(kind))
        self.assertIn('2 tin chờ duyệt', visible)
        self.assertIn('2 tin đang được hệ thống kiểm tra', visible)
        for button, route in (('admin_review_agent_open', 'integrity'), ('admin_publication_open', 'price_review')):
            with self.subTest(route=route):
                app.button(key=button).click().run()
                self.assertEqual(list(app.exception), [])
                self.assertEqual(app.session_state.fixture_route, route)
                if button == 'admin_review_agent_open':
                    self.assertEqual(app.session_state.integrity_source, 'sample')

    def test_live_admin_navigation_groups_ai_work_and_sidebar_shortcut_reaches_real_route(self):
        fixture = app_suite.AppInteractionTests(methodName='runTest')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.login_as_role('Admin')
        app = fixture.app
        daily = next(block for block in app.get('flex_container')
                     if block.proto.id.endswith('hn-sidebar-group-admin'))
        self.assertEqual({button.key for button in daily.get('button')},
                         {'nav_overview', 'nav_price_review', 'nav_integrity', 'nav_messages'})
        app.button(key='sidebar_agent_open').click().run()
        fixture.assert_no_exception()
        self.assertEqual(app.session_state.view, 'integrity')
        self.assertTrue(any('Kiểm duyệt tin đăng' in item.value for item in app.title))


if __name__ == '__main__':
    unittest.main()
