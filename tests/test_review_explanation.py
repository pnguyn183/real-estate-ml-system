"""Lời giải thích phải đúng bằng chứng và giúp quản trị viên biết bước tiếp theo."""

from copy import deepcopy
from datetime import datetime, timezone
import json
import unittest

from homenest.graph.graph_demo_data import build_demo_graph, evaluate_demo_graph
from homenest.review.review_explanation import case_caption, case_sort_key, explain_case


NOW = datetime(2026, 10, 30, 12, tzinfo=timezone.utc)


class ReviewExplanationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = build_demo_graph(NOW)
        cls.evaluation = evaluate_demo_graph(cls.graph)
        cls.cases = {frozenset((case['left']['id'], case['right']['id'])): case
                     for case in cls.evaluation['report']['cases']}

    def case(self, left=1001, right=1002):
        return deepcopy(self.cases[frozenset((left, right))])

    def test_all_eight_real_engine_scenarios_remain_consistent_and_explanations_do_not_mutate(self):
        self.assertTrue(self.evaluation['passed'])
        self.assertEqual(len(self.evaluation['checks']), 8)
        original = deepcopy(self.evaluation)
        required = {'priority', 'priority_label', 'category', 'title', 'summary', 'suspect_side',
                    'issue_labels', 'evidence_rows', 'facts', 'uncertainties', 'recommended_actions',
                    'identity_confidence_label', 'market_confidence_label', 'can_rank_price'}
        for case in self.evaluation['report']['cases']:
            with self.subTest(ids=(case['left']['id'], case['right']['id'])):
                explained = explain_case(case)
                self.assertEqual(set(explained), required)
                self.assertGreaterEqual(len(explained['recommended_actions']), 3)
                self.assertTrue(explained['facts'])
                self.assertTrue(all(set(row) == {'Nội dung', 'Tin A', 'Tin B', 'Nhận xét'}
                                    for row in explained['evidence_rows']))
                json.dumps(explained, ensure_ascii=False, allow_nan=False)
        self.assertEqual(self.evaluation, original)
        # Đáp án mẫu không được tạo ra báo cáo trùng cho các cặp khác mã căn,
        # khác số nhà, xa nhau hoặc khác nhu cầu/kỳ giá.
        for ids in ((1201, 1202), (1301, 1302), (1401, 1402), (1501, 1502)):
            self.assertNotIn(frozenset(ids), self.cases)

    def test_expensive_and_underpriced_ads_have_correct_signed_explanations(self):
        high = explain_case(self.case())
        low = explain_case(self.case(1101, 1102))
        self.assertEqual(high['priority'], 'high')
        self.assertEqual(high['category'], 'price_outlier')
        self.assertEqual(high['suspect_side'], 'B')
        self.assertIn('cao hơn', high['title'])
        self.assertIn('100,0%', high['summary'])
        self.assertIn('100.000.000 đồng/m²', high['summary'])
        self.assertEqual(low['suspect_side'], 'B')
        self.assertIn('thấp hơn', low['title'])
        self.assertIn('80,0%', low['summary'])
        self.assertNotIn('lừa đảo', (high['summary'] + low['summary']).lower())

    def test_sparse_market_describes_price_conflict_without_naming_a_wrong_listing(self):
        explained = explain_case(self.case(1451, 1452))
        self.assertEqual(explained['priority'], 'medium')
        self.assertEqual(explained['category'], 'price_conflict')
        self.assertFalse(explained['can_rank_price'])
        self.assertIsNone(explained['suspect_side'])
        self.assertIn('Chưa đủ bằng chứng', explained['summary'])
        self.assertTrue(any('2 mẫu' in message for message in explained['uncertainties']))
        self.assertTrue(any('ít nhất 3 mẫu' in action for action in explained['recommended_actions']))

    def test_selected_listing_must_itself_be_an_outlier_and_have_dated_benchmarks(self):
        for invalid in ('normal_winner', 'undated', 'too_few', 'bad_deviation', 'unknown_winner'):
            with self.subTest(invalid=invalid):
                case = self.case()
                if invalid == 'normal_winner':
                    case['more_suspicious_key'] = case['left']['key']
                    case['left_market']['outlier'] = False
                    case['left_market']['deviation_pct'] = 200
                    case['right_market']['outlier'] = True
                elif invalid == 'undated':
                    case['right_market']['has_undated_references'] = True
                elif invalid == 'too_few':
                    case['right_market']['sample_count'] = 2
                elif invalid == 'bad_deviation':
                    case['right_market']['deviation_pct'] = float('nan')
                else:
                    case['more_suspicious_key'] = 'a-key-not-in-this-pair'
                explained = explain_case(case)
                self.assertFalse(explained['can_rank_price'])
                self.assertIsNone(explained['suspect_side'])
                self.assertNotEqual(explained['priority'], 'high')
                json.dumps(explained, allow_nan=False)

    def test_empty_or_invalid_inputs_never_fabricate_numbers_or_winner(self):
        for invalid in (None, {}, {'left': {'price': True, 'area': 'nan'},
                                   'right': {'price': float('inf'), 'area': 0},
                                   'score': float('nan'), 'distance_m': float('inf')}):
            with self.subTest(invalid=invalid):
                explained = explain_case(invalid)
                self.assertIsNone(explained['suspect_side'])
                self.assertFalse(explained['can_rank_price'])
                self.assertEqual(explained['priority'], 'low')
                serialized = json.dumps(explained, ensure_ascii=False, allow_nan=False)
                self.assertNotIn('NaN', serialized)
                self.assertNotIn('Infinity', serialized)
                self.assertIn('Chưa có thông tin', serialized)

    def test_different_rental_periods_are_explained_in_vietnamese_without_price_ranking(self):
        case = self.case()
        case['left'].update(status='Cho thuê', rental_period='day')
        case['right'].update(status='Cho thuê', rental_period='month')
        explained = explain_case(case)
        self.assertFalse(explained['can_rank_price'])
        self.assertEqual(explained['category'], 'insufficient_evidence')
        row = next(row for row in explained['evidence_rows'] if row['Nội dung'] == 'Nhu cầu / kỳ giá')
        self.assertIn('theo ngày', row['Tin A'])
        self.assertIn('theo tháng', row['Tin B'])
        self.assertIn('không so sánh giá trực tiếp', row['Nhận xét'])

    def test_area_and_unit_price_are_explained_separately_and_no_contact_is_exported(self):
        case = self.case()
        case['right'].update(area=105, unit_price=case['right']['price'] / 105)
        case['right']['raw']['contact'] = '0901234567'
        case['duplicate_reasons'].append('Liên hệ trùng 0901 234 567.')
        explanation = explain_case(case)
        areas = next(row for row in explanation['evidence_rows'] if row['Nội dung'] == 'Diện tích')
        self.assertIn('105,0 m²', areas['Tin B'])
        self.assertIn('đơn giá/m²', areas['Nhận xét'])
        fields = {row['Nội dung'] for row in explanation['evidence_rows']}
        self.assertIn('Tổng giá chào', fields)
        self.assertIn('Đơn giá / m²', fields)
        serialized = json.dumps(explanation, ensure_ascii=False)
        self.assertNotIn('0901234567', serialized)
        self.assertNotIn('0901 234 567', serialized)

    def test_tied_or_unselected_market_findings_remain_conservative(self):
        case = self.case()
        case['more_suspicious_key'] = None
        case['left_market'].update(outlier=True, deviation_pct=80)
        case['right_market'].update(outlier=True, deviation_pct=80)
        explained = explain_case(case)
        self.assertFalse(explained['can_rank_price'])
        self.assertIsNone(explained['suspect_side'])
        self.assertIn('chưa ưu tiên', explained['market_confidence_label'].lower())

    def test_queue_caption_is_readable_and_high_priority_sorts_first(self):
        high, sparse = self.case(), self.case(1451, 1452)
        caption = case_caption(high)
        self.assertIn('Ưu tiên cao', caption)
        self.assertIn('1001', caption)
        self.assertIn('1002', caption)
        self.assertNotIn(high['case_id'], caption)
        self.assertLess(case_sort_key(high), case_sort_key(sparse))


if __name__ == '__main__':
    unittest.main()
