"""Satisfaction schedules, submissions and email leases survive concurrent clients."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from homenest.community.feedback_api import create_feedback_router
from homenest.community import feedback_store as store
from homenest.data import storage


NOW = datetime(2026, 10, 31, 8, tzinfo=timezone.utc)


class FeedbackStoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='feedback-tests-')
        self.addCleanup(directory.cleanup)
        isolation = patch.object(storage, 'DATA_FILE', Path(directory.name) / 'properties.json')
        isolation.start()
        self.addCleanup(isolation.stop)

    def submit(self, actor='user@example.test', **overrides):
        arguments = dict(request_id=str(uuid4()), rating=4, category='agent',
                         comment='Rà soát dễ hiểu.', now=NOW)
        return store.submit_feedback(actor, **(arguments | overrides))

    def test_first_prompt_after_three_active_minutes_then_day_snooze_and_thirty_day_repeat(self):
        first = store.get_feedback_status('user', now=NOW)
        self.assertFalse(first['due'])
        self.assertEqual(datetime.fromisoformat(first['next_due_at']), NOW + timedelta(minutes=3))
        self.assertEqual(first['first_prompt_after_seconds'], 180)
        self.assertFalse(store.get_feedback_status('user', now=NOW + timedelta(days=7))['due'])
        for tick in range(13):
            status = store.heartbeat_feedback('user', now=NOW + timedelta(seconds=tick * 15))
            self.assertEqual(status['active_usage_seconds'], tick * 15)
            self.assertEqual(status['due'], tick == 12)
        first_due = NOW + timedelta(minutes=3)
        snoozed = store.snooze_feedback('user', now=first_due)
        self.assertTrue(snoozed['snoozed'])
        self.assertFalse(snoozed['due'])
        self.assertEqual(datetime.fromisoformat(snoozed['snoozed_until']), first_due + timedelta(days=1))
        self.assertFalse(store.snooze_feedback('user', now=first_due + timedelta(hours=1))['snoozed'])
        submitted_at = first_due + timedelta(days=1)
        self.assertTrue(store.get_feedback_status('user', now=submitted_at)['due'])
        result = self.submit('user', now=submitted_at)
        self.assertFalse(result['status']['due'])
        self.assertIsNone(result['status']['snoozed_until'])
        self.assertEqual(result['status']['active_usage_seconds'], 0)
        repeat_due = submitted_at + timedelta(days=30)
        self.assertFalse(store.get_feedback_status('user', now=repeat_due)['due'])
        for tick in range(13):
            status = store.heartbeat_feedback('user', now=repeat_due + timedelta(seconds=tick * 15))
        self.assertTrue(status['due'])

    def test_overlapping_tabs_share_time_and_concurrent_heartbeats_credit_once(self):
        store.heartbeat_feedback('user', now=NOW)
        for tick in range(1, 7):
            moment = NOW + timedelta(seconds=tick * 15)
            with ThreadPoolExecutor(max_workers=5) as pool:
                statuses = list(pool.map(lambda _: store.heartbeat_feedback('user', now=moment), range(5)))
            self.assertTrue(all(status['active_usage_seconds'] == tick * 15 for status in statuses))
        self.assertFalse(store.get_feedback_status('user', now=NOW + timedelta(hours=2))['due'])
        self.assertEqual(store.get_feedback_status('another-user', now=NOW)['active_usage_seconds'], 0)

    def test_long_gaps_do_not_count_idle_time_and_backward_clocks_cannot_double_credit(self):
        store.heartbeat_feedback('user', now=NOW)
        later = NOW + timedelta(hours=3)
        self.assertEqual(store.heartbeat_feedback('user', now=later)['active_usage_seconds'], 0)
        self.assertEqual(store.heartbeat_feedback('user', now=later + timedelta(seconds=40))['active_usage_seconds'], 30)
        self.assertEqual(store.heartbeat_feedback('user', now=later)['active_usage_seconds'], 30)
        self.assertEqual(store.heartbeat_feedback('user', now=later + timedelta(seconds=55))['active_usage_seconds'], 45)
        # Merely polling the status endpoint cannot simulate application usage.
        self.assertEqual(store.get_feedback_status('user', now=later + timedelta(days=50))['active_usage_seconds'], 45)

    def test_legacy_schedule_migration_preserves_submission_and_existing_snooze(self):
        path = store.database_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        submitted = NOW - timedelta(days=3)
        snoozed = NOW + timedelta(days=4)
        repeat = submitted + timedelta(days=30)
        with closing(sqlite3.connect(path)) as connection:
            connection.execute('''CREATE TABLE feedback_schedule (
                actor TEXT PRIMARY KEY,first_seen_at TEXT NOT NULL,next_due_at TEXT NOT NULL,
                last_submitted_at TEXT,snoozed_until TEXT)''')
            connection.execute('INSERT INTO feedback_schedule VALUES (?,?,?,?,?)',
                ('legacy', (NOW - timedelta(days=20)).isoformat(), repeat.isoformat(),
                 submitted.isoformat(), snoozed.isoformat()))
            connection.commit()
        migrated = store.get_feedback_status('legacy', now=NOW)
        self.assertEqual(migrated['last_submitted_at'], submitted.isoformat())
        self.assertEqual(migrated['snoozed_until'], snoozed.isoformat())
        self.assertEqual(datetime.fromisoformat(migrated['next_due_at']), repeat)
        self.assertEqual(migrated['active_usage_seconds'], 0)
        self.assertFalse(migrated['due'])
        item = self.submit('preserved-rating')['feedback']
        with closing(sqlite3.connect(path)) as connection:
            connection.execute('UPDATE feedback_schedule SET prompt_policy_version=1 WHERE actor=?',
                               ('preserved-rating',))
            connection.commit()
        store.get_feedback_status('preserved-rating', now=NOW)
        self.assertEqual(store.get_feedback(item['id'])['rating'], 4)

    def test_manual_submission_before_due_cooldown_and_idempotent_retries(self):
        request_id = str(uuid4())
        first = self.submit(request_id=request_id)
        repeat = self.submit(request_id=request_id, now=NOW + timedelta(hours=1))
        self.assertTrue(first['created'])
        self.assertFalse(repeat['created'])
        self.assertEqual(first['feedback']['id'], repeat['feedback']['id'])
        with self.assertRaises(store.FeedbackConflictError):
            self.submit(request_id=request_id, rating=1)
        with self.assertRaises(store.FeedbackConflictError):
            self.submit(now=NOW + timedelta(hours=23, minutes=59))
        self.assertTrue(self.submit(now=NOW + timedelta(hours=24))['created'])
        self.assertEqual(store.list_feedback()['total'], 2)

    def test_concurrent_duplicate_submissions_persist_once_and_keep_schedule_consistent(self):
        request_id = str(uuid4())
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda _: self.submit(request_id=request_id), range(6)))
        self.assertEqual(sum(result['created'] for result in results), 1)
        self.assertEqual(len({result['feedback']['id'] for result in results}), 1)
        self.assertEqual(store.list_feedback()['total'], 1)
        self.assertEqual(store.get_feedback_status('user@example.test', now=NOW)['last_submitted_at'], NOW.isoformat(timespec='microseconds'))

    def test_concurrent_distinct_requests_cannot_bypass_submission_cooldown(self):
        def submit_once(_):
            try:
                return self.submit()['created']
            except store.FeedbackConflictError:
                return False
        with ThreadPoolExecutor(max_workers=5) as pool:
            outcomes = list(pool.map(submit_once, range(5)))
        self.assertEqual(sum(outcomes), 1)
        self.assertEqual(store.list_feedback()['total'], 1)

    def test_request_ids_are_scoped_per_user_and_a_different_user_gets_their_own_schedule(self):
        request_id = str(uuid4())
        first = self.submit('alice', request_id=request_id)
        second = self.submit('bob', request_id=request_id)
        self.assertNotEqual(first['feedback']['id'], second['feedback']['id'])
        self.assertFalse(store.get_feedback_status('new-user', now=NOW + timedelta(days=60))['due'])
        self.assertEqual(store.list_feedback()['total'], 2)

    def test_admin_filters_use_literal_search_and_status_updates_are_audited_once(self):
        first = self.submit('first', rating=2, comment='Chậm 100%_thật')['feedback']
        self.submit('second', rating=5, comment='Rất tốt')
        result = store.list_feedback(rating=2, query='100%_')
        self.assertEqual(result['total'], 1)
        self.assertEqual(result['items'][0]['id'], first['id'])
        self.assertEqual(result['metrics']['total'], 2)
        self.assertEqual(result['metrics']['average_rating'], 3.5)
        self.assertEqual(result['histogram']['2'], 1)
        for _ in range(2):
            updated = store.update_feedback_status(first['id'], status='reviewed', actor='admin', now=NOW)
        self.assertEqual(updated['reviewed_by'], 'admin')
        self.assertEqual(store.list_feedback(status='new')['total'], 1)
        with closing(sqlite3.connect(store.database_path())) as connection:
            self.assertEqual(connection.execute('SELECT COUNT(*) FROM feedback_audit').fetchone()[0], 1)
        self.assertEqual(len(store.list_feedback(page_size=1)['items']), 1)
        self.assertEqual(store.list_feedback(page=3, page_size=1)['items'], [])

    def test_notification_lease_prevents_double_send_and_rejects_stale_completion(self):
        item = self.submit()['feedback']
        self.assertEqual(len(store.list_pending_notifications(now=NOW)), 1)
        first = store.claim_feedback_notification(item['id'], now=NOW)
        self.assertIsNotNone(first)
        self.assertIsNone(store.claim_feedback_notification(item['id'], now=NOW + timedelta(minutes=9)))
        retry = store.claim_feedback_notification(item['id'], now=NOW + timedelta(minutes=10))
        self.assertIsNotNone(retry)
        self.assertFalse(store.complete_feedback_notification(item['id'], state='sent',
            claim_token=first['notification_claim_token'], now=NOW + timedelta(minutes=11)))
        self.assertTrue(store.complete_feedback_notification(item['id'], state='sent',
            claim_token=retry['notification_claim_token'], now=NOW + timedelta(minutes=11)))
        self.assertIsNone(store.claim_feedback_notification(item['id'], now=NOW + timedelta(days=1)))
        self.assertEqual(store.list_pending_notifications(now=NOW + timedelta(days=1)), [])
        self.assertNotIn('notification_claim_token', store.get_feedback(item['id']))

    def test_disabled_mail_can_be_retried_after_configuration_without_exhausting_attempts(self):
        item = self.submit()['feedback']
        for attempt in range(7):
            claim = store.claim_feedback_notification(item['id'], now=NOW)
            self.assertIsNotNone(claim)
            store.complete_feedback_notification(item['id'], state='disabled',
                claim_token=claim['notification_claim_token'], now=NOW)
        self.assertEqual(store.get_feedback(item['id'])['notification_attempts'], 0)
        self.assertEqual(store.list_pending_notifications(now=NOW), [])
        claim = store.claim_feedback_notification(item['id'], now=NOW)
        store.complete_feedback_notification(item['id'], state='failed',
            claim_token=claim['notification_claim_token'], error='SMTP tạm thời không khả dụng.', now=NOW)
        self.assertEqual(store.get_feedback(item['id'])['notification_state'], 'failed')
        self.assertEqual(len(store.list_pending_notifications(now=NOW)), 1)

    def test_only_one_notification_worker_claims_the_item_and_repeated_failures_are_bounded(self):
        identifier = self.submit()['feedback']['id']
        with ThreadPoolExecutor(max_workers=5) as pool:
            claims = list(pool.map(lambda _: store.claim_feedback_notification(identifier, now=NOW), range(5)))
        claimed = [item for item in claims if item is not None]
        self.assertEqual(len(claimed), 1)
        current = claimed[0]
        for attempt in range(store.MAX_NOTIFICATION_ATTEMPTS):
            store.complete_feedback_notification(identifier, state='failed',
                claim_token=current['notification_claim_token'], error='SMTP unavailable', now=NOW)
            current = store.claim_feedback_notification(identifier, now=NOW)
            if attempt < store.MAX_NOTIFICATION_ATTEMPTS - 1:
                self.assertIsNotNone(current)
        self.assertIsNone(current)
        self.assertEqual(store.list_pending_notifications(now=NOW), [])

    def test_strict_store_validation_cannot_persist_hostile_or_missing_fields(self):
        for overrides in ({'rating': True}, {'rating': 0}, {'rating': 6}, {'rating': '5'},
                          {'category': None}, {'category': 'unknown'}, {'comment': None},
                          {'comment': 'x' * 2001}, {'comment': 'x\x00'}, {'request_id': 'bad'}):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                self.submit(**overrides)
        self.assertEqual(store.list_feedback()['total'], 0)


class FeedbackAPITests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='feedback-api-tests-')
        self.addCleanup(directory.cleanup)
        isolation = patch.object(storage, 'DATA_FILE', Path(directory.name) / 'properties.json')
        isolation.start()
        self.addCleanup(isolation.stop)
        self.principal = None
        self.notifications = []

        def principal():
            if self.principal is None:
                raise HTTPException(401, 'Cần đăng nhập.')
            return self.principal

        def require_roles(identity, *roles):
            if identity['app_role'] not in roles:
                raise HTTPException(403, 'Không có quyền.')

        self.notify = lambda item: self.notifications.append(item)
        application = FastAPI()
        application.include_router(create_feedback_router(principal, require_roles,
            lambda identity: identity['sub'], notify_callback=lambda item: self.notify(item),
            mail_status_callback=lambda: {'configured': True, 'enabled': True, 'provider': 'gmail',
                                         'sender_masked': 'a***@gmail.com', 'recipient_masked': 'b***@gmail.com'}))
        self.client = TestClient(application)
        self.addCleanup(self.client.close)

    def role(self, role, subject=None):
        self.principal = {'app_role': role, 'sub': subject or role.lower()}

    def payload(self, **overrides):
        return {'request_id': str(uuid4()), 'rating': 5, 'category': 'interface', 'comment': 'Dễ dùng.'} | overrides

    def test_role_boundaries_protect_comments_and_prevent_admin_pollution(self):
        for path in ('/api/v1/feedback/status', '/api/v1/admin/feedback'):
            self.assertEqual(self.client.get(path).status_code, 401)
        self.assertEqual(self.client.post('/api/v1/feedback', json=self.payload()).status_code, 401)
        self.assertEqual(self.client.post('/api/v1/feedback/heartbeat', json={}).status_code, 401)
        for role in ('User', 'Manager'):
            self.role(role)
            self.assertEqual(self.client.get('/api/v1/feedback/status').status_code, 200)
            self.assertEqual(self.client.post('/api/v1/feedback/heartbeat', json={}).status_code, 200)
            self.assertEqual(self.client.get('/api/v1/admin/feedback').status_code, 403)
            self.assertEqual(self.client.post('/api/v1/admin/feedback/' + str(uuid4()) + '/email-retry').status_code, 403)
        self.role('Admin')
        self.assertEqual(self.client.get('/api/v1/feedback/status').status_code, 403)
        self.assertEqual(self.client.post('/api/v1/feedback', json=self.payload()).status_code, 403)
        self.assertEqual(self.client.post('/api/v1/feedback/heartbeat', json={}).status_code, 403)
        self.assertEqual(self.client.get('/api/v1/admin/feedback').status_code, 200)

    def test_heartbeat_uses_authenticated_actor_and_rejects_client_duration_or_actor(self):
        self.role('User', 'trusted-user')
        response = self.client.post('/api/v1/feedback/heartbeat', json={})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['active_usage_seconds'], 0)
        self.assertEqual(response.json()['first_prompt_after_seconds'], 180)
        for payload in ({'actor': 'someone-else'}, {'seconds': 100000}, {'duration': 180},
                        {'first_seen_at': '2000-01-01T00:00:00Z'}):
            with self.subTest(payload=payload):
                self.assertEqual(self.client.post('/api/v1/feedback/heartbeat', json=payload).status_code, 422)
        self.assertFalse(store.get_feedback_status('someone-else')['due'])

    def test_actor_is_authenticated_and_duplicate_requests_do_not_notify_twice(self):
        self.role('User', 'trusted-user')
        payload = self.payload()
        first = self.client.post('/api/v1/feedback', json=payload)
        self.assertEqual(first.status_code, 201, first.text)
        self.assertEqual(store.get_feedback(first.json()['feedback']['id'])['actor'], 'trusted-user')
        self.assertNotIn('actor', first.json()['feedback'])
        self.assertTrue(first.json()['created'])
        retry = self.client.post('/api/v1/feedback', json=payload)
        self.assertEqual(retry.status_code, 201)
        self.assertFalse(retry.json()['created'])
        self.assertEqual(len(self.notifications), 1)
        self.assertEqual(self.client.post('/api/v1/feedback', json=self.payload(actor='forged')).status_code, 422)
        self.assertEqual(self.client.post('/api/v1/feedback', json=self.payload()).status_code, 409)

    def test_delivery_failure_does_not_lose_feedback_or_report_submission_failure(self):
        self.role('User')
        self.notify = lambda item: (_ for _ in ()).throw(RuntimeError('Simulated delivery failure'))
        response = self.client.post('/api/v1/feedback', json=self.payload())
        self.assertEqual(response.status_code, 201)
        identifier = response.json()['feedback']['id']
        self.assertEqual(store.get_feedback(identifier)['notification_state'], 'pending')
        self.assertEqual(store.list_feedback()['total'], 1)

    def test_idempotent_user_receipt_never_exposes_reviewer_or_notification_details(self):
        self.role('User', 'trusted-user')
        payload = self.payload()
        first = self.client.post('/api/v1/feedback', json=payload)
        identifier = first.json()['feedback']['id']
        store.update_feedback_status(identifier, status='reviewed', actor='private-admin@example.test')
        claim = store.claim_feedback_notification(identifier)
        store.complete_feedback_notification(identifier, state='failed',
            claim_token=claim['notification_claim_token'], error='PRIVATE_MAIL_DIAGNOSTIC')
        replay = self.client.post('/api/v1/feedback', json=payload)
        self.assertEqual(replay.status_code, 201)
        self.assertFalse(replay.json()['created'])
        self.assertEqual(set(replay.json()['feedback']), {'id', 'rating', 'category', 'comment', 'created_at'})
        self.assertNotIn('private-admin@example.test', replay.text)
        self.assertNotIn('PRIVATE_MAIL_DIAGNOSTIC', replay.text)
        for field in ('actor', 'reviewed_by', 'notification_state', 'notification_attempts', 'last_notification_error'):
            self.assertNotIn(field, replay.json()['feedback'])
        self.role('Admin')
        admin_item = self.client.get('/api/v1/admin/feedback').json()['items'][0]
        self.assertEqual(admin_item['reviewed_by'], 'private-admin@example.test')
        self.assertEqual(admin_item['last_notification_error'], 'PRIVATE_MAIL_DIAGNOSTIC')

    def test_strict_fields_admin_filters_and_authenticated_status_audit(self):
        self.role('User')
        for invalid in ({'rating': True}, {'rating': '5'}, {'category': None}, {'comment': None},
                        {'request_id': 'not-a-uuid'}, {'created_at': 'forged'}, {'comment': 'x' * 2001}):
            with self.subTest(invalid=invalid):
                self.assertEqual(self.client.post('/api/v1/feedback', json=self.payload(**invalid)).status_code, 422)
        response = self.client.post('/api/v1/feedback', json=self.payload())
        identifier = response.json()['feedback']['id']
        self.role('Admin', 'real-admin')
        inbox = self.client.get('/api/v1/admin/feedback?rating=5&status=new&page_size=1').json()
        self.assertEqual(inbox['total'], 1)
        self.assertTrue(inbox['email_configuration']['configured'])
        self.assertNotIn('notification_claim_token', inbox['items'][0])
        updated = self.client.post('/api/v1/admin/feedback/' + identifier + '/status', json={'status': 'reviewed'})
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()['reviewed_by'], 'real-admin')
        self.assertEqual(self.client.get('/api/v1/admin/feedback?page_size=101').status_code, 422)
        self.assertEqual(self.client.get('/api/v1/admin/feedback?rating=0').status_code, 422)
        self.assertEqual(self.client.post('/api/v1/admin/feedback/' + str(uuid4()) + '/status', json={'status': 'new'}).status_code, 404)
        self.assertEqual(self.client.post('/api/v1/admin/feedback/' + identifier + '/email-retry').status_code, 200)


if __name__ == '__main__':
    unittest.main()
