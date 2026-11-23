"""Keep graph development fixtures isolated from the final administrator route."""

from copy import deepcopy
import unittest
from streamlit.testing.v1 import AppTest

from homenest.review import review_service
from homenest.data import storage
from tests import test_app as app_suite


class GraphDemoUITests(unittest.TestCase):
    def setUp(self):
        self.fixture = app_suite.AppInteractionTests(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.app = self.fixture.app

    def enter_sandbox(self):
        self.app = AppTest.from_string('''
import streamlit as st
from homenest.graph.graph_view import render_graph_sandbox
st.set_page_config(layout='wide')
st.session_state.role = 'Admin'
render_graph_sandbox()
''', default_timeout=15).run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(list(self.app.error), [])
        self.assertTrue(any('DỮ LIỆU GIẢ LẬP' in element.value
                            for element in self.app.warning))
        return self.app.session_state.graph_demo_dataset

    def test_admin_evaluates_graph_without_changing_real_catalog_or_decisions(self):
        original_catalog = storage.DATA_FILE.read_bytes()
        original_history = review_service.decision_history()
        graph = self.enter_sandbox()
        original_graph = deepcopy(graph)
        self.assertEqual(graph['dataset_id'], 'homenest-review-demo-v1')
        self.assertTrue(graph['synthetic'])
        self.assertGreaterEqual(len(graph['listings']), 30)
        self.assertGreaterEqual(len(graph['scenarios']), 6)

        self.app.button(key='graph_demo_evaluate').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(list(self.app.error), [])
        self.assertTrue(list(self.app.success), 'Successful scenario evaluation should be visible.')
        self.assertEqual(self.app.session_state.graph_demo_dataset, original_graph)
        self.assertEqual(storage.DATA_FILE.read_bytes(), original_catalog)
        self.assertEqual(review_service.decision_history(), original_history)
        self.assertFalse(any(button.label == 'Lưu quyết định rà soát' for button in self.app.button))

    def test_scenario_selection_regeneration_and_return_to_live_review_remain_isolated(self):
        original_catalog = storage.DATA_FILE.read_bytes()
        original_history = review_service.decision_history()
        graph = self.enter_sandbox()
        scenarios = graph['scenarios']
        self.app.selectbox(key='graph_demo_scenario').select(scenarios[-1]['id']).run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(self.app.selectbox(key='graph_demo_scenario').value, scenarios[-1]['id'])

        self.app.button(key='graph_demo_evaluate').click().run()
        self.assertEqual(list(self.app.exception), [])
        self.app.button(key='graph_demo_regenerate').click().run()
        self.assertEqual(list(self.app.exception), [])
        regenerated = self.app.session_state.graph_demo_dataset
        self.assertEqual(regenerated['dataset_id'], graph['dataset_id'])
        self.assertTrue(regenerated['synthetic'])
        self.assertEqual(storage.DATA_FILE.read_bytes(), original_catalog)
        self.assertEqual(review_service.decision_history(), original_history)

        self.app = self.fixture.app
        self.fixture.scan_integrity()
        self.fixture.login_as_role('Admin')
        self.fixture.navigate('duplicates')
        self.assertEqual(list(self.app.exception), [])
        self.assertFalse(any('DỮ LIỆU GIẢ LẬP' in element.value for element in self.app.warning))
        self.assertFalse(any(button.key == 'graph_demo_evaluate' for button in self.app.button))
        self.assertEqual(self.app.session_state.view, 'integrity')
        self.assertNotIn('nav_duplicates', {button.key for button in self.app.button})
        scanned_metrics = [metric.value for metric in self.app.metric if metric.label == 'Tin đã phân tích']
        self.assertEqual(scanned_metrics, [str(len(self.fixture.records))])
        self.assertEqual(storage.DATA_FILE.read_bytes(), original_catalog)
        self.assertEqual(review_service.decision_history(), original_history)

    def test_admin_final_route_has_no_demo_controls_even_with_saved_demo_state(self):
        self.fixture.login_as_role('Admin')
        self.app.session_state.review_graph_demo_mode = True
        self.fixture.navigate('duplicates')
        self.assertEqual(list(self.app.exception), [])
        self.assertFalse(any(item.key == 'review_graph_demo_mode' for item in self.app.toggle))
        self.assertFalse(any(item.key == 'graph_demo_evaluate' for item in self.app.button))
        self.assertFalse(any('DỮ LIỆU GIẢ LẬP' in item.value for item in self.app.warning))

    def test_member_cannot_enter_graph_sandbox_by_forging_route_or_mode_state(self):
        original_catalog = storage.DATA_FILE.read_bytes()
        original_history = review_service.decision_history()
        self.fixture.login_as_role('User')
        self.assertNotIn('nav_duplicates', {button.key for button in self.app.button})
        self.app.session_state.view = 'duplicates'
        self.app.session_state.review_graph_demo_mode = True
        self.app.run()
        self.assertEqual(list(self.app.exception), [])
        self.assertEqual(len(self.app.error), 1)
        self.assertFalse(any(button.key == 'graph_demo_evaluate' for button in self.app.button))
        self.assertFalse(any(widget.key == 'review_graph_demo_mode' for widget in self.app.toggle))
        self.assertEqual(storage.DATA_FILE.read_bytes(), original_catalog)
        self.assertEqual(review_service.decision_history(), original_history)

    def test_price_edit_updates_graph_evidence_without_writing_real_data(self):
        original_catalog = storage.DATA_FILE.read_bytes()
        original_history = review_service.decision_history()
        graph = self.enter_sandbox()
        scenario = graph['scenarios'][0]
        identifier = scenario['listing_ids'][-1]
        updated_price = 8_000_000_000.0
        self.app.selectbox(key=f'graph_demo_edit_listing_{scenario["id"]}').select(identifier).run()
        price_input = next(item for item in self.app.number_input if item.label == 'Tổng giá giả lập mới (VNĐ)')
        self.assertEqual(price_input.value, next(item['price'] for item in graph['listings'] if item['id'] == identifier))
        price_input.set_value(updated_price)
        apply = next(button for button in self.app.button if button.label == 'Áp dụng giá thử trong phiên')
        apply.click().run()
        self.assertEqual(list(self.app.exception), [])

        changed = self.app.session_state.graph_demo_dataset
        record = next(item for item in changed['listings'] if item['id'] == identifier)
        self.assertEqual(record['price'], updated_price)
        self.assertTrue(record['is_synthetic'])
        listing_node = next(node for node in changed['nodes']
                            if 'Listing' in node['labels'] and node['properties'].get('id') == identifier)
        self.assertEqual(listing_node['properties']['price'], updated_price)
        observation_ids = {edge['end'] for edge in changed['relationships']
                           if edge['type'] == 'HAS_PRICE' and edge['start'] == listing_node['id']}
        observations = [node for node in changed['nodes'] if node['id'] in observation_ids]
        self.assertTrue(observations)
        self.assertTrue(any(observation['properties']['price_vnd'] == updated_price
                            and observation['properties']['unit_price_vnd'] == updated_price / record['area']
                            for observation in observations),
                        'The graph must contain an observation consistent with the edited asking price.')
        self.assertEqual(storage.DATA_FILE.read_bytes(), original_catalog)
        self.assertEqual(review_service.decision_history(), original_history)
