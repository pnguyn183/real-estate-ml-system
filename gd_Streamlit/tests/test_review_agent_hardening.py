"""Hostile evidence, ambiguous identities and audit retries stay contained."""

from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from homenest.listings import listing_review
from homenest.review import review_service
from homenest.data import storage
from tests.test_review_service import property_pair


class EvidenceBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.records = property_pair()

    def test_malformed_records_are_excluded_without_breaking_valid_cases(self):
        hostile = [None, 'text', [], {'_review_normalized': True},
                   {'_review_normalized': True, 'raw': {}, 'source': []}]
        report = review_service.scan_listings(self.records + hostile)
        self.assertEqual(len(report['cases']), 1)
        self.assertEqual(report['rejected_count'], len(hostile))
        json.dumps(review_service.public_report(report), allow_nan=False)

    def test_normalized_marker_cannot_override_derived_numeric_or_identity_fields(self):
        normalized = listing_review.normalize_listing(self.records[0])
        changed = {**normalized, 'price': 1, 'unit_price': 1, 'key': 'catalog:forged',
                   'status': 'Cho thuê', 'latitude': float('nan')}
        self.assertEqual(listing_review.normalize_listing(changed), normalized)
        raw = {**self.records[0], '_review_source': 'market'}
        self.assertEqual(listing_review.normalize_listing(raw)['source'], 'catalog')

    def test_conflicting_repeated_identity_is_quarantined_in_either_order(self):
        conflicting = {**self.records[0], 'price': 9_000_000_000}
        for records in (self.records + [conflicting], [conflicting] + self.records):
            with self.subTest(order=records[0]['price']):
                report = review_service.scan_listings(records)
                self.assertEqual(report['scanned_count'], 1)
                self.assertEqual(report['identity_conflict_count'], 1)
                self.assertEqual(report['rejected_count'], 2)
                self.assertEqual(report['cases'], [])

    def test_identical_repeated_records_do_not_create_false_conflicts(self):
        report = review_service.scan_listings(self.records + deepcopy(self.records))
        self.assertEqual(report['scanned_count'], 2)
        self.assertEqual(report['identity_conflict_count'], 0)
        self.assertEqual(len(report['cases']), 1)

    def test_source_alias_evidence_changes_invalidate_fingerprint(self):
        original = review_service.scan_listings(self.records)['cases'][0]['fingerprint']
        for field, value in (('phone', '0911111111'), ('contact_phone', '0922222222'),
                             ('image_hashes', ['new-source-image']), ('apartment_number', 'A-001'),
                             ('training_excluded', True), ('validation_errors', ['needs-review'])):
            changed = deepcopy(self.records)
            changed[0][field] = value
            with self.subTest(field=field):
                case = review_service.scan_listings(changed)['cases'][0]
                self.assertNotEqual(case['fingerprint'], original)

    def test_nested_evidence_dictionary_order_does_not_invalidate_fingerprint(self):
        left = deepcopy(self.records)
        right = deepcopy(self.records)
        left[0]['validation_errors'] = [{'a': 1, 'b': 2}]
        right[0]['validation_errors'] = [{'b': 2, 'a': 1}]
        self.assertEqual(review_service.scan_listings(left)['evidence_version'],
                         review_service.scan_listings(right)['evidence_version'])

    def test_reordered_snapshot_keeps_pair_sides_and_fingerprint_stable(self):
        original = review_service.scan_listings(self.records)['cases'][0]
        reordered = review_service.scan_listings(list(reversed(self.records)))['cases'][0]
        self.assertEqual(original['left']['key'], reordered['left']['key'])
        self.assertEqual(original['fingerprint'], reordered['fingerprint'])

    def test_scan_limit_uses_real_date_order_across_utc_offsets(self):
        records = [{**self.records[0], 'id': 1, 'observed_at': '2026-10-30T09:00:00+07:00'},
                   {**self.records[1], 'id': 2, 'observed_at': '2026-10-30T03:00:00+00:00'},
                   {**self.records[0], 'id': 3, 'observed_at': '2026-10-30T02:30:00+00:00'}]
        with patch.object(review_service, 'MAX_SCAN_RECORDS', 2):
            report = review_service.scan_listings(records)
        self.assertEqual({report['cases'][0][side]['id'] for side in ('left', 'right')}, {2, 3})

    def test_input_consumption_is_bounded_even_for_an_infinite_source(self):
        consumed = []

        def records():
            index = 0
            while True:
                consumed.append(index)
                yield {**self.records[0], 'id': index}
                index += 1

        with patch.object(review_service, 'MAX_INPUT_RECORDS', 3):
            report = review_service.scan_listings(records())
        self.assertEqual(consumed, [0, 1, 2, 3])
        self.assertEqual(report['scanned_count'], 3)
        self.assertTrue(report['input_truncated'])
        self.assertTrue(report['truncated'])

    def test_oversized_text_is_excluded_without_using_a_matching_prefix(self):
        oversized = {**self.records[0], 'id': 500,
                     'description': 'x' * (listing_review.MAX_DESCRIPTION_TEXT + 1)}
        report = review_service.scan_listings(self.records + [oversized])
        self.assertEqual(report['scanned_count'], 2)
        self.assertEqual(report['rejected_count'], 1)
        with patch.object(listing_review, 'SequenceMatcher', side_effect=AssertionError('unbounded similarity')):
            self.assertEqual(listing_review._similar('a' * 3000, 'a' * 2999 + 'b'), 0)

    def test_large_image_arrays_and_image_values_are_excluded(self):
        for field in ('images', 'image_hashes'):
            for value in (['source-image'] * (listing_review.MAX_IMAGE_EVIDENCE + 1),
                          ['x' * (listing_review.MAX_FIELD_TEXT + 1)]):
                with self.subTest(field=field, count=len(value)):
                    record = {**self.records[0], 'id': 500, field: value}
                    report = review_service.scan_listings(self.records + [record])
                    self.assertEqual(report['rejected_count'], 1)
                    self.assertEqual(report['scanned_count'], 2)

    def test_malformed_json_field_shapes_and_extreme_numbers_remain_serializable(self):
        from tests.test_listing_review import listing, references, NOW
        values = [None, True, False, [], {}, ['x'], {'x': 'y'}, '', 'nan',
                  float('nan'), float('inf'), -float('inf'), 1e308, 1e-308, -1e308, 0]
        fields = ('id', 'type', 'property_type', 'status', 'transaction_type', 'images',
                  'image_hashes', 'observed_at', 'created_at', 'price', 'price_vnd', 'area',
                  'area_m2', 'url', 'canonical_url', 'is_synthetic', 'source_type',
                  'generated_by', 'training_excluded', 'validation_errors', 'unit',
                  'unit_number', 'apartment_number', 'contact', 'phone', 'contact_phone',
                  'title', 'description', 'location', 'street', 'province', 'district',
                  'latitude', 'longitude', '_review_normalized', 'raw', 'source')
        for field in fields:
            for value in values:
                with self.subTest(field=field, value=value):
                    records = [listing(**{field: value}), listing(2, price=1e10)] + references()
                    result = review_service.scan_listings(records, now=NOW)
                    json.dumps(review_service.public_report(result), allow_nan=False)

    def test_nontext_observation_date_stays_invalid_instead_of_becoming_undated(self):
        normalized = listing_review.normalize_listing({**self.records[0], 'observed_at': ['invalid']})
        self.assertEqual(normalized['observed_at'], 'invalid-date')

    def test_invalid_url_forms_do_not_become_rendered_source_links(self):
        for url in ('https://example.com:bad/a', 'https://example.com\\@evil.test/a',
                    'javascript:alert(1)', 'https://name:secret@example.com/a'):
            with self.subTest(url=url):
                record = listing_review.normalize_listing({**self.records[0], 'url': url})
                self.assertEqual(record['url'], '')


class AuditBoundaryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='homenest-audit-boundary-')
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'properties.json'
        isolation = patch.object(storage, 'DATA_FILE', self.path)
        isolation.start()
        self.addCleanup(isolation.stop)
        self.report = review_service.scan_listings(property_pair())
        case = self.report['cases'][0]
        self.payload = dict(case_id=case['case_id'], fingerprint=case['fingerprint'],
                            actor='admin@example.test', decision='needs_verification', note='Đã liên hệ.')

    def test_retried_identical_decision_returns_original_event(self):
        first = review_service.save_decision(self.report, **self.payload)
        retry = review_service.save_decision(self.report, **self.payload)
        self.assertEqual(first, retry)
        self.assertEqual(review_service.decision_history(), [first])
        changed = review_service.save_decision(self.report, **{**self.payload, 'note': 'Đã xác minh giấy tờ.'})
        self.assertEqual(review_service.decision_history(), [first, changed])

    def test_invalid_decision_shapes_raise_value_error_before_writing(self):
        for field, value in (('actor', None), ('actor', True), ('note', None), ('note', []),
                             ('decision', {}), ('case_id', None), ('fingerprint', 'invalid')):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                review_service.save_decision(self.report, **{**self.payload, field: value})
        self.assertFalse(self.path.with_name('listing_review_decisions.json').exists())

    def test_malformed_audit_schema_blocks_append_and_preserves_original_bytes(self):
        audit = self.path.with_name('listing_review_decisions.json')
        for malformed in ([{}], [{**self.payload, 'created_at': 'not-a-date'}],
                          [{**self.payload, 'created_at': datetime.now().isoformat()}]):
            with self.subTest(malformed=malformed):
                original = json.dumps(malformed, ensure_ascii=False).encode()
                audit.write_bytes(original)
                with self.assertRaises(storage.DataStoreError):
                    review_service.attach_decisions(deepcopy(self.report))
                with self.assertRaises(storage.DataStoreError):
                    review_service.save_decision(self.report, **self.payload)
                self.assertEqual(audit.read_bytes(), original)


if __name__ == '__main__':
    unittest.main()
