import os
from datetime import datetime, timezone
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import api
from homenest.valuation.micro_location_engine import validate_micro_subject, value_micro_location
from homenest.valuation.micro_location_store import MicroLocationStore
from tests.api_patch import patch_api


FEATURES = {'access_type': 'alley', 'alley_width_m': 3.2, 'alley_depth_m': 60.0}


def _source():
    return {
        'kind': 'field_inspection',
        'title': 'Khảo sát hiện trường',
        'reference': 'Biên bản khảo sát nội bộ',
        'observed_at': datetime.now(timezone.utc).isoformat(),
    }


def _listing(identifier, price):
    observed_at = datetime.now(timezone.utc).isoformat()
    return {
        'id': identifier, 'title': f'Nhà phố khảo sát {identifier}',
        'location': 'Phường thử nghiệm', 'province': 'Tỉnh thử nghiệm',
        'ward': 'Phường thử nghiệm', 'type': 'Nhà phố', 'status': 'Bán',
        'area': 100, 'price': price, 'created_at': observed_at,
    }


class MicroLocationEngineTests(unittest.TestCase):
    def test_coordinates_never_supply_access_or_alley_facts(self):
        subject = {
            'location': 'Phường thử nghiệm', 'type': 'Nhà phố', 'area': 100,
            'latitude': 10.1, 'longitude': 106.2,
        }
        result = value_micro_location(subject, [])
        self.assertEqual(result['status'], 'insufficient_data')
        self.assertEqual(result['features']['access_type']['status'], 'missing')
        self.assertEqual(result['features_used'], [])
        self.assertIn('tọa độ không thay thế', ' '.join(result['explanations']))

    def test_validation_rejects_internal_and_unsupported_fields(self):
        base = {'location': 'Phường thử nghiệm', 'type': 'Nhà phố', 'area': 100}
        for values in (
            {**base, '_server_record': {'micro_location_evidence': {}}},
            {**base, 'street_distance_guess': 100},
            {**base, 'latitude': 10},
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                validate_micro_subject(values)

    def test_verified_cohort_is_used_only_with_three_matching_samples(self):
        now = datetime.now(timezone.utc)
        evidence = {
            field: {
                'value': value, 'provenance': 'verified', 'verified_by': 'admin@example.test',
                'verified_at': now.isoformat(),
                'source': {**_source(), 'observed_at': now.isoformat()},
            }
            for field, value in FEATURES.items()
        }
        listings = []
        for identifier, price in ((1, 9_000_000_000), (2, 10_000_000_000),
                                  (3, 11_000_000_000)):
            listings.append({**_listing(identifier, price), 'micro_location_evidence': evidence})
        subject = {
            'location': 'Phường thử nghiệm', 'type': 'Nhà phố', 'area': 100,
            'micro_features': FEATURES,
        }
        result = value_micro_location(
            subject, listings, now=now, verified_enricher=lambda record: record,
        )
        self.assertEqual(result['status'], 'micro_comparables')
        self.assertEqual(result['unit_price_vnd_m2'], 100_000_000)
        self.assertEqual(result['confidence']['verified_micro_sample_count'], 3)
        self.assertEqual(set(result['features_used']), set(FEATURES))

    def test_store_verification_and_revocation_are_audited(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = MicroLocationStore(Path(temporary) / 'micro.sqlite3')
            stored = store.save_verified_features(
                17, FEATURES, {field: _source() for field in FEATURES},
                property_record=_listing(17, 5_000_000_000), actor='admin@example.test',
            )
            self.assertEqual(stored['features'], FEATURES)
            snapshot = store.verified_feature_snapshot()
            self.assertEqual(snapshot['17']['features']['alley_width_m']['provenance'], 'verified')
            self.assertTrue(store.deactivate_feature(17, 'alley_width_m', actor='admin@example.test'))
            snapshot = store.verified_feature_snapshot()
            self.assertNotIn('alley_width_m', snapshot['17']['features'])
            self.assertEqual([row['action'] for row in store.audit_history(17)[:2]],
                             ['revoke', 'verify'])

    def test_store_rejects_bad_sources_and_nonpositive_listing_id(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = MicroLocationStore(Path(temporary) / 'micro.sqlite3')
            with self.assertRaises(ValueError):
                store.save_verified_features(1, FEATURES, {}, property_record=_listing(1, 1),
                                             actor='admin@example.test')
            with self.assertRaises(ValueError):
                store.save_verified_features(0, FEATURES, {}, property_record=_listing(0, 1),
                                             actor='admin@example.test')
            invalid_source = {**_source(), 'url': 'http://127.0.0.1/private'}
            with self.assertRaises(ValueError):
                store.save_verified_features(
                    1, {'access_type': 'alley'}, {'access_type': invalid_source},
                    property_record=_listing(1, 1), actor='admin@example.test',
                )

    def test_listing_identity_change_invalidates_other_verified_features(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = MicroLocationStore(Path(temporary) / 'micro.sqlite3')
            original = _listing(17, 5_000_000_000)
            store.save_verified_features(
                17, FEATURES, {field: _source() for field in FEATURES},
                property_record=original, actor='admin@example.test',
            )
            revised = {**original, 'title': 'Bất động sản khác'}
            store.save_verified_features(
                17, {'alley_width_m': 4.0}, {'alley_width_m': _source()},
                property_record=revised, actor='admin@example.test',
            )
            snapshot = store.verified_feature_snapshot()['17']['features']
            self.assertEqual(list(snapshot), ['alley_width_m'])
            actions = [item['action'] for item in store.audit_history(17)]
            self.assertIn('identity_changed', actions)

    def test_existing_unbound_evidence_is_preserved_but_deactivated(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'micro.sqlite3'
            with sqlite3.connect(path) as connection:
                connection.execute('''
                    CREATE TABLE verified_micro_location_features (
                        listing_id TEXT NOT NULL, feature_key TEXT NOT NULL,
                        value_json TEXT NOT NULL, source_json TEXT NOT NULL,
                        verified_by TEXT NOT NULL, verified_at TEXT NOT NULL,
                        active INTEGER NOT NULL DEFAULT 1,
                        PRIMARY KEY (listing_id, feature_key)
                    )
                ''')
                connection.execute('''
                    INSERT INTO verified_micro_location_features
                    VALUES (?, ?, ?, ?, ?, ?, 1)
                ''', ('17', 'access_type', json.dumps('alley'), json.dumps(_source()),
                      'admin@example.test', datetime.now(timezone.utc).isoformat()))
            connection.close()
            store = MicroLocationStore(path)
            self.assertEqual(store.verified_feature_snapshot(), {})
            with sqlite3.connect(path) as connection:
                active, value = connection.execute(
                    'SELECT active,value_json FROM verified_micro_location_features'
                ).fetchone()
            connection.close()
            self.assertEqual(active, 0)
            self.assertEqual(json.loads(value), 'alley')


class MicroLocationAPITests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='homenest-micro-api-')
        self.addCleanup(self.temporary.cleanup)
        self.records = [_listing(1, 9_000_000_000), _listing(2, 10_000_000_000),
                        _listing(3, 11_000_000_000), _listing(4, 12_000_000_000)]
        environment = patch.dict(os.environ, {
            'AUTH_OIDC_ISSUER': 'https://identity.example.test',
            'AUTH_OIDC_CLIENT_ID': 'homenest-client',
            'AUTH_ADMIN_GROUPS': 'homenest-admin',
            'AUTH_MANAGER_GROUPS': 'homenest-manager',
            'HOMENEST_MICRO_LOCATION_DB': str(Path(self.temporary.name) / 'micro.sqlite3'),
        })
        environment.start()
        self.addCleanup(environment.stop)
        verifier = patch_api('verify_id_token', side_effect=self.verify_test_token)
        verifier.start()
        self.addCleanup(verifier.stop)
        data = patch_api('load_properties', return_value=self.records)
        data.start()
        self.addCleanup(data.stop)
        self.client = TestClient(api.app)
        self.addCleanup(self.client.close)

    @staticmethod
    def verify_test_token(token):
        from fastapi import HTTPException
        roles = {
            'user-token': [],
            'manager-token': ['homenest-manager'],
            'admin-token': ['homenest-admin'],
        }
        if token not in roles:
            raise HTTPException(401, 'Invalid test token')
        return {
            'sub': token, 'iss': 'https://identity.example.test',
            'aud': 'homenest-client', 'groups': roles[token],
        }

    @staticmethod
    def headers(token):
        return {'Authorization': f'Bearer {token}'}

    def test_location_feature_catalog_is_authenticated_and_descriptive(self):
        self.assertEqual(self.client.get('/api/v1/valuation/location-features').status_code, 401)
        response = self.client.get('/api/v1/valuation/location-features',
                                   headers=self.headers('user-token'))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()['gis']['coordinate_distance_used_for_price'])
        self.assertEqual(response.json()['minimum_micro_samples'], 3)

    def test_admin_evidence_drives_micro_estimate_without_changing_baseline_api(self):
        sources = {field: _source() for field in FEATURES}
        for identifier in (1, 2, 3):
            saved = self.client.post(
                f'/api/v1/admin/listings/{identifier}/micro-location-features',
                json={'features': FEATURES, 'sources': sources},
                headers=self.headers('admin-token'),
            )
            self.assertEqual(saved.status_code, 200, saved.text)

        payload = {'subject': {'listing_id': 4, 'micro_features': FEATURES}}
        response = self.client.post('/api/v1/valuation/micro-location', json=payload,
                                    headers=self.headers('user-token'))
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result['status'], 'micro_comparables')
        self.assertEqual(result['unit_price_vnd_m2'], 100_000_000)
        self.assertEqual(result['confidence']['verified_micro_sample_count'], 3)

        self.records[0]['title'] = 'Tin đăng đã đổi sang bất động sản khác'
        stale = self.client.post('/api/v1/valuation/micro-location', json=payload,
                                 headers=self.headers('user-token'))
        self.assertEqual(stale.status_code, 200, stale.text)
        self.assertEqual(stale.json()['status'], 'baseline_fallback')
        self.records[0]['title'] = 'Nhà phố khảo sát 1'

        baseline = self.client.post(
            '/api/v1/valuations',
            json={'location': 'Phường thử nghiệm', 'type': 'Nhà phố', 'area': 100},
            headers=self.headers('user-token'),
        )
        self.assertEqual(baseline.status_code, 200)
        self.assertEqual(baseline.json()['method'], 'comparable-median-v1')

    def test_compare_and_privilege_boundaries(self):
        payload = {'left': {'listing_id': 1}, 'right': {'listing_id': 2}}
        denied = self.client.post('/api/v1/valuation/compare', json=payload,
                                  headers=self.headers('admin-token'))
        self.assertEqual(denied.status_code, 403)
        compared = self.client.post('/api/v1/valuation/compare', json=payload,
                                    headers=self.headers('user-token'))
        self.assertEqual(compared.status_code, 200, compared.text)
        self.assertFalse(compared.json()['comparison']['causal'])
        same = self.client.post('/api/v1/valuation/compare',
                                json={'left': {'listing_id': 1}, 'right': {'listing_id': 1}},
                                headers=self.headers('user-token'))
        self.assertEqual(same.status_code, 422)
        denied_verification = self.client.post(
            '/api/v1/admin/listings/1/micro-location-features',
            json={'features': FEATURES, 'sources': {field: _source() for field in FEATURES}},
            headers=self.headers('user-token'),
        )
        self.assertEqual(denied_verification.status_code, 403)


if __name__ == '__main__':
    unittest.main()
