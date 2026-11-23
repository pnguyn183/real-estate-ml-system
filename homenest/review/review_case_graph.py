"""Dựng đồ thị trình bày một cặp tin thật, không ghi hay thay dữ liệu nguồn.

Đối tượng cha là vùng đối chiếu cần xác minh. Việc nối hai tin vào vùng này
không xác nhận chúng thuộc cùng một căn nhà. Mẫu giá giữ bất động sản riêng.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from hashlib import sha256
import math

from homenest.listings.listing_review import find_duplicate_pairs
from homenest.review.review_explanation import explain_case


MAX_REFERENCES_PER_SIDE = 5
_PUBLIC_TEXT_FIELDS = ('type', 'status', 'address', 'location', 'street', 'ward',
                       'district', 'province', 'observed_at', 'rental_period', 'url', 'source')
_PUBLIC_NUMBER_FIELDS = ('price', 'area', 'unit_price', 'latitude', 'longitude')


def _text(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return ' '.join(str(value).split()) if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ''


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _identity(record):
    key = _text(record.get('key'))
    if key:
        return ('key', key)
    url = _text(record.get('url'))
    if url:
        return ('url', url)
    return ('facts', tuple(_text(record.get(field)) for field in
                           ('id', 'title', 'address', 'location', 'type', 'status', 'price', 'area')))


def _same_subject(record, subjects):
    for subject in subjects:
        if _identity(record) == _identity(subject):
            return True
        if record.get('url') and record.get('url') == subject.get('url'):
            return True
        # Reuse actual identity rules defensively; source IDs alone are not
        # proof that two observations describe independent properties.
        try:
            if find_duplicate_pairs([subject, record]):
                return True
        except (ValueError, TypeError, KeyError):
            # Missing normalized fields cannot manufacture identity evidence.
            continue
    return False


def build_case_graph(case):
    """Return ``(graph, scenario, evaluation)`` for the current case renderer.

    Numeric display IDs are allocated only when source IDs collide or are not
    integers. Original IDs and source keys remain available as display metadata.
    The graph is an ephemeral view; it is neither a fixture nor a market source.
    """
    if not isinstance(case, Mapping) or any(not isinstance(case.get(side), Mapping) for side in ('left', 'right')):
        raise ValueError('Cần đủ hai tin để dựng đồ thị đối chiếu.')
    subjects = [case['left'], case['right']]
    diagnosis = explain_case(case)
    scenario_id = 'case-' + (_text(case.get('case_id')) or 'current')
    nodes, edges, records = [], [], []
    node_index, edge_ids, used_ids = {}, set(), set()
    subject_display = {}
    next_display_id = 1_000_001

    def display_id(record):
        nonlocal next_display_id
        supplied = record.get('id')
        if isinstance(supplied, int) and not isinstance(supplied, bool) and abs(supplied) <= 2 ** 53 and supplied not in used_ids:
            used_ids.add(supplied)
            return supplied
        while next_display_id in used_ids:
            next_display_id += 1
        result = next_display_id
        used_ids.add(result)
        next_display_id += 1
        return result

    def node(identifier, label, properties):
        if identifier not in node_index:
            item = {'id': identifier, 'labels': [label], 'properties': properties,
                    'display_name': properties.get('display_name', '')}
            node_index[identifier] = item
            nodes.append(item)
        return identifier

    def edge(kind, start, end):
        if start is None or end is None:
            return
        identifier = f'{kind}:{start}:{end}'
        if identifier not in edge_ids:
            edges.append({'id': identifier, 'type': kind, 'start': start, 'end': end, 'properties': {}})
            edge_ids.add(identifier)

    def region_id(label, values):
        return 'case:region:' + label + ':' + sha256('\x1f'.join(values).encode('utf-8')).hexdigest()[:16]

    def geography(record, *, full):
        province, district, ward, street = [_text(record.get(field)) for field in ('province', 'district', 'ward', 'street')]
        province_node = district_node = ward_node = street_node = None
        if full and province:
            province_node = node(region_id('province', [province]), 'Province', {'name': province, 'display_name': province})
        if full and district:
            district_node = node(region_id('district', [province, district]), 'District', {'name': district, 'display_name': district})
            edge('IN_PROVINCE', district_node, province_node)
        if full and ward:
            ward_node = node(region_id('ward', [province, district, ward]), 'Ward', {'name': ward, 'display_name': ward})
            edge('IN_DISTRICT', ward_node, district_node)
            if district_node is None:
                edge('IN_PROVINCE', ward_node, province_node)
        if street:
            street_node = node(region_id('street', [province, district, ward, street]), 'Street',
                               {'name': street, 'display_name': street})
            if full:
                edge('IN_WARD', street_node, ward_node)
                if ward_node is None:
                    edge('IN_DISTRICT', street_node, district_node)
                if ward_node is None and district_node is None:
                    edge('IN_PROVINCE', street_node, province_node)
        return street_node

    candidate = node('case:property', 'Property', {
        'name': 'Bất động sản đang đối chiếu', 'display_name': 'Bất động sản đang đối chiếu',
        'is_candidate_context': True, 'description': 'Chưa xác nhận hai tin thuộc cùng một bất động sản.'})

    def listing(record, identifier, title, *, side=None):
        number = display_id(record)
        original = record.get('id')
        readable_id = _text(original) or _text(record.get('key')) or 'chưa có mã'
        props = {field: _text(record.get(field)) for field in _PUBLIC_TEXT_FIELDS}
        props.update({field: _number(record.get(field)) for field in _PUBLIC_NUMBER_FIELDS})
        props.update(id=number, title=title, display_name=title, display_identifier=readable_id,
                     original_identifier=original if isinstance(original, (str, int)) and not isinstance(original, bool) else None,
                     original_key=_text(record.get('key')), scenario_id=scenario_id)
        if side:
            props['side'] = side
            market = case.get('left_market' if side == 'A' else 'right_market') or {}
            props['deviation_pct'] = _number(market.get('deviation_pct'))
            props['price_deviation_pct'] = props['deviation_pct']
            props['is_price_priority'] = bool(diagnosis['can_rank_price'] and case.get('more_suspicious_key')
                                             and record.get('key') == case['more_suspicious_key'])
            props['problem_summary'] = (diagnosis['summary'][:600] if props['is_price_priority']
                                        else 'Tin đang được đối chiếu; chưa có kết luận tin này sai giá.')
        records.append(dict(props))
        return node(identifier, 'Listing', props), number

    for side, record in zip(('A', 'B'), subjects):
        readable_id = _text(record.get('id')) or _text(record.get('key')) or 'chưa có mã'
        title = f'Tin {side} · mã {readable_id} · ' + (_text(record.get('title')) or 'Chưa có tiêu đề')
        listing_node, identifier = listing(record, 'case:' + side, title, side=side)
        subject_display[side] = identifier
        edge('ADVERTISES', listing_node, candidate)
        street_node = geography(record, full=True)
        edge('LOCATED_ON', listing_node, street_node)
        observation = {'display_name': f'Giá chào của tin {side}',
                       'name': f'Giá chào của tin {side}',
                       'price_vnd': _number(record.get('price')), 'area_m2': _number(record.get('area')),
                       'unit_price_vnd': _number(record.get('unit_price')), 'observed_at': _text(record.get('observed_at')),
                       'status': _text(record.get('status')), 'rental_period': _text(record.get('rental_period'))}
        edge('HAS_PRICE', listing_node, node('case:price:' + side, 'PriceObservation', observation))

    reasons = ' '.join(_text(reason).casefold() for reason in case.get('duplicate_reasons', []))
    if 'trùng' in reasons and ('điện thoại' in reasons or 'liên hệ' in reasons):
        shared = node('case:shared-contact', 'Contact', {'name': 'Có thông tin liên hệ trùng',
                      'display_name': 'Có thông tin liên hệ trùng', 'value': 'Đã ẩn số liên hệ'})
        for side in ('A', 'B'):
            edge('HAS_CONTACT', 'case:' + side, shared)
    if 'ảnh' in reasons and ('trùng' in reasons or 'chung' in reasons):
        shared = node('case:shared-image', 'Image', {'name': 'Có ảnh nguồn trùng',
                      'display_name': 'Có ảnh nguồn trùng'})
        for side in ('A', 'B'):
            edge('USES_IMAGE', 'case:' + side, shared)

    references, reference_for, seen_urls = {}, {}, set()
    available_reference_keys = set()
    for side, market_key in (('A', 'left_market'), ('B', 'right_market')):
        selected_keys = set()
        market = case.get(market_key)
        if not isinstance(market, Mapping):
            continue
        comparables = market.get('comparables', [])
        if not isinstance(comparables, (list, tuple)):
            continue
        for record in comparables:
            if not isinstance(record, Mapping) or _same_subject(record, subjects):
                continue
            url = _text(record.get('url'))
            identity = ('url', url) if url else _identity(record)
            available_reference_keys.add(identity)
            if identity in selected_keys or len(selected_keys) >= MAX_REFERENCES_PER_SIDE:
                continue
            selected_keys.add(identity)
            reference_for.setdefault(identity, []).append(side)
            if identity in references or url and url in seen_urls:
                continue
            if url:
                seen_urls.add(url)
            references[identity] = record
    for index, (identity, record) in enumerate(references.items(), 1):
        readable_id = _text(record.get('id')) or str(index)
        title = f'Mẫu tham chiếu {readable_id} · ' + (_text(record.get('title')) or 'Bất động sản độc lập')
        listing_node, _ = listing(record, f'case:reference:{index}', title)
        node_index[listing_node]['properties']['reference_for'] = list(dict.fromkeys(reference_for[identity]))
        parent = node(f'case:reference-property:{index}', 'Property', {
            'name': 'Bất động sản tham chiếu độc lập ' + str(index),
            'display_name': 'Bất động sản tham chiếu độc lập ' + str(index),
            'address': _text(record.get('address') or record.get('location'))})
        edge('ADVERTISES', listing_node, parent)
        edge('LOCATED_ON', parent, geography(record, full=False))

    graph = {'is_display_graph': True, 'synthetic': False, 'nodes': nodes, 'relationships': edges,
             'listings': records, 'case_id': _text(case.get('case_id')),
             'shown_reference_count': len(references), 'available_reference_count': len(available_reference_keys),
             'reference_limit_per_subject': MAX_REFERENCES_PER_SIDE,
             'notice': 'Sơ đồ trình bày bằng chứng của cặp đang rà soát; đối tượng cha chưa xác nhận cùng căn.'}
    scenario = {'id': scenario_id, 'title': 'Đồ thị đối chiếu hai tin đăng',
                'listing_ids': [subject_display['A'], subject_display['B']]}
    evaluation = {'report': {'cases': [{
        'left': {'id': subject_display['A'], 'key': _text(subjects[0].get('key'))},
        'right': {'id': subject_display['B'], 'key': _text(subjects[1].get('key'))},
        'more_suspicious_key': case.get('more_suspicious_key'),
    }]}}
    return graph, scenario, evaluation
