"""Đánh dấu đối tượng cần chú ý bằng kết quả rà soát, không dùng đáp án mẫu."""

from __future__ import annotations

from collections.abc import Mapping

from homenest.graph.graph_vietnamese import LABELS, RELATIONSHIPS


def build_review_emphasis(graph, evaluation=None):
    """Tách tin nghi trùng khỏi các tin khác nối đến cùng bất động sản.

    Chỉ các cặp được agent trả về mới được làm nổi bật. Quan hệ mẫu giữa tin và
    bất động sản chỉ xác định vị trí vẽ của đối tượng cha, không tạo kết luận trùng.
    """
    nodes = graph.get('nodes', [])
    edges = graph.get('relationships', [])
    node_roles = {node['id']: 'context' for node in nodes}
    edge_roles = {edge['id']: 'context' for edge in edges}
    listing_nodes, property_nodes = {}, set()
    for node in nodes:
        labels = node.get('labels', [])
        if any(label in ('Property', LABELS['Property']) for label in labels):
            property_nodes.add(node['id'])
        if not any(label in ('Listing', LABELS['Listing']) for label in labels):
            continue
        identifier = node.get('properties', {}).get('id')
        if identifier is None:
            identifier = node.get('properties', {}).get('mã_tin')
        if isinstance(identifier, int) and not isinstance(identifier, bool):
            listing_nodes.setdefault(identifier, []).append(node['id'])

    cases = []
    if isinstance(evaluation, Mapping) and isinstance(evaluation.get('report'), Mapping):
        candidate_cases = evaluation['report'].get('cases', [])
        if isinstance(candidate_cases, list):
            cases = candidate_cases
    pairs = set()
    for case in cases:
        if not isinstance(case, Mapping):
            continue
        identifiers = []
        for side in ('left', 'right'):
            listing = case.get(side)
            identifier = listing.get('id') if isinstance(listing, Mapping) else None
            if (not isinstance(identifier, int) or isinstance(identifier, bool)
                    or identifier not in listing_nodes):
                break
            identifiers.append(identifier)
        if len(identifiers) == 2 and identifiers[0] != identifiers[1]:
            pairs.add(tuple(sorted(identifiers)))

    duplicate_listing_ids = {identifier for pair in pairs for identifier in pair}
    highlighted_nodes = {node_id for identifier in duplicate_listing_ids
                         for node_id in listing_nodes[identifier]}
    for node_id in highlighted_nodes:
        node_roles[node_id] = 'duplicate'
    for edge in edges:
        if (edge.get('type') in {'ADVERTISES', RELATIONSHIPS['ADVERTISES']}
                and edge.get('start') in highlighted_nodes
                and edge.get('end') in property_nodes):
            node_roles[edge['end']] = 'parent'
            edge_roles[edge['id']] = 'duplicate'
    return {'duplicate_listing_ids': duplicate_listing_ids,
            'duplicate_pair_count': len(pairs),
            'node_roles': node_roles, 'edge_roles': edge_roles}
