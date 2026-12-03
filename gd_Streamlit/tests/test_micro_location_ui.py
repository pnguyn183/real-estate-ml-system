"""Micro-location user journeys use explicit, mocked API and map actions."""

from copy import deepcopy
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from homenest.valuation import micro_location_view as view


HARNESS = '''
import streamlit as st
from homenest.valuation import micro_location_view as view
view.render_micro_location(st.session_state.get('records', []))
'''


def listing(identifier, **changes):
    return {'id': identifier, 'title': f'Tài sản {identifier}', 'location': 'Phường Bến Nghé, TP.HCM',
            'area': 80, 'type': 'Nhà phố', 'status': 'Bán', 'price': 4_000_000_000, **changes}


def result(**changes):
    return {'status': 'baseline_fallback', 'price': 4_000_000_000,
            'unit_price_vnd_m2': 50_000_000, 'low': 3_600_000_000, 'high': 4_400_000_000,
            'method': 'Đối chiếu dữ liệu cơ sở',
            'features': {'alley_width_m': {'value': 3, 'status': 'declared', 'source': 'Thông tin từ người dùng'},
                         'access_type': {'value': 'alley', 'status': 'verified', 'source': 'Biên bản kiểm tra'},
                         'flood_risk': {'value': None, 'status': 'missing', 'source': None}},
            'features_used': ['access_type'], 'unsupported_features': ['alley_width_m', 'flood_risk'],
            'confidence': {'level': 'low', 'reason': 'Chưa đủ mẫu vi mô đã xác minh'},
            'sources': [{'title': 'Dữ liệu đối chiếu thử nghiệm', 'url': 'https://example.test/evidence'}],
            'samples': [], 'limitations': ['Giá chào chưa chứng minh giao dịch thành công.'],
            'explanations': ['Không tự áp dụng hệ số cho độ sâu hẻm.'],
            'model': {'available': False, 'used': False, 'reason': 'Chưa có mô hình đã kiểm định.'}, **changes}


class MicroLocationUITests(unittest.TestCase):
    def setUp(self):
        self.valuation = self._patch('micro_location_valuation', return_value=result())
        self.comparison = self._patch('compare_micro_locations', return_value={
            'left': result(), 'right': result(price=3_000_000_000, unit_price_vnd_m2=37_500_000),
            'comparison': {'unit_price_difference_vnd_m2': -12_500_000, 'pct': -25,
                'feature_differences': [{'feature': 'access_type', 'left': 'frontage', 'right': 'alley',
                                         'left_status': 'verified', 'right_status': 'declared'}],
                'explanations': ['Các mẫu so sánh có mức độ đầy đủ khác nhau.'], 'causal': False}})
        self.lookup = self._patch('geocode_address', return_value=[
            {'latitude': 10.7, 'longitude': 106.7, 'label': 'Địa chỉ gợi ý', 'kind': 'address'}])
        self._patch('api_bearer_token', return_value='test-session-token')
        self.app = AppTest.from_string(HARNESS, default_timeout=15)

    def _patch(self, name, **kwargs):
        patcher = patch.object(view, name, **kwargs)
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    def run_app(self):
        self.app.run()
        self.assertEqual(list(self.app.exception), [])

    def rendered(self):
        return '\n'.join(str(item.value) for kind in ('markdown', 'caption', 'text', 'info', 'warning', 'error')
                         for item in self.app.get(kind))

    def manual(self, kind='Nhà phố'):
        self.run_app()
        self.app.selectbox(key='micro_input_type').set_value(kind)
        self.app.number_input(key='micro_input_area').set_value(80.0)
        self.app.text_input(key='micro_input_location').set_value('Phường Bến Nghé, TP.HCM').run()
        self.assertEqual(list(self.app.exception), [])

    def estimate(self):
        self.app.button(key='micro_estimate').click().run()
        self.assertEqual(list(self.app.exception), [])

    def test_empty_catalog_still_allows_manual_valuation_without_automatic_network(self):
        self.run_app()
        self.assertIn('micro_estimate', {button.key for button in self.app.button})
        self.assertIn('micro_input_area', {item.key for item in self.app.number_input})
        self.valuation.assert_not_called()
        self.comparison.assert_not_called()
        self.lookup.assert_not_called()
        self.assertIn('Cần ít nhất hai tin công khai', self.rendered())

    def test_required_fields_and_coordinate_pair_prevent_invalid_submission(self):
        self.run_app()
        self.estimate()
        self.valuation.assert_not_called()
        self.assertIn('Nhập diện tích lớn hơn 0', self.rendered())
        self.manual()
        self.app.number_input(key='micro_input_latitude').set_value(10.0).run()
        self.estimate()
        self.valuation.assert_not_called()
        self.assertIn('Cần đủ cặp tọa độ', self.rendered())

    def test_submission_keeps_unknown_absent_zero_and_false_and_server_owns_provenance(self):
        self.manual()
        self.app.selectbox(key='micro_input_access_type').set_value('alley')
        self.app.selectbox(key='micro_input_car_access').set_value(False)
        self.app.number_input(key='micro_input_alley_depth_m').set_value(0.0).run()
        self.estimate()
        payload = self.valuation.call_args.args[0]
        self.assertEqual(payload['subject']['micro_features'],
                         {'access_type': 'alley', 'car_access': False, 'alley_depth_m': 0.0})
        self.assertNotIn('flood_risk', payload['subject']['micro_features'])
        self.assertNotIn('latitude', payload['subject'])
        self.assertEqual(self.valuation.call_args.kwargs, {'access_token': 'test-session-token'})
        self.assertNotIn('verified', str(payload))
        self.assertNotIn('source', str(payload))

    def test_apartment_inputs_do_not_leak_into_house_after_type_change(self):
        self.manual('Căn hộ')
        self.app.text_input(key='micro_input_project_id').set_value('PROJECT-001')
        self.app.number_input(key='micro_input_floor').set_value(12)
        self.app.selectbox(key='micro_input_view').set_value('river').run()
        self.estimate()
        features = self.valuation.call_args.args[0]['subject']['micro_features']
        self.assertEqual(features['project_id'], 'PROJECT-001')
        self.assertEqual(features['floor'], 12)
        self.assertEqual(features['view'], 'river')
        self.app.selectbox(key='micro_input_type').set_value('Nhà phố').run()
        self.estimate()
        self.assertNotIn('project_id', self.valuation.call_args.args[0]['subject']['micro_features'])
        self.assertNotIn('floor', self.valuation.call_args.args[0]['subject']['micro_features'])

    def test_map_lookup_is_explicit_and_address_edit_clears_selected_point(self):
        self.manual()
        self.lookup.assert_not_called()
        self.app.button(key='micro_map_lookup').click().run()
        self.lookup.assert_called_once()
        self.assertIsNone(self.app.number_input(key='micro_input_latitude').value)
        self.app.selectbox(key='micro_map_candidate').set_value(0).run()
        self.assertEqual(self.app.number_input(key='micro_input_latitude').value, 10.7)
        self.assertEqual(self.app.number_input(key='micro_input_longitude').value, 106.7)
        self.app.text_input(key='micro_input_location').set_value('Địa chỉ khác, Hà Nội').run()
        self.assertEqual(list(self.app.exception), [])
        self.assertIsNone(self.app.number_input(key='micro_input_latitude').value)
        self.assertIsNone(self.app.number_input(key='micro_input_longitude').value)
        self.assertNotIn('micro_map_candidate', {item.key for item in self.app.selectbox})
        self.assertEqual(self.lookup.call_count, 1)

    def test_listing_selection_resets_optional_drafts_and_coordinates(self):
        self.app.session_state.records = [listing(1, latitude=10.0, longitude=106.0), listing(2)]
        self.run_app()
        self.app.selectbox(key='micro_listing').set_value(1).run()
        self.assertEqual(self.app.number_input(key='micro_input_latitude').value, 10.0)
        self.app.number_input(key='micro_input_alley_width_m').set_value(3.0).run()
        self.app.selectbox(key='micro_listing').set_value(2).run()
        self.assertEqual(list(self.app.exception), [])
        self.assertIsNone(self.app.number_input(key='micro_input_latitude').value)
        self.assertIsNone(self.app.number_input(key='micro_input_alley_width_m').value)
        self.estimate()
        self.assertEqual(self.valuation.call_args.args[0]['subject']['listing_id'], 2)

    def test_result_is_honest_about_fallback_sources_and_not_reused_after_edit(self):
        self.manual()
        self.estimate()
        self.assertIn('Đang dùng định giá cơ sở', self.rendered())
        self.assertIn('Chưa đủ mẫu vi mô đã xác minh', self.rendered())
        facts = self.app.dataframe[0].value
        self.assertEqual(set(facts['Nguồn gốc']), {'Đã xác minh', 'Người dùng khai báo', 'Chưa có dữ liệu'})
        self.assertNotIn('%', self.rendered())
        self.run_app()
        self.assertEqual(self.valuation.call_count, 1)
        self.app.number_input(key='micro_input_area').set_value(90.0).run()
        self.assertIn('Thông tin đã thay đổi', self.rendered())
        self.assertNotIn('Đang dùng định giá cơ sở', self.rendered())
        self.assertEqual(len(self.app.metric), 0)
        self.assertEqual(self.valuation.call_count, 1)

    def test_user_session_and_catalog_changes_invalidate_cached_result(self):
        self.manual()
        self.estimate()
        self.app.session_state.records = [listing(10)]
        self.run_app()
        self.assertEqual(len(self.app.metric), 0)
        with patch.object(view, 'api_bearer_token', return_value='different-session'):
            self.run_app()
            self.assertEqual(len(self.app.metric), 0)

    def test_missing_or_nonfinite_price_never_shows_a_fabricated_estimate(self):
        self.valuation.return_value = result(status='insufficient_data', price=float('nan'),
                                              unit_price_vnd_m2=None, low=None, high=None)
        self.manual()
        self.estimate()
        self.assertIn('Chưa đủ dữ liệu đáng tin cậy', self.rendered())
        self.assertTrue(all(item.value == 'Chưa đủ dữ liệu' for item in self.app.metric))
        self.assertNotIn('nan', self.rendered().lower())

    def test_api_error_preserves_inputs_and_does_not_show_old_result(self):
        self.manual()
        self.estimate()
        self.valuation.side_effect = view.ValuationAPIError('API tạm thời chưa sẵn sàng')
        self.estimate()
        self.assertIn('API tạm thời chưa sẵn sàng', self.rendered())
        self.assertEqual(self.app.number_input(key='micro_input_area').value, 80.0)
        self.assertEqual(self.app.text_input(key='micro_input_location').value, 'Phường Bến Nghé, TP.HCM')
        self.assertEqual(len(self.app.metric), 0)

    def test_comparison_uses_only_public_listing_ids_and_does_not_claim_causality(self):
        self.app.session_state.records = [listing(1), listing(2)]
        self.run_app()
        self.comparison.assert_not_called()
        self.app.button(key='micro_compare').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.comparison.assert_called_once_with({'left': {'listing_id': 1}, 'right': {'listing_id': 2}},
                                                access_token='test-session-token')
        self.assertIn('Không chứng minh riêng một yếu tố', self.rendered())
        table = next(item.value for item in self.app.dataframe if 'Nguồn B' in item.value.columns)
        self.assertEqual(table.iloc[0]['Tài sản A'], 'Mặt tiền')
        self.assertEqual(table.iloc[0]['Nguồn B'], 'Người dùng khai báo')
        self.app.selectbox(key='micro_compare_right').set_value(1).run()
        self.assertTrue(self.app.button(key='micro_compare').disabled)
        self.assertIn('Chọn hai tin khác nhau', self.rendered())
        self.assertFalse(any('Nguồn B' in item.value.columns for item in self.app.dataframe))

    def test_untrusted_source_urls_are_not_clickable(self):
        response = deepcopy(result())
        response['sources'] = [{'title': '<script>alert(1)</script>', 'url': 'javascript:alert(1)'},
                               {'title': 'Credential URL', 'url': 'https://secret@example.test/path'}]
        self.valuation.return_value = response
        self.manual()
        self.estimate()
        self.assertIn('<script>alert(1)</script>', self.rendered())
        links = self.app.get('link_button')
        self.assertTrue(all('javascript:' not in str(item.proto) and 'secret@' not in str(item.proto) for item in links))


if __name__ == '__main__':
    unittest.main()
