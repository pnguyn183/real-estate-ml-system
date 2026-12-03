"""Agent advice stays advisory; only an authorized administrator publishes a listing."""

from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import homenest.publication.price_view as view
from homenest.publication.price_review import review_publication_price
from homenest.publication.reference_store import PublicationReferenceStore
from tests.test_publication_price_review import NOW, market, reference, subject, land_market
from tests.test_publication_reference_store import government


FIELDS = '''
import streamlit as st
from homenest.publication.price_view import render_publication_fields
with st.form('editor_form'):
    values = render_publication_fields(st.session_state.get('defaults', {}), 'editor_1')
    submitted = st.form_submit_button('Đăng tin', key='save_editor')
if submitted:
    st.session_state['values'] = values
'''
REPORT = '''
import streamlit as st
from homenest.publication.price_view import render_price_review
render_price_review(st.session_state['report'])
'''
ADMIN = '''
import streamlit as st
from homenest.publication.price_view import render_publication_admin
st.session_state.setdefault('publication_show_advanced', True)
def decide(identifier, **kwargs):
    st.session_state['decision_called'] = (identifier, kwargs)
render_publication_admin(st.session_state.get('records', []), on_decision=decide)
'''
ADMIN_IDENTITY = {'username': 'admin@example.test', 'role': 'Admin'}


class PublicationFieldsUITests(unittest.TestCase):
    def test_fields_start_unknown_and_preserve_explicit_land_and_alley_inputs(self):
        app = AppTest.from_string(FIELDS).run()
        self.assertEqual(list(app.exception), [])
        for field in ('land_use', 'price_scope', 'area_basis', 'access_type', 'terrain', 'road_surface'):
            self.assertIsNone(app.selectbox(key=f'editor_1_pub_{field}').value)
        for field in ('land_area_m2', 'alley_width_m', 'alley_depth_m', 'alley_turns'):
            self.assertIsNone(app.number_input(key=f'editor_1_pub_{field}').value)
        app.selectbox(key='editor_1_pub_land_use').select('residential')
        app.selectbox(key='editor_1_pub_price_scope').select('land_only')
        app.selectbox(key='editor_1_pub_area_basis').select('land')
        app.selectbox(key='editor_1_pub_access_type').select('alley')
        app.number_input(key='editor_1_pub_land_area_m2').set_value(100.0)
        app.number_input(key='editor_1_pub_alley_width_m').set_value(3.5)
        app.number_input(key='editor_1_pub_alley_depth_m').set_value(120.0)
        app.number_input(key='editor_1_pub_alley_turns').set_value(2)
        app.multiselect(key='editor_1_pub_disadvantages').select('limited_access')
        app.button(key='save_editor').click().run()
        self.assertEqual(list(app.exception), [])
        values = app.session_state.values
        self.assertEqual(values['area_basis'], 'land')
        self.assertEqual(values['alley_depth_m'], 120.0)
        self.assertEqual(values['alley_turns'], 2)
        self.assertEqual(values['disadvantages'], ['limited_access'])
        self.assertIsNone(values['terrain'])

    def test_editor_existing_fields_restore_and_untrusted_metadata_does_not_crash_widgets(self):
        app = AppTest.from_string(FIELDS)
        app.session_state.defaults = {'ward': '![ảnh](https://tracker.test)', 'land_use': [],
                                     'terrain': {'bad': True}, 'alley_width_m': True,
                                     'disadvantages': [{'bad': True}, 'noise']}
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(app.text_input(key='editor_1_pub_ward').value, '![ảnh](https://tracker.test)')
        self.assertIsNone(app.selectbox(key='editor_1_pub_land_use').value)
        self.assertIsNone(app.number_input(key='editor_1_pub_alley_width_m').value)
        self.assertEqual(app.multiselect(key='editor_1_pub_disadvantages').value, ['noise'])
        self.assertFalse(any('![ảnh](' in element.value for element in app.markdown))

    def test_report_flags_outlier_for_admin_instead_of_rejecting_seller_and_escapes_text(self):
        report = review_publication_price(subject(price=20_000_000_000),
            [reference()] + [land_market(index) for index in range(3)], now=NOW)
        report['reasons'].append('![ảnh](https://tracker.test) [link](https://fake.test)')
        app = AppTest.from_string(REPORT)
        app.session_state.report = report
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(list(app.error), [])
        self.assertTrue(any('kiểm tra trước khi phê duyệt' in item.value for item in app.warning))
        self.assertTrue(any('không phải giá trần giao dịch' in element.value for element in app.caption))
        self.assertFalse(any('![ảnh](' in element.value for element in app.markdown))
        self.assertEqual(len(app.metric), 3)

    def test_missing_reference_report_is_pending_not_a_fake_pass(self):
        app = AppTest.from_string(REPORT)
        app.session_state.report = review_publication_price(subject(), [], now=NOW)
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertTrue(any('trước khi công khai' in item.value for item in app.warning))
        self.assertEqual(list(app.success), [])
        self.assertIn('Chưa xác định', app.metric[1].value)

    def test_market_report_displays_sample_units_observation_dates_and_source_links(self):
        rental = subject(type='Căn hộ', status='Cho thuê', price=20_000_000, rental_period='month',
                         price_scope='whole_property', area_basis='floor')
        app = AppTest.from_string(REPORT)
        app.session_state.report = review_publication_price(rental, [market(index) for index in range(3)], now=NOW)
        app.run()
        self.assertEqual(list(app.exception), [])
        self.assertTrue(list(app.success))
        self.assertTrue(any('/m²/tháng' in item.value for item in app.text))
        self.assertTrue(any('Thời điểm ghi nhận:' in item.value for item in app.text))
        self.assertEqual(len(app.get('link_button')), 3)


class PublicationAdminUITests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='publication-ui-')
        self.addCleanup(temporary.cleanup)
        self.store = PublicationReferenceStore(Path(temporary.name) / 'references.sqlite3')
        for patcher in (patch.object(view, '_store', return_value=self.store),
                        patch.object(view, 'current_identity', return_value=ADMIN_IDENTITY)):
            value = patcher.start()
            self.addCleanup(patcher.stop)
            if patcher.attribute == 'current_identity':
                self.identity = value
        self.app = AppTest.from_string(ADMIN, default_timeout=10)

    def run_app(self, open_detail=True):
        self.app.run()
        self.assertEqual(list(self.app.exception), [])
        # The queue opens as a list; the review form appears after Chi tiết.
        openers = [button for button in self.app.button
                   if button.key and button.key.startswith('publication_open_')]
        if open_detail and openers:
            openers[0].click().run()
            self.assertEqual(list(self.app.exception), [])

    def test_queue_lists_pending_listings_and_opens_form_only_from_detail(self):
        self.pending()
        first = deepcopy(self.app.session_state.records[0])
        self.app.session_state.records = [first, {**first, 'id': 11, 'title': 'Tin khác'}]
        self.run_app(open_detail=False)
        keys = {button.key for button in self.app.button}
        self.assertTrue({f'publication_open_{first["id"]}', 'publication_open_11'} <= keys)
        self.assertNotIn('publication_approve', keys)
        self.assertFalse(any(item.key == 'publication_decision_reason' for item in self.app.text_area))
        self.app.button(key='publication_open_11').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(self.app.selectbox(key='publication_pending_id').value, 11)
        self.assertTrue(any(item.key == 'publication_decision_reason' for item in self.app.text_area))
        self.app.button(key='publication_back_to_list').click().run()
        self.assertNotIn('publication_approve', {button.key for button in self.app.button})

    def pending(self):
        report = review_publication_price(subject(), [], now=NOW)
        self.app.session_state.records = [{**subject(), 'publication_status': 'pending_price_review',
                                           'pricing_review': report}]
        return report

    def test_nonadmin_cannot_read_sources_or_pending_queue(self):
        self.identity.return_value = {'username': 'user@example.test', 'role': 'User'}
        with patch.object(view, '_store') as store:
            self.run_app()
        store.assert_not_called()
        self.assertTrue(list(self.app.error))
        self.assertFalse(any(item.key == 'publication_pending_id' for item in self.app.selectbox))

    def test_empty_store_shows_no_fabricated_reference_and_admin_can_save_policy(self):
        self.run_app()
        self.assertTrue(any('Chưa có bảng giá' in item.value for item in self.app.info))
        self.assertEqual(self.store.snapshot()['references'], [])
        self.app.number_input(key='publication_tolerance').set_value(30.0)
        self.app.button(key='publication_policy_save').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(self.store.snapshot()['policy']['tolerance_pct'], 30)
        self.assertEqual(self.store.audit_history()[0]['actor'], 'admin@example.test')

    def test_policy_save_rechecks_current_role_and_keeps_original_when_revoked(self):
        self.run_app()
        self.app.number_input(key='publication_tolerance').set_value(30.0)
        self.identity.side_effect = [ADMIN_IDENTITY, {'username': 'user@example.test', 'role': 'User'}]
        self.app.button(key='publication_policy_save').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertTrue(list(self.app.error))
        self.assertEqual(self.store.snapshot()['policy']['tolerance_pct'], 20)

    def test_invalid_source_upload_fails_without_replacing_existing_reference(self):
        self.store.import_rows([government()], actor='admin', verify_sources=True, now=NOW)
        original = deepcopy(self.store.list_references())
        bad_upload = SimpleNamespace(name='prices.json', getvalue=lambda: json.dumps(
            [{'source_kind': 'government_land', 'price_vnd_per_m2': 1, 'source_url': 'https://fake.test'}]).encode())
        with patch.object(view.st, 'file_uploader', return_value=bad_upload):
            self.run_app()
            self.app.button(key='publication_reference_import').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertTrue(list(self.app.error))
        self.assertEqual(self.store.list_references(), original)

    def test_approval_requires_reason_and_acknowledgment_and_passes_snapshot_fingerprint(self):
        report = self.pending()
        self.run_app()
        self.assertTrue(self.app.button(key='publication_approve').disabled)
        self.app.text_area(key='publication_decision_reason').set_value('Đã đối chiếu hồ sơ và nguồn giá.')
        self.app.checkbox(key='publication_decision_confirmed').check().run()
        self.app.button(key='publication_approve').click().run()
        self.assertEqual(list(self.app.exception), [])
        identifier, details = self.app.session_state.decision_called
        self.assertEqual(identifier, 10)
        self.assertEqual(details['decision'], 'approve')
        self.assertEqual(details['expected_fingerprint'], report['fingerprint'])
        self.assertTrue(details['reason'])

    def test_pending_decision_does_not_run_after_admin_role_revocation(self):
        self.pending()
        self.run_app()
        self.app.text_area(key='publication_decision_reason').set_value('Đã kiểm tra.')
        self.app.checkbox(key='publication_decision_confirmed').check().run()
        self.identity.side_effect = [ADMIN_IDENTITY, {'username': 'user@example.test', 'role': 'User'}]
        self.app.button(key='publication_approve').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertNotIn('decision_called', self.app.session_state)
        self.assertTrue(list(self.app.error))

    def test_selecting_another_pending_record_clears_approval_acknowledgment(self):
        self.pending()
        first = deepcopy(self.app.session_state.records[0])
        self.app.session_state.records = [first, {**first, 'id': 11, 'title': 'Tin khác'}]
        self.run_app()
        self.app.text_area(key='publication_decision_reason').set_value('Lý do cho tin thứ nhất.')
        self.app.checkbox(key='publication_decision_confirmed').check().run()
        self.app.selectbox(key='publication_pending_id').select(11).run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(self.app.text_area(key='publication_decision_reason').value, '')
        self.assertFalse(self.app.checkbox(key='publication_decision_confirmed').value)
        self.assertTrue(self.app.button(key='publication_approve').disabled)

    def test_next_pending_shortcut_clears_previous_listing_confirmation(self):
        self.pending()
        first = deepcopy(self.app.session_state.records[0])
        self.app.session_state.records = [first, {**first, 'id': 11, 'title': 'Tin tiếp theo'}]
        self.run_app()
        self.app.text_area(key='publication_decision_reason').set_value('Đã kiểm tra tin trước.')
        self.app.checkbox(key='publication_decision_confirmed').check().run()
        self.app.button(key='publication_next').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(self.app.selectbox(key='publication_pending_id').value, 11)
        self.assertFalse(self.app.checkbox(key='publication_decision_confirmed').value)
        self.assertEqual(self.app.text_area(key='publication_decision_reason').value, '')

    def test_queue_prioritizes_oldest_submission_and_displays_lifecycle_times(self):
        report = review_publication_price(subject(), [], now=NOW)
        records = [
            {**subject(id=10, title='Gửi sau', created_at='2026-11-03T08:00:00Z',
                       submitted_at='2026-11-03T09:00:00Z'),
             'publication_status': 'pending_price_review', 'pricing_review': report,
             'publication_review_job': {'status': 'completed', 'queued_at': '2026-11-03T09:00:00Z'}},
            {**subject(id=11, title='Gửi trước', created_at='2026-11-01T08:00:00Z',
                       submitted_at='2026-11-01T09:00:00Z'),
             'publication_status': 'pending_price_review', 'pricing_review': report,
             'publication_review_job': {'status': 'completed', 'queued_at': '2026-11-01T09:00:00Z'}},
        ]
        self.app.session_state.records = records
        self.run_app()
        self.assertEqual(self.app.selectbox(key='publication_queue_sort').value, 'Đã gửi duyệt lâu nhất')
        self.assertEqual(self.app.selectbox(key='publication_pending_id').value, 11)
        self.assertTrue(any('01/11/2026 · 16:00' in item.value for item in self.app.caption))
        self.app.button(key='publication_next').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(self.app.selectbox(key='publication_pending_id').value, 10)
        self.assertTrue(self.app.button(key='publication_next').disabled)

    def test_processing_job_cannot_be_approved_or_rejected_before_assessment_finishes(self):
        self.pending()
        self.app.session_state.records[0]['publication_review_job'] = {'status': 'reviewing', 'timeout_seconds': 30}
        self.run_app()
        self.app.text_area(key='publication_decision_reason').set_value('Đã xem thông tin người đăng cung cấp.')
        self.app.checkbox(key='publication_decision_confirmed').check().run()
        self.assertTrue(self.app.button(key='publication_approve').disabled)
        self.assertTrue(self.app.button(key='publication_reject').disabled)
        self.assertTrue(any('Chờ kiểm tra tự động hoàn tất' in item.value for item in self.app.info))
        self.assertFalse(any('Nhận xét tự động' == item.value for item in self.app.subheader))
        self.assertIn('publication_queue_refresh', [item.key for item in self.app.button])

    def test_outlier_advice_allows_admin_to_approve_after_recording_reason(self):
        report = self.pending()
        report.update(decision='rejected', recommendation='needs_attention',
                      summary='Giá chào cao hơn mức tham chiếu; kiểm tra lại căn cụ thể.')
        self.app.session_state.records[0]['pricing_review'] = report
        self.app.session_state.records[0]['publication_review_job'] = {'status': 'completed', 'elapsed_seconds': .25}
        self.run_app()
        self.assertTrue(any('Giá chào cao hơn' in item.value for item in self.app.text))
        self.app.text_area(key='publication_decision_reason').set_value('Đã đối chiếu thực tế, công trình mới và hồ sơ phù hợp.')
        self.app.checkbox(key='publication_decision_confirmed').check().run()
        self.assertFalse(self.app.button(key='publication_approve').disabled)
        self.app.button(key='publication_approve').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(self.app.session_state.decision_called[1]['decision'], 'approve')
        self.assertEqual(report['decision'], 'rejected')

    def test_failed_assessment_permits_manual_admin_review_but_invalid_core_price_never_publishes(self):
        self.pending()
        self.app.session_state.records[0]['publication_review_job'] = {'status': 'failed', 'error': 'Chưa đọc được nguồn giá.'}
        self.run_app()
        self.app.text_area(key='publication_decision_reason').set_value('Đã kiểm tra hồ sơ và đối chiếu bằng tài liệu gốc.')
        self.app.checkbox(key='publication_decision_confirmed').check().run()
        self.assertFalse(self.app.button(key='publication_approve').disabled)
        self.app.session_state.records[0]['price'] = 0
        self.run_app()
        self.assertTrue(self.app.button(key='publication_approve').disabled)
        self.assertFalse(self.app.button(key='publication_reject').disabled)
        self.assertTrue(any('Giá hoặc diện tích' in item.value for item in self.app.error))

    def test_government_candidates_show_source_and_position_without_fabricating_exact_match(self):
        report = self.pending()
        report.update(recommendation='insufficient_data',
                      verification_needed=['Xác định đúng nhóm vị trí hẻm từ hồ sơ.'],
                      government_candidates=[{'reference_id': 'alley-reference', 'document_number': '123/QĐ-UBND',
                          'price_vnd_per_m2': 5_000_000, 'access_type': 'alley', 'alley_width_min_m': 3,
                          'road_distance_min_m': 100, 'effective_from': '2026-01-01',
                          'source_url': 'https://example.gov.vn/prices'},
                          {'reference_id': 'unsafe-url', 'source_url': 'javascript:alert(1)'}])
        self.app.session_state.records[0]['pricing_review'] = report
        self.run_app()
        self.assertTrue(any('123/QĐ-UBND' in item.value for item in self.app.text))
        self.assertTrue(any('Hẻm rộng tối thiểu' in item.value for item in self.app.text))
        self.assertTrue(any('Xác định đúng nhóm vị trí' in item.value for item in self.app.text))
        self.assertTrue(any('Chỉ đối chiếu trực tiếp' in item.value for item in self.app.caption))
        self.assertEqual(sum(item.url == 'https://example.gov.vn/prices'
                             for item in self.app.get('link_button')), 1)
        self.assertFalse(any(item.url.startswith('javascript:') for item in self.app.get('link_button')))

    def test_queue_filter_does_not_include_completed_reports_in_processing(self):
        self.pending()
        first = deepcopy(self.app.session_state.records[0])
        self.app.session_state.records = [first, {**first, 'id': 11, 'title': 'Đang chờ Agent',
                                                  'publication_review_job': {'status': 'queued'}}]
        self.run_app()
        self.app.selectbox(key='publication_queue_filter').select('processing').run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(self.app.selectbox(key='publication_pending_id').value, 11)
        self.assertTrue(self.app.button(key='publication_approve').disabled)

    def test_firm_price_gate_blocks_approval_and_filter_shows_the_case(self):
        self.pending()
        record = self.app.session_state.records[0]
        record['pricing_review']['publication_gate'] = {'status': 'blocked', 'reason': 'Giá vượt ngưỡng của các mẫu phù hợp đã xác minh.'}
        self.run_app()
        self.app.selectbox(key='publication_queue_filter').select('blocked').run()
        self.app.text_area(key='publication_decision_reason').set_value('Đã kiểm tra nhưng cần yêu cầu sửa giá trước.')
        self.app.checkbox(key='publication_decision_confirmed').check().run()
        self.assertTrue(self.app.button(key='publication_approve').disabled)
        self.assertFalse(self.app.button(key='publication_reject').disabled)
        self.assertTrue(any('Giá vượt ngưỡng' in item.value for item in self.app.error))

    def test_own_history_duplicate_requires_separate_confirmation_and_displays_original(self):
        self.pending()
        record = self.app.session_state.records[0]
        record['duplicate_review'] = {'status': 'needs_admin_review', 'fingerprint': 'duplicate-v1',
            'candidate_count': 1, 'matches': [{'listing_id': 4, 'snapshot': {
                'id': 4, 'title': 'Bài đăng gốc trong lịch sử', 'address': '12 Phan Đình Phùng',
                'type': 'Nhà phố', 'status': 'Bán', 'price': 900_000_000, 'area': 100},
                'evidence': ['Cùng tài khoản và số nhà cụ thể.']}]}
        self.run_app()
        self.app.selectbox(key='publication_queue_filter').select('duplicates').run()
        self.assertTrue(any('Cùng tài khoản và số nhà' in item.value for item in self.app.text))
        self.assertTrue(any('Bài đăng gốc trong lịch sử' in str(item.value) for item in self.app.dataframe))
        self.app.text_area(key='publication_decision_reason').set_value('Đã đối chiếu bài gốc, cho phép đăng lại theo hồ sơ mới.')
        self.app.checkbox(key='publication_decision_confirmed').check().run()
        self.assertTrue(self.app.button(key='publication_approve').disabled)
        self.app.checkbox(key='publication_duplicate_confirmed').check().run()
        self.assertFalse(self.app.button(key='publication_approve').disabled)
        record['duplicate_review']['fingerprint'] = 'duplicate-v2'
        self.run_app()
        self.assertFalse(self.app.checkbox(key='publication_duplicate_confirmed').value)

    def test_history_is_searchable_and_csv_export_is_available(self):
        self.pending()
        self.app.session_state.records[0]['publication_history'] = [{
            'decision': 'request_changes', 'actor': 'admin@example.test',
            'reason': 'Bổ sung thông tin phù hợp trước khi phê duyệt.',
            'reviewed_at': '2026-11-05T10:00:00+07:00'}]
        self.run_app()
        self.assertIn('publication_history_export', [item.key for item in self.app.get('download_button')])
        self.app.text_input(key='publication_history_search').set_value('missing-user').run()
        self.assertTrue(any('Không có quyết định khớp' in item.value for item in self.app.info))


if __name__ == '__main__':
    unittest.main()
