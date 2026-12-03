"""Automatic satisfaction dialogs, preserved drafts and authenticated admin inbox."""

from copy import deepcopy
import unittest
from unittest.mock import patch
from uuid import UUID

from streamlit.testing.v1 import AppTest

from homenest.integrations import api_client
from homenest.community import feedback_view


HARNESS = '''
import streamlit as st
from homenest.community.feedback_view import render_feedback_invitation, render_admin_feedback
st.session_state.setdefault('logged_in', True)
st.session_state.setdefault('role', 'User')
st.session_state.setdefault('username', 'alice@example.test')
st.session_state.setdefault('auth_mode', 'internal')
st.session_state.setdefault('auth_token', 'test-token-a')
st.session_state.setdefault('view', 'overview')
st.session_state.setdefault('_feedback_mode', 'invitation')
if st.session_state['_feedback_mode'] == 'admin':
    render_admin_feedback()
else:
    st.text_input('Nội dung đang nhập', key='draft_field')
    render_feedback_invitation()
'''

ACTIVE = {'visible': True, 'quiet': True, 'dialog_open': False}


def status(*, due=False, can_submit=True):
    return {'due': due, 'can_submit': can_submit, 'first_seen_at': '2026-11-01T00:00:00Z',
            'next_due_at': '2026-11-01T00:03:00Z', 'last_submitted_at': None,
            'snoozed_until': None, 'next_submission_at': '2026-11-02T00:00:00Z',
            'first_prompt_after_seconds': 180, 'active_usage_seconds': 180 if due else 15,
            'remaining_usage_seconds': 0 if due else 165, 'heartbeat_interval_seconds': 15}


def inbox():
    return {'items': [{'id': '4b21bff6-c139-4b3f-9c60-7e543c60de42', 'actor': '[Click](https://evil.test)',
                       'rating': 2, 'category': 'interface', 'comment': '=HYPERLINK("https://evil.test")',
                       'status': 'new', 'created_at': '2026-10-31T08:00:00Z',
                       'notification_state': 'failed', 'notification_attempts': 1}],
            'total': 1, 'page': 1, 'page_size': 10, 'pages': 1,
            'metrics': {'total': 1, 'average_rating': 2.0, 'new_count': 1, 'low_rating_count': 1},
            'histogram': {'1': 0, '2': 1, '3': 0, '4': 0, '5': 0},
            'email_configuration': {'enabled': True, 'configured': True, 'provider': 'gmail',
                                    'recipient_masked': 'a***@example.test', 'sender_masked': 'n***@gmail.com'}}


class FeedbackUITests(unittest.TestCase):
    def setUp(self):
        self.mocks = {}
        defaults = {'feedback_status': status(), 'feedback_heartbeat': status(),
                    'submit_feedback': {'feedback': {'id': 'test'}, 'created': True, 'status': status(can_submit=False)},
                    'snooze_feedback': status(), 'admin_feedback': inbox(),
                    'update_feedback_status': {'status': 'reviewed'}, 'retry_feedback_email': {'item': {'notification_state': 'sent'}}}
        for name, value in defaults.items():
            mocked = patch.object(api_client, name, return_value=deepcopy(value), create=True)
            self.mocks[name] = mocked.start()
            self.addCleanup(mocked.stop)
        activity = patch.object(feedback_view, '_activity_state', return_value=deepcopy(ACTIVE), create=True)
        self.activity = activity.start()
        self.addCleanup(activity.stop)
        self.app = AppTest.from_string(HARNESS, default_timeout=10)

    def run_app(self):
        self.app.run()
        self.assertEqual(list(self.app.exception), [])

    def open_prompt(self):
        self.mocks['feedback_heartbeat'].return_value = status(due=True)
        self.run_app()
        self.assertTrue(any(item.key == 'feedback_rating' for item in self.app.radio))

    def open_admin(self):
        self.app.session_state['_feedback_mode'] = 'admin'
        self.app.session_state.role = 'Admin'
        self.run_app()

    def submit(self):
        self.app.button(key='feedback_prompt_submit').click().run()
        self.assertEqual(list(self.app.exception), [])

    def test_before_due_is_silent_and_due_opens_dialog_without_navigation_button(self):
        self.run_app()
        self.assertFalse(any(item.key == 'feedback_rating' for item in self.app.radio))
        self.assertFalse(any(button.key == 'feedback_invitation_open' for button in self.app.button))
        self.mocks['feedback_heartbeat'].assert_called_once_with(access_token='test-token-a')
        self.app.session_state.username = 'bob@example.test'
        self.app.session_state.auth_token = 'test-token-b'
        self.mocks['feedback_heartbeat'].return_value = status(due=True)
        self.app.text_input(key='draft_field').set_value('Giữ nguyên bản nháp').run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(self.app.radio(key='feedback_rating').value, None)
        self.assertEqual(self.app.text_input(key='draft_field').value, 'Giữ nguyên bản nháp')
        self.assertEqual(self.app.session_state.view, 'overview')
        self.assertFalse(any(button.key == 'feedback_invitation_open' for button in self.app.button))
        self.assertEqual(self.mocks['feedback_heartbeat'].call_args.kwargs['access_token'], 'test-token-b')

    def test_no_prompt_or_heartbeat_for_admin_or_anonymous(self):
        self.app.session_state.role = 'Admin'
        self.run_app()
        self.app.session_state.role = 'User'
        self.app.session_state.logged_in = False
        self.run_app()
        self.mocks['feedback_heartbeat'].assert_not_called()
        self.assertEqual(list(self.app.radio), [])

    def test_hidden_tab_does_not_send_usage_and_typing_defers_the_dialog(self):
        self.activity.return_value = {**ACTIVE, 'visible': False}
        self.run_app()
        self.mocks['feedback_heartbeat'].assert_not_called()
        self.activity.return_value = {**ACTIVE, 'quiet': False}
        self.mocks['feedback_heartbeat'].return_value = status(due=True)
        self.run_app()
        self.assertEqual(list(self.app.radio), [])
        self.activity.return_value = ACTIVE
        self.run_app()
        self.assertTrue(any(item.key == 'feedback_rating' for item in self.app.radio))

    def test_protected_form_view_keeps_due_prompt_closed_until_user_leaves(self):
        self.app.session_state.view = 'editor'
        self.mocks['feedback_heartbeat'].return_value = status(due=True)
        self.run_app()
        self.assertEqual(list(self.app.radio), [])
        self.app.session_state.view = 'overview'
        self.run_app()
        self.assertTrue(any(item.key == 'feedback_rating' for item in self.app.radio))

    def test_defer_closes_in_place_and_does_not_reopen_when_cached_server_status_is_due(self):
        self.open_prompt()
        self.app.button(key='feedback_invitation_snooze').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.mocks['snooze_feedback'].assert_called_once_with(access_token='test-token-a')
        self.assertEqual(list(self.app.radio), [])
        self.run_app()
        self.assertEqual(list(self.app.radio), [])
        self.assertEqual(self.app.session_state.view, 'overview')

    def test_failed_snooze_still_suppresses_reopening_in_the_current_session(self):
        self.open_prompt()
        self.mocks['snooze_feedback'].side_effect = api_client.ValuationAPIError('Mất kết nối tạm thời.')
        self.app.button(key='feedback_invitation_snooze').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.run_app()
        self.assertEqual(list(self.app.radio), [])

    def test_prompt_requires_rating_and_retry_keeps_same_request_after_token_rotation(self):
        self.open_prompt()
        self.submit()
        self.mocks['submit_feedback'].assert_not_called()
        self.app.radio(key='feedback_rating').set_value(4)
        self.app.selectbox(key='feedback_category').select('interface')
        self.app.text_area(key='feedback_comment').set_value('Tôi muốn thao tác nhanh hơn.')
        self.mocks['submit_feedback'].side_effect = [api_client.ValuationAPIError('Kết nối gián đoạn.'),
            {'feedback': {'id': 'test'}, 'created': True, 'status': status(can_submit=False)}]
        self.submit()
        self.assertEqual(self.app.text_area(key='feedback_comment').value, 'Tôi muốn thao tác nhanh hơn.')
        self.app.session_state.auth_token = 'refreshed-token-for-same-account'
        self.submit()
        first, second = [call.args[0] for call in self.mocks['submit_feedback'].call_args_list]
        self.assertEqual(first['request_id'], second['request_id'])
        self.assertEqual(str(UUID(first['request_id'])), first['request_id'])
        self.assertEqual(first['rating'], 4)
        self.assertEqual(first['category'], 'interface')
        self.assertNotIn('actor', first)
        self.assertEqual(list(self.app.radio), [])

    def test_heartbeat_outage_is_silent_and_does_not_block_the_page(self):
        self.mocks['feedback_heartbeat'].side_effect = api_client.ValuationAPIError('Dịch vụ tạm thời gián đoạn.')
        self.run_app()
        self.assertEqual(list(self.app.warning), [])
        self.assertEqual(list(self.app.error), [])
        self.assertTrue(any(item.key == 'draft_field' for item in self.app.text_input))

    def test_admin_inbox_renders_user_text_literally_and_marks_reviewed(self):
        self.open_admin()
        self.assertTrue(any(item.value == 'Người gửi: [Click](https://evil.test)' for item in self.app.text))
        self.assertFalse(any('evil.test' in str(item.value) for item in self.app.markdown))
        item = inbox()['items'][0]
        self.app.button(key=f'feedback_mark_{item["id"]}').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.mocks['update_feedback_status'].assert_called_once_with(item['id'], 'reviewed', access_token='test-token-a')
        self.assertTrue(any('Đã cập nhật' in item.value for item in self.app.success))

    def test_admin_filters_request_only_server_filters_and_retry_email(self):
        self.open_admin()
        self.app.selectbox(key='feedback_admin_rating').select(2)
        self.app.selectbox(key='feedback_admin_status').select('new')
        self.app.text_input(key='feedback_admin_query').set_value('giao diện')
        next(button for button in self.app.button if button.label == 'Áp dụng bộ lọc').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(self.mocks['admin_feedback'].call_args.args[0],
                         {'page': 1, 'page_size': 10, 'rating': 2, 'status': 'new', 'query': 'giao diện'})
        item = inbox()['items'][0]
        self.app.button(key=f'feedback_retry_email_{item["id"]}').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.mocks['retry_feedback_email'].assert_called_once_with(item['id'], access_token='test-token-a')

    def test_non_admin_cannot_read_admin_inbox(self):
        self.app.session_state['_feedback_mode'] = 'admin'
        self.run_app()
        self.assertEqual(len(self.app.error), 1)
        self.mocks['admin_feedback'].assert_not_called()

    def test_admin_can_recover_an_abandoned_email_but_not_an_active_lease(self):
        from datetime import datetime, timedelta, timezone
        value = inbox()
        item = value['items'][0]
        item['notification_state'] = 'sending'
        item['notification_updated_at'] = (datetime.now(timezone.utc) - timedelta(minutes=11)).isoformat()
        self.mocks['admin_feedback'].return_value = value
        self.open_admin()
        self.app.button(key=f'feedback_retry_email_{item["id"]}').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.mocks['retry_feedback_email'].assert_called_once_with(item['id'], access_token='test-token-a')
        item['notification_updated_at'] = datetime.now(timezone.utc).isoformat()
        self.app.button(key='feedback_admin_refresh').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertFalse(any(button.key == f'feedback_retry_email_{item["id"]}' for button in self.app.button))


class FeedbackAppIntegrationTests(unittest.TestCase):
    def test_automatic_member_dialog_submits_to_real_authenticated_admin_inbox(self):
        from tests import test_app as app_suite
        from homenest.community import feedback_store

        fixture = app_suite.AppInteractionTests(methodName='runTest')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        with patch.dict('os.environ', {'HOMENEST_GMAIL_ENABLED': 'false'}), \
                patch('homenest.community.feedback_view._activity_state', return_value=ACTIVE), \
                patch('homenest.integrations.api_client.feedback_heartbeat', return_value=status(due=True)):
            fixture.login_as_role('User')
            app = fixture.app
            self.assertFalse(any(button.key == 'nav_feedback' for button in app.button))
            app.radio(key='feedback_rating').set_value(5)
            app.selectbox(key='feedback_category').select('interface')
            app.text_area(key='feedback_comment').set_value('Dễ sử dụng và rõ ràng.')
            app.button(key='feedback_prompt_submit').click().run()
            fixture.assert_no_exception()
            stored = feedback_store.list_feedback()
            self.assertEqual(stored['total'], 1)
            item = stored['items'][0]
            self.assertEqual(item['actor'], 'alice@example.test')
            self.assertEqual(item['rating'], 5)
            self.assertEqual(item['notification_state'], 'disabled')
            self.assertEqual(list(app.radio), [])
            app.button(key='logout').click().run()
            fixture.login_as_role('Admin')
            fixture.navigate('feedback')
            app.button(key=f'feedback_mark_{item["id"]}').click().run()
            fixture.assert_no_exception()
            updated = feedback_store.get_feedback(item['id'])
            self.assertEqual(updated['status'], 'reviewed')
            self.assertEqual(updated['reviewed_by'], 'admin@example.test')


if __name__ == '__main__':
    unittest.main()
