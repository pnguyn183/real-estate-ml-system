"""Offline catalog membership and address normalization at the write boundary."""

import unittest

from homenest.listings.listing_address import (address_catalog_metadata, compose_address, geocode_query,
                             confirm_listing_address, is_current_address_record,
                             is_apartment, province_options, resolve_province,
                             resolve_ward, validate_listing_address, wards_for_province)


def address(**changes):
    return {'province_code': '01', 'ward_code': '00004', 'street': 'Nguyễn Thái Học',
            'house_number': '12/3A', 'apartment_number': '', **changes}


class ListingAddressTests(unittest.TestCase):
    def test_bundled_offline_catalog_is_complete_and_has_unique_children(self):
        provinces = province_options()
        self.assertEqual(len(provinces), 34)
        self.assertEqual(len({unit.code for unit in provinces}), 34)
        wards = [ward for province in provinces for ward in wards_for_province(province.code)]
        self.assertEqual(len(wards), 3321)
        self.assertEqual(len({unit.code for unit in wards}), 3321)
        self.assertEqual(resolve_ward('01', '00004').name, 'Phường Ba Đình')
        self.assertIsNone(resolve_ward('79', '00004'))
        self.assertEqual(wards_for_province('bad'), ())
        self.assertEqual(wards_for_province([]), ())
        metadata = address_catalog_metadata()
        self.assertEqual(metadata['dataset_version'], 'v5.2.0')
        self.assertEqual(metadata['effective_date'], '2026-09-20')

    def test_legacy_city_aliases_resolve_without_remapping_other_merged_provinces(self):
        for value in ('TP.HCM', 'Thành phố Hồ Chí Minh', 'Hồ Chí Minh', '79'):
            with self.subTest(value=value):
                self.assertEqual(resolve_province(value).code, '79')
        self.assertEqual(resolve_province('Hà Nội').code, '01')
        self.assertIsNone(resolve_province('Bình Dương'))
        self.assertIsNone(resolve_province(True))

    def test_normalized_address_and_code_parentage_are_server_owned(self):
        result = validate_listing_address(address(street='  Nguyễn  Thái Học  ',
                                                 province='forged city', ward='forged ward'))
        self.assertEqual(result['province'], 'Thành phố Hà Nội')
        self.assertEqual(result['ward'], 'Phường Ba Đình')
        self.assertEqual(result['street'], 'Nguyễn Thái Học')
        self.assertEqual(result['location'], '12/3A Nguyễn Thái Học, Phường Ba Đình, Thành phố Hà Nội')
        self.assertEqual(result['address'], result['location'])
        self.assertIsNone(result['latitude'])
        with self.assertRaises(ValueError):
            validate_listing_address(address(province_code='79'))

    def test_explicit_address_confirmation_preserves_legacy_facts_and_marks_current_codes(self):
        source = {
            'id': 42, 'location': 'Quận cũ, TP.HCM', 'address': '12 Đường cũ, Quận cũ, TP.HCM',
            'province': 'TP.HCM', 'district': 'Quận cũ', 'ward': '',
            'price': 9_000_000_000, 'latitude': 10.7, 'longitude': 106.7,
        }
        values = address(latitude=10.7, longitude=106.7)
        confirmed = confirm_listing_address(source, values, confirmed_by='admin@example.test',
                                            method='admin_manual')
        self.assertEqual(confirmed['canonical_address'], confirmed['address'])
        self.assertEqual(confirmed['location'], confirmed['canonical_address'])
        self.assertEqual(confirmed['legacy_address'], source['address'])
        self.assertEqual(confirmed['legacy_district'], 'Quận cũ')
        self.assertEqual(confirmed['address_resolution_status'], 'user_confirmed')
        self.assertEqual(confirmed['address_resolution_method'], 'admin_manual')
        self.assertEqual(confirmed['address_confirmed_by'], 'admin@example.test')
        self.assertEqual(confirmed['price'], source['price'])
        self.assertEqual((confirmed['latitude'], confirmed['longitude']), (10.7, 106.7))
        self.assertTrue(is_current_address_record(confirmed))

    def test_names_or_codes_without_current_catalog_version_are_not_canonical(self):
        values = validate_listing_address(address())
        unversioned = {key: value for key, value in values.items() if key != 'address_catalog_version'}
        self.assertFalse(is_current_address_record(unversioned))
        current = {
            **values,
            'canonical_address': values['address'],
            'address_resolution_status': 'user_confirmed',
        }
        self.assertTrue(is_current_address_record(current))
        self.assertFalse(is_current_address_record({
            **current, 'ward': 'Phường khác',
        }))

    def test_missing_invalid_overlong_and_control_character_inputs_are_rejected(self):
        for changes in ({'province_code': 'unknown'}, {'ward_code': 'unknown'}, {'street': ''},
                        {'house_number': ''}, {'street': 12}, {'house_number': True},
                        {'street': 'X' * 201}, {'house_number': 'X' * 61},
                        {'apartment_number': 'X' * 61}, {'street': 'Road\nNew street'},
                        {'house_number': '12\x00A'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_listing_address(address(**changes))

    def test_map_coordinates_must_be_a_complete_valid_pair(self):
        for changes in ({'latitude': 21.03}, {'latitude': float('nan'), 'longitude': 105.8},
                        {'latitude': True, 'longitude': 105.8}, {'latitude': 91, 'longitude': 105.8}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_listing_address(address(**changes))
        result = validate_listing_address(address(latitude=21.03, longitude=105.8,
                                                 map_location_source='geocode'))
        self.assertTrue(result['map_location_approximate'])
        self.assertEqual(result['map_location_source'], 'geocode')
        supplied = validate_listing_address(address(latitude=21.03, longitude=105.8,
                                                   map_location_source=['verified']))
        self.assertEqual(supplied['map_location_source'], 'provided')
        self.assertTrue(supplied['map_location_approximate'])

    def test_apartment_number_is_displayed_but_not_sent_to_geocoder(self):
        values = validate_listing_address(address(apartment_number='A1203'))
        self.assertTrue(values['location'].startswith('Căn A1203, '))
        self.assertNotIn('A1203', geocode_query(values))
        self.assertIn('12/3A Nguyễn Thái Học', geocode_query(values))
        self.assertTrue(geocode_query(values).endswith('Việt Nam'))
        self.assertTrue(is_apartment('Căn hộ'))
        self.assertFalse(is_apartment('Nhà phố'))
        self.assertEqual(compose_address({}), '')
        long_values = {**values, 'street': 'Đường ' + 'A' * 194, 'house_number': '1' * 60}
        self.assertLessEqual(len(geocode_query(long_values)), 300)
        self.assertTrue(geocode_query(long_values).endswith('Phường Ba Đình, Thành phố Hà Nội, Việt Nam'))


if __name__ == '__main__':
    unittest.main()
