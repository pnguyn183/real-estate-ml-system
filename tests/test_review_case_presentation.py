"""Phiếu giải thích và biểu đồ không biến dữ liệu thiếu thành kết luận sai."""

from copy import deepcopy
from datetime import datetime, timezone
import unittest
from unittest.mock import patch

from homenest.review import review_case_view
from homenest.graph.graph_demo_data import build_demo_graph, evaluate_demo_graph


class CasePresentationTests(unittest.TestCase):
    def setUp(self):
        graph = build_demo_graph(datetime(2026, 10, 30, 12, tzinfo=timezone.utc))
        self.case = next(case for case in evaluate_demo_graph(graph)['report']['cases']
                         if {case['left']['id'], case['right']['id']} == {1001, 1002})

    def test_printable_report_escapes_source_data_and_rejects_script_links(self):
        case = deepcopy(self.case)
        case['left']['address'] = '<script>alert("x")</script>'
        case['left_market']['comparables'][0]['title'] = '<script>bad()</script>'
        case['left_market']['comparables'][0]['url'] = 'javascript:alert(1)'
        output = review_case_view.case_report_html(case)
        self.assertIn('&lt;script&gt;', output)
        self.assertNotIn('<script>', output)
        self.assertNotIn('href="javascript:', output)
        self.assertIn('giờ Việt Nam', output)
        self.assertIn('Đề xuất bước xử lý', output)
        self.assertNotIn('0000001001', output)

    def test_synthetic_report_is_marked_and_does_not_instruct_saving_real_decision(self):
        output = review_case_view.case_report_html(self.case, synthetic=True)
        self.assertIn('DỮ LIỆU GIẢ LẬP', output)
        self.assertIn('ghi lại kết quả thử nghiệm', output)
        self.assertNotIn('Lưu quyết định rà soát và ghi chú xác minh', output)

    def test_price_chart_respects_rental_period_and_does_not_plot_incompatible_prices(self):
        case = deepcopy(self.case)
        case['left'].update(status='Cho thuê', rental_period='month')
        case['right'].update(status='Cho thuê', rental_period='day')
        with patch.object(review_case_view.st, 'altair_chart') as chart, patch.object(review_case_view.st, 'info') as info:
            review_case_view.render_price_position(case)
        chart.assert_not_called()
        self.assertIn('kỳ tính giá', info.call_args.args[0])

    def test_market_chart_keeps_actual_price_and_reference_band_separate(self):
        with patch.object(review_case_view.st, 'altair_chart') as chart, patch.object(review_case_view.st, 'caption'):
            review_case_view.render_price_position(self.case)
        specification = chart.call_args.args[0].to_dict()
        rows = [row for values in specification['datasets'].values() for row in values]
        prices = {row['Tin']: row['Đơn giá chào'] for row in rows}
        self.assertEqual(prices, {'Tin A': 50, 'Tin B': 100})
        self.assertTrue(all(row['Cận dưới'] < row['Trung vị'] < row['Cận trên'] for row in rows))
