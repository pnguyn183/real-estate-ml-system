"""Explainable national price-review dossiers built only from server evidence.

This agent makes a review recommendation, never a publication decision. A
province with a few imported rows is not presented as nationwide coverage.
Search snippets, nearby coordinates and model-generated prices are not sources.
"""

from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
import hashlib
import json
from functools import lru_cache

from homenest.paths import PROJECT_ROOT
from homenest.listings.listing_address import province_options, resolve_province
from homenest.valuation.micro_location_engine import FEATURE_SPECS, normalize_micro_features
from homenest.listings.publication_price_review import _trusted, _norm, _TYPES


AGENT_VERSION = 2
OFFICIAL_DOCUMENTS = {
    '01': {
        'title': 'Nghị quyết 52/2025/NQ-HĐND – bảng giá đất Hà Nội từ 01/01/2026',
        'url': 'https://vanban.hanoi.gov.vn/chi-tiet-van-ban/ve-viec-quy-dinh-ve-bang-gia-dat-lan-dau-de-cong-bo-va-ap-dung-tu-ngay-01-thang-01-nam-2026-tren-di-228293',
    },
    '79': {
        'title': 'Nghị quyết 87/2025/NQ-HĐND – bảng giá đất TP.HCM từ 01/01/2026',
        'url': 'https://www.congbao.hochiminhcity.gov.vn/cong-bao/van-ban/nghi-quyet/so/87-2025-nq-hdnd/ngay/26-12-2025/48983?cbid=48994',
    },
}


def _now(value):
    result = value if value is not None else datetime.now(timezone.utc)
    if not isinstance(result, datetime) or result.tzinfo is None:
        raise ValueError('Thời điểm đánh giá cần có múi giờ.')
    return result.astimezone(timezone.utc)


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True,
                                    allow_nan=False).encode()).hexdigest()


def micro_evidence_fingerprint(snapshot):
    return _digest({'features': snapshot.get('verified_micro_features', {}),
                    'status': snapshot.get('micro_evidence_status', 'missing')})


@lru_cache(maxsize=1)
def national_source_manifest():
    """Document metadata is discovery context, never trusted numeric evidence."""
    from homenest.listings.publication_reference_store import verified_source_url
    path = PROJECT_ROOT / 'assets/data/national_price_sources.json'
    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
        rows = raw['provinces']
        if (raw.get('metadata_only') is not True or raw.get('price_rows_imported') != 0
                or len(rows) != len(province_options())
                or {row['province_code'] for row in rows} != {unit.code for unit in province_options()}):
            raise ValueError('Invalid discovery manifest')
        result = {}
        for row in rows:
            source_url = row.get('official_document_url')
            if source_url:
                source_url = verified_source_url(source_url, government=True)
            result[row['province_code']] = {
                'status': row['status'] if row['status'] in {'metadata_verified', 'metadata_conflict', 'missing'} else 'missing',
                'document_number': row.get('document_number'), 'url': source_url,
                'effective_from': row.get('effective_from'), 'checked_on': row.get('checked_on'),
                'current_applicability_verified': False, 'price_rows_imported': 0,
            }
        return result
    except (OSError, KeyError, TypeError, ValueError):
        return {}


def current_reference(row, policy, *, now):
    """Expiry and market freshness are separate checks, both required."""
    if not _trusted(row, now):
        return False
    if row.get('source_kind') == 'market':
        try:
            observed = datetime.fromisoformat(row.get('observed_at', '').replace('Z', '+00:00'))
            return (observed.tzinfo is not None and now - timedelta(
                days=policy.get('market_max_age_days', 90)) <= observed <= now)
        except (ValueError, TypeError, OverflowError):
            return False
    return True


def national_coverage(references, policy=None, *, now=None, government=None):
    """Count actual usable rows per official province, never invent coverage %."""
    moment, policy = _now(now), policy or {}
    discovery = national_source_manifest()
    buckets = {unit.code: {'province_code': unit.code, 'province': unit.name,
               'government_rows': 0, 'market_rows': 0, 'unusable_rows': 0,
               'source_metadata': discovery.get(unit.code, {'status': 'missing'}),
               '_wards': set(), '_streets': set(), 'official_document': OFFICIAL_DOCUMENTS.get(unit.code)}
               for unit in province_options()}
    unknown = 0
    for row in references:
        if not isinstance(row, Mapping):
            unknown += 1
            continue
        province = resolve_province(row.get('province'))
        if province is None:
            unknown += 1
            continue
        bucket = buckets[province.code]
        if current_reference(row, policy, now=moment):
            bucket['government_rows' if row['source_kind'] == 'government_land' else 'market_rows'] += 1
            bucket['_wards'].add(_norm(row.get('ward')))
            bucket['_streets'].add((_norm(row.get('ward')), _norm(row.get('street'))))
        else:
            bucket['unusable_rows'] += 1
    government = government or {}
    documents = {row['id'] for row in government.get('documents', []) if row.get('usable') is True}
    versioned_count = 0
    for row in government.get('rows', []):
        if row.get('document_id') not in documents or row.get('province_code') not in buckets:
            continue
        bucket = buckets[row['province_code']]
        bucket['government_rows'] += 1
        bucket['_wards'].add(_norm(row.get('ward')))
        bucket['_streets'].add((_norm(row.get('ward')), _norm(row.get('street'))))
        versioned_count += 1
    rows = []
    for bucket in buckets.values():
        rows.append({**{key: value for key, value in bucket.items() if not key.startswith('_')},
                     'wards_with_rows': len(bucket['_wards']), 'streets_with_rows': len(bucket['_streets']),
                     'status': 'partial' if bucket['government_rows'] + bucket['market_rows'] else 'missing'})
    return {'generated_at': moment.isoformat(), 'provinces': rows, 'province_count': len(rows),
            'provinces_with_evidence': sum(row['status'] == 'partial' for row in rows),
            'government_rows': sum(row['government_rows'] for row in rows),
            'market_rows': sum(row['market_rows'] for row in rows), 'unresolved_rows': unknown,
            'versioned_government_rows': versioned_count,
            'government_snapshot_truncated': bool(government.get('truncated')),
            'source_discovery': {'metadata_verified': sum(row.get('status') == 'metadata_verified' for row in discovery.values()),
                                 'metadata_conflict': sum(row.get('status') == 'metadata_conflict' for row in discovery.values()),
                                 'metadata_only': True, 'price_rows_imported': 0},
            'nationwide_complete': False,
            'limitations': ['Có dữ liệu tại một tỉnh không có nghĩa đã bao phủ mọi đường, vị trí hay loại hình.',
                            'Liên kết văn bản là điểm tra cứu; chưa nhập và xác minh từng dòng thì chưa có giá sử dụng.',
                            'Bảng giá đất tham khảo phần đất; nhà, căn hộ và tiền thuê cần nguồn thị trường phù hợp.']}


def review_micro_evidence(record, evidence, *, now=None):
    """Evidence must originate from a fingerprint-bound server snapshot."""
    moment = _now(now)
    evidence = evidence if isinstance(evidence, Mapping) else {}
    declared = record.get('micro_features')
    declared = declared if isinstance(declared, Mapping) else {}
    observations, verified = {}, {}
    for field, spec in FEATURE_SPECS.items():
        value = declared.get(field, record.get(field))
        try:
            value = normalize_micro_features({field: value}).get(field)
        except ValueError:
            value = None
        entry = evidence.get(field)
        entry = entry if isinstance(entry, Mapping) else {}
        valid = False
        try:
            stamp = datetime.fromisoformat(entry.get('verified_at', '').replace('Z', '+00:00'))
            source = entry.get('source')
            observed = datetime.fromisoformat((source.get('observed_at', '') if isinstance(source, Mapping) else '').replace('Z', '+00:00'))
            valid = (entry.get('provenance') == 'verified'
                     and isinstance(entry.get('verified_by'), str) and bool(entry['verified_by'].strip())
                     and stamp.tzinfo is not None and stamp <= moment and isinstance(source, Mapping)
                     and observed.tzinfo is not None and observed <= stamp
                     and isinstance(source.get('kind'), str)
                     and source.get('kind') in {'field_inspection', 'public_record', 'listing_document', 'other'}
                     and all(isinstance(source.get(key), str) and source[key].strip()
                             for key in ('title', 'reference')))
            if valid:
                value = normalize_micro_features({field: entry.get('value')}).get(field)
                valid = value is not None
        except (ValueError, TypeError, AttributeError, OverflowError):
            valid = False
        if valid:
            verified[field] = value
        observations[field] = {'label': spec['label'], 'value': value,
            'status': 'verified' if valid else 'declared' if value is not None else 'missing',
            'source': dict(entry['source']) if valid else None,
            'verified_at': entry.get('verified_at') if valid else None}
    return observations, verified


def _unsupported_micro_conditions(verified):
    """The legacy price cohort does not encode these verified conditions.

    Matching a source's street/land category is not evidence for an unmodelled
    access restriction, risk level, amenity distance or apartment attribute.
    No monetary adjustment is invented to bridge that evidence gap.
    """
    supported = {'access_type', 'alley_width_m', 'alley_depth_m', 'terrain', 'road_surface'}
    baseline_conditions = {'car_access', 'flood_risk', 'noise_level'}
    unsupported = {key for key in verified if key not in supported | baseline_conditions}
    if verified.get('car_access') is False:
        unsupported.add('car_access')
    if verified.get('flood_risk') in {'medium', 'high'}:
        unsupported.add('flood_risk')
    if verified.get('noise_level') in {'moderate', 'noisy'}:
        unsupported.add('noise_level')
    return sorted(unsupported)


def build_national_assessment(record, report, snapshot, *, now=None):
    """Produce a concise verdict plus an inspectable, reproducible evidence trail."""
    moment = _now(now)
    observations, verified = review_micro_evidence(record, snapshot.get('verified_micro_features'), now=moment)
    kind = _TYPES.get(_norm(record.get('type', record.get('property_type'))))
    critical = (['project_id', 'building_id', 'floor', 'view', 'noise_level', 'furnishing']
                if kind == 'apartment' else ['access_type', 'car_access', 'flood_risk', 'terrain'])
    if verified.get('access_type', record.get('access_type')) == 'alley':
        critical += ['alley_width_m', 'alley_depth_m']
    missing = [field for field in critical if observations[field]['status'] != 'verified']
    reference_rows = [row for row in snapshot.get('references', [])
                      if current_reference(row, snapshot.get('policy', {}), now=moment)]
    gate = report.get('publication_gate') or {}
    benchmark = report.get('benchmark') or {}
    government = [row for row in reference_rows if row.get('source_kind') == 'government_land']
    government_quote = report.get('government_price') or {}
    government_match = government_quote.get('status') == 'matched'
    market = report.get('market_reference') or {}
    exact = bool(benchmark.get('unit_price_vnd_m2'))
    blocked = gate.get('status') == 'blocked' or report.get('invalid_core_fields') is True
    # Legacy market references do not carry project/building/floor/view cohorts.
    # Complete subject evidence alone cannot establish apartment comparability.
    apartment_cohort_unsupported = kind == 'apartment'
    unsupported = _unsupported_micro_conditions(verified)
    needs_verification = bool(missing or not exact or apartment_cohort_unsupported or unsupported)
    action = 'request_changes' if blocked else 'verify_before_decision' if needs_verification else 'consider_approval'
    confidence = 'insufficient' if not exact else 'limited' if needs_verification else 'supported'
    headline = {
        'request_changes': 'Đề nghị yêu cầu chỉnh sửa trước khi công khai',
        'verify_before_decision': 'Đề nghị xác minh bổ sung trước khi duyệt',
        'consider_approval': 'Có căn cứ để admin cân nhắc phê duyệt',
    }[action]
    findings = []
    if blocked:
        findings.append({'severity': 'high', 'code': 'price_gate', 'text': gate.get('reason') or report.get('summary')})
    if not exact:
        findings.append({'severity': 'warning', 'code': 'no_exact_benchmark',
                         'text': 'Chưa có mức giá khớp đầy đủ loại hình, đơn vị, kỳ giá và điều kiện vị trí.'})
    if missing:
        findings.append({'severity': 'warning', 'code': 'unverified_micro_location',
                         'text': 'Cần xác minh: ' + ', '.join(FEATURE_SPECS[field]['label'] for field in missing) + '.'})
    if apartment_cohort_unsupported:
        findings.append({'severity': 'warning', 'code': 'apartment_cohort_unavailable',
                         'text': 'Nguồn đối chiếu giá đăng tin chưa phân nhóm dự án/tòa/tầng/view. Cần kiểm tra mẫu căn hộ phù hợp trước khi duyệt.'})
    if unsupported:
        findings.append({'severity': 'warning', 'code': 'unsupported_verified_micro_conditions',
                         'text': 'Đã có bằng chứng về ' + ', '.join(FEATURE_SPECS[field]['label'] for field in unsupported)
                                 + ', nhưng nguồn giá chưa đối chiếu cùng các điều kiện này. Cần admin xác minh mẫu phù hợp; chưa áp hệ số điều chỉnh giá.'})
    if snapshot.get('micro_evidence_status') == 'unavailable':
        findings.append({'severity': 'warning', 'code': 'evidence_store_unavailable',
                         'text': 'Chưa đọc được kho bằng chứng vị trí. Không coi thuộc tính tự khai là đã xác minh.'})
    if len(snapshot.get('references', [])) > 2000:
        findings.append({'severity': 'warning', 'code': 'reference_limit',
                         'text': 'Vượt giới hạn 2.000 dòng tại địa chỉ; cần thu hẹp hoặc xử lý nguồn trùng trước khi duyệt.'})
        confidence = 'insufficient'
        if not blocked:
            action, headline = 'verify_before_decision', 'Cần kiểm tra tập nguồn bị giới hạn'
    steps = list(dict.fromkeys([str(item) for item in report.get('verification_needed', []) if isinstance(item, str)]))
    if action == 'request_changes':
        steps.insert(0, 'Yêu cầu sửa giá/thông tin hoặc cập nhật nguồn đối chiếu đúng; sau đó chạy lại Agent.')
    if missing:
        steps.insert(0, 'Bổ sung bằng chứng vị trí ở mục Xác minh dữ kiện ngay dưới hồ sơ; chạy lại Agent sau khi lưu.')
    if unsupported:
        steps.append('Đối chiếu thêm nguồn giá có cùng điều kiện đã xác minh về tiếp cận, rủi ro, tiện ích hoặc đặc điểm căn hộ.')
    if not government and not government_match:
        steps.append('Nhập bảng giá đất của đúng địa phương từ văn bản chính thức còn hiệu lực, giữ nguyên đơn vị và điều kiện vị trí.')
    if kind != 'land':
        steps.append('Bổ sung giá chào/giao dịch có quyền sử dụng, đúng loại hình; không lấy giá đất thay giá nhà hay tiền thuê.')
    result = {'agent': 'HomeNest National Price Review', 'version': AGENT_VERSION,
              'recommended_action': action, 'headline': headline, 'confidence': confidence,
              'auto_publish': False, 'requires_admin_decision': True,
              'price_assessment': {'listing_unit_price_vnd_m2': report.get('unit_price_vnd_m2'),
                  'benchmark': benchmark or None, 'accepted_range': gate.get('accepted_unit_price_range_vnd_m2'),
                  'price_period': (report.get('price_basis') or {}).get('price_period')},
              'evidence': {'government_rows_at_address': len(government) + int(government_match),
                  'government_lookup_status': government_quote.get('status', 'insufficient_data'),
                  'independent_market_samples': market.get('sample_count', 0),
                  'reference_revision': snapshot.get('revision'), 'verified_micro_fields': sorted(verified),
                  'missing_verified_fields': missing, 'unsupported_verified_fields': unsupported,
                  'micro_evidence_status': snapshot.get('micro_evidence_status', 'missing')},
              'micro_location': observations, 'findings': findings, 'next_steps': steps[:15],
              'scope': {'province': record.get('province'), 'ward': record.get('ward'), 'street': record.get('street'),
                        'coverage': 'address_only', 'nationwide_complete': False},
              'limitations': ['Đây là đề xuất rà soát, không phải chứng thư thẩm định giá hay xác nhận pháp lý.',
                  'Không suy hẻm/ngập từ tọa độ; không áp hệ số tăng giảm cố định khi thiếu bằng chứng.',
                  'Không khẳng định đã đọc toàn bộ giá nhà đất Việt Nam; chỉ tính từ dữ liệu xác minh đã nhập.',
                  'Chưa có model vi mô được kiểm định; không tạo điểm chính xác % hoặc đóng góp tiền giả định.']}
    result['fingerprint'] = _digest(result)
    return result
