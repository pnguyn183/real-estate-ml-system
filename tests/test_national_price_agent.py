"""Nationwide review never implies national completeness or invented prices."""

from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

import api
from homenest.national_price import national_price_view
from homenest.national_price.national_price_agent import national_coverage, build_national_assessment, review_micro_evidence
from homenest.national_price.national_price_import import parse_national_pack
from homenest.valuation.micro_location_store import MicroLocationStore, property_fingerprint
from homenest.listings.publication_price_review import DEFAULT_POLICY
from homenest.listings.publication_reference_store import PublicationReferenceStore
from homenest.listings.publication_review_agent import analyze_publication
from homenest.listings import publication_service as service
from homenest.listings.publication_visibility import is_public_listing
from homenest.data import storage
from tests.test_publication_price_review import NOW, subject, reference, market
from tests.test_publication_service import importable_reference


def source():
    return {'kind': 'field_inspection', 'title': 'TEST FIXTURE ONLY',
            'reference': 'Test record; never a real valuation source', 'observed_at': NOW.isoformat()}


class NationalAgentTests(unittest.TestCase):
    def test_empty_coverage_lists_every_province_without_claiming_completeness(self):
        report = national_coverage([], now=NOW)
        self.assertEqual(report['province_count'], 34)
        self.assertEqual(report['provinces_with_evidence'], 0)
        self.assertFalse(report['nationwide_complete'])
        self.assertTrue(all(row['status'] == 'missing' for row in report['provinces']))
        self.assertEqual(report['source_discovery']['metadata_verified'], 10)
        self.assertEqual(report['source_discovery']['metadata_conflict'], 1)
        self.assertEqual(report['source_discovery']['price_rows_imported'], 0)
        self.assertEqual(report['government_rows'], 0)

    def test_coverage_filters_unverified_expired_future_and_old_market_rows(self):
        rows = [reference(), reference(reference_id='unverified', source_verified=False),
                reference(reference_id='expired', effective_to='2026-01-31'),
                reference(reference_id='future', effective_from='2027-01-01'),
                market(1), market(2, observed_at='2025-11-01T00:00:00Z')]
        report = national_coverage(rows, now=NOW)
        row = next(row for row in report['provinces'] if row['province_code'] == '79')
        self.assertEqual((row['government_rows'], row['market_rows'], row['unusable_rows']), (1, 1, 4))
        self.assertEqual(report['provinces_with_evidence'], 1)
        self.assertFalse(report['nationwide_complete'])

    def test_no_reference_returns_no_fake_price_and_explicit_manual_recommendation(self):
        report = analyze_publication(subject(), {'references': [], 'policy': DEFAULT_POLICY, 'revision': 0}, now=NOW)
        dossier = report['national_assessment']
        self.assertEqual(dossier['recommended_action'], 'verify_before_decision')
        self.assertIsNone(dossier['price_assessment']['benchmark'])
        self.assertFalse(dossier['auto_publish'])
        self.assertTrue(dossier['requires_admin_decision'])
        self.assertEqual(dossier['micro_location']['access_type']['status'], 'declared')

    def test_fake_evidence_in_listing_is_ignored(self):
        record = subject(micro_location_evidence={'access_type': {'value': 'alley', 'provenance': 'verified'}})
        report = analyze_publication(record, {'references': [reference()], 'policy': DEFAULT_POLICY, 'revision': 1}, now=NOW)
        self.assertEqual(report['national_assessment']['evidence']['verified_micro_fields'], [])

    def test_source_needs_chronology_not_just_verified_label(self):
        entry = {'value': 'alley', 'provenance': 'verified', 'verified_by': 'admin',
                 'verified_at': NOW.isoformat(), 'source': source()}
        before = deepcopy(entry)
        valid, _ = review_micro_evidence(subject(), {'access_type': entry}, now=NOW)
        self.assertEqual(valid['access_type']['status'], 'verified')
        entry['source']['observed_at'] = '2027-01-01T00:00:00Z'
        invalid, _ = review_micro_evidence(subject(), {'access_type': entry}, now=NOW)
        self.assertNotEqual(invalid['access_type']['status'], 'verified')
        self.assertEqual(before['source']['observed_at'], NOW.isoformat())

    def test_bulk_pack_validates_all_rows_and_never_accepts_trust_metadata(self):
        pack = parse_national_pack(json.dumps([importable_reference()]).encode(), 'prices.json', now=NOW)
        self.assertEqual(pack['row_count'], 1)
        self.assertEqual(pack['province_codes'], ['79'])
        self.assertFalse(pack['sources_verified'])
        for invalid in ([importable_reference(), importable_reference(price_vnd_per_m2=-1)],
                        [{**importable_reference(), 'source_verified': True}],
                        [importable_reference(), importable_reference()]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                parse_national_pack(json.dumps(invalid).encode(), 'prices.json', now=NOW)

    def test_bulk_pack_rejects_duplicate_keys_nonfinite_and_nonstructured_files(self):
        for content, name in ((b'[{"a":1,"a":2}]', 'x.json'), (b'[NaN]', 'x.json'),
                              (b'%PDF-1.7', 'x.pdf'), (b'a,a\n1,2', 'x.csv')):
            with self.subTest(name=name), self.assertRaises(ValueError):
                parse_national_pack(content, name, now=NOW)


class NationalAgentIntegrationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='national-agent-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for patcher in (patch.dict(os.environ, {'HOMENEST_DATA_DIR': str(self.root),
                         'HOMENEST_MICRO_LOCATION_DB': str(self.root / 'micro_location.sqlite3')}),
                        patch.object(storage, 'DATA_FILE', self.root / 'properties.json')):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.refs = PublicationReferenceStore()
        self.refs.import_rows([importable_reference()], actor='admin', verify_sources=True, now=NOW)
        self.micro = MicroLocationStore()
        storage.save_properties([])

    def reviewed(self):
        record = service.queue_publication(subject())
        storage.save_properties([record])
        with patch.object(service, '_run_analysis', side_effect=lambda record, snapshot, timeout:
                          analyze_publication(record, snapshot)):
            self.assertEqual(service.process_pending_publications(limit=1), 1)
        return storage.load_properties()[0]

    def decide(self, record):
        return service.decide_pending_publication(record['id'], actor='admin', role='Admin',
            decision='approve', reason='Verified the evidence and property documentation.',
            expected_fingerprint=record['pricing_review']['fingerprint'])

    def test_worker_persists_dossier_and_never_auto_publishes(self):
        record = self.reviewed()
        self.assertIn('national_assessment', record['pricing_review'])
        self.assertFalse(is_public_listing(record))
        self.assertTrue(is_public_listing(self.decide(record)))

    def test_verified_alley_overrides_self_declared_frontage_and_invalidates_old_approval(self):
        record = self.reviewed()
        self.micro.save_verified_features(record['id'], {'access_type': 'alley'},
            {'access_type': source()}, property_record=record, actor='admin')
        with self.assertRaises(ValueError):
            self.decide(record)
        current = storage.load_properties()[0]
        self.assertFalse(is_public_listing(current))
        self.assertIsNone(current['pricing_review']['benchmark'])
        self.assertEqual(current['pricing_review']['national_assessment']['micro_location']['access_type']['value'], 'alley')

    def test_property_fingerprint_binds_coordinates_and_nested_features(self):
        record = subject()
        for changes in ({'latitude': 10.2}, {'micro_features': {'floor': 7}}, {'user_id': 'other'}):
            with self.subTest(changes=changes):
                self.assertNotEqual(property_fingerprint(record), property_fingerprint({**record, **changes}))

    def test_evidence_revoked_between_assessment_and_commit_cannot_publish(self):
        from contextlib import contextmanager
        record = service.queue_publication(subject())
        self.micro.save_verified_features(record['id'], {'terrain': 'flat'},
            {'terrain': source()}, property_record=record, actor='admin')
        storage.save_properties([record])
        with patch.object(service, '_run_analysis', side_effect=lambda item, snapshot, timeout:
                          analyze_publication(item, snapshot)):
            service.process_pending_publications(limit=1)
        record = storage.load_properties()[0]
        original_lock = service.locked_micro_evidence

        @contextmanager
        def revoke_before_lock(item):
            self.micro.deactivate_feature(item['id'], 'terrain', actor='admin')
            with original_lock(item) as snapshot:
                yield snapshot

        with patch.object(service, 'locked_micro_evidence', side_effect=revoke_before_lock):
            with self.assertRaisesRegex(ValueError, 'Bằng chứng vị trí vừa thay đổi'):
                self.decide(record)
        self.assertFalse(is_public_listing(storage.load_properties()[0]))

    def test_recheck_is_admin_only_version_checked_and_preserves_private_status(self):
        record = self.reviewed()
        params = {'actor': 'admin', 'expected_fingerprint': record['pricing_review']['fingerprint']}
        with self.assertRaises(PermissionError):
            service.request_publication_recheck(record['id'], role='User', **params)
        with self.assertRaises(ValueError):
            service.request_publication_recheck(record['id'], role='Admin', **{**params, 'expected_fingerprint': 'stale'})
        with patch.object(service, 'ensure_publication_worker') as worker:
            queued = service.request_publication_recheck(record['id'], role='Admin', **params)
            worker.assert_called_once()
        self.assertFalse(is_public_listing(queued))
        self.assertEqual(queued['publication_review_job']['status'], 'queued')

    def test_national_import_is_atomic_on_invalid_second_row(self):
        old = self.refs.snapshot()['revision']
        with self.assertRaises(ValueError):
            self.refs.import_national_rows([importable_reference(reference_id='new'),
                importable_reference(reference_id='bad', price_vnd_per_m2=-1)], actor='admin', verify_sources=True)
        self.assertEqual(self.refs.snapshot()['revision'], old)
        self.assertFalse(any(row['reference_id'] == 'new' for row in self.refs.list_references()))

    def test_admin_apis_deny_users_and_do_not_write_during_preview(self):
        with TestClient(api.app) as client:
            # Dependency override avoids account-store or production-token access.
            api.app.dependency_overrides[api.current_principal] = lambda: {'app_role': 'User', 'sub': 'user'}
            try:
                self.assertEqual(client.get('/api/v1/admin/price-agent/coverage').status_code, 403)
                self.assertEqual(client.get('/api/v1/admin/listings/10/price-review').status_code, 403)
                self.assertEqual(client.post('/api/v1/admin/price-agent/import', json={
                    'filename': 'x.json', 'content': '[]'}).status_code, 403)
            finally:
                api.app.dependency_overrides.clear()

    def test_admin_import_preview_apply_and_coverage_use_authenticated_actor(self):
        api.app.dependency_overrides[api.current_principal] = lambda: {'app_role': 'Admin', 'sub': 'admin-token'}
        self.addCleanup(api.app.dependency_overrides.clear)
        client = TestClient(api.app)
        self.addCleanup(client.close)
        row = importable_reference(reference_id='national-new')
        payload = {'filename': 'sources.json', 'content': json.dumps([row])}
        old_revision = self.refs.snapshot()['revision']
        preview = client.post('/api/v1/admin/price-agent/import', json=payload)
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.json()['mode'], 'dry_run')
        self.assertEqual(self.refs.snapshot()['revision'], old_revision)
        applied = client.post('/api/v1/admin/price-agent/import', json={**payload, 'apply': True, 'verify_sources': True})
        self.assertEqual(applied.status_code, 200, applied.text)
        self.assertEqual(self.refs.audit_history()[0]['actor'], 'admin-token')
        coverage = client.get('/api/v1/admin/price-agent/coverage')
        self.assertEqual(coverage.status_code, 200)
        self.assertEqual(coverage.json()['government_rows'], 2)
        self.assertFalse(coverage.json()['nationwide_complete'])

    def test_admin_dossier_does_not_publish_and_import_rejects_forged_verification(self):
        record = service.queue_publication(subject())
        storage.save_properties([record])
        api.app.dependency_overrides[api.current_principal] = lambda: {'app_role': 'Admin', 'sub': 'admin-token'}
        self.addCleanup(api.app.dependency_overrides.clear)
        client = TestClient(api.app)
        self.addCleanup(client.close)
        response = client.get('/api/v1/admin/listings/10/price-review')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn('national_assessment', response.json())
        self.assertFalse(is_public_listing(storage.load_properties()[0]))
        bad = client.post('/api/v1/admin/price-agent/import', json={
            'filename': 'x.json', 'content': json.dumps([{**importable_reference(), 'verified_by': 'pretend-admin'}]),
            'apply': True, 'verify_sources': True})
        self.assertEqual(bad.status_code, 422)
        self.assertEqual(client.get('/api/v1/admin/listings/999/price-review').status_code, 404)

    def test_bulk_csv_and_json_match_without_writing_in_dry_run(self):
        import csv
        import io
        row = importable_reference()
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=list(row))
        writer.writeheader()
        writer.writerow({key: json.dumps(value) if isinstance(value, list) else value
                         for key, value in row.items()})
        pack = parse_national_pack(output.getvalue().encode('utf-8'), 'x.csv', now=NOW)
        self.assertEqual(pack['rows'][0]['price_vnd_per_m2'], row['price_vnd_per_m2'])

    def test_cli_dry_run_does_not_create_database(self):
        import subprocess
        import sys
        path = self.root / 'sources.json'
        path.write_text(json.dumps([importable_reference()]), encoding='utf-8')
        db = self.root / 'must-not-exist.sqlite3'
        process = subprocess.run([sys.executable, '-X', 'utf8', 'scripts/import_national_prices.py',
            '--file', str(path), '--database', str(db)], cwd=Path(__file__).resolve().parents[1],
            capture_output=True, text=True, encoding='utf-8', timeout=20,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(json.loads(process.stdout)['mode'], 'dry_run')
        self.assertFalse(db.exists())

    def test_dossier_and_coverage_native_ui_render_without_invented_metrics(self):
        report = service.assess_publication(subject())
        app = AppTest.from_string('''
import streamlit as st
from homenest.national_price.national_price_view import render_national_dossier, render_national_coverage
render_national_dossier(st.session_state.report['national_assessment'])
render_national_coverage([], {})
''', default_timeout=10)
        app.session_state.report = report
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertTrue(any('Kết luận đề xuất' in item.value for item in app.subheader))
        self.assertTrue(any(item.value == '0/34' for item in app.metric))


if __name__ == '__main__':
    unittest.main()
