"""Real Streamlit/API/editor flow using the existing disposable test harness."""
from datetime import datetime, timezone
from copy import deepcopy
import unittest
from unittest.mock import patch

import requests
from homenest.data import storage
from tests import test_customer_portal_ui as portal_ui
from homenest.listings.listing_address import address_catalog_metadata, compose_address


class UserValuationUITests(unittest.TestCase):
    def setUp(self):
        self.fixture = portal_ui.CustomerPortalUITests(methodName='runTest')
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.app = self.fixture.app
        now = datetime.now(timezone.utc).isoformat()
        base = deepcopy(storage.load_properties()[0])
        base.update(type='Nhà phố', status='Bán', area=100.0, province='Thành phố Hồ Chí Minh',
                    province_code='79', ward='Phường Tân Định', ward_code='26737',
                    publication_status='published', address_catalog_version=address_catalog_metadata()['dataset_version'],
                    address_resolution_status='catalog_verified', address_resolution_method='catalog_code',
                    street='Đường thử nghiệm')
        records = []
        for i in (1, 2, 3):
            row = dict(base, id=i, property_uid=f'ui-independent-{i}',
                       title=f'Tài sản kiểm thử riêng {i}', price=i*1_000_000_000,
                       created_at=now, updated_at=now, house_number=str(i))
            canonical_address = compose_address(row)
            row.update(address=canonical_address, canonical_address=canonical_address, location=canonical_address)
            records.append(row)
        storage.save_properties(records)

    def open_default(self):
        self.app.button(key='nav_valuation').click().run()
        self.fixture.clean()
        self.assertEqual(self.app.segmented_control(key='cp_valuation_tool').value, 'Định giá và lưu')
        # Comparables from real listings are the default; ML is a reference option (03/12/2026).
        self.assertEqual(self.app.selectbox(key='cp_value_mode').value, 'micro')
        self.assertEqual(self.app.selectbox(key='cp_value_mode').options[-1], 'Model ML xuất ngày 20/11/2026 (tham khảo)')

    def enter_subject(self):
        self.app.selectbox(key='cp_value_type').select('Nhà phố').run()
        self.app.selectbox(key='cp_value_province_code').select('79').run()
        self.app.selectbox(key='cp_value_ward_code').select('26737').run()
        self.app.text_input(key='cp_value_street').set_value('Đường thử nghiệm')
        self.app.text_input(key='cp_value_house_number').set_value('99')
        self.app.text_input(key='cp_value_title').set_value('Nhà cần định giá')
        self.app.number_input(key='cp_value_area').set_value(100.0)
        self.app.selectbox(key='cp_value_feature_access_type').select('alley')
        self.app.number_input(key='cp_value_feature_alley_width_m').set_value(3.5)

    def estimate(self):
        self.app.button(key='cp_value_estimate').click().run()
        self.fixture.clean()

    def test_home_opens_independent_default_and_invalid_area_is_readable(self):
        self.app.button(key='home_price_guide').click().run()
        self.fixture.clean()
        self.assertEqual(self.app.session_state.view, 'valuation')
        self.assertEqual(self.app.segmented_control(key='cp_valuation_tool').value, 'Định giá và lưu')
        self.app.button(key='cp_value_estimate').click().run()
        self.fixture.fixture.assert_no_exception()
        self.assertTrue(any('Diện tích' in error.value for error in self.app.error))
        self.assertNotIn('cp_value_sell', {row.key for row in self.app.button})

    def test_estimate_handoff_and_submit_stays_pending_admin_review(self):
        self.open_default()
        self.enter_subject()
        before = deepcopy(storage.load_properties())
        self.estimate()
        preview = self.app.session_state._cp_valuation_preview
        self.assertEqual(preview['result']['price'], 2_000_000_000)
        self.assertEqual(storage.load_properties(), before)
        self.assertTrue(any('2,00 tỷ đồng' == row.value for row in self.app.metric))
        self.assertTrue(any('Chưa có dữ liệu giá đất Nhà nước đã xác minh' in row.value for row in self.app.info))
        self.app.button(key='cp_value_sell').click().run()
        self.fixture.clean()
        self.assertEqual(self.app.session_state.view, 'editor')
        prefix = self.fixture.fixture.prefix()
        self.assertEqual(self.app.text_input(key=prefix+'_title').value, 'Nhà cần định giá')
        self.assertEqual(self.app.number_input(key=prefix+'_area').value, 100)
        self.assertEqual(self.app.number_input(key=prefix+'_price').value, 0)
        self.assertEqual(self.app.selectbox(key=prefix+'_province').value, '79')
        self.assertEqual(self.app.selectbox(key=prefix+'_ward').value, '26737')
        self.assertEqual(self.app.text_input(key=prefix+'_house_number').value, '99')
        self.assertEqual(self.app.selectbox(key=prefix+'_context_access_type').value, 'alley')
        self.assertEqual(self.app.number_input(key=prefix+'_context_alley_width_m').value, 3.5)
        self.assertEqual(storage.load_properties(), before)
        self.app.selectbox(key=prefix+'_price_unit').set_value('đồng')
        self.app.number_input(key=prefix+'_price').set_value(2_300_000_000)
        self.app.text_input(key=prefix+'_contact').set_value('0900000000')
        self.app.text_area(key=prefix+'_description').set_value('Mô tả tài sản của chủ sở hữu để gửi Admin kiểm duyệt.')
        self.app.button(key='submit_editor').click().run()
        self.fixture.clean()
        added = next(row for row in storage.load_properties() if row['id'] == 4)
        self.assertEqual(added['price'], 2_300_000_000)
        self.assertEqual(added['user_id'], 'alice@example.test')
        self.assertEqual(added['publication_status'], 'pending_price_review')
        from homenest.publication.visibility import is_public_listing
        self.assertFalse(is_public_listing(added))

    def test_api_unavailable_removes_previous_result_without_traceback(self):
        self.open_default()
        self.enter_subject()
        self.estimate()
        with patch('homenest.integrations.api_client.requests.post', side_effect=requests.ConnectionError('SECRET-URL')):
            self.app.button(key='cp_value_estimate').click().run()
        self.fixture.fixture.assert_no_exception()
        self.assertTrue(any('Không kết nối được dịch vụ HomeNest' in row.value for row in self.app.error))
        self.assertNotIn('cp_value_sell', {row.key for row in self.app.button})
        self.assertFalse(any('SECRET-URL' in row.value for row in self.app.error))

    def test_province_change_resets_ward_and_switching_type_omits_stale_features(self):
        self.open_default()
        self.enter_subject()
        self.app.selectbox(key='cp_value_province_code').select('01').run()
        self.assertIsNone(self.app.selectbox(key='cp_value_ward_code').value)
        self.app.selectbox(key='cp_value_type').select('Căn hộ').run()
        self.assertNotIn('cp_value_feature_access_type', {row.key for row in self.app.selectbox})
        self.assertIn('cp_value_feature_floor', {row.key for row in self.app.number_input})

    def test_malformed_api_response_does_not_render_a_result_or_traceback(self):
        self.open_default()
        self.enter_subject()
        with patch('homenest.portal.valuation_view.client.post', return_value={'preview': {'result': {}}}):
            self.app.button(key='cp_value_estimate').click().run()
        self.fixture.fixture.assert_no_exception()
        self.assertTrue(any('chưa đủ dữ liệu' in row.value for row in self.app.error))
        self.assertNotIn('cp_value_sell', {row.key for row in self.app.button})

    def test_demo_rental_preview_shows_demo_warning_and_monthly_units(self):
        self.open_default()
        self.enter_subject()
        self.app.selectbox(key='cp_value_transaction').select('Cho thuê').run()
        self.app.selectbox(key='cp_value_period').select('month').run()
        preview = {
            'id': 'demo-preview-id', 'mode': 'micro',
            'subject': {'type': 'Nhà phố', 'area': 100, 'location': 'Phường Tân Định, Thành phố Hồ Chí Minh',
                        'province': 'Thành phố Hồ Chí Minh', 'ward': 'Phường Tân Định',
                        'status': 'Cho thuê', 'transaction': 'rent', 'rental_period': 'month'},
            'result': {'status': 'baseline_fallback', 'method': 'demo-area-median-v1',
                       'price': 11_000_000, 'unit_price_vnd_m2': 110_000, 'low': 9_000_000,
                       'high': 12_000_000, 'sample_count': 3, 'input_count': 40,
                       'candidate_count': 3, 'comparison_scope': 'Cùng khu vực chính xác',
                       'data_mode': 'demo', 'disclaimer': 'DỮ LIỆU DEMO – KẾT QUẢ MÔ PHỎNG.',
                       'generated_at': datetime.now(timezone.utc).isoformat(),
                       'samples': [], 'sources': [], 'features': {}, 'model': {'used': False}},
            'government_land': {'status': 'not_available_in_demo'},
            'data_mode': 'demo', 'demo_mode': True,
            'demo_disclaimer': 'DỮ LIỆU DEMO – KẾT QUẢ MÔ PHỎNG.',
        }
        with patch('homenest.portal.valuation_view.client.post', return_value={'preview': preview}):
            self.estimate()
        self.fixture.fixture.assert_no_exception()
        self.assertTrue(any('DỮ LIỆU DEMO' in row.value for row in self.app.warning))
        labels = {row.label for row in self.app.metric}
        self.assertIn('Giá thuê tham khảo / tháng', labels)
        self.assertIn('Đơn giá thuê tham khảo / m² / tháng', labels)

    def test_reset_and_fresh_editor_do_not_reuse_valuation_draft(self):
        self.open_default()
        self.enter_subject()
        self.estimate()
        self.app.button(key='cp_value_sell').click().run()
        self.fixture.clean()
        self.app.button(key='reset_editor').click().run()
        self.fixture.clean()
        prefix = self.fixture.fixture.prefix()
        self.assertEqual(self.app.text_input(key=prefix+'_title').value, '')
        self.assertEqual(self.app.number_input(key=prefix+'_area').value, 0)
