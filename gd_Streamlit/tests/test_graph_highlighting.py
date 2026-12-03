"""Chỉ làm nổi bật tin dựa trên cặp mà agent thực sự phát hiện."""

from copy import deepcopy
from datetime import datetime, timezone
import unittest

from homenest.graph.graph_demo_data import build_demo_graph, evaluate_demo_graph
from homenest.graph.graph_highlighting import build_review_emphasis
from homenest.graph.graph_vietnamese import LABELS, RELATIONSHIPS, to_vietnamese_properties


NOW = datetime(2026, 10, 30, 12, tzinfo=timezone.utc)


class GraphHighlightingTests(unittest.TestCase):
    def setUp(self):
        self.graph = build_demo_graph(NOW)

    def evaluation(self, *pairs):
        return {'report': {'cases': [{'left': {'id': left}, 'right': {'id': right}}
                                    for left, right in pairs]}}

    def test_common_property_and_expected_answers_never_create_a_highlight(self):
        for evaluation in (None, {}, {'report': {'cases': []}}):
            with self.subTest(evaluation=evaluation):
                emphasis = build_review_emphasis(self.graph, evaluation)
                self.assertEqual(emphasis['duplicate_listing_ids'], set())
                self.assertEqual(emphasis['duplicate_pair_count'], 0)
                self.assertTrue(all(role == 'context' for role in emphasis['node_roles'].values()))
                self.assertTrue(all(role == 'context' for role in emphasis['edge_roles'].values()))

    def test_real_engine_results_control_emphasis_without_mutation(self):
        evaluation = evaluate_demo_graph(self.graph)
        before = deepcopy((self.graph, evaluation))
        emphasis = build_review_emphasis(self.graph, evaluation)
        self.assertEqual(emphasis['duplicate_pair_count'], 4)
        self.assertEqual(emphasis['duplicate_listing_ids'],
                         {1001, 1002, 1101, 1102, 1451, 1452, 1601, 1602})
        for identifier in emphasis['duplicate_listing_ids']:
            self.assertEqual(emphasis['node_roles'][f'listing:{identifier}'], 'duplicate')
        for identifier in (1201, 1202, 1301, 1302, 1401, 1402, 1501, 1502, 1503):
            self.assertEqual(emphasis['node_roles'][f'listing:{identifier}'], 'context')
        self.assertEqual((self.graph, evaluation), before)
        self.assertEqual(build_review_emphasis(self.graph, evaluation), emphasis)

    def test_other_child_of_same_parent_remains_context(self):
        graph = deepcopy(self.graph)
        graph['nodes'].append({'id': 'listing:9999', 'labels': ['Listing'],
                               'properties': {'id': 9999}})
        graph['relationships'].append({'id': 'extra-child', 'type': 'ADVERTISES',
                                       'start': 'listing:9999', 'end': 'house-high',
                                       'properties': {}})
        emphasis = build_review_emphasis(graph, self.evaluation((1001, 1002)))
        self.assertEqual(emphasis['node_roles']['house-high'], 'parent')
        self.assertEqual(emphasis['node_roles']['listing:9999'], 'context')
        self.assertEqual(emphasis['edge_roles']['extra-child'], 'context')
        for edge in graph['relationships']:
            if edge['type'] == 'ADVERTISES' and edge['start'] in {'listing:1001', 'listing:1002'}:
                self.assertEqual(emphasis['edge_roles'][edge['id']], 'duplicate')

    def test_non_listing_numeric_ids_and_malformed_results_do_not_highlight(self):
        graph = deepcopy(self.graph)
        graph['nodes'].append({'id': 'fake-property', 'labels': ['Property'],
                               'properties': {'id': 8888}})
        cases = self.evaluation((1001, 8888), (1001, True), (1001, 1001),
                                ('1001', 1002), (1001, 999999))
        cases['report']['cases'].extend([None, {'left': None}, {'left': {'id': 1001}, 'right': []}])
        emphasis = build_review_emphasis(graph, cases)
        self.assertEqual(emphasis['duplicate_listing_ids'], set())
        self.assertEqual(emphasis['node_roles']['fake-property'], 'context')

    def test_duplicate_pair_count_is_unique_and_two_distinct_parents_are_marked(self):
        graph = deepcopy(self.graph)
        edge = next(edge for edge in graph['relationships']
                    if edge['type'] == 'ADVERTISES' and edge['start'] == 'listing:1002')
        edge['end'] = 'house-low'
        emphasis = build_review_emphasis(graph, self.evaluation((1001, 1002), (1002, 1001)))
        self.assertEqual(emphasis['duplicate_pair_count'], 1)
        self.assertEqual(emphasis['node_roles']['house-high'], 'parent')
        self.assertEqual(emphasis['node_roles']['house-low'], 'parent')

    def test_localized_graph_labels_and_relationships_are_supported(self):
        graph = deepcopy(self.graph)
        for node in graph['nodes']:
            node['labels'] = [LABELS[label] for label in node['labels']]
            node['properties'] = to_vietnamese_properties(node['properties'])
        for edge in graph['relationships']:
            edge['type'] = RELATIONSHIPS[edge['type']]
        emphasis = build_review_emphasis(graph, self.evaluation((1001, 1002)))
        self.assertEqual(emphasis['duplicate_listing_ids'], {1001, 1002})
        self.assertEqual(emphasis['node_roles']['house-high'], 'parent')


if __name__ == '__main__':
    unittest.main()
