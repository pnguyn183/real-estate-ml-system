"""Quản trị viên nhận ra vấn đề, chọn đúng tin và không đọc lại nguồn đã cũ."""

from datetime import datetime, timezone
import unittest

from homenest.graph.graph_demo_data import build_demo_graph, prepare_demo_records
from homenest.review import review_service
from homenest.data import storage
from tests import test_app as app_suite
from tests.review_widget_harness import evidence_widget_app


class ReviewWorkspaceClarityTests(unittest.TestCase):
    def setUp(self):
        self.fixture = app_suite.AppInteractionTests(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.app = self.fixture.app
        # Chỉ dùng dữ liệu tạm của fixture để thử luồng tin thật.
        self.records = prepare_demo_records(build_demo_graph())
        storage.save_properties(self.records)
        self.app = evidence_widget_app(self.fixture)
        self.fixture.assert_no_exception()

    def open_high_case(self):
        report = review_service.scan_listings(storage.load_properties())
        case = next(case for case in report['cases'] if {case['left']['id'], case['right']['id']} == {1001, 1002})
        self.app.selectbox(key='review_case_selected').select(case['case_id']).run()
        self.fixture.assert_no_exception()
        return case

    def test_readable_queue_prioritizes_real_price_evidence_and_explains_what_to_do(self):
        self.app.selectbox(key='review_priority_filter').select('Ưu tiên cao').run()
        self.fixture.assert_no_exception()
        rows = next(item.value for item in self.app.dataframe if 'Vấn đề chính' in item.value.columns)
        self.assertEqual(len(rows), 3)
        self.assertEqual(set(rows['Mức cần chú ý']), {'Ưu tiên cao'})
        self.assertTrue(all('mã ' in option and 'Tin ' in option for option in self.app.selectbox(key='review_case_selected').options))
        self.open_high_case()
        self.assertTrue(any('Tin B (mã 1002)' in item.value for item in self.app.subheader))
        rendered = '\n'.join(str(item.value) for item in self.app.markdown)
        self.assertIn('Vì sao trường hợp này cần chú ý?', rendered)
        self.assertIn('Nên làm gì tiếp theo?', rendered)
        self.assertIn('100,0%', rendered)
        self.assertEqual(list(self.app.error), [])

    def test_changed_evidence_hides_web_sources_from_previous_version(self):
        case = self.open_high_case()
        self.app.session_state.review_web_results = {
            'case_id': case['case_id'], 'fingerprint': case['fingerprint'],
            'fetched_at': datetime.now(timezone.utc).isoformat(),
            'results': [{'title': 'Nguồn thử', 'url': 'https://homedy.com/tin-thu', 'content': 'OLD_SOURCE_SENTINEL'}]}
        self.app.run()
        self.fixture.assert_no_exception()
        self.assertTrue(any('OLD_SOURCE_SENTINEL' in item.value for item in self.app.text))
        changed = storage.load_properties()
        next(item for item in changed if item['id'] == 1002)['price'] = 8_000_000_000
        storage.save_properties(changed)
        self.app.run()
        self.fixture.assert_no_exception()
        self.assertFalse(any('OLD_SOURCE_SENTINEL' in item.value for item in self.app.text))

    def test_live_comparison_shows_both_original_posts_without_a_node_picker(self):
        case = self.open_high_case()
        for side, record in (('A', case['left']), ('B', case['right'])):
            with self.subTest(side=side):
                card = next(block for block in self.app.get('flex_container')
                            if block.proto.id.endswith(f'_listing_{side}'))
                visible = '\n'.join(str(item.value) for kind in ('markdown', 'text', 'caption', 'subheader')
                                    for item in card.get(kind))
                self.assertIn(f'Tin {side}', visible)
                self.assertIn(str(record['id']), visible)
                self.assertIn(record['title'], visible)
                self.assertIn(record['raw']['description'], '\n'.join(item.value for item in card.get('text')))
                self.assertIn(record['address'], visible)
                self.assertIn(f'{record["price"]:,.0f}'.replace(',', '.'), visible)
        self.assertFalse(any(item.key and item.key.endswith('_node') for item in self.app.selectbox))
        self.assertFalse(any('mã 1000001' in item.value for item in self.app.markdown))
        self.assertEqual(list(self.app.error), [])

    def test_live_graph_opens_with_current_case_without_loading_development_data(self):
        case = self.open_high_case()
        original = storage.DATA_FILE.read_bytes()
        self.app.session_state.review_case_graph_panel = True
        self.app.run()
        self.fixture.assert_no_exception()
        relations = next(item.value for item in self.app.dataframe if 'Mối quan hệ' in item.value.columns)
        self.assertGreater(len(relations), 0)
        self.assertTrue(any(str(case['left']['id']) in str(value) for value in relations['Từ đối tượng']))
        self.assertNotIn('graph_demo_dataset', self.app.session_state)
        self.assertFalse(any(item.key and item.key.endswith('_node') for item in self.app.selectbox))
        self.assertEqual(storage.DATA_FILE.read_bytes(), original)

    def test_final_workspace_uses_live_evidence_even_if_old_demo_state_remains(self):
        self.app.session_state.review_graph_demo_mode = True
        self.app.run()
        self.fixture.assert_no_exception()
        self.assertFalse(any(item.key == 'review_graph_demo_mode' for item in self.app.toggle))
        self.assertFalse(any(item.key == 'graph_demo_evaluate' for item in self.app.button))
        cards = [block for block in self.app.get('flex_container')
                 if block.proto.id.endswith(('_listing_A', '_listing_B'))]
        self.assertEqual(len(cards), 2)
        self.assertFalse(any(item.key and item.key.endswith('_node') for item in self.app.selectbox))
        report = review_service.scan_listings(storage.load_properties())
        self.assertFalse(any({case['left']['id'], case['right']['id']} == {1201, 1202}
                             for case in report['cases']))
        self.assertEqual(list(self.app.error), [])
