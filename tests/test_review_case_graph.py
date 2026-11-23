"""Đồ thị ca rà soát trình bày nguồn thật mà không lộ dữ liệu riêng tư."""

from copy import deepcopy
from datetime import datetime, timezone
import json
import unittest

from homenest.graph.graph_demo_data import build_demo_graph, evaluate_demo_graph
from homenest.graph.graph_highlighting import build_review_emphasis
from homenest.listings.listing_review import normalize_listing
from homenest.review.review_case_graph import build_case_graph


NOW = datetime(2026, 10, 30, 12, tzinfo=timezone.utc)


class ReviewCaseGraphTests(unittest.TestCase):
    def setUp(self):
        evaluation = evaluate_demo_graph(build_demo_graph(NOW))
        self.case = next(case for case in evaluation['report']['cases']
                         if {case['left']['id'], case['right']['id']} == {1001, 1002})

    def subjects(self, graph):
        return [node for node in graph['nodes'] if node['properties'].get('side') in {'A', 'B'}]

    def test_parent_is_an_explicit_unconfirmed_context_and_real_results_drive_highlights(self):
        graph, scenario, evaluation = build_case_graph(self.case)
        self.assertTrue(graph['is_display_graph'])
        self.assertFalse(graph['synthetic'])
        self.assertEqual(len(self.subjects(graph)), 2)
        candidate = next(node for node in graph['nodes'] if node['id'] == 'case:property')
        self.assertEqual(candidate['display_name'], 'Bất động sản đang đối chiếu')
        self.assertTrue(candidate['properties']['is_candidate_context'])
        self.assertNotIn('address', candidate['properties'])
        self.assertIn('Chưa xác nhận', candidate['properties']['description'])
        emphasis = build_review_emphasis(graph, evaluation)
        self.assertEqual(emphasis['duplicate_listing_ids'], set(scenario['listing_ids']))
        self.assertEqual(emphasis['node_roles']['case:property'], 'parent')
        self.assertEqual(emphasis['duplicate_pair_count'], 1)
        subjects = {node['properties']['side']: node['properties'] for node in self.subjects(graph)}
        self.assertFalse(subjects['A']['is_price_priority'])
        self.assertTrue(subjects['B']['is_price_priority'])
        self.assertEqual(subjects['B']['original_key'], self.case['right']['key'])
        self.assertEqual(subjects['B']['price_deviation_pct'], self.case['right_market']['deviation_pct'])

    def test_references_have_their_own_properties_and_are_not_highlighted_as_subjects(self):
        graph, _, evaluation = build_case_graph(self.case)
        emphasis = build_review_emphasis(graph, evaluation)
        references = [node for node in graph['nodes'] if node['id'].startswith('case:reference:')]
        self.assertEqual(len(references), 5)
        self.assertEqual(graph['shown_reference_count'], 5)
        self.assertEqual(graph['available_reference_count'], 6)
        targets = []
        for reference in references:
            self.assertEqual(emphasis['node_roles'][reference['id']], 'context')
            targets.extend(edge['end'] for edge in graph['relationships']
                           if edge['start'] == reference['id'] and edge['type'] == 'ADVERTISES')
        self.assertEqual(len(targets), 5)
        self.assertEqual(len(set(targets)), 5)
        self.assertNotIn('case:property', targets)
        self.assertLess(len(graph['nodes']), 50)

    def test_graph_cannot_prioritize_price_when_the_explanation_has_weak_evidence(self):
        case = deepcopy(self.case)
        case['left_market']['has_undated_references'] = True
        graph, _, _ = build_case_graph(case)
        self.assertTrue(all(not node['properties']['is_price_priority'] for node in self.subjects(graph)))

    def test_collision_string_and_missing_source_ids_keep_unique_display_identity(self):
        for left_id, right_id in [('nguồn-12', 'nguồn-13'), (None, None), (7, 7), (True, 1002)]:
            with self.subTest(left_id=left_id, right_id=right_id):
                case = deepcopy(self.case)
                case['left']['id'], case['right']['id'] = left_id, right_id
                graph, scenario, evaluation = build_case_graph(case)
                listing_ids = [node['properties']['id'] for node in graph['nodes'] if 'Listing' in node['labels']]
                self.assertEqual(len(listing_ids), len(set(listing_ids)))
                self.assertTrue(all(isinstance(identifier, int) and not isinstance(identifier, bool) for identifier in listing_ids))
                self.assertEqual(len(build_review_emphasis(graph, evaluation)['duplicate_listing_ids']), 2)
                self.assertEqual(len(set(scenario['listing_ids'])), 2)
                for node in self.subjects(graph):
                    self.assertTrue(node['properties']['display_identifier'])
                    self.assertIn('Tin ' + node['properties']['side'], node['display_name'])

    def test_reposts_and_subject_urls_cannot_reappear_as_independent_reference_nodes(self):
        case = deepcopy(self.case)
        clone = deepcopy(case['left'])
        clone.update(id=9999, key='market:reposted-subject', url='https://example.test/reposted-subject')
        same_url = deepcopy(case['right'])
        same_url.update(id=9998, key='market:same-subject-url')
        for side in ('left_market', 'right_market'):
            case[side]['comparables'] = [clone, same_url] + case[side]['comparables']
        graph, _, _ = build_case_graph(case)
        identifiers = {node['properties'].get('original_identifier') for node in graph['nodes'] if 'Listing' in node['labels']}
        self.assertNotIn(9999, identifiers)
        self.assertNotIn(9998, identifiers)
        self.assertEqual(graph['shown_reference_count'], 5)

    def test_private_payloads_are_never_copied_and_original_case_is_not_mutated(self):
        case = deepcopy(self.case)
        case['left']['raw'].update(contact='PRIVATE_PHONE_SENTINEL',
                                   description='PRIVATE_DESCRIPTION_SENTINEL',
                                   user_id='PRIVATE_ACCOUNT_SENTINEL')
        case['right']['raw']['images'] = ['PRIVATE_IMAGE_SENTINEL']
        before = deepcopy(case)
        graph, scenario, evaluation = build_case_graph(case)
        self.assertEqual(case, before)
        serialized = json.dumps((graph, scenario, evaluation), ensure_ascii=False, allow_nan=False)
        for secret in ('PRIVATE_PHONE_SENTINEL', 'PRIVATE_DESCRIPTION_SENTINEL', 'PRIVATE_ACCOUNT_SENTINEL', 'PRIVATE_IMAGE_SENTINEL'):
            self.assertNotIn(secret, serialized)
        self.assertFalse(any('raw' in node['properties'] or 'contact' in node['properties']
                             or 'images' in node['properties'] for node in graph['nodes']))

    def test_bounded_context_stays_small_even_when_each_side_has_distinct_references(self):
        case = deepcopy(self.case)
        for side, base in (('left_market', 2000), ('right_market', 3000)):
            case[side]['comparables'] = [normalize_listing({
                'id': base + index, 'title': 'Mẫu tham chiếu độc lập',
                'type': 'Nhà phố', 'status': 'Bán', 'price': 5e9, 'area': 100,
                'address': f'{index + 200} Đường {index}', 'street': f'Đường {base + index}',
                'district': f'Quận {base + index}', 'province': f'Tỉnh {base + index}',
            }) for index in range(20)]
        graph, _, _ = build_case_graph(case)
        self.assertEqual(graph['shown_reference_count'], 10)
        self.assertEqual(graph['available_reference_count'], 40)
        self.assertLess(len(graph['nodes']), 50)
        ids = {node['id'] for node in graph['nodes']}
        self.assertTrue(all(edge['start'] in ids and edge['end'] in ids for edge in graph['relationships']))

    def test_missing_or_nonfinite_information_is_not_invented(self):
        case = deepcopy(self.case)
        for side in ('left', 'right'):
            case[side].update(price=float('nan'), unit_price=float('inf'), latitude=None, longitude=None,
                              street='', district='', province='', observed_at=None)
        case['left_market']['comparables'] = case['right_market']['comparables'] = []
        graph, scenario, evaluation = build_case_graph(case)
        for node in self.subjects(graph):
            self.assertIsNone(node['properties']['price'])
            self.assertIsNone(node['properties']['unit_price'])
            self.assertIsNone(node['properties']['latitude'])
            self.assertEqual(node['properties']['observed_at'], '')
        self.assertFalse(any(node['labels'][0] in {'Street', 'Province', 'District'} for node in graph['nodes']))
        json.dumps((graph, scenario, evaluation), allow_nan=False)

    def test_two_subject_records_are_required(self):
        for case in ({}, {'left': {}, 'right': []}, None):
            with self.subTest(case=case), self.assertRaises(ValueError):
                build_case_graph(case)

