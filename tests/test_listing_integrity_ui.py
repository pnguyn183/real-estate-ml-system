"""Admin integrity journeys using in-memory services, never real accounts/data."""

import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import homenest.integrity.view as view


def group_fixture():
    members = [{'key': f'catalog:{index}', 'id': index, 'title': f'TEST FIXTURE ONLY · bản đăng {index}',
                'type': 'Nhà phố', 'status': 'Bán', 'price': price, 'area': area,
                'unit_price': price / area, 'address': 'Địa chỉ minh họa dùng kiểm thử',
                'source': 'catalog', 'observed_at': '2026-11-06T09:00:00+07:00',
                'publisher_key': f'publisher-{index}', 'url': 'https://example.test/listing/' + str(index)}
               for index, price, area in ((1, 6200000000, 80), (2, 6500000000, 80), (3, 6300000000, 85))]
    return {'group_id': 'DG' + 'a' * 24, 'fingerprint': 'b' * 64,
        'member_keys': [item['key'] for item in members], 'members': members,
        'duplicate_confidence': {'level': 'high', 'score': 0.9, 'interpretation': 'rule_score_not_probability'},
        'detected_at': '2026-11-06T09:00:00+07:00',
        'conflicts': [{'code': 'area_conflict', 'field': 'area', 'severity': 'high',
            'message': 'TEST: diện tích 80 và 85 m² chưa thống nhất.',
            'resolution': 'Đối chiếu giấy tờ và cơ sở diện tích.', 'training_critical': True}],
        'evidence': [{'left_key': 'catalog:1', 'right_key': 'catalog:2', 'score': 0.9,
                      'reasons': ['TEST: nội dung, mã căn và thuộc tính có nhiều điểm tương đồng.']}],
        'recommendation': {'action': 'KEEP_CANONICAL', 'canonical_key': 'catalog:1',
            'reference_keys': ['catalog:2', 'catalog:3'], 'exclude_from_training': True,
            'reasons': ['TEST: tin này đầy đủ và cập nhật hơn; đây chỉ là đại diện tạm thời.'],
            'next_steps': ['Xác minh diện tích, giá chào hiện tại trước khi huấn luyện.']},
        'listing_quality': {item['key']: {'score': 80 - index, 'verification_status': 'insufficient_evidence',
            'components': {'completeness': 35, 'consistency': 25, 'freshness': 15, 'image_evidence': 5},
            'formula': 'TEST: completeness + consistency + freshness + image_evidence',
            'reasons': ['TEST: điểm công thức không chứng minh giá đúng.']} for index, item in enumerate(members)},
        'review_state': {'status': 'pending', 'review_version': 0, 'canonical_key': None, 'last_action_id': None}}


HARNESS = '''
import copy
import json
import streamlit as st
import homenest.integrity.view as view
from tests.test_listing_integrity_ui import group_fixture
st.set_page_config(layout='wide')
st.session_state.setdefault('fixture_role', 'Admin')
st.session_state.setdefault('fixture_version', 0)
st.session_state.setdefault('fixture_tab', 'So sánh & mâu thuẫn')
st.session_state.setdefault('integrity_detail_tabs', st.session_state.fixture_tab)
view.current_identity=lambda: {'username':'fixture-admin', 'role':st.session_state.fixture_role}
view.api_bearer_token=lambda:'disposable-token'
def summary(token, source='catalog'):
    st.session_state.fixture_read=True
    if st.session_state.get('fixture_summary_error'):
        raise view.ValuationAPIError('TEST: API đang kết nối lại.')
    empty=st.session_state.get('fixture_empty', False)
    return {'summary': {'analyzed_count':0 if empty else 3, 'suspected_listing_count':0 if empty else 3,
        'group_count':0 if empty else 1, 'conflict_group_count':0 if empty else 1,
        'pending_group_count':0 if empty else 1, 'resolved_group_count':0},
        'generated_at':None if st.session_state.get('fixture_missing') else '2026-11-06T09:00:00+07:00',
        'stale':st.session_state.get('fixture_stale',False),
        'latest_job':st.session_state.get('fixture_latest_job')}
def group(identifier, token, source='catalog'):
    item=group_fixture()
    item['review_state']['review_version']=st.session_state.fixture_version
    item['review_state']['last_action_id']=st.session_state.get('fixture_last_action')
    if st.session_state.get('fixture_title'):
        item['members'][0]['title']=st.session_state.fixture_title
    if st.session_state.get('fixture_no_conflict'):
        item['conflicts']=[]
    return item
def groups(params, token):
    st.session_state.fixture_query=params
    return {'items':[] if st.session_state.get('fixture_empty') else [group('',token)], 'total':0 if st.session_state.get('fixture_empty') else 1,
            'page':params['page'], 'page_size':params['page_size'],'stale':st.session_state.get('fixture_stale',False)}
def scan(payload, token):
    st.session_state.fixture_scan_count=st.session_state.get('fixture_scan_count',0)+1
    st.session_state.fixture_scan={'payload':payload,'token':token}
    return {'job_id':'fixture-job','status':'queued','reused':False}
def job(identifier, token):
    return {'job_id':identifier,'status':st.session_state.get('fixture_job_status','completed')}
def review(identifier, payload, token, source='catalog'):
    if st.session_state.get('fixture_reject'):
        raise view.ValuationAPIError('Bằng chứng đã thay đổi. Hãy quét lại dữ liệu.')
    st.session_state.fixture_saved={'group_id':identifier,'payload':payload,'token':token}
    st.session_state.fixture_version+=1
    st.session_state.fixture_last_action='fixture-action'
    return {'action_id':'fixture-action','review_version':st.session_state.fixture_version,
            'review_state':{'review_version':st.session_state.fixture_version}}
def audit(params,token):
    items=[]
    if st.session_state.get('fixture_last_action'):
        items=[{'action_id':'fixture-action','action':'KEEP_CANONICAL','actor':'fixture-admin',
                'created_at':'2026-11-06T10:00:00+07:00','note':'TEST ONLY: Đã đối chiếu bằng chứng gốc.'}]
    return {'items':items,'total':len(items),'page':1,'page_size':20}
def revert(identifier,payload,token,source='catalog'):
    st.session_state.fixture_reverted={'action_id':identifier,'payload':payload,'token':token}
    st.session_state.fixture_version+=1
    st.session_state.fixture_last_action=None
    return {'review_state':{'review_version':st.session_state.fixture_version}}
def export(token,source='catalog'):
    st.session_state.fixture_exported=True
    return {'groups':[group('',token)],'stale':False,'summary':summary(token)['summary']}
view.integrity_summary=summary
view.integrity_group=group
view.integrity_groups=groups
view.integrity_scan=scan
view.integrity_job=job
view.integrity_review=review
view.integrity_audit=audit
view.integrity_revert=revert
view.integrity_export=export
view.render_listing_integrity()
for name in ('fixture_saved','fixture_reverted','fixture_scan'):
    if name in st.session_state:
        st.text('TEST_'+name+' '+json.dumps(st.session_state[name],ensure_ascii=False,sort_keys=True))
'''


class ListingIntegrityUITests(unittest.TestCase):
    def setUp(self):
        # The AppTest harness injects functions into the imported view module.
        # Restore them so later real-route tests never inherit fixture auth/API.
        originals = {name: getattr(view, name) for name in (
            'current_identity', 'api_bearer_token', 'integrity_summary', 'integrity_group',
            'integrity_groups', 'integrity_scan', 'integrity_job', 'integrity_review',
            'integrity_audit', 'integrity_revert', 'integrity_export')}
        self.addCleanup(lambda: [setattr(view, name, value) for name, value in originals.items()])
        self.app = AppTest.from_string(HARNESS, default_timeout=15)

    def run_app(self, open_detail=True):
        self.app.run()
        self.assertEqual(list(self.app.exception), [])
        # Groups are listed first; the comparison opens in a dialog from Chi tiết.
        already_open = ('integrity_detail_open' in self.app.session_state
                        and self.app.session_state['integrity_detail_open'])
        if open_detail and not already_open:
            self.open_first_group()

    def open_first_group(self):
        openers = [button for button in self.app.button
                   if button.key and button.key.startswith('integrity_open_') and button.key[15:].isdigit()]
        if openers:
            openers[0].click().run()
            self.assertEqual(list(self.app.exception), [])

    def test_groups_are_listed_and_comparison_opens_only_from_detail(self):
        self.run_app(open_detail=False)
        keys = {button.key for button in self.app.button}
        self.assertIn('integrity_open_0', keys)
        self.assertNotIn('integrity_simple_save', keys)
        self.app.button(key='integrity_open_0').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertIn('integrity_simple_save', {button.key for button in self.app.button})
        self.app.button(key='integrity_close_detail').click().run()
        self.assertNotIn('integrity_simple_save', {button.key for button in self.app.button})

    def rendered(self):
        return '\n'.join(str(item.value) for kind in ('text', 'caption', 'markdown', 'error', 'warning', 'success', 'info')
                         for item in self.app.get(kind))

    def decision_tab(self):
        self.app.session_state.fixture_tab = 'Quyết định & lịch sử'
        self.run_app()

    def valid_decision(self, action='KEEP_CANONICAL'):
        self.decision_tab()
        self.app.selectbox(key='integrity_action').set_value(action).run()
        self.app.text_area(key='integrity_note').set_value('TEST ONLY: đã kiểm tra hồ sơ và bằng chứng của nhóm.')
        self.app.checkbox(key='integrity_confirmed').check()

    def test_nonadmin_cannot_load_private_reports(self):
        self.app.session_state.fixture_role = 'User'
        self.run_app()
        self.assertNotIn('fixture_read', self.app.session_state)
        self.assertIn('Chỉ quản trị viên', self.rendered())

    def test_overview_comparison_and_empty_queue_are_honest(self):
        self.run_app()
        self.assertEqual(len(self.app.metric), 3)
        self.assertIn('diện tích 80 và 85', self.rendered())
        self.assertIn('Tin thành viên đăng', str([badge.label for badge in self.app.get('badge')]) + self.rendered()
                      if self.app.get('badge') else self.rendered())
        self.assertNotIn('fixture_saved', self.app.session_state)
        self.app.session_state.fixture_empty = True
        self.run_app()
        self.assertIn('Không còn nhóm tin trùng nào cần xem', self.rendered())

    def test_simple_filters_reach_server(self):
        self.run_app()
        self.assertEqual((self.app.session_state.fixture_query['status'], self.app.session_state.fixture_query['origin'],
                          self.app.session_state.fixture_query['source']), ('open', 'all', 'catalog'))
        self.app.session_state.integrity_view = 'all'
        self.app.session_state.integrity_origin = 'member'
        self.app.text_input(key='integrity_query').set_value('TEST ONLY').run()
        query = self.app.session_state.fixture_query
        self.assertEqual((query['status'], query['origin'], query['query'], query['page_size']),
                         ('all', 'member', 'TEST ONLY', 8))

    def test_empty_search_says_no_match(self):
        self.app.session_state.fixture_empty = True
        self.app.session_state.integrity_query = 'không khớp'
        self.run_app()
        self.assertIn('Chưa có nhóm phù hợp', self.rendered())

    def simple_save(self, choice):
        self.run_app()
        self.assertTrue(self.app.button(key='integrity_simple_save').disabled)
        self.app.radio(key='integrity_choice').set_value(choice).run()
        self.app.button(key='integrity_simple_save').click().run()
        self.assertEqual(list(self.app.exception), [])
        return self.app.session_state.fixture_saved['payload']

    def test_same_property_with_open_difference_keeps_listing_without_training_claim(self):
        payload = self.simple_save('same')
        self.assertEqual(payload['action'], 'KEEP_CANONICAL')
        self.assertEqual(payload['canonical_key'], 'catalog:1')
        self.assertEqual(payload['resolved_conflict_codes'], [])
        self.assertEqual(payload['expected_fingerprint'], 'b' * 64)
        self.assertEqual(payload['expected_review_version'], 0)
        self.assertTrue(payload['idempotency_key'])
        self.assertGreaterEqual(len(payload['note']), 10)

    def test_same_property_without_difference_links_duplicates(self):
        self.app.session_state.fixture_no_conflict = True
        payload = self.simple_save('same')
        self.assertEqual(payload['action'], 'LINK_AS_DUPLICATE')
        self.assertEqual(payload['canonical_key'], 'catalog:1')

    def test_different_and_unsure_send_no_canonical(self):
        for choice, action in (('different', 'MARK_AS_NOT_DUPLICATE'), ('unsure', 'REQUEST_VERIFICATION')):
            with self.subTest(choice=choice):
                self.app = AppTest.from_string(HARNESS, default_timeout=15)
                payload = self.simple_save(choice)
                self.assertEqual(payload['action'], action)
                self.assertIsNone(payload['canonical_key'])

    def test_simple_decision_can_be_undone_in_one_click(self):
        self.simple_save('different')
        self.app.button(key='integrity_undo').click().run()
        self.assertEqual(list(self.app.exception), [])
        result = self.app.session_state.fixture_reverted
        self.assertEqual(result['action_id'], 'fixture-action')
        self.assertEqual(result['payload']['expected_review_version'], 1)
        self.assertIn('Đã hoàn tác', self.rendered())
        self.assertNotIn('_integrity_last_decision', self.app.session_state)

    def test_saving_keeps_the_chosen_source_and_shows_undo(self):
        self.run_app()
        self.app.selectbox(key='integrity_source').set_value('pipeline').run()
        self.app.radio(key='integrity_choice').set_value('different').run()
        self.app.button(key='integrity_simple_save').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(self.app.session_state.fixture_query['source'], 'pipeline')
        self.assertIn('Không phải cùng một căn', ' '.join(item.value for item in self.app.markdown))
        self.assertFalse(self.app.button(key='integrity_undo').disabled)

    def test_simple_save_respects_stale_data_and_role(self):
        self.app.session_state.fixture_stale = True
        self.run_app()
        self.app.radio(key='integrity_choice').set_value('different').run()
        self.assertTrue(self.app.button(key='integrity_simple_save').disabled)
        self.app = AppTest.from_string(HARNESS, default_timeout=15)
        self.run_app()
        self.app.radio(key='integrity_choice').set_value('different').run()
        self.app.session_state.fixture_role = 'Manager'
        self.app.button(key='integrity_simple_save').click().run()
        self.assertNotIn('fixture_saved', self.app.session_state)

    def test_simple_save_server_conflict_is_reported(self):
        self.run_app()
        self.app.radio(key='integrity_choice').set_value('different').run()
        self.app.session_state.fixture_reject = True
        self.app.button(key='integrity_simple_save').click().run()
        self.assertNotIn('fixture_saved', self.app.session_state)
        self.assertIn('Bằng chứng đã thay đổi', self.rendered())

    def test_source_change_resets_page_and_clears_export_from_previous_source(self):
        self.run_app()
        self.app.button(key='integrity_prepare_export').click().run()
        self.assertEqual(len(self.app.get('download_button')), 1)
        self.app.session_state.integrity_page = 4
        self.app.selectbox(key='integrity_source').set_value('pipeline').run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(self.app.session_state.fixture_query['page'], 1)
        self.assertEqual(len(self.app.get('download_button')), 0)

    def test_selected_pipeline_source_is_used_for_reads_and_scan(self):
        self.run_app()
        self.app.selectbox(key='integrity_source').set_value('pipeline').run()
        self.assertEqual(self.app.session_state.fixture_query['source'], 'pipeline')
        self.app.button(key='integrity_scan').click().run()
        self.assertEqual(self.app.session_state.fixture_scan['payload']['source'], 'pipeline')

    def test_fresh_report_can_be_rescanned_without_blocking_ui(self):
        self.run_app()
        self.assertNotIn('fixture_scan', self.app.session_state)
        self.app.selectbox(key='integrity_source').set_value('combined').run()
        self.app.button(key='integrity_scan').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(self.app.session_state.fixture_scan,
                         {'payload': {'source': 'combined', 'force': True}, 'token': 'disposable-token'})

    def test_missing_or_stale_report_starts_agent_without_a_click_and_only_once(self):
        for condition in ('fixture_missing', 'fixture_stale'):
            with self.subTest(condition=condition):
                self.app = AppTest.from_string(HARNESS, default_timeout=15)
                self.app.session_state[condition] = True
                self.run_app()
                self.assertEqual(self.app.session_state.fixture_scan['payload']['source'], 'catalog')
                self.assertFalse(self.app.session_state.fixture_scan['payload']['force'])
                self.assertEqual(self.app.session_state.fixture_scan_count, 1)
                self.run_app()
                self.assertEqual(self.app.session_state.fixture_scan_count, 1)

    def test_existing_background_job_is_tracked_without_launching_another(self):
        self.app.session_state.fixture_missing = True
        self.app.session_state.fixture_latest_job = {'job_id': 'fixture-job', 'status': 'running'}
        self.app.session_state.fixture_job_status = 'running'
        self.run_app()
        self.assertNotIn('fixture_scan', self.app.session_state)
        self.assertIn('Tiến độ và kết quả tự cập nhật', self.rendered())
        self.assertEqual(self.app.session_state._integrity_job_id, 'fixture-job')

    def test_watcher_is_registered_even_if_initial_summary_is_temporarily_unavailable(self):
        self.app.session_state.fixture_summary_error = True
        with patch.object(view, '_watch_integrity') as watcher:
            self.run_app()
        watcher.assert_called_once_with('catalog')
        self.assertIn('API đang kết nối lại', self.rendered())

    def test_decision_form_is_available_below_evidence_without_switching_tabs(self):
        self.run_app()
        self.assertEqual(len(self.app.tabs), 2)
        self.assertFalse(self.app.button(key='integrity_review_save').disabled)

    def test_quality_is_explained_without_claiming_ownership_or_truth(self):
        self.app.session_state.fixture_tab = 'Chất lượng & đề xuất'
        self.run_app()
        self.assertIn('đại diện tạm thời', self.rendered())
        self.assertIn('không phải xác suất tin đúng', self.rendered())
        self.assertIn('Chưa đủ dữ liệu xác minh', str(self.app.dataframe[-1].value))

    def test_decision_needs_note_confirmation_and_actual_canonical(self):
        self.decision_tab()
        self.app.button(key='integrity_review_save').click().run()
        self.assertNotIn('fixture_saved', self.app.session_state)
        self.assertIn('Cần xác nhận', self.rendered())
        self.app.selectbox(key='integrity_action').set_value('KEEP_CANONICAL').run()
        self.app.selectbox(key='integrity_canonical').set_value(None)
        self.app.text_area(key='integrity_note').set_value('TEST ONLY: Đã đọc đầy đủ các bằng chứng.')
        self.app.checkbox(key='integrity_confirmed').check()
        self.app.button(key='integrity_review_save').click().run()
        self.assertNotIn('fixture_saved', self.app.session_state)
        self.assertIn('Chọn một tin', self.rendered())

    def test_review_uses_revision_fingerprint_and_idempotency(self):
        self.valid_decision()
        self.app.button(key='integrity_review_save').click().run()
        self.assertEqual(list(self.app.exception), [])
        saved = self.app.session_state.fixture_saved
        self.assertEqual(saved['payload']['expected_fingerprint'], 'b' * 64)
        self.assertEqual(saved['payload']['expected_review_version'], 0)
        self.assertEqual(saved['payload']['canonical_key'], 'catalog:1')
        self.assertTrue(saved['payload']['idempotency_key'])
        self.assertNotIn('actor', saved['payload'])
        self.assertEqual(self.app.session_state.fixture_version, 1)

    def test_mark_not_duplicate_and_training_exclusion_send_no_stale_canonical(self):
        for action in ('MARK_AS_NOT_DUPLICATE', 'EXCLUDE_FROM_TRAINING', 'REQUEST_VERIFICATION', 'NEEDS_MANUAL_REVIEW'):
            with self.subTest(action=action):
                self.app = AppTest.from_string(HARNESS, default_timeout=15)
                self.valid_decision(action)
                self.app.button(key='integrity_review_save').click().run()
                self.assertEqual(list(self.app.exception), [])
                self.assertEqual(self.app.session_state.fixture_saved['payload']['action'], action)
                self.assertIsNone(self.app.session_state.fixture_saved['payload']['canonical_key'])

    def test_duplicate_link_requires_explicit_conflict_resolution_for_training(self):
        self.valid_decision('LINK_AS_DUPLICATE')
        self.app.button(key='integrity_review_save').click().run()
        self.assertNotIn('fixture_saved', self.app.session_state)
        self.app.multiselect(key='integrity_resolved_conflicts').set_value(['area_conflict'])
        self.app.button(key='integrity_review_save').click().run()
        self.assertEqual(self.app.session_state.fixture_saved['payload']['resolved_conflict_codes'],
                         ['area_conflict'])

    def test_role_revocation_and_stale_evidence_prevent_mutations(self):
        self.valid_decision()
        self.app.session_state.fixture_role = 'Manager'
        self.app.button(key='integrity_review_save').click().run()
        self.assertNotIn('fixture_saved', self.app.session_state)
        self.app.session_state.fixture_role = 'Admin'
        self.app.session_state.fixture_stale = True
        self.run_app()
        self.assertTrue(self.app.button(key='integrity_review_save').disabled)

    def test_server_conflict_keeps_draft_for_review_without_fake_success(self):
        self.valid_decision()
        self.app.session_state.fixture_reject = True
        self.app.button(key='integrity_review_save').click().run()
        self.assertNotIn('fixture_saved', self.app.session_state)
        self.assertIn('Bằng chứng đã thay đổi', self.rendered())
        self.assertIn('TEST ONLY', self.app.text_area(key='integrity_note').value)

    def test_latest_action_can_be_reverted_with_reason_and_revision(self):
        self.valid_decision()
        self.app.button(key='integrity_review_save').click().run()
        self.open_first_group()  # saving closes the dialog; reopen the group to undo
        self.app.text_area(key='integrity_revert_note').set_value('TEST ONLY: cần sửa quyết định sau khi kiểm tra lại.')
        self.app.checkbox(key='integrity_revert_confirmed').check()
        self.app.button(key='integrity_revert_save').click().run()
        self.assertEqual(list(self.app.exception), [])
        result = self.app.session_state.fixture_reverted
        self.assertEqual(result['action_id'], 'fixture-action')
        self.assertEqual(result['payload']['expected_review_version'], 1)
        self.assertTrue(result['payload']['idempotency_key'])

    def test_untrusted_title_stays_literal_and_export_is_explicit(self):
        self.app.session_state.fixture_title = '![TRACK](https://evil.example/image.png) <script>alert(1)</script>'
        self.run_app()
        self.assertNotIn('fixture_exported', self.app.session_state)
        self.assertTrue(any('![TRACK]' in item.value for item in self.app.text))
        self.app.button(key='integrity_prepare_export').click().run()
        self.assertTrue(self.app.session_state.fixture_exported)
        self.assertEqual(len(self.app.get('download_button')), 1)


class IntegrityLiveWatchTests(unittest.TestCase):
    """A background tick refreshes changed evidence, not an unchanged form."""

    class State(dict):
        __getattr__ = dict.__getitem__
        __setattr__ = dict.__setitem__

    def setUp(self):
        self.report = {'snapshot_id': 'snapshot-a', 'generated_at': '2026-11-10T09:00:00+07:00',
                       'summary': {'groups_pending': 1, 'groups_resolved': 0},
                       'stale': False, 'latest_job': None}
        self.state = self.State(integrity_source='catalog', integrity_note='Bản nháp đang xác minh.',
                                _integrity_watch_signature=view._summary_signature(self.report, 'catalog'),
                                _integrity_export={'snapshot_id': 'snapshot-a'})
        self.role = 'Admin'
        for owner, attribute, arguments in (
            (view.st, 'session_state', {'new': self.state}),
            (view, 'current_identity', {'side_effect': lambda: {'role': self.role}}),
            (view, 'api_bearer_token', {'return_value': 'fresh-private-token'}),
            (view, 'integrity_summary', {'return_value': self.report}),
            (view, 'integrity_job', {}),
            (view.st, 'rerun', {}),
            (view.st, 'caption', {}),
            (view.st, 'badge', {}),
            (view.st, 'warning', {}),
            (view.st, 'error', {}),
        ):
            replacement = patch.object(owner, attribute, **arguments)
            mock = replacement.start()
            self.addCleanup(replacement.stop)
            if attribute in {'integrity_summary', 'integrity_job', 'rerun', 'api_bearer_token'}:
                setattr(self, attribute, mock)

    def tick(self, source='catalog'):
        view._watch_integrity.__wrapped__(source)

    def test_snapshot_from_another_session_refreshes_queue_even_with_no_known_active_job(self):
        self.assertNotIn('_integrity_job_id', self.state)
        self.report['snapshot_id'] = 'snapshot-b'
        self.tick()
        self.integrity_summary.assert_called_once_with('fresh-private-token', source='catalog')
        self.rerun.assert_called_once_with()
        self.assertNotIn('_integrity_export', self.state)
        self.assertIn('phiên bản mới nhất', self.state['_integrity_notice'])
        self.rerun.reset_mock()
        self.tick()
        self.rerun.assert_not_called()

    def test_unchanged_evidence_keeps_draft_and_export_without_a_full_rerun(self):
        for _ in range(3):
            self.tick()
        self.rerun.assert_not_called()
        self.assertEqual(self.state['integrity_note'], 'Bản nháp đang xác minh.')
        self.assertEqual(self.state['_integrity_export']['snapshot_id'], 'snapshot-a')
        self.integrity_job.assert_not_called()
        self.assertEqual(self.api_bearer_token.call_count, 3)

    def test_job_transitions_update_only_the_fragment_and_keep_the_draft(self):
        for status in ('queued', 'running', 'completed', 'failed'):
            with self.subTest(status=status):
                self.report['latest_job'] = {'job_id': 'job-from-another-session', 'status': status,
                                             'updated_at': 'new-progress-timestamp'}
                self.tick()
                self.assertEqual(self.state['_integrity_job_status'], status)
                self.assertEqual(self.state['_integrity_job_id'], 'job-from-another-session')
                self.assertEqual(self.state['integrity_note'], 'Bản nháp đang xác minh.')
                self.rerun.assert_not_called()
        self.integrity_job.assert_not_called()

    def test_stale_or_review_counts_change_refreshes_visible_evidence(self):
        self.report['stale'] = True
        self.tick()
        self.rerun.assert_called_once_with()
        self.rerun.reset_mock()
        self.report['summary'].update(groups_pending=0, groups_resolved=1)
        self.tick()
        self.rerun.assert_called_once_with()

    def test_revoked_role_requests_auth_refresh_before_reading_private_data(self):
        self.role = 'User'
        self.tick()
        self.rerun.assert_called_once_with()
        self.api_bearer_token.assert_not_called()
        self.integrity_summary.assert_not_called()
        self.integrity_job.assert_not_called()

    def test_source_switch_does_not_poll_a_previous_sources_private_report(self):
        self.state['integrity_source'] = 'pipeline'
        self.tick('catalog')
        self.integrity_summary.assert_not_called()
        self.integrity_job.assert_not_called()
        self.rerun.assert_not_called()

    def test_navigation_away_does_not_poll_or_refresh_a_previous_page(self):
        self.state['view'] = 'overview'
        self.tick()
        self.integrity_summary.assert_not_called()
        self.integrity_job.assert_not_called()
        self.rerun.assert_not_called()

    def test_connection_failure_keeps_draft_and_retries_on_next_tick(self):
        self.integrity_summary.side_effect = view.ValuationAPIError('offline')
        self.tick()
        self.rerun.assert_not_called()
        self.assertEqual(self.state['integrity_note'], 'Bản nháp đang xác minh.')
        self.integrity_summary.side_effect = None
        self.report['snapshot_id'] = 'snapshot-after-reconnect'
        self.tick()
        self.rerun.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
