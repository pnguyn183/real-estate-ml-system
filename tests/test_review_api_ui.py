"""Admin review endpoints and the actual Streamlit workflow use isolated data."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import api
from homenest.review import review_service
from homenest.data import storage
from tests import test_app as app_suite
from tests.test_review_service import property_pair


class ReviewAPITests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='homenest-review-api-')
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        isolation = patch.object(storage, 'DATA_FILE', self.directory / 'properties.json')
        isolation.start()
        self.addCleanup(isolation.stop)
        self.records = property_pair()
        storage.save_properties(self.records)
        previous = dict(api.app.dependency_overrides)
        self.addCleanup(lambda: (api.app.dependency_overrides.clear(), api.app.dependency_overrides.update(previous)))
        api.app.dependency_overrides.clear()
        self.client = TestClient(api.app)
        self.addCleanup(self.client.close)

    def as_role(self, role):
        api.app.dependency_overrides[api.current_principal] = lambda: {
            'app_role': role, 'email': f'{role.lower()}@example.test', 'sub': f'{role}-test-id',
        }

    def payload(self):
        response = self.client.get('/api/v1/admin/listing-review')
        self.assertEqual(response.status_code, 200, response.text)
        case = response.json()['cases'][0]
        return {key: case[key] for key in ('case_id', 'fingerprint')} | {
            'decision': 'confirmed_duplicate', 'note': 'Đối chiếu trực tiếp với người đăng.',
        }

    def test_anonymous_and_non_admins_cannot_read_or_write_reviews(self):
        payload = {'case_id': 'a' * 24, 'fingerprint': 'b' * 64,
                   'decision': 'needs_verification'}
        for method, path, arguments in (
            ('get', '/api/v1/admin/listing-review', {}),
            ('post', '/api/v1/admin/listing-review/decisions', {'json': payload}),
        ):
            self.assertEqual(getattr(self.client, method)(path, **arguments).status_code, 401)
            for role in ('User', 'Manager'):
                with self.subTest(method=method, role=role):
                    self.as_role(role)
                    self.assertEqual(getattr(self.client, method)(path, **arguments).status_code, 403)
            api.app.dependency_overrides.clear()
        self.assertEqual(review_service.decision_history(), [])

    def test_legacy_pair_endpoint_is_read_only_and_directs_admin_to_group_decisions(self):
        self.as_role('Admin')
        payload = self.payload()
        response = self.client.post('/api/v1/admin/listing-review/decisions', json=payload)
        self.assertEqual(response.status_code, 410, response.text)
        self.assertIn('/api/v1/admin/duplicates/groups/{group_id}/review', response.json()['detail'])
        report = self.client.get('/api/v1/admin/listing-review')
        self.assertEqual(report.status_code, 200)
        self.assertEqual(report.json()['scanned_count'], 2)
        self.assertIsNone(report.json()['cases'][0]['decision'])
        self.assertEqual(review_service.decision_history(), [])
        self.assertNotIn('PRIVATE_DESCRIPTION_SENTINEL', report.text)
        self.assertNotIn('0901234567', report.text)
        self.assertEqual(storage.load_properties(), self.records)

    def test_retired_endpoint_never_writes_a_second_history_after_catalog_changes(self):
        self.as_role('Admin')
        payload = self.payload()
        self.records[1]['price'] = 8_000_000_000
        storage.save_properties(self.records)
        response = self.client.post('/api/v1/admin/listing-review/decisions', json=payload)
        self.assertEqual(response.status_code, 410, response.text)
        self.assertEqual(review_service.decision_history(), [])

    def test_client_cannot_supply_actor_or_catalog_in_decision(self):
        self.as_role('Admin')
        payload = self.payload() | {'actor': 'forged@example.test', 'records': []}
        response = self.client.post('/api/v1/admin/listing-review/decisions', json=payload)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(review_service.decision_history(), [])


class ReviewUITests(unittest.TestCase):
    def setUp(self):
        self.fixture = app_suite.AppInteractionTests(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.app = self.fixture.app

    def test_merged_review_saves_only_canonical_group_decision_and_reopens_after_source_edit(self):
        from homenest.integrity.store import IntegrityStore
        import homenest.integrity.service as integrity
        records = property_pair()
        storage.save_properties(records)
        self.fixture.scan_integrity()
        self.fixture.login_as_role('Admin')
        self.assertTrue(any(button.key == 'admin_review_agent_open' for button in self.app.button))
        self.fixture.navigate('duplicates')
        self.fixture.assert_no_exception()
        self.assertEqual(self.app.session_state.view, 'integrity')
        self.app.button(key='integrity_open_0').click().run()
        self.fixture.assert_no_exception()
        self.assertNotIn('nav_duplicates', {button.key for button in self.app.button})
        self.assertEqual(len(self.app.error), 0)
        self.assertTrue(any(metric.label == 'Chênh tổng giá' and metric.value == '100,0%' for metric in self.app.metric))
        group_id = self.app.session_state.integrity_selected_group
        self.app.selectbox(key='integrity_action').select('MARK_AS_NOT_DUPLICATE')
        self.app.text_area(key='integrity_note').set_value('Đã đối chiếu giấy tờ và xác minh đây là hai tài sản riêng.')
        self.app.checkbox(key='integrity_confirmed').check()
        self.app.button(key='integrity_review_save').click().run()
        self.fixture.assert_no_exception()
        self.assertEqual(integrity.integrity_group(group_id)['review_state']['status'], 'not_duplicate')
        self.assertEqual(IntegrityStore().audit(group_id=group_id, source='catalog')['total'], 1)
        self.assertEqual(review_service.decision_history(), [])
        self.app.run()
        self.fixture.assert_no_exception()
        self.assertEqual(integrity.integrity_summary()['summary']['groups_resolved'], 1)
        self.assertEqual(storage.load_properties(), records)
        records[1]['price'] = 8_000_000_000
        storage.save_properties(records)
        self.app.session_state.integrity_view = 'all'
        self.app.run()
        self.fixture.assert_no_exception()
        self.assertTrue(any('Danh sách tin vừa thay đổi' in item.value for item in self.app.info))
        self.app.button(key='integrity_open_0').click().run()  # reopen the group after saving closed it
        self.fixture.assert_no_exception()
        self.assertTrue(self.app.button(key='integrity_review_save').disabled)
        self.app.radio(key='integrity_choice').set_value('different').run()
        self.assertTrue(self.app.button(key='integrity_simple_save').disabled)
        self.fixture.scan_integrity()
        self.app.run()
        self.fixture.assert_no_exception()
        self.assertEqual(integrity.integrity_group(group_id)['review_state']['status'], 'pending')
        self.assertEqual(IntegrityStore().audit(group_id=group_id, source='catalog')['total'], 1)
        self.assertEqual(review_service.decision_history(), [])

    def test_empty_review_has_no_decision_actions(self):
        storage.save_properties([property_pair()[0]])
        self.fixture.scan_integrity()
        self.fixture.login_as_role('Admin')
        self.fixture.navigate('duplicates')
        self.fixture.assert_no_exception()
        self.assertTrue(any('Không còn nhóm tin trùng nào cần xem' in element.value for element in self.app.success))
        self.assertFalse(any(button.key == 'integrity_review_save' for button in self.app.button))

    def test_user_cannot_enter_admin_review_route(self):
        self.fixture.login_as_role('User')
        self.assertNotIn('nav_integrity', {button.key for button in self.app.button})
        self.app.session_state.view = 'duplicates'
        self.app.run()
        self.fixture.assert_no_exception()
        self.assertEqual(len(self.app.error), 1)
        self.assertFalse(any(button.key == 'integrity_review_save' for button in self.app.button))
        self.assertEqual(review_service.decision_history(), [])
