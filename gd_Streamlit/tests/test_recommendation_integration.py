"""Personalized cards keep real listing actions and private profile preferences."""

from copy import deepcopy
import unittest
from unittest.mock import patch

from homenest.data import storage
from tests import test_app as app_suite


class RecommendationIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = app_suite.AppInteractionTests(methodName='runTest')
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.app = self.fixture.app
        self.email = self.fixture.accounts['alice'][0]
        self.preferences = {'address': '12 Đường mẫu, Quận 7, TP.HCM', 'district': 'Quận 7',
                            'latitude': 10.734, 'longitude': 106.719, 'radius_km': 3,
                            'property_types': ['Căn hộ'], 'budget_min': None,
                            'budget_max': 4_000_000_000, 'transaction': 'auto'}
        profiles = storage.load_users()
        profiles[self.email].update(city='TP.HCM', purpose='buy', recommendation_preferences=deepcopy(self.preferences))
        profiles[self.fixture.accounts['bob'][0]].update(city='Hà Nội', purpose='buy')
        storage.save_users(profiles)
        base = {**deepcopy(self.fixture.records[0]), 'status': 'Bán', 'type': 'Căn hộ',
                'price': 3_000_000_000, 'area': 80, 'location': 'Quận 7, TP.HCM',
                'province': 'TP.HCM', 'district': 'Quận 7', 'latitude': 10.735,
                'longitude': 106.720, 'user_id': 'listing-owner@example.test'}
        self.records = [dict(base, id=201, title='Căn hộ phù hợp gần bạn'),
                        dict(base, id=202, title='Căn hộ Hà Nội', location='Ba Đình, Hà Nội',
                             province='Hà Nội', district='Ba Đình', latitude=21.028, longitude=105.834),
                        dict(base, id=203, title='Vượt ngân sách', price=6_000_000_000),
                        dict(base, id=204, title='Căn hộ cho thuê', status='Cho thuê', price=12_000_000,
                             rental_period='month'),
                        dict(base, id=205, title='Không đúng loại', type='Nhà phố'),
                        dict(base, id=206, title='Tin của chính bạn', user_id=self.email),
                        dict(base, id=207, title='Cùng quận, chưa rõ khoảng cách', latitude=None, longitude=None)]
        storage.save_properties(self.records)

    def ids(self, prefix):
        return {int(button.key.removeprefix(prefix + '_detail_')) for button in self.app.button
                if button.key and button.key.startswith(prefix + '_detail_')}

    def test_home_and_dedicated_page_match_profile_and_listing_actions_stay_functional(self):
        with patch('homenest.recommendations.recommendation_view.geocode_address') as lookup:
            self.fixture.login_as_role('User')
            self.assertEqual(self.ids('home_recommendations'), {201, 207})
            self.app.button(key='home_recommendations_more').click().run()
            self.fixture.assert_no_exception()
            self.assertEqual(self.app.session_state.view, 'recommendations')
            self.assertEqual(self.ids('personal_recommendations'), {201, 207})
            self.app.button(key='personal_recommendations_fav_201').click().run()
            self.fixture.assert_no_exception()
            saved = storage.load_users()[self.email]
            self.assertIn(201, saved['favorites'])
            self.assertEqual(saved['recommendation_preferences'], self.preferences)
            self.app.button(key='personal_recommendations_detail_201').click().run()
            self.fixture.assert_no_exception()
            self.assertEqual(self.app.session_state.selected_id, 201)
            self.app.button(key='detail_back').click().run()
            self.fixture.assert_no_exception()
            self.assertEqual(self.app.session_state.view, 'recommendations')
            lookup.assert_not_called()

    def test_saved_preferences_change_recommendations_via_real_account_api(self):
        self.fixture.login_as_role('User')
        self.fixture.navigate('recommendations')
        self.app.button(key='personal_recommendations_preferences').click().run()
        self.fixture.assert_no_exception()
        self.assertEqual(self.app.session_state.view, 'account')
        self.assertEqual(self.app.session_state.account_tabs, 'Tùy chọn')
        self.app.selectbox(key='rec_pref_transaction').select('rent')
        self.app.number_input(key='rec_pref_budget_max').set_value(20_000_000.0)
        self.app.button(key='rec_pref_save').click().run()
        self.fixture.assert_no_exception()
        prefs = storage.load_users()[self.email]['recommendation_preferences']
        self.assertEqual(prefs['transaction'], 'rent')
        self.assertEqual(prefs['budget_max'], 20_000_000)
        self.assertEqual(prefs['latitude'], self.preferences['latitude'])
        self.fixture.navigate('recommendations')
        self.assertEqual(self.ids('personal_recommendations'), {204})

    def test_other_account_gets_its_own_city_without_previous_members_point(self):
        self.fixture.login('alice')
        self.assertEqual(self.ids('home_recommendations'), {201, 207})
        self.app.button(key='logout').click().run()
        self.fixture.login('bob')
        self.fixture.navigate('recommendations')
        self.fixture.assert_no_exception()
        self.assertEqual(self.ids('personal_recommendations'), {202})
        visible = '\n'.join(str(item.value) for kind in ('markdown', 'text', 'caption') for item in self.app.get(kind))
        self.assertIn('Tin bán: 1 tin', visible)
        self.assertNotIn('Tin bán: 2 tin', visible)
        self.assertNotIn('12 Đường mẫu', visible)
        self.assertNotIn('10.734', visible)

    def test_inline_preferences_save_with_real_account_api_and_keep_current_page(self):
        self.fixture.login('alice')
        self.fixture.navigate('recommendations')
        profile_before = storage.load_users()[self.email]
        with patch('homenest.recommendations.recommendation_view.geocode_address') as lookup:
            self.app.selectbox(key='rec_pref_transaction').select('rent')
            self.app.number_input(key='rec_pref_budget_max').set_value(20_000_000.0)
            self.app.button(key='rec_pref_save').click().run()
            self.fixture.assert_no_exception()
            lookup.assert_not_called()
        self.assertEqual(self.app.session_state.view, 'recommendations')
        profile_after = storage.load_users()[self.email]
        self.assertEqual(profile_after['city'], profile_before['city'])
        self.assertEqual(profile_after['purpose'], profile_before['purpose'])
        self.assertEqual(profile_after['recommendation_preferences']['transaction'], 'rent')
        self.assertEqual(profile_after['recommendation_preferences']['latitude'], self.preferences['latitude'])
        self.assertEqual(self.ids('personal_recommendations'), {204})

    def test_sourced_markdown_cannot_insert_images_in_recommended_cards_or_detail(self):
        attack = '![Ảnh](https://tracker.example/pixel) [Đăng nhập](https://fake.example)'
        self.records[0].update(title=attack, description=attack, area='80')
        storage.save_properties(self.records)
        self.fixture.login('alice')
        self.fixture.navigate('recommendations')
        self.fixture.assert_no_exception()
        for kind in ('subheader', 'markdown', 'caption'):
            for item in self.app.get(kind):
                self.assertNotIn('![Ảnh](', item.value)
                self.assertNotIn('[Đăng nhập](', item.value)
        self.app.button(key='personal_recommendations_detail_201').click().run()
        self.fixture.assert_no_exception()
        for kind in ('title', 'markdown', 'caption'):
            for item in self.app.get(kind):
                self.assertNotIn('![Ảnh](', item.value)
                self.assertNotIn('[Đăng nhập](', item.value)


if __name__ == '__main__':
    unittest.main()
