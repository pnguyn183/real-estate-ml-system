"""A due invitation reaches the real API and administrator inbox end to end."""

from datetime import datetime, timedelta, timezone
import os
import unittest
from unittest.mock import patch

from homenest.community import feedback_store
from homenest.community import feedback_view
from homenest.data import storage
from tests import test_app as app_suite


class FeedbackIntegrationTests(unittest.TestCase):
    def setUp(self):
        disabled_mail = patch.dict(os.environ, {'HOMENEST_GMAIL_ENABLED': 'false'})
        disabled_mail.start()
        self.addCleanup(disabled_mail.stop)
        self.fixture = app_suite.AppInteractionTests(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.app = self.fixture.app
        activity = patch.object(feedback_view, '_activity_state', return_value={
            'visible': True, 'quiet': True, 'dialog_open': False})
        activity.start()
        self.addCleanup(activity.stop)

    def test_due_member_rating_is_saved_and_admin_can_read_and_review_it(self):
        email = self.fixture.accounts['alice'][0]
        start = datetime.now(timezone.utc) - timedelta(minutes=3)
        for tick in range(13):
            feedback_store.heartbeat_feedback(email, now=start + timedelta(seconds=15 * tick))
        self.fixture.login_as_role('User')
        self.fixture.assert_no_exception()
        self.assertFalse(any(button.key == 'nav_feedback' for button in self.app.button))
        self.app.radio(key='feedback_rating').set_value(2)
        self.app.selectbox(key='feedback_category').select('performance')
        self.app.text_area(key='feedback_comment').set_value('Trang tải hơi chậm khi xem nhiều tin đăng.')
        self.app.button(key='feedback_prompt_submit').click().run()
        self.fixture.assert_no_exception()
        self.assertTrue(any('Đánh giá đã được lưu' in item.value for item in self.app.toast))
        saved = feedback_store.list_feedback()['items'][0]
        self.assertEqual(saved['actor'], email)
        self.assertEqual(saved['rating'], 2)
        self.assertEqual(saved['notification_state'], 'disabled')
        self.app.button(key='logout').click().run()
        self.fixture.open_login()
        self.fixture.login_as_role('Admin')
        self.fixture.navigate('feedback')
        self.fixture.assert_no_exception()
        self.assertTrue(any(item.value == saved['comment'] for item in self.app.text))
        self.app.button(key=f'feedback_mark_{saved["id"]}').click().run()
        self.fixture.assert_no_exception()
        self.assertEqual(feedback_store.get_feedback(saved['id'])['status'], 'reviewed')
        self.assertEqual(feedback_store.get_feedback(saved['id'])['reviewed_by'], self.fixture.accounts['admin'][0])

    def test_signup_cannot_create_credentials_with_an_incomplete_profile(self):
        self.app.button(key='show_register').click().run()
        for key, value in {'register_full_name': 'Người dùng mới', 'register_email': 'new@example.test',
                           'register_password': 'New-Password-123', 'register_password_confirm': 'New-Password-123'}.items():
            self.app.text_input(key=key).set_value(value)
        self.app.button(key='register_submit').click().run()
        self.fixture.assert_no_exception()
        self.assertFalse(self.app.session_state.logged_in)
        self.assertIsNone(self.fixture.auth_store.get_user('new@example.test'))
        self.assertNotIn('new@example.test', storage.load_users())
        self.assertTrue(any('Số điện thoại' in item.value for item in self.app.error))


if __name__ == '__main__':
    unittest.main()
