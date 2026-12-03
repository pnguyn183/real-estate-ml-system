"""Kiểm tra tin nghi trùng nổi bật hơn các đối tượng liên quan trên đồ thị."""

from contextlib import nullcontext
from datetime import datetime, timezone
import unittest
from unittest.mock import patch

from homenest.graph.graph_demo_data import build_demo_graph, evaluate_demo_graph
from homenest.graph.graph_view import _show_graph
from homenest.graph import graph_view


class GraphVisualEmphasisTests(unittest.TestCase):
    def setUp(self):
        self.graph = build_demo_graph(datetime(2026, 10, 30, 12, tzinfo=timezone.utc))

    def chart(self, scenario, evaluation=None):
        with patch.object(graph_view.st, 'altair_chart') as render, \
                patch.object(graph_view.st, 'caption'), \
                patch.object(graph_view.st, 'expander', return_value=nullcontext()), \
                patch.object(graph_view.st, 'dataframe'):
            _show_graph(self.graph, scenario, evaluation)
        specification = render.call_args.args[0].to_dict()
        return [row for values in specification['datasets'].values() for row in values]

    def test_reviewed_duplicate_ads_have_larger_markers_stronger_borders_and_connections(self):
        rows = self.chart(self.graph['scenarios'][0], evaluate_demo_graph(self.graph))
        highlighted = [row for row in rows if row.get('Trạng thái') in {'Tin nghi trùng', 'Cần xác minh giá'}]
        context = [row for row in rows if row.get('Trạng thái') == 'Đối tượng liên quan']
        parents = [row for row in rows if row.get('Trạng thái') == 'Bất động sản cha']
        self.assertEqual(len(highlighted), 2)
        self.assertTrue(context)
        self.assertTrue(parents)
        self.assertGreater(min(row['Kích thước'] for row in highlighted), max(row['Kích thước'] for row in context))
        self.assertGreater(min(row['Độ nổi bật'] for row in highlighted), max(row['Độ nổi bật'] for row in context))
        self.assertGreater(min(row['Độ dày viền'] for row in highlighted), max(row['Độ dày viền'] for row in context))
        self.assertTrue(all('Nghi trùng' in row['Chú thích'] or 'Xác minh giá' in row['Chú thích'] for row in highlighted))
        self.assertEqual(sum(row['Trạng thái'] == 'Cần xác minh giá' for row in highlighted), 1)
        self.assertEqual(sum(row.get('Độ dày') == 3.5 for row in rows), 2)
        self.assertTrue(all(row['Loại đối tượng'] in {
            'Tin đăng', 'Bất động sản', 'Người đăng', 'Đường', 'Phường/Xã',
            'Quận/Huyện', 'Tỉnh/Thành', 'Liên hệ', 'Hình ảnh', 'Lịch sử giá'}
            for row in rows if 'Loại đối tượng' in row))

    def test_unreviewed_and_distinct_apartment_units_are_not_highlighted(self):
        unreviewed = self.chart(self.graph['scenarios'][0])
        self.assertFalse(any(row.get('Trạng thái') == 'Tin nghi trùng' for row in unreviewed))
        scenario = next(item for item in self.graph['scenarios'] if item['id'] == 'different-units')
        reviewed = self.chart(scenario, evaluate_demo_graph(self.graph))
        self.assertFalse(any(row.get('Trạng thái') == 'Tin nghi trùng' for row in reviewed))

