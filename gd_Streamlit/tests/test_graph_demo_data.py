"""The graph fixture remains isolated and the real agent meets its test oracle."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import unittest

from homenest.graph.graph_demo_data import DATASET_ID, build_demo_graph, evaluate_demo_graph, prepare_demo_records
from homenest.listings.listing_review import find_duplicate_pairs


NOW = datetime(2026, 10, 30, 12, tzinfo=timezone.utc)


class GraphDemoDataTests(unittest.TestCase):
    def test_deterministic_fixture_has_unique_referentially_valid_graph(self):
        graph = build_demo_graph(NOW)
        self.assertEqual(graph, build_demo_graph(NOW))
        self.assertEqual(len(graph['listings']), 40)
        nodes = {node['id']: node for node in graph['nodes']}
        self.assertEqual(len(nodes), len(graph['nodes']))
        self.assertEqual({label for node in nodes.values() for label in node['labels']},
                         {'Listing', 'Property', 'Poster', 'Street', 'Ward', 'District',
                          'Province', 'Contact', 'Image', 'PriceObservation'})
        edges = {edge['id'] for edge in graph['relationships']}
        self.assertEqual(len(edges), len(graph['relationships']))
        for edge in graph['relationships']:
            self.assertIn(edge['start'], nodes)
            self.assertIn(edge['end'], nodes)
        for node in graph['nodes']:
            self.assertTrue(node['properties']['is_synthetic'])
            self.assertEqual(node['properties']['demo_dataset_id'], DATASET_ID)
            for value in node['properties'].values():
                self.assertIsInstance(value, (str, bool, int, float, list))
                if isinstance(value, list):
                    self.assertTrue(all(isinstance(item, (str, bool, int, float)) for item in value))
        json.dumps(graph, allow_nan=False, ensure_ascii=False)

    def test_shared_physical_property_and_distinct_apartment_units_have_correct_edges(self):
        graph = build_demo_graph(NOW)
        advertised = {edge['start']: edge['end'] for edge in graph['relationships']
                      if edge['type'] == 'ADVERTISES'}
        self.assertEqual(advertised['listing:1001'], advertised['listing:1002'])
        self.assertEqual(advertised['listing:1601'], advertised['listing:1602'])
        self.assertNotEqual(advertised['listing:1201'], advertised['listing:1202'])

    def test_freshness_is_relative_and_explicit_timestamp_is_supported(self):
        graph = build_demo_graph(NOW + timedelta(days=400))
        for record in graph['listings']:
            self.assertEqual(datetime.fromisoformat(record['observed_at']), NOW + timedelta(days=397))
        self.assertEqual(build_demo_graph(NOW.isoformat()), build_demo_graph(NOW))
        with self.assertRaises(ValueError):
            build_demo_graph(123)

    def test_production_review_rejects_original_synthetic_fixture(self):
        graph = build_demo_graph(NOW)
        self.assertEqual(find_duplicate_pairs(graph['listings']), [])

    def test_projection_is_independent_and_excludes_oracle_or_source_control_fields(self):
        graph = build_demo_graph(NOW)
        original = deepcopy(graph)
        graph['listings'][0]['_review_normalized'] = True
        graph['listings'][0]['key'] = 'forged-key'
        projected = prepare_demo_records(graph)
        self.assertEqual(projected[0]['url'], 'https://example.test/graph-demo/1001')
        for record in projected:
            self.assertFalse({'property_id', 'scenario_id', 'is_synthetic', 'source_type',
                              'demo_dataset_id', 'generated_by', '_review_normalized', 'key'} & record.keys())
        projected[0]['image_hashes'].append('changed')
        self.assertEqual(graph['listings'][0]['image_hashes'], original['listings'][0]['image_hashes'])
        self.assertTrue(graph['listings'][0]['is_synthetic'])

    def test_projection_rejects_mixed_real_or_unmarked_rows(self):
        for mutation in (
            lambda graph: graph.update(dataset_id='real-data'),
            lambda graph: graph.update(synthetic=False),
            lambda graph: graph['listings'][0].pop('is_synthetic'),
            lambda graph: graph['listings'][0].update(source_type='website'),
            lambda graph: graph['listings'][0].update(demo_dataset_id='other'),
            lambda graph: graph['listings'][0].update(url='https://real.example/listing'),
            lambda graph: graph['listings'][0].update(id=True),
            lambda graph: graph['listings'].append(deepcopy(graph['listings'][0])),
            lambda graph: graph.update(listings=graph['listings'] * 13),
        ):
            with self.subTest(mutation=mutation):
                graph = build_demo_graph(NOW)
                mutation(graph)
                with self.assertRaises(ValueError):
                    prepare_demo_records(graph)

    def test_real_agent_passes_each_scenario_without_mutating_graph(self):
        graph = build_demo_graph(NOW)
        original = deepcopy(graph)
        result = evaluate_demo_graph(graph)
        self.assertTrue(result['passed'], json.dumps(result['checks'], ensure_ascii=False))
        self.assertEqual(len(result['checks']), 8)
        self.assertEqual(result['unexpected_duplicate_pairs'], [])
        self.assertTrue(all(check['passed'] for check in result['checks']))
        self.assertEqual(graph, original)
        self.assertTrue(result['report']['synthetic'])
        json.dumps(result, allow_nan=False, ensure_ascii=False)

    def test_evaluation_detects_changed_price_without_using_expected_answer(self):
        graph = build_demo_graph(NOW)
        next(record for record in graph['listings'] if record['id'] == 1002)['price'] = 5e9
        result = evaluate_demo_graph(graph)
        check = next(item for item in result['checks'] if item['scenario_id'] == 'high-price')
        self.assertFalse(check['passed'])
        self.assertEqual(check['actual']['suspicious_ids'], [])


if __name__ == '__main__':
    unittest.main()
