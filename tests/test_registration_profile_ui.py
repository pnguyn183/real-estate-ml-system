"""Signup profile fields stay usable throughout account and admin workflows."""

from copy import deepcopy
import unittest
from unittest.mock import patch

from homenest.integrations import api_client
from homenest.data import storage
from tests import test_app as app_suite
from tests.test_account_settings_ui import picture_upload


class RegistrationProfileUITests(unittest.TestCase):
    def setUp(self):
        self.fixture = app_suite.AppInteractionTests(methodName='runTest')
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.app = self.fixture.app
        self.email = 'signup-profile@example.test'
        self.password = 'Profile-Signup-Password-123'
        pending = api_client.register_account(self.email, 'Nguyễn Minh Anh', self.password,
                                    phone='0912345678', city='Thành phố Hồ Chí Minh',
                                    purpose='buy', bio='Tôi đang tìm một căn hộ cho gia đình.')
        code = self.fixture.registration_sender.call_args.args[1]
        api_client.verify_registration(pending['challenge_id'], code)
        self.fixture.accounts['signup'] = (self.email, 'Nguyễn Minh Anh', self.password, 'User')

    def assert_clean(self):
        self.fixture.assert_no_exception()
        self.assertEqual(list(self.app.error), [])

    def open_settings(self, username='signup'):
        self.fixture.login(username)
        self.app.button(key='header_account_settings').click().run()
        self.assert_clean()

    def test_new_user_can_view_edit_and_preserve_signup_fields_when_saving_preferences_and_images(self):
        self.open_settings()
        self.assertEqual(self.app.text_input(key='account_city').value, 'Thành phố Hồ Chí Minh')
        self.assertEqual(self.app.selectbox(key='account_purpose').value, 'buy')
        self.app.text_input(key='account_city').set_value('  Đà Nẵng  ')
        self.app.selectbox(key='account_purpose').select('rent')
        self.app.button(key='account_save_profile').click().run()
        self.assert_clean()
        profile = storage.load_users()[self.email]
        self.assertEqual((profile['city'], profile['purpose']), ('Đà Nẵng', 'rent'))
        remote = api_client.get_account_settings(self.app.session_state.auth_token)['profile']
        self.assertEqual((remote['city'], remote['purpose']), ('Đà Nẵng', 'rent'))

        self.app.selectbox(key='account_page_size').select(18)
        self.app.button(key='account_save_preferences').click().run()
        self.assert_clean()
        profile = storage.load_users()[self.email]
        self.assertEqual((profile['city'], profile['purpose'], profile['page_size']), ('Đà Nẵng', 'rent', 18))
        uploads = {'account_avatar_upload': picture_upload(), 'account_cover_upload': None}
        with patch('streamlit.file_uploader', side_effect=lambda *args, **kwargs: uploads[kwargs['key']]):
            self.app.button(key='account_save_images').click().run()
        self.assert_clean()
        profile = storage.load_users()[self.email]
        self.assertTrue(profile['avatar_image'])
        self.assertEqual((profile['city'], profile['purpose']), ('Đà Nẵng', 'rent'))

    def test_legacy_user_can_leave_optional_fields_blank_and_save_other_settings(self):
        self.open_settings('alice')
        self.assertEqual(self.app.text_input(key='account_city').value, '')
        self.assertEqual(self.app.selectbox(key='account_purpose').value, '')
        self.app.button(key='account_save_profile').click().run()
        self.assert_clean()
        profile = storage.load_users()[self.fixture.accounts['alice'][0]]
        self.assertEqual((profile['city'], profile['purpose']), ('', ''))
        self.app.selectbox(key='account_page_size').select(18)
        self.app.button(key='account_save_preferences').click().run()
        self.assert_clean()

    def test_admin_reads_city_and_purpose_as_plain_text_without_editing_them(self):
        self.fixture.login_as_role('Admin')
        self.fixture.navigate('accounts')
        self.app.selectbox(key='account_selected').select(self.email).run()
        self.assert_clean()
        visible = '\n'.join(item.value for item in self.app.text)
        self.assertIn('Tỉnh/thành phố: Thành phố Hồ Chí Minh', visible)
        self.assertIn('Nhu cầu sử dụng: Mua bất động sản', visible)
        self.app.text_input(key='admin_account_name').set_value('Nguyễn Minh Anh Updated')
        self.app.button(key='account_update_submit').click().run()
        self.assert_clean()
        profile = storage.load_users()[self.email]
        self.assertEqual((profile['city'], profile['purpose']), ('Thành phố Hồ Chí Minh', 'buy'))

    def test_api_preserves_omitted_fields_and_rejects_invalid_nonempty_fields(self):
        self.open_settings()
        token = self.app.session_state.auth_token
        settings = api_client.get_account_settings(token)['profile']
        payload = {key: value for key, value in settings.items()
                   if key not in {'city', 'purpose', 'avatar_image', 'cover_image'}}
        api_client.update_account_settings({**payload, 'page_size': 18}, token)
        profile = storage.load_users()[self.email]
        self.assertEqual((profile['city'], profile['purpose']), ('Thành phố Hồ Chí Minh', 'buy'))
        original = deepcopy(storage.load_users())
        for extra in ({'city': 'A'}, {'city': ['Hà Nội']}, {'purpose': 'Admin'}, {'purpose': None}):
            with self.subTest(extra=extra), self.assertRaises(api_client.ValuationAPIError):
                api_client.update_account_settings({**payload, **extra}, token)
        self.assertEqual(storage.load_users(), original)


if __name__ == '__main__':
    unittest.main()
