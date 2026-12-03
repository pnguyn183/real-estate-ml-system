"""Scoped Neo4j HTTP storage for the isolated, synthetic review sandbox.

Only the ReviewDemo dataset is written. Production listings and arbitrary Cypher
are never accepted by this adapter. No extra database driver is required.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import secrets
from urllib.parse import urlsplit, urlunsplit

import requests

from homenest.paths import PROJECT_ROOT
from homenest.graph.graph_vietnamese import (BASE_LABEL, LABELS, METADATA_LABEL, PROPERTIES,
                              RELATIONSHIPS, from_vietnamese_properties,
                              from_vietnamese_metadata, to_vietnamese_metadata,
                              to_vietnamese_properties)


DATASET_ID = 'homenest-review-demo-v1'
MAX_GRAPH_BYTES = 2 * 1024 * 1024
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
NODE_LABELS = frozenset({'Listing', 'Property', 'Poster', 'Street', 'Ward', 'District',
                         'Province', 'Contact', 'Image', 'PriceObservation'})
RELATIONSHIP_TYPES = frozenset({'ADVERTISES', 'POSTED_BY', 'HAS_CONTACT', 'USES_IMAGE',
    'HAS_PRICE', 'OBSERVED_FOR', 'LOCATED_ON', 'IN_WARD', 'IN_DISTRICT', 'IN_PROVINCE',
    'USES_CONTACT'})
RESERVED_PROPERTIES = frozenset({'dataset_id', 'graph_id'})
GRAPH_ENVIRONMENT_KEYS = frozenset({'HOMENEST_GRAPH_URL', 'HOMENEST_GRAPH_USER', 'HOMENEST_GRAPH_PASSWORD'})


def _environment_file(path=None):
    return Path(path) if path is not None else PROJECT_ROOT / '.env.graph-demo'


def _environment_entries(path):
    try:
        text = path.read_text(encoding='utf-8-sig')
    except OSError as error:
        raise GraphStoreError('Không đọc được cấu hình đồ thị thử nghiệm.') from error
    entries = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        name, value = line.split('=', 1)
        name = name.removeprefix('export ').strip()
        if name not in GRAPH_ENVIRONMENT_KEYS:
            continue
        if name in entries:
            raise GraphStoreError('Cấu hình đồ thị thử nghiệm có biến bị khai báo nhiều lần.')
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'\"', "'"}:
            value = value[1:-1]
        else:
            value = value.split(' #', 1)[0].rstrip()
        entries[name] = value
    return entries


def initialize_graph_environment(path=None):
    """Create an ignored graph-only env file once; never replace a password."""
    path = _environment_file(path)
    if path.exists():
        entries = _environment_entries(path)
        password = entries.get('HOMENEST_GRAPH_PASSWORD', '')
        if (not GRAPH_ENVIRONMENT_KEYS.issubset(entries) or len(password) < 12
                or password in {'CHANGE_ME', 'password', 'neo4j'}):
            raise GraphStoreError('Cấu hình đồ thị thử nghiệm hiện có thiếu giá trị hoặc mật khẩu chưa đủ mạnh; dữ liệu được giữ nguyên.')
        return False
    content = ('# Local synthetic Neo4j sandbox; keep this file private.\n'
               'HOMENEST_GRAPH_URL=http://127.0.0.1:7474\n'
               'HOMENEST_GRAPH_USER=neo4j\n'
               'HOMENEST_GRAPH_PASSWORD=' + secrets.token_urlsafe(36) + '\n')
    try:
        with path.open('x', encoding='utf-8') as handle:
            handle.write(content)
    except FileExistsError:
        return initialize_graph_environment(path)
    except OSError as error:
        raise GraphStoreError('Không tạo được cấu hình đồ thị thử nghiệm.') from error
    return True


def load_graph_environment(path=None):
    """Load only graph variables without executing dotenv text or printing keys."""
    path = _environment_file(path)
    if path.is_file():
        for name, value in _environment_entries(path).items():
            os.environ.setdefault(name, value)


class GraphStoreError(RuntimeError):
    """Recoverable graph storage failure with no credentials or raw responses."""


def _settings():
    value = os.environ.get('HOMENEST_GRAPH_URL', 'http://127.0.0.1:7474').strip()
    try:
        parts = urlsplit(value)
        if (parts.scheme not in {'http', 'https'} or not parts.hostname
                or parts.username is not None or parts.password is not None
                or parts.query or parts.fragment or parts.path.rstrip('/')
                or any(character.isspace() for character in value)):
            raise ValueError('invalid endpoint')
        parts.port  # Validate a malformed or out-of-range explicit port.
    except (ValueError, TypeError) as error:
        raise GraphStoreError('HOMENEST_GRAPH_URL phải là địa chỉ HTTP/HTTPS của Neo4j, không kèm tài khoản hoặc đường dẫn.') from error
    user = os.environ.get('HOMENEST_GRAPH_USER', 'neo4j').strip()
    password = os.environ.get('HOMENEST_GRAPH_PASSWORD', '')
    if not user or not password:
        raise GraphStoreError('Cần cấu hình HOMENEST_GRAPH_USER và HOMENEST_GRAPH_PASSWORD để kết nối đồ thị thử nghiệm.')
    endpoint = urlunsplit((parts.scheme, parts.netloc, '/db/neo4j/tx/commit', '', ''))
    return endpoint, user, password


def graph_settings_configured():
    try:
        _settings()
    except GraphStoreError:
        return False
    return True


def _transaction(statements):
    endpoint, user, password = _settings()
    response = None
    try:
        response = requests.post(endpoint, auth=(user, password),
            json={'statements': statements}, headers={'Accept': 'application/json'},
            timeout=(3, 20), allow_redirects=False, stream=True)
        if response.status_code in {401, 403}:
            raise GraphStoreError('Neo4j từ chối xác thực. Kiểm tra tài khoản và mật khẩu đồ thị thử nghiệm.')
        if not 200 <= response.status_code < 300:
            raise GraphStoreError('Neo4j chưa sẵn sàng. Kiểm tra container graph và cổng HTTP.')
        body = bytearray()
        for chunk in response.iter_content(chunk_size=65536):
            if chunk:
                body.extend(chunk)
                if len(body) > MAX_RESPONSE_BYTES:
                    raise GraphStoreError('Kết quả graph vượt giới hạn dữ liệu cho phiên thử nghiệm.')
        payload = json.loads(body.decode('utf-8'))
        if (not isinstance(payload, Mapping) or not isinstance(payload.get('errors'), list)
                or not isinstance(payload.get('results'), list)):
            raise ValueError('invalid transaction response')
        if payload['errors']:
            raise GraphStoreError('Không thực hiện được truy vấn đồ thị thử nghiệm. Kiểm tra trạng thái và quyền của Neo4j.')
        if len(payload['results']) != len(statements):
            raise ValueError('unexpected result count')
        return payload['results']
    except GraphStoreError:
        raise
    except (requests.RequestException, ValueError, TypeError, UnicodeError) as error:
        raise GraphStoreError('Không kết nối được đồ thị thử nghiệm. Kiểm tra Neo4j và cấu hình kết nối.') from error
    finally:
        if response is not None:
            try:
                response.close()
            except Exception:
                pass


def _statement(query, **parameters):
    return {'statement': query, 'parameters': parameters, 'resultDataContents': ['row']}


def _properties(value):
    if not isinstance(value, Mapping) or RESERVED_PROPERTIES.intersection(value):
        raise GraphStoreError('Thuộc tính đồ thị thử nghiệm không hợp lệ hoặc trùng khóa quản lý dataset.')
    result = dict(value)
    for key, item in result.items():
        if not isinstance(key, str) or not key or len(key) > 100:
            raise GraphStoreError('Tên thuộc tính đồ thị thử nghiệm không hợp lệ.')
        if item is None or isinstance(item, (str, bool, int)):
            continue
        if isinstance(item, float) and math.isfinite(item):
            continue
        if isinstance(item, list) and all(isinstance(part, str) for part in item):
            continue
        raise GraphStoreError('Đồ thị thử nghiệm chỉ nhận thuộc tính phẳng, số hữu hạn và danh sách chuỗi.')
    return result


def _identifier(value):
    if not isinstance(value, str) or not value or len(value) > 200:
        raise GraphStoreError('Mã node hoặc quan hệ đồ thị thử nghiệm không hợp lệ.')
    return value


def validate_demo_graph(graph):
    """Validate namespace, topology and synthetic boundaries before any writes."""
    if (not isinstance(graph, Mapping) or graph.get('dataset_id') != DATASET_ID
            or graph.get('synthetic') is not True):
        raise GraphStoreError('Chỉ được nạp bộ graph giả lập HomeNest đã định danh.')
    try:
        serialized = json.dumps(graph, ensure_ascii=False, allow_nan=False)
    except (ValueError, TypeError, RecursionError) as error:
        raise GraphStoreError('Đồ thị thử nghiệm phải là dữ liệu JSON hữu hạn hợp lệ.') from error
    if len(serialized.encode('utf-8')) > MAX_GRAPH_BYTES:
        raise GraphStoreError('Đồ thị thử nghiệm vượt giới hạn 2 MB.')
    nodes, edges, listings = graph.get('nodes'), graph.get('relationships'), graph.get('listings')
    if (not isinstance(nodes, list) or not 1 <= len(nodes) <= 5000
            or not isinstance(edges, list) or len(edges) > 20000
            or not isinstance(listings, list) or not 1 <= len(listings) <= 500
            or not isinstance(graph.get('scenarios'), list)):
        raise GraphStoreError('Đồ thị thử nghiệm thiếu node, quan hệ, tin đăng hoặc kịch bản hợp lệ.')
    node_ids, edge_ids, listing_nodes = set(), set(), []
    for node in nodes:
        if not isinstance(node, Mapping):
            raise GraphStoreError('Node đồ thị thử nghiệm không hợp lệ.')
        identifier = _identifier(node.get('id'))
        if identifier in node_ids or identifier == '__dataset__':
            raise GraphStoreError('Mã node đồ thị thử nghiệm bị trùng hoặc dành riêng cho hệ thống.')
        node_ids.add(identifier)
        labels = node.get('labels')
        if (not isinstance(labels, list) or not labels
                or any(not isinstance(label, str) or label not in NODE_LABELS for label in labels)
                or len(set(labels)) != len(labels)):
            raise GraphStoreError('Nhãn node nằm ngoài schema đồ thị thử nghiệm.')
        properties = _properties(node.get('properties'))
        if properties.get('is_synthetic') is not True or properties.get('demo_dataset_id') != DATASET_ID:
            raise GraphStoreError('Mọi node phải có nhãn dữ liệu giả lập đúng dataset.')
        if 'Listing' in labels:
            listing_nodes.append(properties)
    for edge in edges:
        if not isinstance(edge, Mapping):
            raise GraphStoreError('Quan hệ đồ thị thử nghiệm không hợp lệ.')
        identifier = _identifier(edge.get('id'))
        if identifier in edge_ids or not isinstance(edge.get('type'), str) or edge['type'] not in RELATIONSHIP_TYPES:
            raise GraphStoreError('Mã hoặc loại quan hệ nằm ngoài schema đồ thị thử nghiệm.')
        edge_ids.add(identifier)
        start, end = _identifier(edge.get('start')), _identifier(edge.get('end'))
        if start not in node_ids or end not in node_ids:
            raise GraphStoreError('Quan hệ đồ thị thử nghiệm tham chiếu node không tồn tại.')
        properties = _properties(edge.get('properties', {}))
        if properties.get('is_synthetic') is not True or properties.get('demo_dataset_id') != DATASET_ID:
            raise GraphStoreError('Mọi quan hệ phải có nhãn dữ liệu giả lập đúng dataset.')
    if len(listing_nodes) != len(listings):
        raise GraphStoreError('Số node tin đăng và bản ghi đồ thị thử nghiệm không khớp.')
    for record in listings + listing_nodes:
        if (not isinstance(record, Mapping) or record.get('is_synthetic') is not True
                or record.get('demo_dataset_id') != DATASET_ID):
            raise GraphStoreError('Không được trộn tin thật vào đồ thị thử nghiệm.')
    listing_ids = [record.get('id') for record in listings]
    node_listing_ids = [record.get('id') for record in listing_nodes]
    if (not all(type(identifier) is int and identifier > 0 for identifier in listing_ids + node_listing_ids)
            or len(set(listing_ids)) != len(listing_ids) or set(listing_ids) != set(node_listing_ids)):
        raise GraphStoreError('Mã tin trong đồ thị thử nghiệm bị trùng hoặc không khớp node Listing.')
    by_listing_id = {record['id']: record for record in listing_nodes}
    if any(record != by_listing_id[record['id']] for record in listings):
        raise GraphStoreError('Thuộc tính tin trong đồ thị thử nghiệm không khớp node Listing.')
    return graph


def _quoted(identifier):
    """Quote fixed schema identifiers, including Vietnamese spaces and accents."""
    return '`' + identifier.replace('`', '``') + '`'


def _field(key):
    return _quoted(PROPERTIES[key])


def seed_demo_graph(graph):
    graph = validate_demo_graph(graph)
    # Schema and data updates cannot be mixed in one Neo4j transaction. The
    # narrowly scoped constraint precedes one atomic transaction for all data.
    base, dataset, identity = _quoted(BASE_LABEL), _field('dataset_id'), _field('graph_id')
    synthetic = _field('is_synthetic')
    _transaction([_statement('CREATE CONSTRAINT `định_danh_dữ_liệu_thử_nghiệm` IF NOT EXISTS '
        f'FOR (n:{base}) REQUIRE (n.{dataset}, n.{identity}) IS UNIQUE')])
    statements = []
    for labels in sorted({tuple(sorted(node['labels'])) for node in graph['nodes']}):
        rows = [{'graph_id': node['id'], 'properties': to_vietnamese_properties(node['properties'])}
                for node in graph['nodes'] if tuple(sorted(node['labels'])) == labels]
        labels_cypher = ':'.join(_quoted(LABELS[label]) for label in labels)
        statements.append(_statement('UNWIND $rows AS row '
            f'MERGE (n:{base} {{{dataset}: $dataset_id, {identity}: row.graph_id}}) '
            f'SET n:{labels_cypher} SET n += row.properties, n.{synthetic} = true',
            dataset_id=DATASET_ID, rows=rows))
    for kind in sorted({edge['type'] for edge in graph['relationships']}):
        rows = [{'graph_id': edge['id'], 'start': edge['start'], 'end': edge['end'],
                 'properties': to_vietnamese_properties(edge.get('properties', {}))}
                for edge in graph['relationships'] if edge['type'] == kind]
        statements.append(_statement('UNWIND $rows AS row '
            f'MATCH (a:{base} {{{dataset}: $dataset_id, {identity}: row.start}}) '
            f'MATCH (b:{base} {{{dataset}: $dataset_id, {identity}: row.end}}) '
            f'MERGE (a)-[r:{_quoted(RELATIONSHIPS[kind])} {{{dataset}: $dataset_id, {identity}: row.graph_id}}]->(b) '
            f'SET r += row.properties, r.{synthetic} = true', dataset_id=DATASET_ID, rows=rows))
    metadata = {key: value for key, value in graph.items()
                if key not in {'nodes', 'relationships', 'listings'}}
    statements.append(_statement(f'MERGE (m:{base}:{_quoted(METADATA_LABEL)} '
        f'{{{dataset}: $dataset_id, {identity}: $graph_id}}) '
        f'SET m.{_field("metadata_json")} = $metadata_json, m.{synthetic} = true',
        dataset_id=DATASET_ID, graph_id='__dataset__',
        metadata_json=json.dumps(to_vietnamese_metadata(metadata), ensure_ascii=False, allow_nan=False)))
    _transaction(statements)
    return {'dataset_id': DATASET_ID, 'node_count': len(graph['nodes']),
            'relationship_count': len(graph['relationships'])}


def _rows(result):
    if not isinstance(result, Mapping) or not isinstance(result.get('data'), list):
        raise GraphStoreError('Neo4j trả về dữ liệu đồ thị thử nghiệm không hợp lệ.')
    columns = result.get('columns')
    if not isinstance(columns, list) or not all(isinstance(column, str) for column in columns):
        raise GraphStoreError('Neo4j trả về cột dữ liệu đồ thị thử nghiệm không hợp lệ.')
    rows = []
    for item in result['data']:
        if not isinstance(item, Mapping) or not isinstance(item.get('row'), list) or len(item['row']) != len(columns):
            raise GraphStoreError('Neo4j trả về dòng dữ liệu đồ thị thử nghiệm không hợp lệ.')
        rows.append(dict(zip(columns, item['row'])))
    return rows


def _restored_properties(value, *, legacy=False):
    if not isinstance(value, Mapping):
        raise GraphStoreError('Thuộc tính đọc từ đồ thị thử nghiệm không hợp lệ.')
    restored = dict(value) if legacy else from_vietnamese_properties(value)
    return {key: item for key, item in restored.items() if key not in RESERVED_PROPERTIES}


def _load_demo_graph(*, legacy=False, missing_ok=False):
    base = 'ReviewDemo' if legacy else _quoted(BASE_LABEL)
    metadata_label = 'ReviewDemoDataset' if legacy else _quoted(METADATA_LABEL)
    dataset = 'dataset_id' if legacy else _field('dataset_id')
    identity = 'graph_id' if legacy else _field('graph_id')
    metadata_key = 'metadata_json' if legacy else _field('metadata_json')
    results = _transaction([
        _statement(f'MATCH (m:{base}:{metadata_label} '
            f'{{{dataset}: $dataset_id, {identity}: $graph_id}}) '
            f'RETURN m.{metadata_key} AS metadata_json', dataset_id=DATASET_ID, graph_id='__dataset__'),
        _statement(f'MATCH (n:{base} {{{dataset}: $dataset_id}}) '
            f'WHERE n.{identity} <> $metadata_id '
            f'RETURN n.{identity} AS id, labels(n) AS labels, properties(n) AS properties ORDER BY id LIMIT 5001',
            dataset_id=DATASET_ID, metadata_id='__dataset__'),
        _statement(f'MATCH (a:{base} {{{dataset}: $dataset_id}})'
            f'-[r {{{dataset}: $dataset_id}}]->(b:{base} {{{dataset}: $dataset_id}}) '
            f'RETURN r.{identity} AS id, type(r) AS type, a.{identity} AS start, b.{identity} AS end, '
            'properties(r) AS properties ORDER BY id LIMIT 20001', dataset_id=DATASET_ID),
    ])
    metadata_rows = _rows(results[0])
    if missing_ok and not metadata_rows and not _rows(results[1]) and not _rows(results[2]):
        return None
    if len(metadata_rows) != 1:
        raise GraphStoreError('Đồ thị thử nghiệm chưa có dữ liệu. Chạy scripts/seed_review_graph.py --seed trước.')
    try:
        metadata = json.loads(metadata_rows[0]['metadata_json'])
        if not isinstance(metadata, dict):
            raise ValueError('invalid metadata')
        if not legacy:
            metadata = from_vietnamese_metadata(metadata)
        inverse_labels = {value: key for key, value in LABELS.items()}
        inverse_relationships = {value: key for key, value in RELATIONSHIPS.items()}
        excluded_label = 'ReviewDemo' if legacy else BASE_LABEL
        nodes = [{'id': row['id'], 'labels': [label if legacy else inverse_labels.get(label, label)
                                             for label in row['labels'] if label != excluded_label],
                  'properties': _restored_properties(row['properties'], legacy=legacy)}
                 for row in _rows(results[1])]
        relationships = [{**row, 'type': row['type'] if legacy else inverse_relationships.get(row['type'], row['type']),
                          'properties': _restored_properties(row['properties'], legacy=legacy)}
                         for row in _rows(results[2])]
    except (KeyError, ValueError, TypeError) as error:
        raise GraphStoreError('Thông tin bộ dữ liệu hoặc cấu trúc đồ thị thử nghiệm không hợp lệ; hãy nạp lại bộ mẫu.') from error
    # Derive current algorithm inputs from actual Listing nodes. Changing a
    # price in Neo4j Browser changes the next agent evaluation, without touching
    # the production catalog or a stale JSON snapshot of the original seed.
    listings = [dict(node['properties']) for node in nodes if 'Listing' in node['labels']]
    graph = {**metadata, 'nodes': nodes, 'relationships': relationships, 'listings': listings}
    return validate_demo_graph(graph)


def load_demo_graph():
    """Read the Vietnamese database schema into the agent's internal contract."""
    return _load_demo_graph()


def load_legacy_demo_graph():
    """Read the former English namespace for backup/migration; never write it."""
    return _load_demo_graph(legacy=True, missing_ok=True)


def _vietnamese_legacy_display(graph):
    """Translate generated captions while preserving custom names and prices."""
    graph = deepcopy(graph)
    node_by_id = {node['id']: node for node in graph['nodes']}
    advertised = {edge['end']: edge['start'] for edge in graph['relationships'] if edge['type'] == 'ADVERTISES'}
    brokers = {'broker-apartments': 'Môi giới căn hộ thử nghiệm',
               'broker-shared': 'Môi giới nhà phố thử nghiệm'}
    for node in graph['nodes']:
        props = node['properties']
        if 'Property' in node['labels'] and props.get('name') == node['id']:
            listing = node_by_id.get(advertised.get(node['id']), {}).get('properties', {})
            props['name'] = f'{listing.get("type", "Bất động sản")} thử nghiệm tại {listing.get("address", props.get("address", ""))}'
            if props.get('unit_number'):
                props['name'] += ' · căn ' + props['unit_number']
        if 'Poster' in node['labels'] and props.get('name') == 'Người đăng giả lập ' + node['id']:
            props['name'] = brokers.get(node['id'], 'Người đăng thử nghiệm ' + node['id'].removeprefix('poster-'))
        if 'Listing' in node['labels'] and isinstance(props.get('description'), str):
            props['description'] = props['description'].replace('chế độ thử nghiệm graph', 'chế độ thử nghiệm đồ thị')
    graph['listings'] = [dict(node['properties']) for node in graph['nodes'] if 'Listing' in node['labels']]
    return graph


def _graph_signature(graph):
    return {'metadata': {key: value for key, value in graph.items() if key not in {'nodes', 'relationships', 'listings'}},
            'nodes': {node['id']: node for node in graph['nodes']},
            'relationships': {edge['id']: edge for edge in graph['relationships']}}


def migrate_legacy_demo_graph():
    """Rename only this owned sandbox after a verified, lossless copy exists.

    Callers should export ``load_legacy_demo_graph()`` before invoking this
    maintenance operation. Failure before cleanup leaves the old graph intact.
    """
    original = load_legacy_demo_graph()
    if original is None:
        graph = load_demo_graph()
        return {'dataset_id': DATASET_ID, 'migrated': False, 'node_count': len(graph['nodes']),
                'relationship_count': len(graph['relationships'])}
    graph = _vietnamese_legacy_display(original)
    seed_demo_graph(graph)
    loaded = load_demo_graph()
    if _graph_signature(loaded) != _graph_signature(graph):
        raise GraphStoreError('Chưa xác minh được bản tiếng Việt đầy đủ; dữ liệu cũ được giữ nguyên.')
    still_legacy = load_legacy_demo_graph()
    if still_legacy is None or _graph_signature(still_legacy) != _graph_signature(original):
        raise GraphStoreError('Dữ liệu cũ vừa thay đổi; đã giữ cả hai bản để tránh mất nội dung.')
    # Refuse cleanup if any legacy node carries a relationship owned by another
    # dataset. Only the exact former demo namespace may be removed.
    cleanup = _transaction([_statement(
        'MATCH (n:ReviewDemo {dataset_id: $dataset_id}) '
        'WITH collect(n) AS nodes '
        'WHERE all(n IN nodes WHERE all(r IN [(n)-[r]-() | r] '
        'WHERE r.dataset_id = $dataset_id)) '
        'FOREACH (n IN nodes | DETACH DELETE n) RETURN size(nodes) AS removed',
        dataset_id=DATASET_ID)])
    rows = _rows(cleanup[0])
    if len(rows) != 1 or rows[0].get('removed') != len(original['nodes']) + 1:
        raise GraphStoreError('Bản tiếng Việt đã sẵn sàng; vùng dữ liệu cũ còn liên kết khác nên được giữ nguyên.')
    _transaction([_statement('DROP CONSTRAINT homenest_review_demo_identity IF EXISTS')])
    return {'dataset_id': DATASET_ID, 'migrated': True, 'node_count': len(loaded['nodes']),
            'relationship_count': len(loaded['relationships']), 'legacy_nodes_removed': rows[0]['removed']}


def inspect_graph():
    graph = load_demo_graph()
    labels = Counter(LABELS[label] for node in graph['nodes'] for label in node['labels'])
    relationships = Counter(RELATIONSHIPS[edge['type']] for edge in graph['relationships'])
    return {'dataset_id': DATASET_ID, 'node_count': len(graph['nodes']),
            'relationship_count': len(graph['relationships']),
            'listing_count': len(graph['listings']), 'labels': dict(labels),
            'relationship_types': dict(relationships)}
