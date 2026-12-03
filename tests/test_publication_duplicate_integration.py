"""Real seller form, durable own-history evidence and explicit admin handling."""

import unittest

from homenest.data import storage
from homenest.publication.service import process_pending_publications
from homenest.publication.visibility import is_public_listing
from tests import test_app as app_suite


class DuplicateSubmissionIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = app_suite.AppInteractionTests(methodName='runTest')
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.app = self.fixture.app
        self.fixture.login('alice')

    def submit_apartment(self, title, *, unit='A1203'):
        self.fixture.navigate('editor')
        prefix = self.fixture.prefix()
        self.app.text_input(key=f'{prefix}_title').set_value(title)
        self.app.selectbox(key=f'{prefix}_type').select('Căn hộ')
        self.app.selectbox(key=f'{prefix}_status').select('Cho thuê')
        self.app.selectbox(key=f'{prefix}_price_unit').set_value('đồng')
        self.app.number_input(key=f'{prefix}_price').set_value(20_000_000)
        self.app.number_input(key=f'{prefix}_area').set_value(80.0)
        self.app.text_input(key=f'{prefix}_contact').set_value('0912345678')
        self.app.text_area(key=f'{prefix}_description').set_value('Căn hộ minh họa dùng để kiểm tra lịch sử đăng lại của chính người dùng.')
        self.fixture.fill_editor_address()
        self.app.text_input(key=f'{prefix}_apartment_number').set_value(unit)
        self.app.button(key='submit_editor').click().run()
        self.fixture.assert_no_exception()
        self.assertEqual(self.app.session_state.view, 'detail')
        return storage.load_properties()[-1]

    def record(self, identifier):
        return next(item for item in storage.load_properties() if item['id'] == identifier)

    def test_own_repost_routes_to_admin_and_requires_separate_duplicate_acknowledgment(self):
        original = self.submit_apartment('Bài đăng căn hộ đầu tiên')
        repost = self.submit_apartment('Tiêu đề mới của căn hộ đăng lại')
        self.assertNotEqual(original['property_uid'], repost['property_uid'])
        self.assertFalse(is_public_listing(repost))
        self.assertEqual(process_pending_publications(limit=5), 2)
        self.assertEqual(self.record(original['id'])['duplicate_review']['status'], 'clear')
        reviewed = self.record(repost['id'])
        self.assertEqual(reviewed['duplicate_review']['status'], 'needs_admin_review')
        self.assertEqual(reviewed['duplicate_review']['matches'][0]['property_uid'], original['property_uid'])
        self.assertFalse(is_public_listing(reviewed))

        self.app.button(key='logout').click().run()
        self.fixture.login('admin')
        self.fixture.navigate('price_review')
        next(button for button in self.app.button
             if button.key and button.key.startswith('publication_open_')).click().run()
        self.app.selectbox(key='publication_pending_id').select(repost['id']).run()
        self.app.text_area(key='publication_decision_reason').set_value('Đã đối chiếu bài gốc và xác nhận có căn cứ hợp lệ cho lần đăng lại.')
        self.app.checkbox(key='publication_decision_confirmed').check().run()
        self.assertTrue(self.app.button(key='publication_approve').disabled)
        self.assertFalse(self.app.checkbox(key='publication_duplicate_confirmed').value)
        self.app.checkbox(key='publication_duplicate_confirmed').check().run()
        self.assertFalse(self.app.button(key='publication_approve').disabled)
        self.app.button(key='publication_approve').click().run()
        self.fixture.assert_no_exception()
        approved = self.record(repost['id'])
        self.assertTrue(is_public_listing(approved))
        self.assertEqual(approved['admin_price_decision']['actor'], 'admin@example.test')
        self.assertTrue(approved['admin_price_decision']['duplicate_confirmed'])

    def test_deleting_original_then_reposting_with_reused_numeric_id_still_matches_history(self):
        original = self.submit_apartment('Bài gốc được lưu trước khi xóa')
        self.fixture.navigate('mine')
        self.app.selectbox(key='manage_selected').select(original['id']).run()
        self.app.button(key='manage_delete').click().run()
        # Match the browser dialog's fragment rerun without losing its opener.
        self.app.button(key='manage_delete').click()
        self.app.button(key='confirm_delete').click().run()
        self.fixture.assert_no_exception()
        self.assertFalse(any(item['id'] == original['id'] for item in storage.load_properties()))
        repost = self.submit_apartment('Bài đăng lại sau khi đã xóa bản gốc')
        self.assertEqual(repost['id'], original['id'])
        self.assertNotEqual(repost['property_uid'], original['property_uid'])
        self.assertEqual(process_pending_publications(), 1)
        duplicate = self.record(repost['id'])['duplicate_review']
        self.assertEqual(duplicate['status'], 'needs_admin_review')
        self.assertEqual(duplicate['matches'][0]['snapshot']['title'], original['title'])
        self.assertEqual(duplicate['matches'][0]['property_uid'], original['property_uid'])

    def test_different_apartments_in_same_building_are_not_duplicate_posts(self):
        first = self.submit_apartment('Căn hộ A1203', unit='A1203')
        second = self.submit_apartment('Căn hộ A1204', unit='A1204')
        self.assertEqual(process_pending_publications(limit=5), 2)
        for identifier in (first['id'], second['id']):
            with self.subTest(identifier=identifier):
                result = self.record(identifier)
                self.assertEqual(result['duplicate_review']['status'], 'clear')
                self.assertEqual(result['duplicate_review']['candidate_count'], 0)
                self.assertFalse(is_public_listing(result))

    def test_editing_existing_listing_keeps_identity_and_is_not_a_new_duplicate(self):
        original = self.submit_apartment('Bài đăng chỉnh sửa thông thường')
        self.assertEqual(process_pending_publications(), 1)
        self.app.button(key='detail_edit').click().run()
        prefix = self.fixture.prefix()
        self.app.text_input(key=f'{prefix}_title').set_value('Nội dung được cập nhật trong cùng bài đăng')
        self.app.selectbox(key=f'{prefix}_price_unit').set_value('đồng')
        self.app.number_input(key=f'{prefix}_price').set_value(22_000_000)
        self.app.button(key='submit_editor').click().run()
        self.fixture.assert_no_exception()
        edited = self.record(original['id'])
        self.assertEqual(edited['property_uid'], original['property_uid'])
        self.assertEqual(process_pending_publications(), 1)
        reviewed = self.record(original['id'])
        self.assertEqual(reviewed['duplicate_review']['status'], 'clear')
        self.assertEqual(reviewed['duplicate_review']['candidate_count'], 0)
        self.assertEqual(reviewed['price'], 22_000_000)


if __name__ == '__main__':
    unittest.main()
