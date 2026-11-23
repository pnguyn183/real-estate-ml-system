"""Ephemeral analytical graph. No database I/O, decisions or price adjustments.

Property nodes describe observations, not resolved physical identity. Candidate
components are never merged into properties, even when their graph is connected.
"""
from collections import Counter
from collections.abc import Mapping
from datetime import datetime, timezone
from hashlib import sha256
import hmac
from itertools import combinations, islice
import json
import math
import secrets

from homenest.listings.listing_integrity_engine import _normalize_records, scan_integrity
from homenest.listings.listing_review import distance_m
from homenest.valuation.micro_location_engine import (_norm, _place, _same_context, normalize_micro_features,
                                   validate_micro_subject, _known_features)

MAX_RECORDS = 200
MAX_REFERENCES = 200
MAX_SIMILAR_EDGES = 800
VERSION = 'relationship-graph-v1'


class GraphUnavailable(RuntimeError):
    pass


def networkx_module():
    try:
        import networkx as nx
        return nx
    except ImportError as error:
        raise GraphUnavailable('Chưa cài thư viện NetworkX. Cài dependencies dự án để dùng Graph.') from error


def _id(kind, *values):
    return kind + ':' + sha256(json.dumps(values, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()[:24]


def _text(value):
    return ' '.join(value.split())[:200] if isinstance(value, str) else ''


def _finite(value, positive=False):
    try:
        return float(value) if type(value) in (int, float) and math.isfinite(value) and (not positive or value > 0) else None
    except OverflowError:
        return None


def _real(record):
    from homenest.portal.services.catalog import real_listing
    return real_listing(record)


class RelationshipGraph:
    def __init__(self, *, demo=False, now=None):
        self.nx = networkx_module()
        self.graph = self.nx.MultiDiGraph(version=VERSION, synthetic=demo, training_excluded=True)
        self.demo = demo
        self.now = now or datetime.now(timezone.utc)
        if not isinstance(self.now, datetime) or self.now.tzinfo is None:
            raise ValueError('Thời điểm Graph phải có múi giờ.')
        self.records = {}  # Server-side source facts; never included in serialize().
        self.properties = {}
        self.locations = {}
        self.types = {}
        self.groups = []
        self.diagnostics = {}
        self.partial = False
        self._privacy_key = secrets.token_bytes(32)

    def node(self, identifier, kind, label, **facts):
        self.graph.add_node(identifier, kind=kind, label=label, synthetic=self.demo, **facts)
        return identifier

    def edge(self, start, end, kind, *, basis, status='declared', **facts):
        if start is None or end is None or start == end:
            return
        if start not in self.graph or end not in self.graph:
            raise ValueError('Quan hệ Graph cần đủ hai node hợp lệ.')
        # Stable keys update the same relation instead of creating parallel duplicates.
        self.graph.add_edge(start, end, key=kind, kind=kind, basis=basis,
                            status=status, verified=False, synthetic=self.demo, **facts)

    def _geography(self, record):
        raw = record.get('raw', record)
        province, ward, street = (_text(raw.get(field)) for field in ('province', 'ward', 'street'))
        parent = None
        if province:
            parent = self.node(_id('location', 'province', _place(province)), 'LOCATION', province, scope='province')
        if province and ward:
            child = self.node(_id('location', 'ward', _place(province), _norm(ward)), 'LOCATION', ward, scope='ward')
            self.edge(child, parent, 'IN_LOCATION', basis=['province', 'ward'])
            parent = child
            if street:
                child = self.node(_id('location', 'street', _place(province), _norm(ward), _norm(street)),
                                  'LOCATION', street, scope='street')
                self.edge(child, parent, 'IN_LOCATION', basis=['province', 'ward', 'street'])
                parent = child
        elif location := _text(raw.get('location')):
            child = self.node(_id('location', 'legacy_location', _norm(location)), 'LOCATION', location, scope='legacy_location')
            # Free-form legacy text is not an inferred ward or street.
            parent = child
        return parent

    def _listing(self, record):
        raw, key = record['raw'], record['key']
        listing = _id('listing', key)
        number = record.get('id')
        number = number if type(number) is int and 0 < number < 2**53 else None
        self.node(listing, 'LISTING', f'Tin #{number}' if number else 'Tin nguồn ' + listing[-6:],
                  listing_id=number, property_type=record['type'], transaction=record['status'],
                  area=record['area'], asking_price=record['price'])
        prop = self.node(_id('property', key), 'PROPERTY', 'Tài sản tự khai ' + (str(number) if number else listing[-6:]),
                         identity_status='unresolved_observation', property_type=record['type'], area=record['area'])
        self.properties[listing] = prop
        self.records[listing] = record
        self.edge(listing, prop, 'DESCRIBES', basis=['listing_record'])
        owner = _text(raw.get('user_id') or raw.get('publisher_id') or raw.get('owner_id'))
        if owner:
            opaque = hmac.new(self._privacy_key, owner.encode(), 'sha256').hexdigest()[:24]
            user = self.node('user:' + opaque, 'USER', 'Người đăng đã ẩn danh')
            self.edge(listing, user, 'POSTED_BY', basis=['publisher_identifier'], status='recorded')
        kind = record['type']
        if kind:
            node = self.node(_id('type', kind), 'PROPERTY_TYPE', kind)
            self.types[prop] = node
            self.edge(prop, node, 'OF_TYPE', basis=['property_type'])
        location = self._geography(record)
        self.locations[prop] = location
        self.edge(prop, location, 'LOCATED_IN', basis=['declared_address'])
        if legacy := _text(raw.get('location')):
            area = self.node(_id('location', 'legacy_location', _norm(legacy)), 'LOCATION', legacy, scope='legacy_location')
            self.edge(prop, area, 'LOCATED_IN', basis=['full_legacy_location'])

    def _pairs(self, integrity):
        by_key = {row['key']: node for node, row in self.records.items()}
        for group in integrity['groups']:
            members = [by_key[key] for key in group['member_keys'] if key in by_key]
            if len(members) < 2:
                continue
            conflicts = [{key: item[key] for key in ('code', 'field', 'severity', 'message') if key in item}
                         for item in group.get('conflicts', [])]
            self.groups.append({'id': group['group_id'], 'members': members, 'kind': group['kind'],
                                'status': 'candidate_only', 'conflicts': conflicts,
                                'requires_admin_review': True})
            for pair in group['evidence']:
                left, right = by_key.get(pair['left_key']), by_key.get(pair['right_key'])
                if left and right:
                    left, right = sorted((left, right))
                    self.edge(left, right, 'POSSIBLE_DUPLICATE' if pair['kind'] == 'duplicate_candidate' else 'EVIDENCE_REUSE',
                        basis=pair['codes'], status='candidate', rule_score=pair['score'],
                        score_is_probability=False)

    def _similarities(self):
        count = 0
        for (ln, left), (rn, right) in combinations(self.records.items(), 2):
            # Reuse the valuation engine's cohort definition; do not infer areas
            # from street names or proximity alone.
            a, b = left['raw'], right['raw']
            subject = {**a, 'type': left['type'], 'transaction': 'rent' if left['status'] == 'Cho thuê' else 'sale'}
            other = {**b, 'type': right['type']}
            same = bool(left['type'] and left['status'] and left['area'] and right['area']
                        and .5 <= left['area']/right['area'] <= 2 and _same_context(subject, other))
            if (a.get('area_basis') and b.get('area_basis') and a['area_basis'] != b['area_basis']):
                same = False
            if same:
                if count >= MAX_SIMILAR_EDGES:
                    self.partial = True
                    break
                lp, rp = sorted((self.properties[ln], self.properties[rn]))
                self.edge(lp, rp, 'SIMILAR_TO', basis=['location', 'property_type', 'transaction', 'area_ratio'], status='candidate')
                count += 1
                try:
                    av, _ = _known_features(a, now=self.now)
                    bv, _ = _known_features(b, now=self.now)
                    shared = [key for key, value in av.items() if value is not None and value == bv.get(key)]
                except ValueError:
                    shared = []
                if shared:
                    self.edge(lp, rp, 'SIMILAR_MICRO_FEATURES', basis=shared, status='declared_match')
            # Great-circle distance is a declared-coordinate relation, never a
            # route/alley distance or proof of matching market values.
            if any(row.get('map_location_approximate') is True or row.get('map_location_source') == 'area'
                   for row in (a, b)):
                continue
            separation = distance_m(left, right)
            if separation is not None and separation <= 500:
                lp, rp = sorted((self.properties[ln], self.properties[rn]))
                self.edge(lp, rp, 'NEARBY', basis=['provided_coordinates', 'great_circle_distance'],
                          status='declared_coordinates', distance_m=round(separation, 2))

    def _references(self, references):
        from homenest.listings.publication_price_review import _trusted, _url, review_publication_price
        refs = list(islice(iter(references), MAX_REFERENCES+1))
        self.partial |= len(refs) > MAX_REFERENCES
        refs = [dict(row) for row in refs[:MAX_REFERENCES] if isinstance(row, Mapping)
                and (self.demo or _real(row))]
        index = {}
        for row in refs:
            identifier = _text(row.get('reference_id'))
            if not identifier:
                continue
            # Conflicting reference IDs are quarantined rather than overwritten.
            matches = [other for other in refs if _text(other.get('reference_id')) == identifier]
            if any(other != row for other in matches):
                self.diagnostics['reference_collisions'] = self.diagnostics.get('reference_collisions', 0)+1
                continue
            trusted = not self.demo and _trusted(row, self.now)
            node = self.node(_id('reference', identifier), 'PRICE_REFERENCE', 'Nguồn giá ' + identifier[:60],
                source_kind=row.get('source_kind') if row.get('source_kind') in {'market', 'government_land'} else 'unknown',
                price_per_m2=_finite(row.get('price_vnd_per_m2'), positive=True),
                source_url=_url(row.get('source_url'), government=row.get('source_kind') == 'government_land') or None,
                source_verified=trusted, asset_verified=False)
            index[identifier] = node
            location = self._geography(row)
            self.edge(node, location, 'LOCATED_IN', basis=['reference_address'], status='source_metadata')
            for listing, record in self.records.items():
                raw = record['raw']
                fields = ('province', 'ward', 'street')
                if all(_norm(raw.get(field)) and _norm(raw.get(field)) == _norm(row.get(field)) for field in fields):
                    self.edge(self.properties[listing], node, 'HAS_REFERENCE_CANDIDATE',
                              basis=list(fields), status='demo_candidate' if self.demo else 'candidate')
        if self.demo:
            return
        for listing, record in self.records.items():
            report = review_publication_price(record['raw'], refs, now=self.now, government_is_advisory=True)
            for reference in report['market_reference'].get('comparables', []):
                if (node := index.get(reference.get('reference_id'))) and self.graph.nodes[node]['source_verified']:
                    self.edge(self.properties[listing], node, 'SUPPORTED_BY_REFERENCE',
                              basis=['publication_price_review_eligible_market_sample'], status='eligible_reference')
            government = report.get('government_reference') or {}
            if government.get('status') == 'matched' and (node := index.get(government.get('reference_id'))):
                self.edge(self.properties[listing], node, 'ADMINISTRATIVE_REFERENCE',
                          basis=['publication_price_review_administrative_match'], status='administrative_only')

    def duplicate_components(self):
        links = self.nx.Graph()
        links.add_edges_from((a, b) for a, b, data in self.graph.edges(data=True) if data['kind'] == 'POSSIBLE_DUPLICATE')
        return [{'members': sorted(group), 'status': 'candidate_only',
                 'complete_link': links.subgraph(group).number_of_edges() == len(group)*(len(group)-1)//2,
                 'physical_identity_verified': False}
                for group in self.nx.connected_components(links) if len(group) > 1]

    def candidates(self, subject):
        """Return raw candidates in source order; the existing engine validates all.

        Relationships only narrow the cohort. No source verification, deduplication,
        age eligibility, model feature selection or price calculation is bypassed.
        """
        from homenest.listings.publication_visibility import is_public_listing
        subject = validate_micro_subject(subject, allow_server_record=True)
        if self.demo:
            raise ValueError('Dữ liệu Graph demo không được dùng làm mẫu định giá thực tế.')
        if any(self.diagnostics.get(key) for key in ('input_truncated','identity_collision_count','invalid_count')):
            raise GraphUnavailable('Graph chưa đủ toàn bộ dữ liệu; dùng lại danh mục gốc để định giá.')
        kind = _id('type', subject['type'])
        if kind not in self.graph:
            return []
        props = {a for a, _, data in self.graph.in_edges(kind, data=True) if data['kind'] == 'OF_TYPE'}
        # Intersect relational ancestors of the ward/legacy area with type nodes.
        if subject.get('province') and subject.get('ward'):
            location = _id('location', 'ward', _place(subject['province']), _norm(subject['ward']))
        else:
            location = _id('location', 'legacy_location', _norm(subject.get('location')))
        if location not in self.graph:
            return []
        geographic = self.nx.DiGraph()
        geographic.add_edges_from((a,b) for a,b,d in self.graph.edges(data=True) if d['kind'] in {'LOCATED_IN','IN_LOCATION'})
        props &= self.nx.ancestors(geographic, location)
        rows = []
        for node, record in self.records.items():
            raw = record['raw']
            if (self.properties[node] in props and is_public_listing(raw) and _real(raw)
                    and _same_context(subject, raw)):
                rows.append(raw)
        return rows

    def serialize(self, *, focus=None, hops=2, max_nodes=400, max_edges=1000):
        if focus is not None and focus not in self.graph:
            raise LookupError('Không tìm thấy node trong Graph hiện tại.')
        if type(hops) is not int or not 0 <= hops <= 3:
            raise ValueError('Độ sâu Graph cần nằm trong khoảng 0–3.')
        graph = self.graph
        if focus:
            selected = list(self.nx.single_source_shortest_path_length(graph.to_undirected(), focus, cutoff=hops))
        else:
            # Listing and property anchors stay first when a large view is bounded.
            selected = sorted(graph, key=lambda n: (graph.nodes[n]['kind'] not in {'LISTING','PROPERTY'}, n))
        selected = selected[:max_nodes]
        subset = graph.subgraph(selected)
        edges = sorted(subset.edges(keys=True, data=True), key=lambda item: item[:3])
        output = {'schema_version': 1, 'version': VERSION, 'generated_at': self.now.isoformat(),
            'synthetic': self.demo, 'training_excluded': True,
            'nodes': [{'id': node, **dict(graph.nodes[node])} for node in selected],
            'relationships': [{'id': _id('edge', a,b,k), 'start': a, 'end': b, **dict(d)} for a,b,k,d in edges[:max_edges]],
            'groups': self.groups, 'duplicate_components': self.duplicate_components(),
            'summary': {'nodes': graph.number_of_nodes(), 'relationships': graph.number_of_edges(),
                'listings': len(self.records), 'duplicate_groups': len(self.groups),
                'node_kinds': dict(Counter(d['kind'] for _,d in graph.nodes(data=True))),
                'relationship_kinds': dict(Counter(d['kind'] for _,_,d in graph.edges(data=True)))},
            'diagnostics': self.diagnostics, 'analysis_partial': self.partial,
            'view_truncated': len(selected) < len(graph) or len(edges) > max_edges,
            'limitations': ['Quan hệ tương đồng/nghi trùng là ứng viên; không xác minh cùng tài sản hoặc mức giá chính xác.',
                'Node tài sản là quan sát tự khai, không tự gộp theo thành phần liên thông.',
                'Cùng đường, độ rộng hoặc tọa độ gần không chứng minh cùng hẻm/lối đi hay giá thị trường.',
                'Nguồn hành chính tách khỏi mẫu thị trường; Graph không tạo hệ số giá hoặc thay model.',
                'Snapshot trong bộ nhớ; không cập nhật tài khoản, tin, database, quyết định hoặc dữ liệu huấn luyện.']}
        # Fail closed if an adapter accidentally introduces a non-JSON numeric value.
        json.dumps(output, allow_nan=False)
        return output


def build_relationship_graph(records, *, references=(), demo=False, now=None, include_pairs=True):
    index = RelationshipGraph(demo=demo, now=now)
    rows = list(islice(iter(records), MAX_RECORDS+1))
    input_truncated = len(rows) > MAX_RECORDS
    rows = rows[:MAX_RECORDS]
    if demo:
        from homenest.review.review_sample_data import sample_analysis_records
        # This existing, validated sandbox adapter only returns private analysis
        # copies. Original demo flags remain intact in the caller and all exports.
        analysis = sample_analysis_records(rows)
    else:
        analysis = [row for row in rows if isinstance(row, Mapping)
                    and _real(row.get('raw',row) if row.get('_review_normalized') is True else row)]
    normalized, diagnostics = _normalize_records(analysis)
    index.diagnostics = {key: diagnostics[key] for key in ('input_count','invalid_count','identity_collision_count')}
    index.diagnostics['input_truncated'] = input_truncated or diagnostics['truncated']
    index.partial = index.diagnostics['input_truncated']
    for record in normalized:
        index._listing(record)
    if include_pairs:
        index._pairs(scan_integrity(analysis, now=index.now))
        index._similarities()
    index._references(references)
    return index


def preselect_valuation_candidates(subject, catalog):
    """Optional adapter: return original input unchanged on incomplete Graph."""
    rows = list(catalog)
    if len(rows) > MAX_RECORDS:
        return rows
    try:
        index = build_relationship_graph(rows, include_pairs=False)
        if index.partial:
            return rows
        selected = index.candidates(subject)
        # Preserve exact source values/order for model and existing engine guards.
        # Normalization takes copies, so match stable engine identities instead.
        from homenest.listings.listing_review import normalize_listing
        keys = {normalize_listing(row)['key'] for row in selected}
        return [row for row in rows if normalize_listing(row)['key'] in keys]
    except Exception:
        # Optional acceleration must never make the established estimator fail.
        # Return original records; the price engine remains responsible for all
        # eligibility, source and prediction validation.
        return rows
