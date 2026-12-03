"""Tên tiếng Việt dùng chung cho cơ sở dữ liệu, giao diện và tệp tải về.

Các mã định danh máy vẫn được giữ để việc chuyển đổi ngôn ngữ không làm thay
đổi dữ liệu hoặc đầu vào của thuật toán rà soát.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
import re


BASE_LABEL = 'Dữ liệu thử nghiệm'
METADATA_LABEL = 'Thông tin bộ dữ liệu'
LABELS = {
    'Listing': 'Tin đăng', 'Property': 'Bất động sản', 'Poster': 'Người đăng',
    'Street': 'Đường', 'Ward': 'Phường/Xã', 'District': 'Quận/Huyện',
    'Province': 'Tỉnh/Thành', 'Contact': 'Liên hệ', 'Image': 'Hình ảnh',
    'PriceObservation': 'Lịch sử giá',
}
RELATIONSHIPS = {
    'ADVERTISES': 'ĐĂNG_CHO', 'POSTED_BY': 'ĐƯỢC_ĐĂNG_BỞI',
    'HAS_CONTACT': 'CÓ_LIÊN_HỆ', 'USES_CONTACT': 'SỬ_DỤNG_LIÊN_HỆ',
    'USES_IMAGE': 'SỬ_DỤNG_ẢNH', 'HAS_PRICE': 'CÓ_LỊCH_SỬ_GIÁ',
    'OBSERVED_FOR': 'GHI_NHẬN_CHO', 'LOCATED_ON': 'NẰM_TRÊN_ĐƯỜNG',
    'IN_WARD': 'THUỘC_PHƯỜNG_XÃ', 'IN_DISTRICT': 'THUỘC_QUẬN_HUYỆN',
    'IN_PROVINCE': 'THUỘC_TỈNH_THÀNH',
}
PROPERTIES = {
    'dataset_id': 'mã_bộ_dữ_liệu', 'graph_id': 'mã_đối_tượng',
    'metadata_json': 'thông_tin_bộ_dữ_liệu_json', 'id': 'mã_tin',
    'title': 'tiêu_đề', 'type': 'loại_bất_động_sản', 'status': 'nhu_cầu',
    'price': 'giá_chào_đồng', 'area': 'diện_tích_m2', 'address': 'địa_chỉ',
    'location': 'khu_vực', 'street': 'tên_đường', 'ward': 'phường_xã',
    'district': 'quận_huyện', 'province': 'tỉnh_thành', 'latitude': 'vĩ_độ',
    'longitude': 'kinh_độ', 'user_id': 'mã_người_đăng', 'contact': 'liên_hệ',
    'description': 'mô_tả', 'image_hashes': 'các_mã_băm_ảnh', 'images': 'các_hình_ảnh',
    'created_at': 'ngày_tạo', 'observed_at': 'ngày_quan_sát', 'url': 'đường_dẫn',
    'is_synthetic': 'là_giả_lập', 'source_type': 'loại_nguồn',
    'generated_by': 'được_tạo_bởi', 'demo_dataset_id': 'mã_bộ_dữ_liệu_thử',
    'property_id': 'mã_bất_động_sản', 'scenario_id': 'mã_kịch_bản',
    'unit_number': 'mã_căn_hộ', 'rental_period': 'kỳ_thuê', 'name': 'tên',
    'value': 'giá_trị', 'image_hash': 'mã_băm_ảnh',
    'price_vnd': 'giá_ghi_nhận_đồng', 'area_m2': 'diện_tích_ghi_nhận_m2',
    'unit_price_vnd': 'đơn_giá_ghi_nhận_đồng_m2',
}

_VALUES = {
    'rental_period': {'month': 'tháng', 'day': 'ngày', 'year': 'năm'},
    'source_type': {'synthetic': 'giả_lập'},
    'generated_by': {'graph_demo_fixture': 'bộ_tạo_dữ_liệu_thử'},
}
BEHAVIORS = {'no_duplicate': 'Không ghép trùng',
             'rank_price': 'Ưu tiên xác minh tin lệch giá',
             'insufficient_data': 'Chưa đủ mẫu giá độc lập'}
_IDENTITY_NAMES = {
    'house-high': 'Nhà có tin giá cao', 'house-low': 'Nhà có tin giá thấp',
    'land-sparse': 'Thửa đất thiếu mẫu giá',
    'house-mixed-transaction': 'Nhà được chào bán và cho thuê',
    'apartment-repost': 'Căn hộ được đăng lại',
    'broker-apartments': 'Môi giới căn hộ',
    'broker-shared': 'Môi giới nhiều bất động sản',
}


def _mapped_value(key, value, *, reverse=False):
    if key == 'name' and isinstance(value, str):
        return _name_value(value, reverse=reverse)
    table = _VALUES.get(key, {})
    if reverse:
        table = {translated: original for original, translated in table.items()}
    return table.get(value, value) if isinstance(value, str) else deepcopy(value)


def to_vietnamese_properties(properties):
    """Đổi tên thuộc tính và giá trị lựa chọn, giữ nguyên mã định danh máy."""
    if not isinstance(properties, Mapping):
        raise ValueError('Thuộc tính cần là một đối tượng có tên trường.')
    return {PROPERTIES.get(key, key): _mapped_value(key, value)
            for key, value in properties.items()}


def from_vietnamese_properties(properties):
    """Khôi phục cấu trúc nội bộ cho thuật toán; không sửa đối tượng gốc."""
    if not isinstance(properties, Mapping):
        raise ValueError('Thuộc tính cần là một đối tượng có tên trường.')
    names = {translated: original for original, translated in PROPERTIES.items()}
    return {names.get(key, key): _mapped_value(names.get(key, key), value, reverse=True)
            for key, value in properties.items()}


def rental_period_label(value):
    return _VALUES['rental_period'].get(value, value or '')


def behavior_label(value):
    return BEHAVIORS.get(value, value)


def _identity_name(value):
    value = str(value or '')
    if value in _IDENTITY_NAMES:
        return _IDENTITY_NAMES[value]
    for prefix, label in (('property-', 'Bất động sản'), ('poster-', 'Người đăng')):
        if value.startswith(prefix):
            return f'{label} {value[len(prefix):]}'
    return value


def _name_value(value, *, reverse=False):
    """Đổi tên mẫu chứa mã tiếng Anh, vẫn khôi phục được cấu trúc cũ."""
    if reverse:
        direct = {translated: original for original, translated in _IDENTITY_NAMES.items()}
        if value in direct:
            return direct[value]
        for pattern, prefix in ((r'Bất động sản (\d+)', 'property-'),
                                (r'Người đăng (\d+)', 'poster-'),
                                (r'Người đăng giả lập (\d+)', 'Người đăng giả lập poster-')):
            if match := re.fullmatch(pattern, value):
                return prefix + match[1]
        generated_brokers = {'Môi giới căn hộ giả lập': 'broker-apartments',
                             'Môi giới nhiều bất động sản giả lập': 'broker-shared'}
        if value in generated_brokers:
            return 'Người đăng giả lập ' + generated_brokers[value]
        return value
    prefix = 'Người đăng giả lập '
    if value.startswith(prefix):
        identity = value[len(prefix):]
        if match := re.fullmatch(r'poster-(\d+)', identity):
            return prefix + match[1]
        if identity in {'broker-apartments', 'broker-shared'}:
            return _IDENTITY_NAMES[identity] + ' giả lập'
    return _identity_name(value)


def human_node_name(node):
    """Tên dễ đọc cho biểu đồ, không dùng chuỗi khóa kỹ thuật làm nhãn."""
    properties = node.get('properties', {})
    if any(key in properties for key in PROPERTIES.values()):
        properties = from_vietnamese_properties(properties)
    labels = node.get('labels', [])
    inverse_labels = {value: key for key, value in LABELS.items()}
    kind = next((inverse_labels.get(label, label) for label in labels
                 if label not in {'ReviewDemo', BASE_LABEL}), '')
    if kind == 'Listing':
        return str(properties.get('title') or f'Tin đăng {properties.get("id", "")}').strip()
    if kind == 'Property':
        address = properties.get('address')
        unit = properties.get('unit_number')
        if address:
            return str(address) + (f' · căn {unit}' if unit else '')
        return _identity_name(properties.get('name')) or 'Bất động sản thử nghiệm'
    if kind == 'Poster':
        value = str(properties.get('name') or '')
        marker = 'Người đăng giả lập '
        if value.startswith(marker):
            value = _identity_name(value[len(marker):])
        return value or 'Người đăng giả lập'
    if kind == 'Contact':
        return 'Liên hệ giả lập ' + str(properties.get('value') or '')
    if kind == 'Image':
        fingerprint = str(properties.get('image_hash') or '').rsplit(':', 1)[-1]
        return 'Hình ảnh thử nghiệm' + (' ' + fingerprint[:8] if fingerprint else '')
    if kind == 'PriceObservation':
        price = properties.get('price_vnd')
        if isinstance(price, (int, float)) and not isinstance(price, bool):
            return 'Giá ghi nhận ' + f'{price:,.0f}'.replace(',', '.') + ' đồng'
        return 'Lịch sử giá thử nghiệm'
    if kind in {'Street', 'Ward', 'District', 'Province'}:
        return str(properties.get('name') or LABELS[kind])
    return str(properties.get('name') or LABELS.get(kind, 'Đối tượng thử nghiệm'))


def localize_scenario(scenario):
    return {'mã_kịch_bản': scenario['id'], 'tên_kịch_bản': scenario['title'],
            'mô_tả': scenario.get('description', ''),
            'các_mã_tin': deepcopy(scenario.get('listing_ids', [])),
            'các_cặp_trùng_kỳ_vọng': deepcopy(scenario.get('expected_duplicate_pairs', [])),
            'mã_tin_cần_ưu_tiên_kỳ_vọng': scenario.get('expected_suspicious_id'),
            'hành_vi_kỳ_vọng': behavior_label(scenario.get('expected_behavior', ''))}


_METADATA_NAMES = {'dataset_id': 'mã_bộ_dữ_liệu', 'generated_at': 'ngày_tạo',
                   'synthetic': 'là_dữ_liệu_giả_lập', 'disclaimer': 'lưu_ý',
                   'scenarios': 'kịch_bản'}
_SCENARIO_NAMES = {'id': 'mã_kịch_bản', 'title': 'tên_kịch_bản', 'description': 'mô_tả',
                  'listing_ids': 'các_mã_tin',
                  'expected_duplicate_pairs': 'các_cặp_trùng_kỳ_vọng',
                  'expected_suspicious_id': 'mã_tin_cần_ưu_tiên_kỳ_vọng',
                  'expected_behavior': 'hành_vi_kỳ_vọng'}


def to_vietnamese_metadata(metadata):
    """Dùng tiếng Việt cả bên trong chuỗi thông tin bộ dữ liệu của Neo4j."""
    if not isinstance(metadata, Mapping):
        raise ValueError('Thông tin bộ dữ liệu chưa đúng cấu trúc.')
    result = {_METADATA_NAMES.get(key, key): deepcopy(value) for key, value in metadata.items()}
    if 'scenarios' in metadata:
        result['kịch_bản'] = [
            {_SCENARIO_NAMES.get(key, key): behavior_label(value) if key == 'expected_behavior'
             else deepcopy(value) for key, value in scenario.items()}
            for scenario in metadata['scenarios']]
    return result


def from_vietnamese_metadata(metadata):
    """Khôi phục đáp án và các mã máy để kiểm tra agent như trước."""
    if not isinstance(metadata, Mapping):
        raise ValueError('Thông tin bộ dữ liệu chưa đúng cấu trúc.')
    inverse = {value: key for key, value in _METADATA_NAMES.items()}
    scenarios = {value: key for key, value in _SCENARIO_NAMES.items()}
    behaviors = {value: key for key, value in BEHAVIORS.items()}
    result = {inverse.get(key, key): deepcopy(value) for key, value in metadata.items()}
    if 'scenarios' in result:
        restored = []
        for scenario in result['scenarios']:
            item = {scenarios.get(key, key): deepcopy(value) for key, value in scenario.items()}
            if isinstance(item.get('expected_behavior'), str):
                item['expected_behavior'] = behaviors.get(item['expected_behavior'], item['expected_behavior'])
            restored.append(item)
        result['scenarios'] = restored
    return result


def localize_check(check):
    expected = check.get('expected', {})
    actual = check.get('actual', {})
    return {'mã_kịch_bản': check.get('scenario_id'), 'tên_kịch_bản': check.get('title', ''),
            'đạt': bool(check.get('passed')),
            'kỳ_vọng': {'các_cặp_trùng': deepcopy(expected.get('duplicate_pairs', [])),
                       'mã_tin_cần_ưu_tiên': expected.get('suspicious_id'),
                       'hành_vi': behavior_label(expected.get('behavior', ''))},
            'kết_quả': {'các_cặp_trùng': deepcopy(actual.get('duplicate_pairs', [])),
                        'các_mã_tin_cần_ưu_tiên': deepcopy(actual.get('suspicious_ids', [])),
                        'đủ_mẫu_giá': bool(actual.get('market_available'))}}


def localize_graph_export(graph):
    """Bản tải về dành cho người dùng Việt; không làm đổi cấu trúc làm việc."""
    return {
        'mã_bộ_dữ_liệu': graph['dataset_id'], 'ngày_tạo': graph['generated_at'],
        'là_dữ_liệu_giả_lập': graph.get('synthetic') is True,
        'lưu_ý': graph.get('disclaimer', ''),
        'đối_tượng': [{'mã': node['id'], 'tên_hiển_thị': human_node_name(node),
                       'loại': [LABELS.get(label, label) for label in node['labels']],
                       'thuộc_tính': to_vietnamese_properties(node['properties'])}
                      for node in graph['nodes']],
        'mối_quan_hệ': [{'mã': edge['id'], 'loại': RELATIONSHIPS.get(edge['type'], edge['type']),
                         'từ': edge['start'], 'đến': edge['end'],
                         'thuộc_tính': to_vietnamese_properties(edge.get('properties', {}))}
                        for edge in graph['relationships']],
        'tin_đăng': [to_vietnamese_properties(record) for record in graph['listings']],
        'kịch_bản': [localize_scenario(scenario) for scenario in graph['scenarios']],
    }


_REPORT_NAMES = {
    'report': 'báo_cáo', 'checks': 'kiểm_tra_kịch_bản', 'passed': 'đạt',
    'unexpected_duplicate_pairs': 'các_cặp_trùng_ngoài_kỳ_vọng',
    'generated_at': 'thời_điểm_lập_báo_cáo', 'scanned_count': 'số_tin_đã_quét',
    'truncated': 'đã_giới_hạn_số_tin', 'limit': 'giới_hạn_số_tin',
    'cases_truncated': 'đã_giới_hạn_số_cặp', 'total_pairs': 'tổng_số_cặp_nghi_trùng',
    'evidence_version': 'phiên_bản_bằng_chứng', 'cases': 'các_cặp_cần_kiểm_tra',
    'method': 'phương_pháp', 'synthetic': 'là_dữ_liệu_giả_lập', 'disclaimer': 'lưu_ý',
    'case_id': 'mã_cặp', 'fingerprint': 'dấu_phiên_bản',
    'left': 'tin_A', 'right': 'tin_B', 'score': 'điểm_tương_tự',
    'reasons': 'các_lý_do', 'duplicate_reasons': 'các_dấu_hiệu_trùng',
    'distance_m': 'khoảng_cách_mét', 'left_market': 'đối_chiếu_giá_tin_A',
    'right_market': 'đối_chiếu_giá_tin_B', 'price_gap_pct': 'chênh_tổng_giá_phần_trăm',
    'unit_gap_pct': 'chênh_đơn_giá_phần_trăm', 'more_suspicious_key': 'mã_tin_cần_ưu_tiên',
    'conclusion': 'nhận_xét', 'sample_count': 'số_mẫu_độc_lập',
    'median_unit_price': 'trung_vị_đơn_giá', 'lower_unit_price': 'cận_dưới_đơn_giá',
    'upper_unit_price': 'cận_trên_đơn_giá', 'deviation_pct': 'độ_lệch_phần_trăm',
    'outlier': 'lệch_ngoài_dải_tham_chiếu', 'comparables': 'các_mẫu_tham_chiếu',
    'scope': 'phạm_vi_tham_chiếu', 'confidence': 'mức_độ_tin_cậy',
    'has_undated_references': 'có_mẫu_thiếu_ngày_quan_sát',
    'key': 'khóa_tin', 'unit_price': 'đơn_giá_đồng_m2', 'source': 'nguồn_dữ_liệu',
    'benchmark_unit_price': 'đơn_giá_đại_diện_nhóm',
    'duplicate_observation_count': 'số_lần_đăng_trong_nhóm',
    '_review_normalized': 'đã_chuẩn_hóa_để_rà_soát',
}
_REPORT_VALUES = {
    'status': {'available': 'đủ_dữ_liệu', 'insufficient_data': 'chưa_đủ_dữ_liệu'},
    'confidence': {'low': 'thấp', 'medium': 'trung_bình', 'high': 'cao'},
    'source': {'catalog': 'danh_mục', 'mongo': 'dữ_liệu_thu_thập', 'market': 'mẫu_thị_trường'},
    'method': {'evidence-review-v1': 'rà_soát_theo_bằng_chứng_phiên_bản_1',
               'evidence-review-v2': 'rà_soát_theo_bằng_chứng_phiên_bản_2'},
}


def localize_evaluation(evaluation):
    """Đổi toàn bộ tên trường của báo cáo thử nghiệm trước khi tải về."""
    names = {**PROPERTIES, **_REPORT_NAMES}

    def translate(value, field=None):
        if isinstance(value, Mapping):
            return {('trạng_thái_đối_chiếu' if key == 'status' and isinstance(item, str)
                     and item in _REPORT_VALUES['status'] else names.get(key, key)): translate(item, key)
                    for key, item in value.items()
                    if key not in {'raw', 'contact', 'description', 'images'}}
        if isinstance(value, (list, tuple)):
            return [translate(item, field) for item in value]
        if isinstance(value, str):
            return _REPORT_VALUES.get(field, {}).get(value, _mapped_value(field, value))
        return deepcopy(value)

    result = translate(evaluation)
    if isinstance(evaluation, Mapping) and 'checks' in evaluation:
        result['kiểm_tra_kịch_bản'] = [localize_check(check) for check in evaluation['checks']]
    return result
