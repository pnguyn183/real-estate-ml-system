"""Kiểm tra tên tiếng Việt xuyên suốt bản lưu và bản tải về đồ thị."""

from copy import deepcopy
from datetime import datetime, timezone
import json
import unittest

from homenest.graph.graph_demo_data import build_demo_graph, evaluate_demo_graph
from homenest.graph.graph_vietnamese import (BASE_LABEL, METADATA_LABEL, LABELS, PROPERTIES,
    RELATIONSHIPS, behavior_label, from_vietnamese_properties, human_node_name,
    localize_check, localize_evaluation, localize_graph_export, localize_scenario,
    rental_period_label, to_vietnamese_properties, to_vietnamese_metadata,
    from_vietnamese_metadata)


NOW = datetime(2026, 10, 30, 12, tzinfo=timezone.utc)


class GraphVietnameseTests(unittest.TestCase):
    def setUp(self):
        self.graph = build_demo_graph(NOW)

    def test_schema_names_are_unique_and_cover_all_fixture_fields(self):
        self.assertEqual(len(PROPERTIES), len(set(PROPERTIES.values())))
        self.assertEqual(len(LABELS), len(set(LABELS.values())))
        self.assertEqual(len(RELATIONSHIPS), len(set(RELATIONSHIPS.values())))
        self.assertEqual(BASE_LABEL, 'Dữ liệu thử nghiệm')
        self.assertEqual(METADATA_LABEL, 'Thông tin bộ dữ liệu')
        for node in self.graph['nodes']:
            self.assertTrue(set(node['labels']) <= LABELS.keys())
            self.assertTrue(set(node['properties']) <= PROPERTIES.keys())
        for edge in self.graph['relationships']:
            self.assertIn(edge['type'], RELATIONSHIPS)
            self.assertTrue(set(edge['properties']) <= PROPERTIES.keys())

    def test_property_round_trip_preserves_engine_input_and_does_not_mutate(self):
        before = deepcopy(self.graph)
        for node in self.graph['nodes']:
            properties = node['properties']
            localized = to_vietnamese_properties(properties)
            self.assertEqual(from_vietnamese_properties(localized), properties)
            self.assertFalse(set(properties) & set(localized))
        self.assertEqual(self.graph, before)
        sample = {'rental_period': 'month', 'source_type': 'synthetic',
                  'generated_by': 'graph_demo_fixture', 'images': ['a']}
        translated = to_vietnamese_properties(sample)
        self.assertEqual(translated['kỳ_thuê'], 'tháng')
        self.assertEqual(translated['loại_nguồn'], 'giả_lập')
        self.assertEqual(translated['được_tạo_bởi'], 'bộ_tạo_dữ_liệu_thử')
        translated['các_hình_ảnh'].append('b')
        self.assertEqual(sample['images'], ['a'])

    def test_unknown_extension_properties_are_preserved_without_execution(self):
        properties = {'custom_key': '$(do-not-execute)', 'rental_period': 'year'}
        self.assertEqual(from_vietnamese_properties(to_vietnamese_properties(properties)), properties)
        self.assertEqual(rental_period_label('day'), 'ngày')
        self.assertEqual(rental_period_label('year'), 'năm')
        self.assertEqual(behavior_label('no_duplicate'), 'Không ghép trùng')

    def test_metadata_round_trip_preserves_scenarios_and_unknown_extensions(self):
        metadata = {key: value for key, value in self.graph.items()
                    if key not in {'nodes', 'relationships', 'listings'}}
        metadata['extension'] = ['safe']
        original = deepcopy(metadata)
        localized = to_vietnamese_metadata(metadata)
        self.assertIn('kịch_bản', localized)
        self.assertNotIn('scenarios', localized)
        self.assertEqual(localized['kịch_bản'][0]['hành_vi_kỳ_vọng'],
                         'Ưu tiên xác minh tin lệch giá')
        self.assertEqual(from_vietnamese_metadata(localized), metadata)
        self.assertEqual(metadata, original)
        self.assertEqual(from_vietnamese_metadata(metadata), metadata)

    def test_stored_human_names_are_translated_reversibly(self):
        for node in self.graph['nodes']:
            original = node['properties']
            localized = to_vietnamese_properties(original)
            if 'name' in original:
                for token in ('property-', 'poster-', 'house-high', 'house-low', 'broker-'):
                    self.assertNotIn(token, localized['tên'])
            self.assertEqual(from_vietnamese_properties(localized), original)

    def test_display_names_hide_machine_identifiers(self):
        original = deepcopy(self.graph)
        for node in self.graph['nodes']:
            label = human_node_name(node)
            self.assertTrue(label)
            for machine_part in ('property-', 'poster-', 'house-high', 'house-low',
                                 'broker-', 'apartment-repost', 'demo-sha256:'):
                self.assertNotIn(machine_part, label)
            localized_node = {'labels': [LABELS[kind] for kind in node['labels']],
                              'properties': to_vietnamese_properties(node['properties'])}
            self.assertEqual(human_node_name(localized_node), label)
        self.assertEqual(self.graph, original)

    def test_export_has_vietnamese_labels_relations_and_property_names(self):
        before = deepcopy(self.graph)
        export = localize_graph_export(self.graph)
        self.assertEqual(len(export['đối_tượng']), 236)
        self.assertEqual(len(export['mối_quan_hệ']), 361)
        self.assertEqual(len(export['tin_đăng']), 40)
        self.assertEqual(len(export['kịch_bản']), 8)
        for node in export['đối_tượng']:
            self.assertTrue(set(node['loại']) <= set(LABELS.values()))
            self.assertTrue(set(node['thuộc_tính']) <= set(PROPERTIES.values()))
        for edge in export['mối_quan_hệ']:
            self.assertIn(edge['loại'], RELATIONSHIPS.values())
        self.assertEqual(export['kịch_bản'][0]['hành_vi_kỳ_vọng'], 'Ưu tiên xác minh tin lệch giá')
        json.dumps(export, ensure_ascii=False, allow_nan=False)
        self.assertEqual(self.graph, before)

    def test_evaluation_and_scenarios_use_vietnamese_human_fields(self):
        evaluation = evaluate_demo_graph(self.graph)
        before = deepcopy(evaluation)
        export = localize_evaluation(evaluation)
        self.assertTrue(export['đạt'])
        self.assertEqual(len(export['kiểm_tra_kịch_bản']), 8)
        self.assertNotIn('checks', export)
        self.assertNotIn('report', export)
        case = export['báo_cáo']['các_cặp_cần_kiểm_tra'][0]
        self.assertEqual(case['tin_A']['nguồn_dữ_liệu'], 'danh_mục')
        self.assertEqual(case['tin_A']['nhu_cầu'], 'Bán')
        self.assertIn(case['đối_chiếu_giá_tin_A']['trạng_thái_đối_chiếu'],
                      {'đủ_dữ_liệu', 'chưa_đủ_dữ_liệu'})
        self.assertIn(case['đối_chiếu_giá_tin_A']['mức_độ_tin_cậy'],
                      {'thấp', 'trung_bình', 'cao'})
        self.assertEqual(export['kiểm_tra_kịch_bản'][0]['kỳ_vọng']['hành_vi'],
                         'Ưu tiên xác minh tin lệch giá')
        self.assertNotIn('expected', localize_check(evaluation['checks'][0]))
        self.assertNotIn('expected_behavior', localize_scenario(self.graph['scenarios'][0]))
        self.assertEqual(evaluation, before)
        json.dumps(export, ensure_ascii=False, allow_nan=False)


if __name__ == '__main__':
    unittest.main()
