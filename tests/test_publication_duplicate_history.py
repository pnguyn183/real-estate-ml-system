"""Same-owner repost evidence persists deletion without merging other units."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from homenest.listings import publication_duplicate_history as history
from homenest.data import storage


def listing(**changes):
    return {**{'id': 1, 'property_uid': 'original-uid', 'user_id': 'seller@example.test',
        'title': 'Căn hộ minh họa', 'type': 'Căn hộ', 'status': 'Cho thuê', 'rental_period': 'month',
        'price': 20_000_000, 'area': 80.0, 'province_code': '01', 'province': 'Thành phố Hà Nội',
        'ward_code': '00004', 'ward': 'Phường Ba Đình', 'street': 'Phan Đình Phùng',
        'house_number': '12/3A', 'apartment_number': 'A1203', 'contact': '0912345678',
        'created_at': '2026-11-01T10:00:00+07:00', 'publication_status': 'published'}, **changes}


class OwnSubmissionHistoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='publication-history-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / 'properties.json'
        patcher = patch.object(storage, 'DATA_FILE', self.path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def repost(self, **changes):
        return listing(**{**{'id': 2, 'property_uid': 'new-uid', 'title': 'Tiêu đề hoàn toàn mới',
                             'price': 35_000_000}, **changes})

    def test_same_unit_repost_is_evidence_even_after_catalog_deletion_and_changed_price_title(self):
        original = listing()
        history.remember_submission(original)
        result = history.review_own_history(self.repost(), [])
        self.assertEqual(result['status'], 'needs_admin_review')
        self.assertEqual(result['candidate_count'], 1)
        self.assertEqual(result['matches'][0]['snapshot']['title'], original['title'])
        self.assertEqual(result['matches'][0]['snapshot']['price'], original['price'])
        self.assertIn('không chỉ cùng tòa nhà', ' '.join(result['matches'][0]['evidence']))

    def test_legitimate_edit_with_same_uid_is_not_a_repost_and_numeric_id_reuse_is(self):
        history.remember_submission(listing())
        self.assertEqual(history.review_own_history(listing(price=28_000_000))['candidate_count'], 0)
        reused = history.review_own_history(self.repost(id=1))
        self.assertEqual(reused['candidate_count'], 1)

    def test_other_owners_units_house_numbers_wards_types_or_periods_are_not_merged(self):
        history.remember_submission(listing())
        variants = ({'user_id': 'another@example.test'}, {'apartment_number': 'A1204'},
                    {'house_number': '123A'}, {'house_number': '12-3A'},
                    {'ward_code': '00008', 'ward': 'Phường Ngọc Hà'}, {'type': 'Nhà phố'},
                    {'status': 'Bán'}, {'rental_period': 'year'})
        for changes in variants:
            with self.subTest(changes=changes):
                result = history.review_own_history(self.repost(**changes))
                self.assertEqual(result['candidate_count'], 0)

    def test_title_phone_and_building_alone_never_prove_same_apartment(self):
        original = listing(apartment_number='')
        result = history.review_own_history(self.repost(apartment_number=''), [original])
        self.assertEqual(result['status'], 'insufficient_identity')
        self.assertEqual(result['matches'], [])

    def test_current_unarchived_record_is_compared_without_creating_a_database(self):
        result = history.review_own_history(self.repost(), [listing()])
        self.assertEqual(result['candidate_count'], 1)
        self.assertFalse((self.root / 'publication_submissions.sqlite3').exists())

    def test_canonical_codes_names_aliases_and_street_prefixes_match(self):
        original = listing(province_code=None, province='Hà Nội', ward_code=None,
                           ward='Ba Đình', street='Đường Phan Đình Phùng', house_number='12 / 3A')
        history.remember_submission(original)
        self.assertEqual(history.review_own_history(self.repost())['candidate_count'], 1)

    def test_legacy_numbered_address_and_apartment_alias_match_without_guessing_from_title(self):
        legacy = listing(house_number='', street='', address='12/3A Phan Đình Phùng, Phường Ba Đình, Hà Nội',
                         apartment_number='', unit_number='A1203')
        self.assertEqual(history.review_own_history(self.repost(), [legacy])['candidate_count'], 1)
        legacy['address'] = 'Phan Đình Phùng, Hà Nội'
        self.assertEqual(history.review_own_history(self.repost(), [legacy])['candidate_count'], 0)

    def test_legacy_legitimate_edit_is_excluded_only_when_id_and_creation_match(self):
        original = listing(property_uid=None)
        self.assertEqual(history.review_own_history(original, [deepcopy(original)])['candidate_count'], 0)
        reused = {**original, 'created_at': '2026-11-05T10:00:00+07:00'}
        self.assertEqual(history.review_own_history(reused, [original])['candidate_count'], 1)

    def test_legacy_record_without_uuid_or_creation_stamp_does_not_match_its_own_archive(self):
        original = listing(property_uid=None, created_at=None)
        history.remember_submission(original)
        result = history.review_own_history(original, [original])
        self.assertEqual(result['status'], 'clear')
        self.assertEqual(result['candidate_count'], 0)
        # New editor submissions always carry a UUID, even when IDs are reused.
        new = self.repost(id=original['id'], created_at=None)
        self.assertEqual(history.review_own_history(new)['candidate_count'], 1)

    def test_remember_is_idempotent_and_concurrent_writers_do_not_duplicate_a_version(self):
        with ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(lambda _: history.remember_submission(listing()), range(8)))
        path = self.root / 'publication_submissions.sqlite3'
        with closing(sqlite3.connect(path)) as connection:
            self.assertEqual(connection.execute('SELECT count(*) FROM publication_submission_history').fetchone()[0], 1)
            self.assertEqual(connection.execute('SELECT revision FROM publication_submission_owner_meta').fetchone()[0], 1)
        self.assertFalse(history.remember_submission(listing())['recorded'])

    def test_multiple_historical_edits_are_one_candidate_and_live_match_is_not_double_counted(self):
        original = listing()
        history.remember_submission(original)
        history.remember_submission({**original, 'price': 25_000_000})
        result = history.review_own_history(self.repost(), [original])
        self.assertEqual(result['candidate_count'], 1)
        self.assertEqual(len(result['matches']), 1)

    def test_fingerprint_ignores_unrelated_owner_and_unrelated_address_but_binds_relevant_evidence(self):
        history.remember_submission(listing())
        before = history.review_own_history(self.repost())['fingerprint']
        history.remember_submission(listing(id=20, property_uid='other-owner', user_id='other@example.test'))
        history.remember_submission(listing(id=30, property_uid='other-house', house_number='90'))
        self.assertEqual(history.review_own_history(self.repost())['fingerprint'], before)
        history.remember_submission(listing(id=40, property_uid='same-physical-place'))
        self.assertNotEqual(history.review_own_history(self.repost())['fingerprint'], before)

    def test_match_list_is_bounded_and_truncation_is_explicit(self):
        for index in range(history.MAX_MATCHES + 3):
            history.remember_submission(listing(id=index + 100, property_uid=f'old-{index}'))
        result = history.review_own_history(self.repost())
        self.assertEqual(len(result['matches']), history.MAX_MATCHES)
        self.assertEqual(result['candidate_count'], history.MAX_MATCHES + 3)
        self.assertTrue(result['truncated'])
        self.assertEqual(result['status'], 'needs_admin_review')

    def test_store_failure_never_returns_clear_and_secrets_are_not_retained(self):
        secret_record = listing(password='private', access_token='private', nested={'password': 'private'})
        history.remember_submission(secret_record)
        result = history.review_own_history(self.repost())
        self.assertNotIn('private', str(result))
        with patch.object(history, '_connection', side_effect=sqlite3.OperationalError('sensitive path')):
            failed = history.review_own_history(self.repost())
        self.assertEqual(failed['status'], 'needs_admin_review')
        self.assertFalse(failed['history_available'])
        self.assertNotIn('sensitive', str(failed))

    def test_later_post_cannot_make_the_original_post_a_duplicate_when_worker_runs_late(self):
        first = listing(publication_review_job={'job_id': 'job-first', 'queued_at': '2026-11-05T02:00:00Z'})
        second = self.repost(publication_review_job={'job_id': 'job-second', 'queued_at': '2026-11-05T02:00:01Z'})
        history.remember_submission(first)
        history.remember_submission(second)
        self.assertEqual(history.review_own_history(first, [first, second])['candidate_count'], 0)
        self.assertEqual(history.review_own_history(second, [first, second])['candidate_count'], 1)


if __name__ == '__main__':
    unittest.main()
