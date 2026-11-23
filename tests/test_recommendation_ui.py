"""Profile updates, honest location labels and explicit geocoder preferences."""

from copy import deepcopy
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from homenest.listings.property_map import GeocodingError
from homenest.recommendations import recommendation_view


USER = 'member@example.test'
HARNESS = '''
import streamlit as st
from homenest.recommendations import recommendation_view as view
st.session_state.setdefault('logged_in', True)
st.session_state.setdefault('role', 'User')
st.session_state.setdefault('username', 'member@example.test')
st.session_state.setdefault('mode', 'home')
st.session_state.setdefault('records', [])
def navigate(destination):
    st.session_state['destination'] = destination
def card(prop, prefix):
    with st.container(border=True):
        st.text(prop['title'])
        st.button('Chi tiết', key=prefix+'_detail_'+str(prop['id']))
def save(prefs):
    view.load_users()[st.session_state.username]['recommendation_preferences'] = prefs
    st.session_state['saved_preferences'] = prefs
if st.session_state.mode == 'preferences':
    view.render_recommendation_preferences(view.load_users()[st.session_state.username], save)
elif st.session_state.mode == 'page':
    view.render_recommendations_page(st.session_state.records, render_card=card, navigate=navigate)
else:
    view.render_recommendation_section(st.session_state.records, render_card=card, navigate=navigate)
'''


def listing(identifier, **changes):
    return {'id': identifier, 'title': f'Tin gợi ý {identifier}', 'status': 'Bán', 'type': 'Nhà phố',
            'price': 3_000_000_000, 'area': 80, 'location': 'Quận 7, TP.HCM',
            'user_id': 'owner@example.test', 'created_at': '2026-11-01T00:00:00Z', **changes}


class RecommendationUITests(unittest.TestCase):
    def setUp(self):
        self.profile = {'city': 'Thành phố Hồ Chí Minh', 'purpose': 'buy',
                        'phone': 'PRIVATE_PHONE', 'bio': 'PRIVATE_BIO', 'email': 'PRIVATE_EMAIL',
                        'recommendation_preferences': {}}
        self.profiles = {USER: self.profile}
        source = patch.object(recommendation_view, 'load_users', return_value=self.profiles)
        self.source = source.start()
        self.addCleanup(source.stop)
        lookup = patch.object(recommendation_view, 'geocode_address', return_value=[
            {'label': '12 Hoa Lan, Quận 7, TP.HCM', 'kind': 'address', 'latitude': 10.0, 'longitude': 106.0}])
        self.lookup = lookup.start()
        self.addCleanup(lookup.stop)
        self.app = AppTest.from_string(HARNESS, default_timeout=10)
        self.app.session_state.records = [listing(index) for index in range(1, 13)]

    def run_app(self, mode=None):
        if mode:
            self.app.session_state.mode = mode
        self.app.run()
        self.assertEqual(list(self.app.exception), [])

    def detail_keys(self):
        return {button.key for button in self.app.button if button.key and '_detail_' in button.key}

    def rendered(self):
        return '\n'.join(str(item.value) for kind in ('markdown', 'caption', 'text', 'info', 'warning', 'error')
                         for item in self.app.get(kind))

    def open_preferences(self):
        self.run_app('preferences')

    def fill_address(self):
        self.app.text_input(key='rec_pref_address').set_value('12 Hoa Lan')
        self.app.text_input(key='rec_pref_district').set_value('Quận 7').run()
        self.assertEqual(list(self.app.exception), [])

    def save_preferences(self):
        self.app.button(key='rec_pref_save').click().run()
        self.assertEqual(list(self.app.exception), [])

    def test_home_limits_three_cards_and_dedicated_page_has_nine_stable_callbacks(self):
        self.run_app()
        self.assertEqual(len(self.detail_keys()), 3)
        self.assertTrue(all(key.startswith('home_recommendations_detail_') for key in self.detail_keys()))
        self.app.button(key='home_recommendations_more').click().run()
        self.assertEqual(self.app.session_state.destination, 'recommendations')
        self.run_app('page')
        self.assertEqual(len(self.detail_keys()), 9)
        self.assertTrue(all(key.startswith('personal_recommendations_detail_') for key in self.detail_keys()))

    def test_no_location_has_no_cards_and_prompts_profile_completion(self):
        self.profile['city'] = ''
        self.run_app()
        self.assertEqual(self.detail_keys(), set())
        self.assertIn('Chưa có tin phù hợp', self.rendered())
        self.assertIn('khu vực quan tâm', self.rendered())
        self.app.button(key='home_recommendations_preferences').click().run()
        self.assertEqual(self.app.session_state.destination, 'account')
        self.assertEqual(self.app.session_state.account_tabs, 'Tùy chọn')
        self.lookup.assert_not_called()

    def test_dedicated_page_exposes_criteria_and_more_results_without_navigation(self):
        self.run_app('page')
        self.assertEqual(len(self.detail_keys()), 9)
        self.assertIn('rec_pref_transaction', {item.key for item in self.app.selectbox})
        self.assertIn('rec_pref_save', {item.key for item in self.app.button})
        self.app.button(key='personal_recommendations_more').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(len(self.detail_keys()), 12)
        self.assertNotIn('personal_recommendations_more', {item.key for item in self.app.button})
        self.lookup.assert_not_called()

    def test_missing_profile_keeps_editing_compact_and_profile_action_before_criteria(self):
        self.profile.update(city='', purpose='')
        self.run_app('page')
        editor = next(item for item in [*self.app.expander, *self.app.status]
                      if item.label == 'Điều chỉnh gợi ý ngay tại đây')
        self.assertFalse(editor.proto.expanded)
        elements = list(self.app.main)
        self.assertLess(elements.index(self.app.button(key='personal_recommendations_preferences')),
                        elements.index(editor))
        self.assertIn('Cần bổ sung:', self.rendered())

    def test_city_match_never_claims_distance_and_profile_changes_update_results(self):
        self.app.session_state.records = [listing(1), listing(2, location='Quận Ba Đình, Hà Nội')]
        self.run_app('page')
        self.assertEqual(self.detail_keys(), {'personal_recommendations_detail_1'})
        self.assertNotIn('Cách ', self.rendered())
        self.assertIn('Cùng tỉnh/thành phố', self.rendered())
        self.profile['city'] = 'Hà Nội'
        self.run_app()
        self.assertEqual(self.detail_keys(), {'personal_recommendations_detail_2'})

    def test_only_real_coordinate_pairs_receive_distance_badges(self):
        self.profile['recommendation_preferences'] = {'latitude': 10, 'longitude': 106, 'radius_km': 1, 'district': 'Quận 7'}
        self.app.session_state.records = [listing(1, latitude=10.005, longitude=106), listing(2)]
        self.run_app('page')
        for identifier, expected in ((1, True), (2, False)):
            block = next(block for block in self.app.get('flex_container')
                         if f'hn-recommendation-item-personal_recommendations-{identifier}' in block.proto.id)
            badges = '\n'.join(item.value for item in block.get('markdown'))
            self.assertEqual('Cách ' in badges, expected)
        self.assertEqual(len(self.detail_keys()), 2)
        self.assertIn('Bán kính chỉ áp dụng cho những tin có đủ tọa độ', self.rendered())

    def test_purpose_type_and_budget_are_used_for_displayed_cards(self):
        self.profile['purpose'] = 'rent'
        self.profile['recommendation_preferences'] = {'property_types': ['Căn hộ'], 'budget_max': 15_000_000}
        self.app.session_state.records = [listing(1), listing(2, type='Căn hộ', status='Cho thuê', price=10_000_000,
                                                                    rental_period='month'),
                                          listing(3, type='Căn hộ', status='Cho thuê', price=20_000_000, rental_period='month')]
        self.run_app('page')
        self.assertEqual(self.detail_keys(), {'personal_recommendations_detail_2'})

    def test_lookup_is_explicit_and_candidate_must_be_confirmed_before_saving_coordinates(self):
        self.open_preferences()
        self.fill_address()
        self.lookup.assert_not_called()
        self.app.button(key='rec_pref_search').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.lookup.assert_called_once_with('12 Hoa Lan, Quận 7, Thành phố Hồ Chí Minh')
        self.assertIsNone(self.app.session_state['_rec_pref_point'])
        self.assertTrue(self.app.button(key='rec_pref_confirm_point').disabled)
        self.app.selectbox(key='rec_pref_candidate').select(0).run()
        self.app.button(key='rec_pref_confirm_point').click().run()
        self.save_preferences()
        saved = self.app.session_state.saved_preferences
        self.assertEqual((saved['latitude'], saved['longitude']), (10.0, 106.0))
        self.assertEqual(saved['address'], '12 Hoa Lan')
        self.assertIsNone(saved['budget_max'])
        self.assertNotIn('PRIVATE_', self.lookup.call_args.args[0])

    def test_coarse_lookup_results_cannot_be_saved_as_a_precise_origin(self):
        self.lookup.return_value = [{'label': 'Quận 7, TP.HCM', 'kind': 'area', 'latitude': 10, 'longitude': 106}]
        self.open_preferences()
        self.fill_address()
        self.app.button(key='rec_pref_search').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertFalse(any(item.key == 'rec_pref_candidate' for item in self.app.selectbox))
        self.assertIn('không được dùng để tính khoảng cách', self.rendered())
        self.save_preferences()
        self.assertIsNone(self.app.session_state.saved_preferences['latitude'])

    def test_address_edit_invalidates_saved_point_before_save(self):
        self.profile['recommendation_preferences'] = {'address': '12 Hoa Lan', 'district': 'Quận 7',
                                                       'latitude': 10, 'longitude': 106}
        self.open_preferences()
        self.app.text_input(key='rec_pref_address').set_value('99 Đường mới').run()
        self.save_preferences()
        self.assertIsNone(self.app.session_state.saved_preferences['latitude'])
        self.assertIsNone(self.app.session_state.saved_preferences['longitude'])
        self.lookup.assert_not_called()

    def test_provider_failure_preserves_typed_draft_and_does_not_invent_coordinates(self):
        self.lookup.side_effect = GeocodingError('Dịch vụ bản đồ tạm thời gián đoạn.')
        self.open_preferences()
        self.fill_address()
        self.app.button(key='rec_pref_search').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(self.app.text_input(key='rec_pref_address').value, '12 Hoa Lan')
        self.assertIsNone(self.app.session_state['_rec_pref_point'])
        self.assertTrue(any('tạm thời gián đoạn' in item.value for item in self.app.warning))
        self.save_preferences()
        self.assertIsNone(self.app.session_state.saved_preferences['latitude'])

    def test_provider_failure_on_unchanged_address_keeps_existing_selected_point(self):
        self.profile['recommendation_preferences'] = {'address': '12 Hoa Lan', 'latitude': 10, 'longitude': 106}
        self.lookup.side_effect = GeocodingError('Chưa kết nối được dịch vụ bản đồ.')
        self.open_preferences()
        self.app.button(key='rec_pref_search').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.save_preferences()
        self.assertEqual(self.app.session_state.saved_preferences['latitude'], 10)

    def test_invalid_budget_never_overwrites_saved_profile(self):
        before = deepcopy(self.profile)
        self.open_preferences()
        self.app.number_input(key='rec_pref_budget_min').set_value(20_000_000.0)
        self.app.number_input(key='rec_pref_budget_max').set_value(10_000_000.0)
        self.save_preferences()
        self.assertTrue(list(self.app.error))
        self.assertEqual(self.profile, before)

    def test_preferences_restore_from_saved_profile_after_other_page_hides_widgets(self):
        self.profile['recommendation_preferences'] = {'address': '12 Hoa Lan', 'district': 'Quận 7', 'radius_km': 5,
                                                       'latitude': 10, 'longitude': 106}
        self.open_preferences()
        self.run_app('page')
        self.open_preferences()
        self.assertEqual(self.app.text_input(key='rec_pref_address').value, '12 Hoa Lan')
        self.assertEqual(self.app.number_input(key='rec_pref_radius').value, 5)
        self.assertEqual(tuple(self.app.session_state['_rec_pref_point']), (10, 106))

    def test_untrusted_reasons_and_context_are_literal_text(self):
        payload = '[Click](https://evil.test) ![image](https://evil.test/pixel)'
        result = {'items': [{'property': listing(1), 'location_basis': 'city', 'distance_km': None, 'reasons': [payload]}],
                  'context': {'transaction_label': 'Mua', 'location_basis': 'city', 'location_label': payload,
                              'notes': [payload], 'missing_fields': []}, 'eligible_count': 1}
        with patch.object(recommendation_view, 'recommend_properties', return_value=result):
            self.run_app('page')
        self.assertTrue(any(item.value == payload for item in self.app.text))
        self.assertFalse(any('[Click](' in item.value for item in self.app.markdown))

    def test_personalized_information_uses_the_whole_matching_sample_not_the_three_visible_cards(self):
        self.app.session_state.records = [listing(index, price=index * 1_000_000_000) for index in range(1, 13)]
        self.run_app()
        self.assertEqual(len(self.detail_keys()), 3)
        self.assertIn('12 tin phù hợp tiêu chí', self.rendered())
        self.assertIn('Tin bán: 12 tin · Giá chào trung vị 6,5 tỷ ₫', self.rendered())
        self.assertEqual([item.value for item in self.app.metric], ['1 tỷ ₫', '6,5 tỷ ₫', '12 tỷ ₫'])
        self.assertIn('mẫu tin đã lọc', self.rendered())

    def test_personalized_information_keeps_sale_and_monthly_rent_separate(self):
        self.profile['purpose'] = 'research'
        self.app.session_state.records = [listing(1, price=2_000_000_000), listing(2, price=4_000_000_000),
                                          listing(3, status='Cho thuê', price=10_000_000, rental_period='month'),
                                          listing(4, status='Cho thuê', price=20_000_000, rental_period='month')]
        self.run_app('page')
        self.assertIn('Tin bán: 2 tin · Giá chào trung vị 3 tỷ ₫', self.rendered())
        self.assertIn('Tin cho thuê: 2 tin · Giá chào trung vị 15 triệu ₫/tháng', self.rendered())
        self.assertEqual(len(self.app.metric), 6)
        self.assertIn('Thông tin cho nhu cầu tìm hiểu thị trường', self.rendered())

    def test_information_and_guidance_follow_saved_need_and_budget_changes(self):
        self.app.session_state.records = [listing(1), listing(2, status='Cho thuê', price=12_000_000,
                                                             rental_period='month'),
                                          listing(3, status='Cho thuê', price=30_000_000, rental_period='month')]
        self.run_app('page')
        self.assertIn('Tin bán: 1 tin', self.rendered())
        self.profile['recommendation_preferences'] = {'transaction': 'rent', 'budget_max': 15_000_000}
        self.run_app('page')
        self.assertIn('Thông tin cho nhu cầu tìm nơi thuê', self.rendered())
        self.assertIn('Tin cho thuê: 1 tin · Giá chào trung vị 12 triệu ₫/tháng', self.rendered())
        self.assertNotIn('Tin bán:', self.rendered())
        self.assertEqual(self.detail_keys(), {'personal_recommendations_detail_2'})

    def test_hidden_area_matches_still_have_unknown_distance_caveat_and_counts(self):
        self.profile['recommendation_preferences'] = {'latitude': 10, 'longitude': 106, 'radius_km': 1}
        self.app.session_state.records = [listing(index, latitude=10, longitude=106) for index in range(1, 4)] + [listing(4)]
        self.run_app()
        self.assertEqual(len(self.detail_keys()), 3)
        self.assertIn('3 tin có khoảng cách trong bán kính', self.rendered())
        self.assertIn('1 tin khớp khu vực, chưa rõ khoảng cách', self.rendered())
        self.assertIn('Bán kính chỉ áp dụng cho những tin có đủ tọa độ', self.rendered())

    def test_assumed_monthly_rents_are_visible_in_summary_and_empty_results_do_not_invent_prices(self):
        self.profile['purpose'] = 'rent'
        self.app.session_state.records = [listing(1, status='Cho thuê', price=12_000_000)]
        self.run_app()
        self.assertIn('1 tin thuê chưa ghi kỳ giá', self.rendered())
        self.profile['city'] = 'Hà Nội'
        self.run_app()
        self.assertNotIn('Thông tin phù hợp với bạn', self.rendered())
        self.assertEqual(len(self.app.metric), 0)

    def test_guidance_respects_seller_landlord_and_investor_purposes(self):
        for purpose, status, title in (
            ('sell', 'Bán', 'Tham khảo trước khi đăng bán'),
            ('lease', 'Cho thuê', 'Tham khảo trước khi đăng cho thuê'),
            ('invest', 'Bán', 'Thông tin cho nhu cầu đầu tư'),
        ):
            with self.subTest(purpose=purpose):
                self.profile['purpose'] = purpose
                self.app.session_state.records = [listing(1, status=status, rental_period='month')]
                self.run_app('page')
                self.assertIn(title, self.rendered())

    def test_large_finite_catalog_values_do_not_create_unbounded_metric_labels(self):
        self.app.session_state.records = [listing(1, price=1e308, area=1e308)]
        self.run_app('page')
        self.assertTrue(all(len(item.value) < 40 for item in self.app.metric))
        self.assertIn('1,00e+308 ₫', self.rendered())


if __name__ == '__main__':
    unittest.main()
