"""Streamlit customer flows against the real API using the existing isolated harness."""
from copy import deepcopy
from uuid import uuid4
import unittest
from unittest.mock import patch

from homenest.data import storage
from tests import test_app as app_suite


class CustomerPortalUITests(unittest.TestCase):
    def setUp(self):
        self.fixture = app_suite.AppInteractionTests(methodName='runTest')
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.app = self.fixture.app
        import api
        import requests
        from fastapi.testclient import TestClient
        client = TestClient(api.app)
        self.addCleanup(client.close)
        def remove(url, **kwargs):
            result = client.delete('/' + url.split('/', 3)[3], headers=kwargs.get('headers', {}))
            response = requests.Response()
            response.status_code, response._content = result.status_code, result.content
            response.headers = dict(result.headers)
            response.url = url
            response.request = requests.Request('DELETE', url).prepare()
            return response
        transport = patch('homenest.integrations.api_client.requests.delete', side_effect=remove)
        transport.start()
        self.addCleanup(transport.stop)
        # Use clearly distinct fixtures so built-in demonstration exclusions do not hide them.
        records = deepcopy(self.fixture.records)
        for row in records:
            row['title'] = 'Customer integration ' + str(row['id'])
        storage.save_properties(records)
        self.fixture.login('alice')

    def clean(self):
        self.fixture.assert_no_exception()
        self.assertFalse(list(self.app.error), [row.value for row in self.app.error])

    def go(self, view):
        self.fixture.navigate(view)
        if view == 'valuation':
            self.app.segmented_control(key='cp_valuation_tool').set_value('Định giá và lưu').run()
        self.clean()

    def test_dashboard_navigation_comparison_and_property_privacy(self):
        self.clean()
        keys = {row.key for row in self.app.sidebar.button}
        self.assertTrue({'nav_comparison', 'nav_valuation_history', 'nav_saved_searches', 'nav_notifications', 'nav_contact'} <= keys)
        self.go('explore')
        self.app.button(key='search_compare_1').click().run()
        self.app.button(key='search_compare_2').click().run()
        self.go('comparison')
        self.assertEqual(self.app.session_state._customer_compare_ids, [1,2])
        self.app.button(key='cp_compare_remove_1').click().run()
        self.assertEqual(self.app.session_state._customer_compare_ids, [2])
        self.app.button(key='cp_compare_detail_2').click().run()
        self.clean()
        self.assertEqual(self.app.session_state.view, 'detail')
        self.assertIn('cp_detail_contact', {row.key for row in self.app.button})
        self.assertFalse(any('pricing_review' in row.value for row in self.app.text))

    def test_save_valuation_history_revalue_and_delete_confirmation(self):
        self.go('valuation')
        # This regression exercises the existing comparable/history path.
        # Actual ML -> history is covered by test_export_ml_integration.
        self.app.selectbox(key='cp_value_mode').select('micro').run()
        self.app.text_input(key='cp_value_title').set_value('Tài sản riêng đã lưu')
        self.app.text_input(key='cp_value_location').set_value(self.fixture.records[0]['location'])
        self.app.selectbox(key='cp_value_type').select(self.fixture.records[0]['type'])
        self.app.number_input(key='cp_value_area').set_value(80.0)
        self.app.button(key='cp_value_estimate').click().run()
        self.clean()
        self.app.button(key='cp_value_save').click().run()
        self.clean()
        self.go('valuation_history')
        self.assertTrue(self.app.button(key='cp_history_delete').disabled)
        self.assertTrue(any('Tài sản riêng đã lưu' in row.value for row in self.app.text))
        self.app.button(key='cp_history_revalue').click().run()
        self.clean()
        self.assertEqual(self.app.number_input(key='cp_value_area').value, 80.0)
        self.go('valuation_history')
        self.app.checkbox(key='cp_history_confirm_' + self.app.selectbox(key='cp_history_selected').value).check().run()
        self.app.button(key='cp_history_delete').click().run()
        self.clean()
        self.assertTrue(any('Chưa có kết quả' in row.value for row in self.app.info))

    def test_saved_search_reopen_and_new_listing_notification(self):
        self.go('explore')
        self.app.selectbox(key='cp_search_transaction').select('sale').run()
        self.app.text_input(key='cp_search_name').set_value('Nhà bán quan tâm')
        self.app.button(key='cp_search_save').click().run()
        self.clean()
        self.go('saved_searches')
        run = next(row for row in self.app.button if str(row.key).startswith('cp_run_'))
        run.click().run()
        self.clean()
        self.assertEqual(self.app.session_state.view, 'explore')
        self.assertEqual(self.app.selectbox(key='cp_search_transaction').value, 'sale')
        records = storage.load_properties()
        records.append(dict(records[0], id=999, property_uid=uuid4().hex, title='Tin mới cho bộ lọc đã lưu'))
        storage.save_properties(records)
        self.go('notifications')
        self.assertTrue(any(row.value == 'Tin mới cho bộ lọc đã lưu' for row in self.app.subheader))
        self.app.button(key='cp_notifications_refresh').click().run()
        self.clean()
        self.assertEqual(sum(row.value == 'Tin mới cho bộ lọc đã lưu' for row in self.app.subheader), 1)

    def test_explore_clear_filters_resets_search_controls(self):
        self.go('explore')
        self.app.text_input(key='search_query').set_value('căn hộ trung tâm')
        self.app.selectbox(key='cp_search_transaction').select('sale')
        self.app.selectbox(key='search_type').select(self.fixture.records[0]['type'])
        self.app.number_input(key='search_budget').set_value(5000000000.0)
        self.app.run()
        self.clean()
        self.app.button(key='cp_search_reset').click().run()
        self.clean()
        self.assertEqual(self.app.text_input(key='search_query').value, '')
        self.assertEqual(self.app.selectbox(key='cp_search_transaction').value, 'all')
        self.assertEqual(self.app.selectbox(key='search_type').value, '')
        self.assertEqual(self.app.number_input(key='search_budget').value, 0.0)

    def test_contact_support_report_and_empty_states(self):
        self.go('contact')
        self.app.text_input(key='support_subject').set_value('Cần hỗ trợ tài khoản')
        self.app.text_area(key='support_content').set_value('Tôi muốn biết cách xem các kết quả định giá đã lưu.')
        self.app.button(key='support_submit').click().run()
        self.clean()
        self.assertEqual(storage.load_messages()[-1]['to'], 'support')
        self.go('report_listing')
        self.app.text_area(key='cp_report_content').set_value('Thông tin ảnh này cần quản trị viên kiểm tra lại.')
        self.app.button(key='cp_report_submit').click().run()
        self.clean()
        self.assertTrue(any('Đã tiếp nhận' in row.value for row in self.app.caption))
        storage.save_properties([])
        self.go('overview')
        self.assertFalse(any(row.label == 'Số lượt xem' for row in self.app.metric))
        self.go('explore')
        self.assertTrue(any('Chưa có tin phù hợp' in row.value for row in self.app.info))

    def test_api_unavailable_does_not_claim_saved_success(self):
        from homenest.integrations.api_client import ValuationAPIError
        with patch('homenest.portal.client.get', side_effect=ValuationAPIError('Backend tạm ngừng')):
            self.fixture.navigate('valuation_history')
            self.assertTrue(any('Backend tạm ngừng' in row.value for row in self.app.error))
            self.fixture.assert_no_exception()

    def test_map_uses_existing_coordinates_without_geocoding(self):
        records = storage.load_properties()
        records[0].update(latitude=10.76, longitude=106.70, location_accuracy='approximate')
        storage.save_properties(records)
        self.go('explore')
        with patch('homenest.listings.property_map.geocode_address') as geocode:
            self.app.segmented_control(key='cp_explore_mode').set_value('Bản đồ').run()
            self.clean()
            geocode.assert_not_called()
        maps = [item.proto.srcdoc for item in self.app.get('iframe')]
        self.assertTrue(any('homenest-map-config' in html and '10.76' in html for html in maps))
        self.assertTrue(any('gần đúng' in row.value for row in self.app.caption))


if __name__ == '__main__':
    unittest.main()
