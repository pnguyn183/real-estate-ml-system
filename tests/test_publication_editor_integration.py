"""Simple editor -> durable agent -> admin approval -> public visibility."""

import unittest
from unittest.mock import patch

from homenest.data import storage
from homenest.publication.reference_store import PublicationReferenceStore
from homenest.publication.service import process_pending_publications
from homenest.publication.visibility import is_public_listing
from tests import test_app as app_suite
from tests.test_publication_reference_store import government


class PublicationEditorIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = app_suite.AppInteractionTests(methodName='runTest')
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.app = self.fixture.app
        self.references = PublicationReferenceStore()

    def fill(self, *, price=1_000_000_000, kind='Đất nền', status='Bán'):
        self.fixture.login('alice')
        self.fixture.navigate('editor')
        prefix = self.fixture.prefix()
        self.app.text_input(key=f'{prefix}_title').set_value('Tin kiểm tra quy trình duyệt bài đăng')
        self.app.text_input(key=f'{prefix}_contact').set_value('0912345678')
        self.app.text_area(key=f'{prefix}_description').set_value('Căn bán hoặc cho thuê với địa chỉ do người đăng cung cấp.')
        self.app.selectbox(key=f'{prefix}_type').select(kind)
        self.app.selectbox(key=f'{prefix}_status').select(status)
        self.app.selectbox(key=f'{prefix}_price_unit').set_value('đồng')
        self.app.number_input(key=f'{prefix}_price').set_value(price)
        self.app.number_input(key=f'{prefix}_area').set_value(100.0)
        self.fixture.fill_editor_address()
        return prefix

    def submit(self):
        self.app.button(key='submit_editor').click().run()
        self.fixture.assert_no_exception()
        return storage.load_properties()[-1]

    def seed_reference(self):
        self.references.import_rows([government(province='Hà Nội', ward='Phường Ba Đình',
            street='Phan Đình Phùng')], actor='admin@example.test', verify_sources=True)

    def login_as(self, username):
        self.app.button(key='logout').click().run()
        self.fixture.login(username)

    def decide_as_admin(self, *, approve=True):
        self.login_as('admin')
        self.fixture.navigate('price_review')
        next(button for button in self.app.button
             if button.key and button.key.startswith('publication_open_')).click().run()
        self.app.text_area(key='publication_decision_reason').set_value('Đã đối chiếu hồ sơ và kiểm tra vị trí thực tế của căn này.')
        self.app.checkbox(key='publication_decision_confirmed').check().run()
        self.app.button(key='publication_approve' if approve else 'publication_reject').click().run()
        self.fixture.assert_no_exception()
        return storage.load_properties()[-1]

    def test_simple_form_has_cascading_address_and_map_without_technical_price_inputs(self):
        prefix = self.fill(kind='Căn hộ')
        self.assertFalse(any('_pub_' in str(item.key) for item in self.app.selectbox))
        self.assertFalse(any(item.label in {'Vị trí chi tiết để đối chiếu tin và giá',
                                          'Đơn giá và điều kiện vị trí để rà soát'} for item in self.app.expander))
        self.assertNotIn(f'{prefix}_latitude', {item.key for item in self.app.text_input})
        self.assertEqual(self.app.selectbox(key=f'{prefix}_province').value, '01')
        self.assertEqual(self.app.selectbox(key=f'{prefix}_ward').value, '00004')
        self.assertIn(f'{prefix}_apartment_number', {item.key for item in self.app.text_input})
        self.assertTrue(any('homenest-map-config' in item.proto.srcdoc for item in self.app.get('iframe')))
        title = self.app.text_input(key=f'{prefix}_title').value
        self.app.selectbox(key=f'{prefix}_province').select('79').run()
        self.assertIsNone(self.app.selectbox(key=f'{prefix}_ward').value)
        self.assertNotIn('Phường Ba Đình', self.app.selectbox(key=f'{prefix}_ward').options)
        self.assertEqual(self.app.text_input(key=f'{prefix}_title').value, title)

    def test_submit_never_geocodes_and_inlier_stays_private_after_completed_agent(self):
        self.seed_reference()
        self.fill(price=1_100_000_000)
        with patch('homenest.listings.listing_address_view.geocode_address') as geocode:
            record = self.submit()
        geocode.assert_not_called()
        self.assertFalse(is_public_listing(record))
        self.assertEqual(record['publication_review_job']['status'], 'queued')
        self.assertEqual(record['house_number'], '12')
        self.assertEqual(record['ward_code'], '00004')
        self.assertFalse(any(item.key == 'hn-publication-price-report' for item in self.app.get('container')))
        self.assertEqual(process_pending_publications(), 1)
        reviewed = storage.load_properties()[-1]
        self.assertFalse(is_public_listing(reviewed))
        self.assertEqual(reviewed['publication_review_job']['status'], 'completed')
        self.assertEqual(reviewed['pricing_review']['unit_price_vnd_m2'], 11_000_000)
        self.assertEqual(reviewed['pricing_review']['government_candidate_count'], 1)
        self.assertTrue(reviewed['pricing_review']['verification_needed'])

    def test_government_difference_is_saved_without_market_outlier_and_admin_decides(self):
        self.seed_reference()
        self.fill(price=2_000_000_000)
        queued = self.submit()
        self.assertEqual(self.app.session_state.view, 'detail')
        self.assertFalse(is_public_listing(queued))
        self.assertEqual(process_pending_publications(), 1)
        report = storage.load_properties()[-1]['pricing_review']
        self.assertEqual(report['recommendation'], 'insufficient_data')
        self.assertTrue(report['advisory_only'])
        approved = self.decide_as_admin()
        self.assertTrue(is_public_listing(approved))
        self.assertEqual(approved['admin_price_decision']['actor'], 'admin@example.test')
        self.assertEqual(approved['pricing_review']['recommendation'], 'insufficient_data')
        self.assertEqual(len(approved['publication_history']), 1)

    def test_rental_missing_reference_is_private_and_admin_can_reject(self):
        prefix = self.fill(kind='Căn hộ', status='Cho thuê', price=20_000_000)
        self.app.text_input(key=f'{prefix}_apartment_number').set_value('A1203')
        queued = self.submit()
        self.assertEqual(queued['unit_number'], 'A1203')
        self.assertEqual(queued['rental_period'], 'month')
        self.assertEqual(process_pending_publications(), 1)
        report = storage.load_properties()[-1]['pricing_review']
        self.assertEqual(report['unit_price_vnd_m2'], 200_000)
        self.assertEqual(report['price_basis']['price_period'], 'month')
        rejected = self.decide_as_admin(approve=False)
        self.assertFalse(is_public_listing(rejected))
        self.assertEqual(rejected['publication_status'], 'price_rejected')

    def test_pending_is_hidden_from_other_users_until_admin_approval(self):
        self.fill()
        queued = self.submit()
        self.login_as('bob')
        self.app.session_state.view = 'detail'
        self.app.session_state.selected_id = queued['id']
        self.app.query_params['view'] = 'detail'
        self.app.query_params['id'] = str(queued['id'])
        self.app.session_state._route_initialized = False
        self.app.run()
        self.fixture.assert_no_exception()
        self.assertFalse(any(item.value == queued['title'] for item in self.app.title))
        self.fixture.navigate('explore')
        self.app.text_input(key='search_query').set_value(queued['title']).run()
        self.assertFalse(any(item.value == queued['title'] for item in self.app.subheader))
        process_pending_publications()
        self.assertTrue(is_public_listing(self.decide_as_admin()))

    def test_resubmission_clears_approval_and_replaces_imported_aliases(self):
        self.fill()
        self.submit()
        process_pending_publications()
        approved = self.decide_as_admin()
        records = storage.load_properties()
        records[-1].update(price_vnd=approved['price'], area_m2=approved['area'], property_type=approved['type'])
        storage.save_properties(records)
        self.fixture.navigate('listings')
        self.app.selectbox(key='manage_selected').select(approved['id']).run()
        self.app.button(key='manage_edit').click().run()
        prefix = self.fixture.prefix()
        self.app.selectbox(key=f'{prefix}_price_unit').set_value('đồng')
        self.app.number_input(key=f'{prefix}_price').set_value(1_300_000_000)
        updated = self.submit()
        self.assertEqual(updated['price'], 1_300_000_000)
        self.assertNotIn('price_vnd', updated)
        self.assertNotIn('admin_price_decision', updated)
        self.assertNotIn('published_at', updated)
        self.assertFalse(is_public_listing(updated))
        self.assertEqual(updated['publication_review_job']['status'], 'queued')

    def test_agent_result_does_not_cause_false_editor_content_conflict(self):
        self.fill()
        original = self.submit()
        self.app.button(key='detail_edit').click().run()
        prefix = self.fixture.prefix()
        self.app.text_input(key=f'{prefix}_title').set_value('Nội dung đã sửa trong khi Agent rà soát')
        process_pending_publications()
        updated = self.submit()
        self.assertEqual(updated['id'], original['id'])
        self.assertEqual(updated['title'], 'Nội dung đã sửa trong khi Agent rà soát')
        self.assertEqual(updated['publication_review_job']['status'], 'queued')


if __name__ == '__main__':
    unittest.main()
