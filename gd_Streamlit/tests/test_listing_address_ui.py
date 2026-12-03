"""Dependent address widgets and explicit geocoding without real network I/O."""

import json
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


SCRIPT = '''
import streamlit as st
from homenest.listings.listing_address_view import render_listing_address
kind = st.selectbox('Loại bất động sản', ['Căn hộ', 'Nhà phố'], key='kind')
values = render_listing_address(st.session_state.get('defaults', {}), 'editor_test', kind)
st.json(values)
st.button('Thao tác khác', key='other')
'''


class ListingAddressUiTests(unittest.TestCase):
    def setUp(self):
        self.app = AppTest.from_string(SCRIPT, default_timeout=10)

    def run_app(self):
        self.app.run()
        self.assertEqual(list(self.app.exception), [])

    def fill(self):
        self.run_app()
        self.app.selectbox(key='editor_test_province').select('01').run()
        self.app.selectbox(key='editor_test_ward').select('00004')
        self.app.text_input(key='editor_test_house_number').set_value('12/3A')
        self.app.text_input(key='editor_test_street').set_value('Nguyễn Thái Học')
        self.run_app()

    def values(self):
        return json.loads(self.app.json[-1].value)

    def test_city_updates_ward_choices_and_preserves_other_inputs_without_network(self):
        with patch('homenest.listings.listing_address_view.geocode_address') as geocode:
            self.fill()
            self.assertFalse(self.app.selectbox(key='editor_test_ward').disabled)
            self.assertEqual(self.values()['ward_code'], '00004')
            self.app.selectbox(key='editor_test_province').select('79').run()
            self.assertIsNone(self.values()['ward_code'])
            self.assertNotIn('Phường Ba Đình', self.app.selectbox(key='editor_test_ward').options)
            self.assertEqual(self.app.text_input(key='editor_test_street').value, 'Nguyễn Thái Học')
            self.assertEqual(self.app.text_input(key='editor_test_house_number').value, '12/3A')
            self.app.button(key='other').click().run()
            geocode.assert_not_called()

    def test_ward_starts_disabled_and_room_input_tracks_apartment_type(self):
        self.run_app()
        self.assertTrue(self.app.selectbox(key='editor_test_ward').disabled)
        self.assertTrue(self.app.button(key='editor_test_map_search').disabled)
        self.app.text_input(key='editor_test_apartment_number').set_value('A1203').run()
        self.assertEqual(self.values()['apartment_number'], 'A1203')
        self.app.selectbox(key='kind').select('Nhà phố').run()
        self.assertFalse(any(item.key == 'editor_test_apartment_number' for item in self.app.text_input))
        self.assertEqual(self.values()['apartment_number'], '')
        self.app.selectbox(key='kind').select('Căn hộ').run()
        self.assertEqual(self.app.text_input(key='editor_test_apartment_number').value, 'A1203')

    def test_explicit_search_and_selection_add_an_approximate_pin_then_address_change_clears_it(self):
        candidate = {'latitude': 21.03, 'longitude': 105.8, 'label': '12/3A Nguyễn Thái Học, Hà Nội', 'kind': 'address'}
        with patch('homenest.listings.listing_address_view.geocode_address', return_value=[candidate]) as geocode:
            self.fill()
            self.app.text_input(key='editor_test_apartment_number').set_value('A1203').run()
            geocode.assert_not_called()
            self.app.button(key='editor_test_map_search').click().run()
            geocode.assert_called_once()
            self.assertNotIn('A1203', geocode.call_args.args[0])
            self.assertIsNone(self.values()['latitude'])
            self.app.selectbox(key='editor_test_map_candidate').select(0).run()
            self.assertEqual(self.values()['latitude'], 21.03)
            self.assertTrue(self.values()['map_location_approximate'])
            self.app.button(key='other').click().run()
            self.assertEqual(self.values()['latitude'], 21.03)
            self.app.text_input(key='editor_test_house_number').set_value('14').run()
            self.assertIsNone(self.values()['latitude'])
            self.assertFalse(any(item.key == 'editor_test_map_candidate' for item in self.app.selectbox))
            self.assertEqual(geocode.call_count, 1)

    def test_changing_city_clears_the_prior_pin_and_ward(self):
        candidate = {'latitude': 21.03, 'longitude': 105.8, 'label': 'Address', 'kind': 'area'}
        with patch('homenest.listings.listing_address_view.geocode_address', return_value=[candidate]):
            self.fill()
            self.app.button(key='editor_test_map_search').click().run()
            self.app.selectbox(key='editor_test_map_candidate').select(0).run()
            self.app.selectbox(key='editor_test_province').select('79').run()
        self.assertIsNone(self.values()['latitude'])
        self.assertIsNone(self.values()['ward_code'])

    def test_unresolved_legacy_address_is_retained_as_context_without_fabricating_choices(self):
        self.app.session_state.defaults = {'location': 'Địa chỉ cũ tại Bình Dương',
                                           'province': 'Bình Dương', 'ward': 'Phường cũ', 'street': 'Đường cũ'}
        self.run_app()
        self.assertIsNone(self.values()['province_code'])
        self.assertIsNone(self.values()['ward_code'])
        self.assertEqual(self.values()['street'], 'Đường cũ')
        self.assertTrue(any('Địa chỉ cũ tại Bình Dương' in item.value for item in self.app.text))

    def test_imported_room_alias_is_preserved_and_legacy_address_is_literal_text(self):
        legacy = '![Địa chỉ](https://example.test/source-image.png)'
        self.app.session_state.defaults = {'province': 'TP.HCM', 'unit_number': 'B1203', 'location': legacy}
        self.run_app()
        self.assertEqual(self.values()['province_code'], '79')
        self.assertEqual(self.values()['apartment_number'], 'B1203')
        self.assertEqual(self.app.text_input(key='editor_test_apartment_number').value, 'B1203')
        self.assertTrue(any(legacy in item.value for item in self.app.text))
        self.assertFalse(any(legacy in item.value for item in self.app.info))


if __name__ == '__main__':
    unittest.main()
