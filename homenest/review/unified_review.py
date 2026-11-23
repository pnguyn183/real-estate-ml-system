"""Immutable pair/market evidence inside the canonical integrity group dossier.

This module never writes a decision. IntegrityStore is the only decision
authority; the older pair-decision file is exposed only as an archive.
"""

from collections.abc import Mapping
from datetime import datetime
from itertools import combinations
import math
from pathlib import PurePath
import re

from homenest.listings.listing_integrity_engine import _normalize_records
from homenest.listings.listing_review import build_market_context, compare_pair, distance_m, normalize_listing
from homenest.review.review_service import _digest, decision_history
from homenest.data import storage


UNIFIED_REVIEW_VERSION = 'unified-group-pair-v1'
MAX_PAIR_CASES = 100
MAX_CONTEXT_RECORDS = 500
MAX_RETURNED_COMPARABLES = 30


def _redacted(value, limit=2000):
    text = str(value or '')[:limit]
    text = re.sub(r'[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}', '[email đã ẩn]', text, flags=re.I)
    return re.sub(r'(?<!\w)(?:\+?84|0)(?:[ .-]?\d){8,10}(?!\w)', '[liên hệ đã ẩn]', text)


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None


def _public_listing(record, *, include_details=True):
    raw = record.get('raw') or {}
    fields = ('key', 'id', 'title', 'type', 'status', 'price', 'area', 'unit_price', 'address',
              'location', 'street', 'district', 'province', 'source', 'url', 'observed_at',
              'rental_period', 'latitude', 'longitude')
    public = {field: record.get(field) for field in fields}
    public['area_basis'] = _area_basis(record)
    for field in ('benchmark_unit_price', 'duplicate_observation_count'):
        if field in record:
            public[field] = _number(record[field])
    if not include_details:
        return public
    image_files = [value for value in raw.get('images', [])[:5]
                   if isinstance(value, str) and value and PurePath(value).name == value
                   and not any(mark in value for mark in ('/', '\\', ':', '..'))] if isinstance(raw.get('images'), list) else []
    public['display_fields'] = {
        'listing_excerpt': _redacted(raw.get('description') or raw.get('content'), 20000),
        'unit_number': str(raw.get('unit_number') or raw.get('apartment_number') or raw.get('unit') or '')[:200],
        'bedrooms': _number(raw.get('bedrooms', raw.get('bedroom_count'))),
        'bathrooms': _number(raw.get('bathrooms', raw.get('bathroom_count'))),
        'poster_label': _redacted(raw.get('author_name') or raw.get('full_name') or raw.get('user_id'), 320),
        'image_files': image_files,
    }
    return public


def _area_basis(record):
    raw = record.get('raw') or {}
    supplied = raw.get('area_basis')
    return supplied if supplied in {'land', 'floor'} else 'floor' if record.get('type') == 'Căn hộ' else 'unknown'


def _market_context(material, group_keys, related_groups=()):
    context = build_market_context(material)
    component_of = context['component_of']
    families = [set(group.get('member_keys', [])) for group in related_groups
                if group.get('kind') in {'duplicate_candidate', 'unresolved_bridge'}]
    families.append(group_keys)
    for family in families:
        group_components = {component_of[key] for key in family if key in component_of}
        if group_components:
            marker = min(family)
            for key, component in list(component_of.items()):
                if key in family or component in group_components:
                    component_of[key] = marker
    return context


def _prepared(records, *, sample_mode=False):
    if sample_mode:
        from homenest.review.review_sample_data import sample_analysis_records
        records = sample_analysis_records(records)
    rows, diagnostics = _normalize_records(records)
    prepared = []
    for row in rows:
        # Preserve integrity's canonical URL and trusted source assignment while
        # normalizing for the older, explainable asking-price comparator.
        raw = {**row['raw'], 'canonical_url': row['url']}
        prepared.append(normalize_listing(raw, source=row['source']))
    return prepared, diagnostics


def group_pair_dossier(group, records, *, references=(), generated_at, captured_source=True, sample_mode=False,
                       snapshot_groups=(), listing_quality=None):
    material, diagnostics = _prepared(records, sample_mode=sample_mode)
    by_key = {record['key']: record for record in material}
    members = [by_key[key] for key in group.get('member_keys', []) if key in by_key]
    limitations = []
    if not captured_source:
        limitations.append('Lượt quét cũ chưa lưu bản chụp nguồn đầy đủ; cần quét lại để xem bằng chứng và nguồn giá hoàn chỉnh.')
    if len(members) != len(group.get('member_keys', [])):
        limitations.append('Một số tin trong nhóm không có bản chụp nguồn hợp lệ; không dùng dữ liệu hiện tại để thay thế bằng chứng cũ.')
    normalized_references = []
    for reference in references:
        try:
            normalized_references.append(normalize_listing(reference))
        except (TypeError, ValueError, KeyError):
            continue
    # Prioritize the selected subjects and explicitly imported evidence. Every
    # omitted context row is disclosed; a bounded view never claims full coverage.
    ordered = members + normalized_references + material
    context_rows = {}
    excluded_quality = set()
    for record in ordered:
        quality = (listing_quality or {}).get(record['key'], {})
        if (record['key'] not in group.get('member_keys', [])
                and any(conflict.get('training_critical') for conflict in quality.get('conflicts', []))):
            excluded_quality.add(record['key'])
            continue
        context_rows.setdefault(record['key'], record)
    if excluded_quality:
        limitations.append(f'Đã loại {len(excluded_quality)} tin có mâu thuẫn nội bộ trọng yếu khỏi nguồn so sánh giá.')
    context_truncated = len(context_rows) > MAX_CONTEXT_RECORDS
    material = list(context_rows.values())[:MAX_CONTEXT_RECORDS]
    if context_truncated or diagnostics.get('truncated'):
        limitations.append('Nguồn so sánh giá được giới hạn 500 tin; báo cáo chỉ phản ánh phạm vi được phân tích.')
    # The integrity graph is also authoritative for benchmark independence.
    # Removing one selected member must remove its entire original group from
    # references, even when the older pair detector did not join that edge.
    group_keys = {member['key'] for member in members}
    context = _market_context(material, group_keys, snapshot_groups)
    contexts = {'unknown': (material, context)}
    edges = {tuple(sorted((edge.get('left_key'), edge.get('right_key')))): edge
             for edge in group.get('evidence', []) if isinstance(edge, Mapping)}
    pairs = list(combinations(sorted(members, key=lambda row: row['key']), 2))
    cases = []
    moment = datetime.fromisoformat(str(generated_at).replace('Z', '+00:00'))
    for left, right in pairs[:MAX_PAIR_CASES]:
        keys = sorted((left['key'], right['key']))
        edge = edges.get(tuple(keys), {})
        reasons = list(edge.get('reasons') or [])
        if not reasons:
            reasons = ['Hai tin nằm trong cùng hồ sơ kiểm duyệt; cần đối chiếu bằng chứng của nhóm trước khi kết luận.']
        pair = {'left': left, 'right': right,
                'score': edge.get('score', group.get('duplicate_confidence', {}).get('score', 0)),
                'reasons': reasons, 'distance_m': distance_m(left, right)}
        left_basis, right_basis = _area_basis(left), _area_basis(right)
        incompatible_basis = left_basis != 'unknown' and right_basis != 'unknown' and left_basis != right_basis
        if left_basis == right_basis and left_basis != 'unknown':
            if left_basis not in contexts:
                compatible = [record for record in material if _area_basis(record) == left_basis]
                contexts[left_basis] = compatible, _market_context(compatible, group_keys, snapshot_groups)
            pair_material, pair_context = contexts[left_basis]
        elif incompatible_basis:
            # An advertised land m² and total floor m² cannot establish a
            # comparable unit-price ranking. Preserve total-price evidence.
            pair_material = [left, right]
            pair_context = _market_context(pair_material, group_keys)
        else:
            pair_material, pair_context = material, context
        assessment = compare_pair(pair, pair_material, now=moment, context=pair_context)
        if incompatible_basis:
            message = 'Hai tin dùng khác cơ sở diện tích đất và sàn; không so chênh đơn giá hoặc xếp hạng giá trước khi xác minh.'
            assessment.update(unit_gap_pct=None, more_suspicious_key=None, conclusion=message)
            assessment['reasons'] = [message]
        for side in ('left_market', 'right_market'):
            comparables = assessment[side].get('comparables', [])
            assessment[side]['comparables_truncated'] = len(comparables) > MAX_RETURNED_COMPARABLES
            assessment[side]['returned_comparable_count'] = min(len(comparables), MAX_RETURNED_COMPARABLES)
            if assessment[side]['comparables_truncated']:
                assessment[side]['reasons'].append(
                    f'Bảng hiển thị {MAX_RETURNED_COMPARABLES}/{len(comparables)} nguồn gần nhất; '
                    'các chỉ số vẫn dùng toàn bộ mẫu độc lập trong phạm vi phân tích.')
            assessment[side]['comparables'] = [_public_listing(row, include_details=False)
                for row in comparables[:MAX_RETURNED_COMPARABLES]]
        safe_pair = {**pair, 'left': _public_listing(left), 'right': _public_listing(right)}
        cases.append({'case_id': _digest(keys)[:24], 'fingerprint': _digest([group['fingerprint'], keys]),
                      **safe_pair, **assessment, 'duplicate_reasons': reasons,
                      'sample_mode': sample_mode, 'group_id': group['group_id']})
    if len(pairs) > MAX_PAIR_CASES:
        limitations.append('Hồ sơ có nhiều cặp; giao diện hiển thị tối đa 100 cặp đối chiếu trong nhóm.')
    legacy_items, legacy_limitations = [], []
    if not sample_mode:
        case_ids = {case['case_id'] for case in cases}
        try:
            legacy_items = [{**entry, 'archived': True} for entry in decision_history()
                            if entry['case_id'] in case_ids][-50:]
        except storage.DataStoreError:
            legacy_limitations.append('Chưa đọc được kho kết luận cũ; không áp dụng kết luận cũ vào hồ sơ hiện tại.')
    return {'pair_cases': cases,
            'pair_analysis': {'total_pairs': len(pairs), 'returned_pairs': len(cases),
                              'truncated': len(pairs) > MAX_PAIR_CASES or context_truncated,
                              'captured_source': captured_source, 'context_count': len(material),
                              'reference_count': len(normalized_references), 'limitations': limitations,
                              'method': UNIFIED_REVIEW_VERSION, 'sample_mode': sample_mode},
            'legacy_history': {'items': legacy_items, 'limitations': legacy_limitations,
                               'read_only': True,
                               'notice': 'Kết luận cũ chỉ là lịch sử tham khảo; quyết định hiện hành được lưu một lần cho toàn hồ sơ.'}}
