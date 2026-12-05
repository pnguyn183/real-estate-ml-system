"""One group dossier contains pair/price evidence and only one decision form."""

from copy import deepcopy
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import homenest.integrity.view as view
from homenest.integrity.engine import scan_integrity
from homenest.integrity.store import public_value
from homenest.review.review_service import scan_listings
from tests.test_listing_integrity_ui import HARNESS
from tests.test_review_service import property_pair
from homenest.review import unified_review_view as pair_view


def group_with_pairs():
    records = property_pair()
    for record in records:
        record['created_at'] = '2026-11-10T08:00:00+07:00'
    records.append(dict(deepcopy(records[-1]), id=103, price=8_500_000_000))
    report = scan_integrity(records)
    group = deepcopy(report['groups'][0])
    group['source'] = 'catalog'
    group['listing_quality'] = report['listing_quality']
    group['review_state'] = {'status': 'pending', 'review_version': 0, 'canonical_key': None, 'last_action_id': None}
    cases = public_value(scan_listings(records)['cases'])
    for case in cases:
        for side in ('left', 'right'):
            case[side]['display_fields'] = {'listing_excerpt': 'Nhà có sân trước, hai phòng ngủ và hồ sơ cần đối chiếu.',
                                          'unit_number': 'A1201', 'bedrooms': 2, 'poster_label': 'Người đăng được ẩn danh'}
    group['pair_cases'] = cases
    group['pair_analysis'] = {'total_pairs': len(cases), 'returned_pairs': len(cases),
                              'truncated': False, 'captured_source': 'catalog', 'limitations': []}
    group['legacy_history'] = {'items': [{'decision': 'needs_verification', 'actor': 'old-admin',
                                         'created_at': '2026-11-09T08:00:00+07:00',
                                         'note': 'Cần xác minh giá trong quy trình trước khi hợp nhất.'}], 'limitations': []}
    return group


PAIR_HARNESS = HARNESS.replace('from tests.test_listing_integrity_ui import group_fixture',
    'from tests.test_unified_review_ui import group_with_pairs as group_fixture').replace(
        "st.session_state.setdefault('fixture_role', 'Admin')",
        "st.session_state.setdefault('fixture_role', 'Admin')\nst.session_state.role = st.session_state.fixture_role")


class UnifiedReviewUITests(unittest.TestCase):
    def setUp(self):
        originals = {name: getattr(view, name) for name in (
            'current_identity', 'api_bearer_token', 'integrity_summary', 'integrity_group',
            'integrity_groups', 'integrity_scan', 'integrity_job', 'integrity_review',
            'integrity_audit', 'integrity_revert', 'integrity_export')}
        self.addCleanup(lambda: [setattr(view, name, value) for name, value in originals.items()])
        self.app = AppTest.from_string(PAIR_HARNESS, default_timeout=20)

    def run_app(self):
        self.app.run()
        self.assertEqual(list(self.app.exception), [])
        # The group comparison opens in a dialog from the first Chi tiết button.
        if 'integrity_open_0' in {button.key for button in self.app.button}:
            self.app.button(key='integrity_open_0').click().run()
            self.assertEqual(list(self.app.exception), [])

    def visible(self):
        return '\n'.join(str(item.value) for kind in ('caption', 'markdown', 'text', 'info', 'warning', 'error', 'subheader')
                         for item in self.app.get(kind))

    def test_pair_evidence_and_single_group_decision_share_one_dossier(self):
        self.run_app()
        self.assertEqual(self.app.title[0].value, 'Tin trùng cần xem')
        self.assertEqual([tab.label for tab in self.app.tabs],
                         ['Hai tin & bằng chứng', 'Giá & nguồn so sánh', 'Mâu thuẫn của nhóm', 'Chất lượng & đề xuất'])
        self.assertIn('Hai bài đăng đang đối chiếu', self.visible())
        self.assertIn('Nhà có sân trước', self.visible())
        self.assertEqual(len(self.app.selectbox(key='integrity_pair_selected').options), 3)
        self.assertEqual(len(self.app.text_area), 1)
        self.assertIn('integrity_review_save', {button.key for button in self.app.button})
        self.assertFalse(any('review_decision_' in (widget.key or '') for widget in self.app.selectbox))

    def test_pair_navigation_keeps_the_same_group_decision_draft(self):
        self.run_app()
        first = self.app.selectbox(key='integrity_pair_selected').value
        self.app.text_area(key='integrity_note').set_value('Đang xác minh toàn nhóm, ghi chú này phải được giữ.').run()
        self.app.button(key='integrity_pair_next').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertNotEqual(self.app.selectbox(key='integrity_pair_selected').value, first)
        self.assertEqual(self.app.text_area(key='integrity_note').value,
                         'Đang xác minh toàn nhóm, ghi chú này phải được giữ.')
        self.app.selectbox(key='integrity_action').set_value('REQUEST_VERIFICATION').run()
        self.app.checkbox(key='integrity_confirmed').check()
        self.app.button(key='integrity_review_save').click().run()
        self.assertEqual(list(self.app.exception), [])
        saved = self.app.session_state.fixture_saved
        self.assertEqual(saved['group_id'], group_with_pairs()['group_id'])
        self.assertEqual(saved['payload']['action'], 'REQUEST_VERIFICATION')

    def test_price_tab_keeps_chart_sources_and_downloads_with_same_decision(self):
        self.run_app()
        # AppTest does not expose interactive Tab elements yet. Send the same
        # string widget state as a browser click instead of setting a Python
        # session variable that an existing widget can overwrite.
        states = self.app._tree.get_widget_states()
        tab = states.widgets.add()
        tab.id = self.app.get('tab_container')[0].proto.tab_container.id
        tab.string_value = self.app.tabs[1].label
        self.app._run(widget_state=states)
        self.assertEqual(list(self.app.exception), [])
        self.assertIn('Giá của hai tin so với nguồn độc lập', self.visible())
        self.assertEqual(len(self.app.get('download_button')), 2)
        self.assertEqual(len(self.app.text_area), 1)
        self.assertIn('integrity_review_save', {button.key for button in self.app.button})
        self.assertEqual(len(self.app.get('vega_lite_chart')), 1)

    def test_legacy_history_is_display_only_and_cannot_create_another_decision(self):
        self.run_app()
        self.assertIn('Cần xác minh giá trong quy trình trước khi hợp nhất.', self.visible())
        self.assertNotIn('fixture_saved', self.app.session_state)
        self.assertEqual(len(self.app.text_area), 1)

    def test_samples_open_from_same_workspace_and_return_to_catalog(self):
        self.run_app()
        self.app.text_input(key='integrity_query').set_value('old search')
        self.app.button(key='integrity_open_samples').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(self.app.selectbox(key='integrity_source').value, 'sample')
        self.assertEqual(self.app.text_input(key='integrity_query').value, '')
        self.assertIn('Bộ dữ liệu kiểm thử riêng', self.visible())
        self.app.button(key='integrity_open_catalog').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(self.app.selectbox(key='integrity_source').value, 'catalog')

    def test_sample_evidence_never_hydrates_matching_catalog_records(self):
        case = group_with_pairs()['pair_cases'][0]
        case['sample_mode'] = True
        records = property_pair()
        for record in records:
            record['created_at'] = '2026-11-10T08:00:00+07:00'
            record['description'] = 'PRIVATE CATALOG SENTINEL'
        with patch.object(pair_view.st, 'session_state', {'properties': records}):
            rendered = pair_view._display_case(case)
        self.assertNotIn('PRIVATE CATALOG SENTINEL', str(rendered))

    def test_cards_use_captured_narrative_even_when_catalog_identity_fields_match(self):
        case = group_with_pairs()['pair_cases'][0]
        records = property_pair()
        for record in records:
            record['created_at'] = '2026-11-10T08:00:00+07:00'
            record['description'] = 'Full local narrative available to this administrator.'
        with patch.object(pair_view.st, 'session_state', {'properties': records}):
            rendered = pair_view._display_case(case)
        match = next(side for side in ('left', 'right') if rendered[side]['id'] in {101, 102})
        self.assertEqual(rendered[match]['raw']['description'], case[match]['display_fields']['listing_excerpt'])
        self.assertNotEqual(rendered[match]['raw']['description'], 'Full local narrative available to this administrator.')
        changed = deepcopy(records)
        for item in changed:
            item['price'] += 100000000
        with patch.object(pair_view.st, 'session_state', {'properties': changed}):
            changed_display = pair_view._display_case(case)
        self.assertEqual(changed_display, rendered)


def sample_panel_report():
    return {'sample_dataset': {'record_count': 4, 'scenario_count': 2},
        'sample_scenarios': [
            {'id': 'S01', 'title': 'Cùng căn đăng lại', 'description': 'Hai bản đăng của cùng mã căn A1208.',
             'listing_ids': [910001, 910002], 'expected_group': True,
             'expected_conflict_codes': [], 'suggested_admin_action': 'LINK_AS_DUPLICATE',
             'verification_steps': ['So mã căn và URL nguồn.']},
            {'id': 'S06', 'title': 'Khác căn trong cùng tòa', 'description': 'Hai căn A0801 và A0802 có diện tích giống nhau.',
             'listing_ids': [910011, 910012], 'expected_group': False, 'expected_conflict_codes': [],
             'suggested_admin_action': 'MARK_AS_NOT_DUPLICATE',
             'verification_steps': ['Đối chiếu từng mã căn.'], 'caution': 'Không ghép theo tọa độ dự án.'}],
        'sample_evaluation': {'basis': 'current_snapshot', 'generated_at': '2026-11-11T09:00:00+07:00',
            'scenarios': [{'scenario_id': 'S06', 'matches_expectation': True, 'observed_group_ids': []}]},
        'sample_records': [{'id': identifier, 'title': f'Căn {unit} An Hòa T1', 'type': 'Căn hộ', 'status': 'Bán',
            'price': 4900000000, 'area': 70, 'address': f'Hàm Nghi, căn {unit}, Hà Nội',
            'observed_at': '2026-11-10T09:00:00+07:00',
            'display_fields': {'unit_number': unit, 'listing_excerpt': f'Căn {unit}, hai phòng ngủ và ban công.'}}
            for identifier, unit in ((910011, 'A0801'), (910012, 'A0802'))]}


SAMPLE_PANEL_HARNESS = '''
import streamlit as st
from tests.test_unified_review_ui import sample_panel_report
from homenest.review.unified_review_view import render_sample_scenarios
st.set_page_config(layout='wide')
render_sample_scenarios(sample_panel_report())
'''


AREA_BASIS_HARNESS = '''
import streamlit as st
from tests.test_unified_review_ui import group_with_pairs
from homenest.review.unified_review_view import render_pair_market
case = group_with_pairs()['pair_cases'][0]
case['left']['area_basis'] = 'land'
case['right']['area_basis'] = 'floor'
render_pair_market(case)
'''


class SampleScenarioPanelTests(unittest.TestCase):
    def setUp(self):
        self.app = AppTest.from_string(SAMPLE_PANEL_HARNESS, default_timeout=10).run()
        self.assertEqual(list(self.app.exception), [])

    def visible(self):
        return '\n'.join(str(item.value) for kind in ('text', 'caption', 'markdown', 'info', 'warning', 'subheader')
                         for item in self.app.get(kind))

    def test_negative_scenario_shows_original_records_and_no_decision_form(self):
        self.app.selectbox(key='integrity_sample_scenario').set_value('S06').run()
        self.assertEqual(list(self.app.exception), [])
        self.assertIn('Kết quả của hệ thống hiện tại: không có nhóm trùng', self.visible())
        self.assertIn('Căn A0801 An Hòa T1', self.visible())
        self.assertIn('Căn A0802 An Hòa T1', self.visible())
        self.assertIn('Tin gốc trong tình huống · chỉ đọc', self.visible())
        self.assertEqual(self.app.session_state.integrity_query, '910011')
        self.assertEqual(len(self.app.text_area), 0)
        self.assertFalse(any(button.key == 'integrity_review_save' for button in self.app.button))

    def test_scenario_selector_resets_old_filters_and_all_option_clears_query(self):
        for key, value in {'integrity_query': 'old', 'integrity_status': 'resolved', 'integrity_page': 9}.items():
            self.app.session_state[key] = value
        self.app.selectbox(key='integrity_sample_scenario').set_value('S01').run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(self.app.session_state.integrity_query, '910001')
        self.assertEqual(self.app.session_state.integrity_status, 'all')
        self.assertEqual(self.app.session_state.integrity_page, 1)
        self.app.selectbox(key='integrity_sample_scenario').set_value(None).run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(self.app.session_state.integrity_query, '')
        self.assertEqual(len(self.app.metric), 0)

    def test_manifest_search_target_keeps_all_bridge_groups_visible(self):
        with patch.object(pair_view.st, 'session_state', {
            'integrity_sample_scenario': 'bridge', '_integrity_sample_manifest': {
                'bridge': {'listing_ids': [910053, 910054, 910055], 'search_listing_id': 910054}}}) as state:
            pair_view._select_sample_scenario()
        self.assertEqual(state['integrity_query'], '910054')

    def test_different_area_bases_are_preserved_and_not_plotted_as_comparable_prices(self):
        case = group_with_pairs()['pair_cases'][0]
        case['left']['area_basis'], case['right']['area_basis'] = 'land', 'floor'
        displayed = pair_view._display_case(case)
        self.assertEqual(displayed['left']['area_basis'], 'land')
        self.assertEqual(displayed['right']['area_basis'], 'floor')
        app = AppTest.from_string(AREA_BASIS_HARNESS, default_timeout=10).run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(len(app.get('vega_lite_chart')), 0)
        self.assertIn('diện tích đất / sàn khác nhau', '\n'.join(item.value for item in app.info))
        self.assertEqual(len(app.get('download_button')), 2)


if __name__ == '__main__':
    unittest.main()
