"""Xuất đồ thị giả lập bằng tiếng Việt và tùy chọn nạp vào Neo4j."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _queries():
    from homenest.graph.graph_demo_data import DATASET_ID
    from homenest.graph.graph_vietnamese import BASE_LABEL, LABELS, PROPERTIES, RELATIONSHIPS

    def quoted(value):
        return '`' + value.replace('`', '``') + '`'

    base = quoted(BASE_LABEL)
    dataset = quoted(PROPERTIES['dataset_id'])
    listing = quoted(LABELS['Listing'])
    property_label = quoted(LABELS['Property'])
    advertises = quoted(RELATIONSHIPS['ADVERTISES'])
    identifier = quoted(PROPERTIES['id'])
    graph_identifier = quoted(PROPERTIES['graph_id'])
    price = quoted(PROPERTIES['price'])
    return (
        '// Đồ thị giả lập dành riêng cho kiểm thử trợ lý rà soát.\n'
        '// Các truy vấn dưới đây không thay đổi danh mục bất động sản thật.\n\n'
        f'MATCH (a:{base} {{{dataset}: "{DATASET_ID}"}})\n'
        f'      -[quan_hệ {{{dataset}: "{DATASET_ID}"}}]->\n'
        f'      (b:{base} {{{dataset}: "{DATASET_ID}"}})\n'
        'RETURN a, quan_hệ, b LIMIT 200;\n\n'
        f'MATCH (tin:{base}:{listing} {{{dataset}: "{DATASET_ID}"}})\n'
        f'      -[:{advertises}]->\n'
        f'      (nhà:{base}:{property_label} {{{dataset}: "{DATASET_ID}"}})\n'
        f'WITH nhà, collect({{{identifier}: tin.{identifier}, {price}: tin.{price}}}) AS các_tin_đăng\n'
        'WHERE size(các_tin_đăng) > 1\n'
        f'RETURN nhà.{graph_identifier} AS bất_động_sản, các_tin_đăng;\n'
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, add_help=False)
    parser._optionals.title = 'Tùy chọn'
    parser.add_argument('-h', '--help', action='help', help='Hiển thị hướng dẫn và thoát.')
    parser.add_argument('--output', '--tep-dau-ra', dest='output', type=Path,
                        default=PROJECT_ROOT / 'runtime' / 'graph_demo' / 'graph.json',
                        help='Tệp JSON kỹ thuật; mặc định runtime/graph_demo/graph.json. Tệp tiếng Việt luôn được tạo kèm.')
    parser.add_argument('--seed', '--nap-neo4j', dest='seed', action='store_true',
                        help='Nạp thêm bộ dữ liệu thử nghiệm vào Neo4j đã cấu hình.')
    parser.add_argument('--init-env', '--tao-cau-hinh', dest='init_env', action='store_true',
                        help='Tạo riêng .env.graph-demo một lần, không in hoặc thay mật khẩu đang dùng.')
    args = parser.parse_args(argv)
    from homenest.graph.graph_demo_data import build_demo_graph
    from homenest.graph.graph_vietnamese import localize_graph_export
    from homenest.graph.graph_store import (GraphStoreError, initialize_graph_environment,
                             load_graph_environment, seed_demo_graph, validate_demo_graph)
    try:
        if args.init_env:
            if args.seed:
                parser.error('Không dùng đồng thời --init-env và --seed.')
            changed = initialize_graph_environment()
            print('Đã tạo .env.graph-demo.' if changed else 'Giữ nguyên cấu hình .env.graph-demo hiện có.')
            return 0
        load_graph_environment()
        graph = build_demo_graph()
        validate_demo_graph(graph)
        if args.output.suffix.lower() != '.json':
            raise GraphStoreError('Tệp xuất đồ thị thử nghiệm phải có đuôi .json.')
        if args.output.exists():
            try:
                previous = json.loads(args.output.read_text(encoding='utf-8-sig'))
            except (ValueError, OSError, UnicodeError) as error:
                raise GraphStoreError('Không ghi đè tệp đã có không phải bản xuất đồ thị thử nghiệm.') from error
            if not isinstance(previous, dict) or previous.get('dataset_id') != graph['dataset_id'] or previous.get('synthetic') is not True:
                raise GraphStoreError('Không ghi đè dữ liệu khác bằng bộ đồ thị thử nghiệm.')
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(graph, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
        localized = localize_graph_export(graph)
        vietnamese_output = args.output.with_name('graph_tieng_viet.json')
        vietnamese_output.write_text(json.dumps(localized, ensure_ascii=False, indent=2,
                                                allow_nan=False), encoding='utf-8')
        manifest = {key: localized[key] for key in
                    ('mã_bộ_dữ_liệu', 'ngày_tạo', 'là_dữ_liệu_giả_lập', 'kịch_bản')}
        args.output.with_name('manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        args.output.with_name('queries.cypher').write_text(_queries(), encoding='utf-8')
        result = seed_demo_graph(graph) if args.seed else {
            'dataset_id': graph['dataset_id'], 'node_count': len(graph['nodes']),
            'relationship_count': len(graph['relationships'])}
    except (GraphStoreError, OSError, ValueError) as error:
        print(str(error) if isinstance(error, GraphStoreError) else 'Không ghi được bộ đồ thị thử nghiệm. Kiểm tra thư mục đầu ra.', file=sys.stderr)
        return 1
    print(json.dumps({'mã_bộ_dữ_liệu': result['dataset_id'],
                      'số_đối_tượng': result['node_count'],
                      'số_quan_hệ': result['relationship_count'],
                      'đã_nạp_neo4j': args.seed,
                      'tệp_tiếng_việt': str(vietnamese_output),
                      'tệp_kỹ_thuật': str(args.output)}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
