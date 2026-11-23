"""Bounded, evidence-based publication analysis, with no store or network access.

The worker passes an immutable listing/reference snapshot over stdin. A land
table supports a reviewer's judgement; it is never a cap on private sale/rent.
"""

from datetime import datetime, timezone
import hashlib
import json
import math
import re
import sys

from homenest.publication.price_review import (listing_price_fingerprint,
                                      _norm, _place, _trusted, _TYPES)

REVIEW_SCHEMA_VERSION = 4


def _number(value):
    try:
        return (float(value) if type(value) in (int, float) and math.isfinite(value)
                and value > 0 else None)
    except (OverflowError, ValueError):
        return None


def _street(value):
    return re.sub(r'^(duong|pho)\s+', '', _norm(value))


def _ward(value):
    return re.sub(r'^(phuong|xa|dac khu)\s+', '', _norm(value))


def valid_core_listing(record):
    if not isinstance(record, dict):
        return False
    prices = [_number(record[field]) for field in ('price', 'price_vnd')
              if record.get(field) not in (None, '')]
    areas = [_number(record[field]) for field in ('area', 'area_m2')
             if record.get(field) not in (None, '')]
    kinds = [_TYPES.get(_norm(record[field])) for field in ('type', 'property_type')
             if record.get(field) not in (None, '')]
    transaction_names = {'ban': 'sale', 'sale': 'sale', 'sell': 'sale', 'cho thue': 'rent', 'rent': 'rent'}
    transactions = [transaction_names.get(_norm(record[field]))
                    for field in ('status', 'transaction', 'transaction_type', 'listing_type')
                    if record.get(field) not in (None, '')]
    for values in (prices, areas, kinds, transactions):
        if not values or any(value is None or value != values[0] for value in values):
            return False
    try:
        unit = prices[0] / areas[0]
        return math.isfinite(unit) and unit > 0
    except (ArithmeticError, OverflowError):
        return False


def _same_address(record, row):
    return (bool(_place(record.get('province'), province=True))
            and _place(record.get('province'), province=True) == _place(row.get('province'), province=True)
            and bool(_ward(record.get('ward'))) and _ward(record.get('ward')) == _ward(row.get('ward'))
            and bool(_street(record.get('street'))) and _street(record.get('street')) == _street(row.get('street')))


def _projection(row):
    fields = ('reference_id', 'source_kind', 'source_url', 'document_number', 'source_clause',
              'effective_from', 'effective_to', 'price_vnd_per_m2', 'province', 'ward', 'street',
              'segment_from', 'segment_to', 'position_code', 'access_type', 'land_use',
              'terrain', 'road_surface', 'adverse_factors', 'alley_width_min_m', 'alley_width_max_m',
              'road_distance_min_m', 'road_distance_max_m', 'alley_turns_min', 'alley_turns_max')
    return {key: row.get(key) for key in fields}


def analyze_publication(record, snapshot, *, now=None):
    """Build an administrator dossier without making a publication decision."""
    from homenest.publication.price_review import review_publication_price
    moment = now or datetime.now(timezone.utc)
    original = dict(record)
    facts = dict(record)
    from homenest.national_price.national_price_agent import (build_national_assessment, review_micro_evidence,
                                      micro_evidence_fingerprint)
    _, verified = review_micro_evidence(record, snapshot.get('verified_micro_features'), now=moment)
    # Only server-managed evidence may override declarations. No geographic
    # shortcut, invented risk fact, or unmeasured alley discount is applied.
    for field in ('access_type', 'alley_width_m', 'alley_depth_m', 'terrain', 'road_surface'):
        if field in verified:
            facts[field] = verified[field]
    kind = _TYPES.get(_norm(record.get('type', record.get('property_type'))))
    transaction = {'ban': 'sale', 'sale': 'sale', 'sell': 'sale', 'cho thue': 'rent',
                   'rent': 'rent'}.get(_norm(record.get('status', record.get('transaction'))))
    price, area = _number(record.get('price', record.get('price_vnd'))), _number(record.get('area', record.get('area_m2')))
    unit = price / area if price is not None and area is not None else None
    invalid_core = not valid_core_listing(record)
    # These are arithmetic categories, not inferred access/terrain conditions.
    if kind == 'land' and transaction == 'sale':
        if not facts.get('price_scope'):
            facts['price_scope'] = 'land_only'
        if not facts.get('area_basis'):
            facts['area_basis'] = 'land'
        if facts.get('land_area_m2') is None:
            facts['land_area_m2'] = area
    else:
        if not facts.get('price_scope'):
            facts['price_scope'] = 'whole_property'
        if kind == 'apartment':
            if not facts.get('area_basis'):
                facts['area_basis'] = 'floor'
    report = review_publication_price(facts, snapshot['references'], snapshot['policy'], now=moment,
                                      government_is_advisory=True)
    report['record_fingerprint'] = listing_price_fingerprint(original)
    report.update(reference_revision=snapshot['revision'], checked_at=moment.isoformat(),
                  advisory_only=True, invalid_core_fields=bool(invalid_core))
    if unit is not None and math.isfinite(unit) and unit > 0:
        report['unit_price_vnd_m2'] = unit
        report['price_basis'] = {
            'area_basis': facts.get('area_basis'), 'area_m2': area,
            'price_period': 'total' if transaction == 'sale' else record.get('rental_period'),
            'transaction': transaction,
        }
    trusted = [row for row in snapshot['references'][:2000]
               if _trusted(row, moment) and _same_address(record, row)]
    government = [row for row in trusted if row.get('source_kind') == 'government_land']
    report['government_candidates'] = [_projection(row) for row in government[:100]]
    report['government_candidate_count'] = len(government)
    report['government_price_range'] = None
    if government:
        prices = [float(row['price_vnd_per_m2']) for row in government]
        report['government_price_range'] = {'min': min(prices), 'max': max(prices),
                                            'currency': 'VND', 'basis': 'land_m2'}
    from homenest.government_land.government_land_price import lookup_government_land
    report['government_price'] = lookup_government_land(original, snapshot, now=moment)
    verification = []
    if not government and report['government_price']['status'] != 'matched':
        verification.append('Chưa có dòng bảng giá đất Nhà nước đã xác minh, còn hiệu lực và khớp địa chỉ này. Admin cần bổ sung nguồn hoặc đối chiếu hồ sơ.')
    if report.get('benchmark') is None:
        verification.append('Chưa có đủ mẫu thị trường tương đồng đã xác minh để đánh giá giá chào; bảng giá đất Nhà nước không thay thế mẫu thị trường.')
    if record.get('access_type') not in {'frontage', 'alley'}:
        verification.append('Chưa xác minh lối vào, chiều rộng, chiều sâu và số lần rẽ trong hẻm; hệ thống không tự giả định nhà nằm mặt tiền.')
    if record.get('terrain') not in {'flat', 'slope', 'low_lying'}:
        verification.append('Chưa có bằng chứng về địa hình, ngập, sạt lở, tiếng ồn hoặc bất lợi khu vực; admin cần kiểm tra trước khi tư vấn người mua/thuê.')
    if kind != 'land' or transaction != 'sale':
        verification.append('Bảng giá đất Nhà nước chỉ tham khảo phần đất; cần mẫu thị trường cùng loại hình và kỳ giá để nhận xét giá nhà/căn hộ hoặc tiền thuê.')
    if transaction == 'rent' and record.get('rental_period') not in {'month', 'year', 'day'}:
        verification.append('Xác minh kỳ tính giá thuê (ngày, tháng hoặc năm).')
    description = _norm(record.get('description'))
    clues = [label for token, label in (('ngap', 'ngập'), ('sat lo', 'sạt lở'),
             ('hem', 'hẻm'), ('ngo', 'ngõ'), ('doc', 'độ dốc')) if re.search(r'\b' + token + r'\b', description)]
    if clues:
        verification.append('Mô tả người đăng có đề cập ' + ', '.join(clues) + '; đây là thông tin tự khai cần xác minh, chưa phải kết luận về vị trí.')
    if '/' in str(record.get('house_number', '')):
        verification.append('Số nhà có dấu phân nhánh; cần kiểm tra lối vào thực tế, không suy ra độ sâu hẻm từ số nhà.')
    decision = report.get('decision')
    recommendation = 'suitable' if decision == 'passed' else 'needs_attention' if decision == 'rejected' else 'insufficient_data'
    summary = {'suitable': 'Đơn giá phù hợp với nguồn đối chiếu hiện có; đề nghị admin kiểm tra nội dung và quyết định phê duyệt.',
               'needs_attention': 'Có điểm cần làm rõ về giá hoặc dữ liệu tin đăng; đề nghị admin kiểm tra trước khi quyết định.',
               'insufficient_data': 'Chưa đủ dữ kiện xác minh vị trí và mức giá áp dụng; đề nghị admin đối chiếu thêm trước khi phê duyệt.'}[recommendation]
    # Government prices are a separate administrative reference. They never
    # create a market outlier, accepted market range or publication price gate.
    report['market_price'] = {'status': 'available' if report.get('benchmark') else 'insufficient_data',
        'reference_price_per_m2': (report.get('benchmark') or {}).get('unit_price_vnd_m2'),
        'sample_count': (report.get('market_reference') or {}).get('sample_count', 0),
        'method': 'verified-independent-market-median-v1' if report.get('benchmark') else None}
    if invalid_core:
        recommendation = 'needs_attention'
        summary = 'Giá, diện tích hoặc loại tin không hợp lệ; cần yêu cầu người đăng sửa trước khi công khai.'
    benchmark = report.get('benchmark') or {}
    exact = isinstance(benchmark, dict) and _number(benchmark.get('unit_price_vnd_m2')) is not None
    gate_status = 'blocked' if invalid_core or (decision == 'rejected' and exact) else 'clear' if decision == 'passed' and exact else 'review'
    gate_reason = (
        'Giá hoặc diện tích chưa hợp lệ. Cần chỉnh sửa trước khi đăng.' if invalid_core else
        'Giá của bạn không hợp lý theo các nguồn đối chiếu phù hợp đã xác minh. Hãy điều chỉnh giá và gửi lại.'
        if gate_status == 'blocked' else
        'Đơn giá nằm trong ngưỡng đối chiếu; bài vẫn cần admin phê duyệt.' if gate_status == 'clear' else
        'Chưa đủ căn cứ đối chiếu chính xác. Bài được giữ để admin xác minh.'
    )
    gate = {'status': gate_status, 'reason': gate_reason,
            'tolerance_pct': snapshot['policy'].get('tolerance_pct', 20),
            'accepted_unit_price_range_vnd_m2': None,
            'price_period': (report.get('price_basis') or {}).get('price_period')}
    if exact:
        reference_price = float(benchmark['unit_price_vnd_m2'])
        tolerance = float(snapshot['policy'].get('tolerance_pct', 20)) / 100
        gate['accepted_unit_price_range_vnd_m2'] = {'min': max(0, reference_price * (1 - tolerance)),
                                                  'max': reference_price * (1 + tolerance)}
        deviation = benchmark.get('deviation_pct')
        if gate_status == 'blocked' and type(deviation) in (int, float) and math.isfinite(deviation):
            gate['reason'] += f' Chênh lệch {deviation:+.1f}%, ngưỡng website ±{tolerance * 100:g}%.'
    report.update(recommendation=recommendation, summary=summary, verification_needed=verification,
                  publication_gate=gate, review_schema_version=REVIEW_SCHEMA_VERSION,
                  advisory_only=gate_status != 'blocked',
                  evidence_quality={'level': 'matched' if exact else 'insufficient',
                      'market_sample_count': (report.get('market_reference') or {}).get('sample_count', 0),
                      'government_candidate_count': len(government), 'requires_location_verification': not exact})
    if gate_status == 'blocked':
        report['summary'] = gate['reason']
    # Second opinion from the live catalogue and the price model: flags only, never blocks.
    try:
        from homenest.portal.services.catalog import public_catalog
        from homenest.data.storage import load_properties
        from homenest.publication.market_check import market_check
        check = market_check(original, public_catalog(load_properties()))
    except Exception:  # the dossier must still be produced if the catalogue is busy
        check = {'status': 'skipped'}
    # Official land price table (activated, in force): street-level evidence for the reviewer.
    from homenest.government_land.street_evidence import street_land_evidence
    evidence = street_land_evidence(original, snapshot)
    report['government_evidence'] = evidence
    if evidence.get('status') == 'matched':
        verification[:] = [item for item in verification if not item.startswith('Chưa có dòng bảng giá đất Nhà nước')]
    if evidence.get('flags'):
        check = dict(check)
        check['flags'] = list(check.get('flags') or []) + evidence['flags']
        check['status'] = 'unusual'
    report['market_check'] = check
    if check.get('status') == 'unusual' and gate_status != 'blocked':
        report['recommendation'] = 'needs_attention'
        report['price_flag'] = 'unusual'
        report['summary'] = 'Giá chào khác thường so với thị trường: ' + ' '.join(check['flags'])
        verification.insert(0, 'Hỏi lại người đăng về giá: ' + ' '.join(check['flags']))
    report['message'] = report['summary']
    report['national_assessment'] = build_national_assessment(original, report, snapshot, now=moment)
    report['micro_evidence_fingerprint'] = micro_evidence_fingerprint(snapshot)
    report['fingerprint'] = hashlib.sha256(json.dumps({
        'engine_fingerprint': report['fingerprint'], 'record_fingerprint': report['record_fingerprint'],
        'schema_version': REVIEW_SCHEMA_VERSION, 'publication_gate': gate,
        'national_assessment': report['national_assessment']['fingerprint'],
        'government_price': report['government_price'],
        'micro_evidence_fingerprint': report['micro_evidence_fingerprint'],
    }, sort_keys=True, ensure_ascii=True, allow_nan=False).encode()).hexdigest()
    return report


def main():
    payload = json.load(sys.stdin)
    result = analyze_publication(payload['record'], payload['snapshot'])
    json.dump(result, sys.stdout, ensure_ascii=True, allow_nan=False)


if __name__ == '__main__':
    main()
