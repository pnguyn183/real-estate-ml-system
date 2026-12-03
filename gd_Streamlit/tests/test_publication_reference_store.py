"""Only explicit, administrator-verified price evidence can enter the gate."""

from copy import deepcopy
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest
import sqlite3

from homenest.publication.reference_store import (PublicationReferenceStore, normalize_reference_row,
    parse_reference_upload, template_reference_csv)


NOW = datetime(2026, 11, 3, 13, tzinfo=timezone.utc)


def government(**changes):
    # A fixture value, never loaded into the actual reference store.
    return {'reference_id': 'fixture-road', 'source_kind': 'government_land',
            'province': 'TP.HCM', 'ward': 'Phường mẫu', 'street': 'Đường thử nghiệm',
            'segment_from': 'Trọn đường', 'segment_to': 'Trọn đường',
            'land_use': 'residential', 'property_type': 'Đất nền', 'access_type': 'frontage',
            'price_vnd_per_m2': 10_000_000, 'area_basis': 'land', 'transaction': 'sale',
            'price_period': 'total', 'document_number': 'TEST-REFERENCE-NOT-REAL',
            'source_clause': 'Dòng minh họa kiểm thử',
            'source_url': 'https://congbao.hochiminhcity.gov.vn/test-reference',
            'effective_from': '2026-01-01', **changes}


def market(**changes):
    return government(**{'source_kind': 'market', 'document_number': '', 'source_clause': '',
                         'reference_id': 'market-fixture', 'property_type': 'Căn hộ', 'area_basis': 'floor',
                         'transaction': 'rent', 'price_period': 'month', 'observed_at': '2026-11-01',
                         'source_url': 'https://example.test/listing/1', 'listing_id': 'listing-1', 'owner_id': 'owner-1',
                         **changes})


class PublicationReferenceStoreTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='publication-reference-test-')
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / 'references.sqlite3'
        self.store = PublicationReferenceStore(self.path)

    def add(self, rows=None, **kwargs):
        return self.store.import_rows(rows or [government()], actor='admin@example.test',
                                      verify_sources=True, now=NOW, **kwargs)

    def test_empty_store_has_default_twenty_percent_hold_policy_and_no_fabricated_prices(self):
        result = self.store.snapshot(now=NOW)
        self.assertEqual(result['references'], [])
        self.assertEqual(result['revision'], 0)
        self.assertEqual(result['policy'], {'tolerance_pct': 20.0, 'missing_reference_action': 'hold',
                                          'market_max_age_days': 90, 'min_market_samples': 3,
                                          'publication_mode': 'manual'})

    def test_locality_query_keeps_other_provinces_out_of_the_engine_scan_budget(self):
        from homenest.publication.price_review import review_publication_price
        from tests.test_publication_price_review import subject
        for batch in range(2):
            self.add([government(reference_id=f'other-{batch}-{index}', province='Hà Nội',
                                 ward='Phường khác', street='Đường khác') for index in range(1000)])
        self.add()
        context = subject(street='Đường thử nghiệm', price=1_000_000_000)
        selected = self.store.snapshot(now=NOW, context=context)
        self.assertEqual(len(self.store.snapshot(now=NOW)['references']), 2001)
        self.assertEqual([row['reference_id'] for row in selected['references']], ['fixture-road'])
        report = review_publication_price(context, selected['references'], selected['policy'], now=NOW)
        self.assertEqual(report['government_reference']['status'], 'matched')
        self.assertEqual(report['decision'], 'needs_review')  # A land table is not market evidence.
        for changes in ({'ward': 'Phường khác'}, {'street': 'Đường khác'}, {'province': None}):
            self.assertEqual(self.store.snapshot(now=NOW, context={**context, **changes})['references'], [])

    def test_locality_index_migration_preserves_existing_source_versions(self):
        legacy = self.path.with_name('legacy.sqlite3')
        with closing(sqlite3.connect(legacy)) as connection:
            connection.execute('''CREATE TABLE publication_references (
                reference_id TEXT PRIMARY KEY,payload TEXT NOT NULL,source_verified INTEGER NOT NULL,
                verified_by TEXT NOT NULL,verified_at TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 1,
                version INTEGER NOT NULL DEFAULT 1)''')
            connection.execute('INSERT INTO publication_references VALUES (?,?,?,?,?,?,?)',
                ('fixture-road', json.dumps(government()), 1, 'admin@example.test', NOW.isoformat(), 1, 3))
            connection.commit()
        migrated = PublicationReferenceStore(legacy)
        result = migrated.snapshot(now=NOW, context={'province': 'THÀNH PHỐ HỒ CHÍ MINH',
                                                    'ward': 'Phường mẫu', 'street': 'Đường thử nghiệm'})
        self.assertEqual(len(result['references']), 1)
        self.assertEqual(result['references'][0]['version'], 3)
        self.assertEqual(result['references'][0]['verified_by'], 'admin@example.test')

    def test_import_verifies_only_from_server_owned_arguments_and_preserves_raw_inputs(self):
        row = government()
        before = deepcopy(row)
        self.add([row])
        evidence = self.store.snapshot(now=NOW)['references'][0]
        self.assertTrue(evidence['source_verified'])
        self.assertEqual(evidence['verified_by'], 'admin@example.test')
        self.assertEqual(evidence['version'], 1)
        self.assertEqual(row, before)
        for metadata in ('source_verified', 'verified_by', 'verified_at', 'active', 'version'):
            with self.subTest(metadata=metadata), self.assertRaises(ValueError):
                self.add([government(**{metadata: True})])
        self.assertEqual(len(self.store.list_references()), 1)

    def test_unverified_future_expired_and_deactivated_rows_never_become_active_evidence(self):
        self.store.import_rows([government()], actor='admin', verify_sources=False, now=NOW)
        self.assertEqual(self.store.snapshot(now=NOW)['references'], [])
        self.assertFalse(self.store.list_references(now=NOW)[0]['source_verified'])
        self.add([government(reference_id='future', effective_from='2027-01-01'),
                  government(reference_id='expired', effective_to='2026-01-02'),
                  government(reference_id='current')])
        self.assertEqual([r['reference_id'] for r in self.store.snapshot(now=NOW)['references']], ['current'])
        self.store.deactivate_reference('current', actor='admin', now=NOW)
        self.assertEqual(self.store.snapshot(now=NOW)['references'], [])
        self.assertEqual(len(self.store.list_references(now=NOW)), 4)

    def test_government_rows_cannot_masquerade_as_rent_or_house_prices_and_need_official_source(self):
        for changes in ({'source_url': 'https://fake-government.example.test/prices'},
                        {'source_url': 'https://chinhphu.vn.fake.test/prices'},
                        {'source_url': 'https://chinhphu.vn@fake.test/prices'},
                        {'source_url': 'javascript:alert(1)'}, {'source_url': 'https://127.0.0.1/private'},
                        {'transaction': 'rent', 'price_period': 'month'},
                        {'property_type': 'Nhà phố'}, {'area_basis': 'floor'},
                        {'document_number': ''}, {'source_clause': ''},
                        {'effective_from': '2026-02-30'}, {'effective_to': '2025-01-01'},
                        {'segment_from': ''}, {'segment_to': ''}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.add([government(**changes)])
        self.assertEqual(self.store.snapshot(now=NOW)['references'], [])

    def test_market_rows_retain_transaction_unit_independent_id_and_explicit_observation(self):
        self.add([market()])
        row = self.store.snapshot(now=NOW)['references'][0]
        self.assertEqual((row['source_kind'], row['area_basis'], row['price_period']), ('market', 'floor', 'month'))
        self.assertEqual((row['listing_id'], row['owner_id']), ('listing-1', 'owner-1'))
        self.assertEqual(row['observed_at'], '2026-10-31T17:00:00+00:00')
        for changes in ({'observed_at': '2027-01-01'}, {'observed_at': '2026-11-01T12:00:00'},
                        {'listing_id': ''}, {'owner_id': ''}, {'price_period': 'total'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.add([market(**changes)])

    def test_numeric_conditions_are_finite_strict_and_interval_boundaries_are_explicit(self):
        valid = government(access_type='alley', position_code='VT3', terrain='flat', road_surface='paved',
                           alley_width_min_m=3, alley_width_max_m=5, road_distance_min_m=0,
                           road_distance_max_m=100, alley_turns_min=1, alley_turns_max=1)
        self.add([valid])
        row = self.store.snapshot(now=NOW)['references'][0]
        self.assertEqual(row['alley_width_max_m'], 5)
        for changes in ({'price_vnd_per_m2': True}, {'price_vnd_per_m2': float('nan')},
                        {'price_vnd_per_m2': float('inf')}, {'price_vnd_per_m2': 0},
                        {'alley_width_min_m': 5, 'alley_width_max_m': 5},
                        {'road_distance_min_m': -1}, {'alley_turns_min': 1.5},
                        {'adverse_factors': ['invented free text']}, {'terrain': 'made_up'},
                        {'access_type': 'frontage'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.add([{**valid, **changes}])

    def test_import_batch_is_atomic_and_versions_audit_and_global_revision_advance(self):
        self.add()
        first = self.store.snapshot(now=NOW)
        with self.assertRaises(ValueError):
            self.add([government(price_vnd_per_m2=20_000_000), government(reference_id='invalid', source_clause='')])
        self.assertEqual(self.store.snapshot(now=NOW), first)
        self.add([government(price_vnd_per_m2=12_000_000)])
        second = self.store.snapshot(now=NOW)
        self.assertEqual(second['revision'], 2)
        self.assertEqual(second['references'][0]['version'], 2)
        self.assertEqual(second['references'][0]['price_vnd_per_m2'], 12_000_000)
        self.assertEqual(self.store.audit_history()[0]['details']['reference_ids'], ['fixture-road'])

    def test_policy_changes_are_audited_and_cannot_allow_unverified_publication(self):
        result = self.store.save_policy({'tolerance_pct': 25, 'market_max_age_days': 30}, actor='admin', now=NOW)
        self.assertEqual(result['tolerance_pct'], 25)
        for changes in ({'missing_reference_action': 'warn'}, {'min_market_samples': 2},
                        {'tolerance_pct': True}, {'tolerance_pct': float('inf')},
                        {'market_max_age_days': 0}, {'forged_key': 1}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.store.save_policy(changes, actor='admin', now=NOW)
        self.assertEqual(self.store.snapshot(now=NOW)['policy'], result)
        self.assertEqual(self.store.audit_history()[0]['action'], 'update_policy')

    def test_replace_deactivates_previous_sources_without_erasing_history(self):
        self.add()
        self.add([government(reference_id='new')], replace=True)
        self.assertEqual([r['reference_id'] for r in self.store.snapshot(now=NOW)['references']], ['new'])
        self.assertEqual(len(self.store.list_references(now=NOW)), 2)
        self.assertEqual(len(self.store.audit_history()), 2)

    def test_effective_date_uses_vietnam_calendar(self):
        moment = datetime(2025, 12, 31, 17, tzinfo=timezone.utc)
        self.store.import_rows([government()], actor='admin', verify_sources=True, now=moment)
        self.assertEqual(len(self.store.snapshot(now=moment)['references']), 1)

    def test_concurrent_imports_preserve_both_sources_and_reference_revision(self):
        def add(identifier):
            store = PublicationReferenceStore(self.path)
            return store.import_rows([government(reference_id=identifier)], actor='admin',
                                      verify_sources=True, now=NOW)
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(add, ['first', 'second']))
        snapshot = self.store.snapshot(now=NOW)
        self.assertEqual(snapshot['revision'], 2)
        self.assertEqual([row['reference_id'] for row in snapshot['references']], ['first', 'second'])

    def test_locked_snapshot_keeps_policy_revision_stable_for_the_publish_transaction(self):
        self.add()
        with self.store.locked_snapshot(now=NOW) as snapshot:
            self.assertEqual(snapshot['revision'], 1)
            self.assertEqual(snapshot['policy']['tolerance_pct'], 20)
            self.assertEqual(snapshot['references'][0]['reference_id'], 'fixture-road')
        self.store.save_policy({'tolerance_pct': 25}, actor='admin', now=NOW)
        self.assertEqual(self.store.snapshot(now=NOW)['revision'], 2)


class ReferenceUploadTests(unittest.TestCase):
    def test_csv_template_and_json_roundtrip_have_no_live_reference_defaults(self):
        template = template_reference_csv().decode('utf-8-sig')
        self.assertEqual(len(template.splitlines()), 1)
        self.assertIn('source_clause', template)
        raw = government()
        parsed = parse_reference_upload(json.dumps([raw]).encode(), 'prices.json')
        self.assertEqual(normalize_reference_row(parsed[0], now=NOW)['price_vnd_per_m2'], 10_000_000)

    def test_csv_parses_only_declared_numeric_and_json_list_fields(self):
        content = b'price_vnd_per_m2,alley_turns_min,adverse_factors\r\n10000000,2,"[""noise""]"\r\n'
        row = parse_reference_upload(content, 'data.csv')[0]
        self.assertEqual(row, {'price_vnd_per_m2': 10_000_000.0, 'alley_turns_min': 2.0, 'adverse_factors': ['noise']})

    def test_unsupported_columns_corrupt_shapes_and_large_files_rejected(self):
        for content, filename in ((b'source_verified\ntrue\n', 'data.csv'),
                                  (b'a,a\n1,2\n', 'data.csv'),
                                  (b'price_vnd_per_m2\n1,2\n', 'data.csv'),
                                  (b'{}', 'data.json'), (b'[]', 'data.json'),
                                  (b'[{"source_url":"a","source_url":"b"}]', 'data.json'),
                                  (b'[true]', 'data.json'), (b'[]', 'data.txt'),
                                  (b'x' * (2 * 1024 * 1024 + 1), 'data.json')):
            with self.subTest(filename=filename, length=len(content)), self.assertRaises(ValueError):
                parse_reference_upload(content, filename)


if __name__ == '__main__':
    unittest.main()
