"""Real valuation adapters and intentionally small, immutable public snapshots."""
from collections.abc import Mapping
import logging
import math
import sqlite3
import unicodedata
from urllib.parse import urlsplit

from homenest.valuation.estimator import estimate
from homenest.valuation.prediction import validate_subject
from homenest.portal.repositories.store import PortalError, utc_now, encode
from homenest.portal.services.catalog import (active_demo_dataset_id, public_catalog,
                                               listing_payload)

logger = logging.getLogger(__name__)
INSUFFICIENT_MESSAGE = 'Hiện hệ thống chưa đủ dữ liệu để định giá chính xác bất động sản này. Vui lòng bổ sung thông tin hoặc thử lại sau.'
GOVERNMENT_MISSING_MESSAGE = 'Chưa có dữ liệu giá đất Nhà nước đã xác minh cho vị trí này.'


SUBJECT_FIELDS = frozenset(('listing_id location province ward street house_number type area status transaction '
    'rental_period latitude longitude title price bedrooms bathrooms floors frontage road_width legal '
    'direction project_hint description micro_features province_code ward_code apartment_number '
    'canonical_address address_catalog_version '
    'province_slug ward_slug district_slug district_mapping_status '
    'segment_from segment_to land_use government_context').split())
RESULT_FIELDS = frozenset(('status method price unit_price unit_price_vnd_m2 low high source generated_at '
    'sample_count candidate_count input_count skipped features_used unsupported_features limitations explanations '
    'confidence transaction price_period data_mode demo_dataset_id disclaimer comparison_level '
    'comparison_scope excluded').split())
RESULT_FIELDS = RESULT_FIELDS | {'artifact_sha256', 'feature_quality_score', 'prediction_range', 'provenance'}
SOURCE_FIELDS = frozenset('kind listing_id title name publisher observed_at retrieved_at effective_from '
    'micro_features_verified demo_dataset_id'.split())
DEMO_DISCLAIMER = 'DỮ LIỆU DEMO – KẾT QUẢ MÔ PHỎNG, KHÔNG PHẢI GIÁ THỊ TRƯỜNG THỰC TẾ.'


def normalize_subject(subject):
    """Same validation for independent input, saved inputs and both engines."""
    from homenest.valuation.micro_location_engine import TYPE_VALUES
    from homenest.listings.listing_address import (address_catalog_metadata, compose_address,
                                 resolve_province, resolve_ward)
    result = dict(subject)
    for field in SUBJECT_FIELDS - {'micro_features', 'government_context'}:
        if isinstance(result.get(field), str):
            result[field] = unicodedata.normalize('NFC', ' '.join(result[field].split()))
    if result.get('type') not in TYPE_VALUES:
        raise PortalError('Loại bất động sản chưa được hỗ trợ. Vui lòng chọn loại trong danh sách HomeNest.')
    try:
        area = float(result.get('area'))
        if isinstance(result.get('area'), bool) or not math.isfinite(area) or not 0 < area <= 1e9:
            raise ValueError
    except (TypeError, ValueError, OverflowError) as error:
        raise PortalError('Diện tích: cần là số dương hữu hạn, không vượt quá 1 tỷ m².') from error
    # Built property far above these sizes is almost surely a typo (an extra zero, or m² vs ha).
    built_limit = {'Căn hộ': 2_000, 'Nhà phố': 10_000, 'Biệt thự': 20_000}.get(result['type'])
    if built_limit and area > built_limit:
        raise PortalError(f'Diện tích {area:,.0f} m² vượt mức hợp lý cho {result["type"].lower()} '
                          f'(tối đa {built_limit:,} m²). Vui lòng kiểm tra lại diện tích.'.replace(',', '.'))
    result['area'] = area
    # Codes, when supplied, must agree with their names and with one another.
    province = resolve_province(result.get('province_code') or result.get('province'))
    ward = resolve_ward(province.code, result.get('ward_code') or result.get('ward')) if province else None
    if result.get('province_code') or result.get('ward_code'):
        if (not province or (result.get('ward_code') and not ward)
                or (result.get('province') and resolve_province(result['province']) != province)
                or (result.get('ward') and resolve_ward(province.code, result['ward']) != ward)):
            raise PortalError('Tỉnh/thành và phường/xã không khớp danh mục địa chỉ.')
    if province:
        result.update(province=province.name, province_code=province.code)
    if ward:
        result.update(ward=ward.name, ward_code=ward.code)
    if province and ward:
        canonical = compose_address(result)
        if result.get('canonical_address') and result['canonical_address'] != canonical:
            raise PortalError('Địa chỉ canonical không khớp tỉnh/thành và phường/xã đã chọn.')
        result.update(canonical_address=canonical,
                      address_catalog_version=address_catalog_metadata()['dataset_version'],
                      location=canonical)
    if not result.get('location') and result.get('province') and result.get('ward'):
        result['location'] = compose_address(result)
    if not result.get('location') and not (result.get('province') and result.get('ward')):
        raise PortalError('Vui lòng chọn tỉnh/thành và phường/xã hoặc nhập khu vực đối chiếu.')
    if result.get('transaction') and result.get('status') and (
            (result['transaction'] == 'rent') != (result['status'] == 'Cho thuê')):
        raise PortalError('Nhu cầu và trạng thái giao dịch không khớp nhau.')
    if result.get('status') in {'Bán', 'Cho thuê'} and not result.get('transaction'):
        result['transaction'] = 'rent' if result['status'] == 'Cho thuê' else 'sale'
    return result


def government_reference(subject):
    """An optional administrative quote; never feed it to a market estimator."""
    from homenest.government_land.government_land_price import lookup_government_land
    from homenest.publication.reference_store import PublicationReferenceStore
    record = {**subject, **{key: value for key, value in (subject.get('micro_features') or {}).items()
                           if key in {'access_type', 'alley_width_m', 'alley_depth_m', 'road_surface'}}}
    try:
        quote = lookup_government_land(record, PublicationReferenceStore().snapshot(context=record),
                                       require_asking_price=False)
        allowed = {'status', 'price_per_m2', 'land_type', 'land_position', 'legal_document', 'source_url',
                   'effective_date', 'effective_to', 'source_page', 'explanation', 'limitations',
                   'location_verification', 'validity_checked_at', 'document_version'}
        result = {key: value for key, value in quote.items() if key in allowed}
        if quote.get('status') != 'matched':
            result.update(price_per_m2=None, message=GOVERNMENT_MISSING_MESSAGE)
        return result
    except (OSError, sqlite3.Error, ValueError, RuntimeError):
        logger.exception('Optional government land lookup unavailable')
        return {'status': 'unavailable', 'price_per_m2': None, 'message': GOVERNMENT_MISSING_MESSAGE}


def checked_result(result, area):
    """No invalid engine result or uncalibrated model interval reaches a snapshot."""
    if not isinstance(result, Mapping):
        raise PortalError(INSUFFICIENT_MESSAGE, 503)
    result = dict(result)
    result.setdefault('generated_at', utc_now())
    if result.get('status') == 'insufficient_data':
        result.update(price=None, unit_price=None, unit_price_vnd_m2=None, low=None, high=None)
        result['explanations'] = [INSUFFICIENT_MESSAGE, *(result.get('explanations') or [])]
        return result
    unit = result.get('unit_price_vnd_m2', result.get('unit_price'))
    price = result.get('price')
    def positive(value):
        try:
            return type(value) in (int, float) and math.isfinite(value) and value > 0
        except OverflowError:
            return False
    if not positive(price) or not positive(unit) or not math.isclose(price / area, unit, rel_tol=1e-6):
        raise PortalError(INSUFFICIENT_MESSAGE, 503)
    low, high = result.get('low'), result.get('high')
    # These bounds are sample extrema, never model confidence bounds. A single
    # sample or a model prediction alone cannot support an expected price range.
    if (result.get('status') == 'validated_model' or len(result.get('samples') or []) < 2
            or not positive(low) or not positive(high) or low > high):
        result.update(low=None, high=None)
    return result


def safe_source(source):
    if not isinstance(source, Mapping):
        return {}
    result = {key: value for key, value in source.items() if key in SOURCE_FIELDS}
    url = source.get('url')
    if isinstance(url, str):
        parts = urlsplit(url)
        if parts.scheme in {'http', 'https'} and parts.hostname and not parts.username and not parts.password:
            result['url'] = url
    return result


def safe_result(result):
    cleaned = {key: value for key, value in result.items() if key in RESULT_FIELDS}
    samples = result.get('samples') or []
    sample_fields = {'id', 'title', 'type', 'status', 'transaction', 'rental_period', 'price', 'area',
                     'location', 'created_at', 'updated_at'}
    cleaned['samples'] = [{**{key: value for key, value in listing_payload(row).items() if key in sample_fields},
                            **{key: row[key] for key in
                               ('transaction', 'unit_price', 'unit_price_vnd_m2', 'observed_at') if key in row}}
        for row in samples[:100] if isinstance(row, dict)]
    cleaned['sample_count'] = result.get('sample_count', len(samples))
    excluded = result.get('excluded')
    if isinstance(excluded, Mapping):
        cleaned['excluded'] = {key: value for key, value in excluded.items()
                               if isinstance(key, str) and type(value) is int and value >= 0}
    cleaned['sources'] = [safe_source(row) for row in result.get('sources', []) if isinstance(row, dict)]
    cleaned['features'] = {key: {'value': row.get('value'), 'status': row.get('status'),
        'source': safe_source(row.get('source'))} for key, row in result.get('features', {}).items() if isinstance(row, dict)}
    model = result.get('model') or {}
    if isinstance(model, dict):
        cleaned['model'] = {key: model[key] for key in ('used', 'available', 'reason') if key in model}
        if model.get('used') is True and model.get('model_version'):
            cleaned['model']['model_version'] = model['model_version']
    if cleaned.get('status') == 'insufficient_data':
        for field in ('price', 'unit_price', 'unit_price_vnd_m2', 'low', 'high'):
            cleaned[field] = None
    return cleaned


def create_snapshot(request, principal, records, micro_callback):
    subject = dict(request.subject)
    if 'district_mapping_status' in subject:
        raise PortalError('Trạng thái xác minh địa giới cũ chỉ được đọc từ dữ liệu quản lý trên server.')
    try:
        serialized = encode(subject)
    except (TypeError, ValueError, RecursionError) as error:
        raise PortalError('Thông tin tài sản phải có dữ liệu và số hữu hạn hợp lệ.') from error
    if set(subject) - SUBJECT_FIELDS or len(serialized) > 20000:
        raise PortalError('Thông tin tài sản chứa trường không được hỗ trợ hoặc quá dài.')
    demo_dataset_id = active_demo_dataset_id()
    catalog = public_catalog(records)
    listing_created_at = None
    if subject.get('listing_id') is not None:
        if type(subject['listing_id']) is not int:
            raise PortalError('Mã tin phải là số nguyên dương.')
        record = next((row for row in catalog if row.get('id') == subject['listing_id']), None)
        if record is None:
            raise PortalError('Không tìm thấy tin công khai để định giá.', 404)
        from homenest.listings.listing_address import is_current_address_record
        if not is_current_address_record(record):
            raise PortalError('Tin này chưa xác minh địa chỉ hành chính mới. Hãy cập nhật địa chỉ trước khi định giá.')
        # Canonical listing facts cannot be overridden by forged requests.
        subject = {**subject, **{key: value for key, value in record.items() if key in SUBJECT_FIELDS and key != 'micro_features'}}
        subject['micro_features'] = dict(record.get('micro_features') or {})
        listing_created_at = record.get('created_at')
    subject = normalize_subject(subject)
    for field in ('location', 'province', 'ward', 'street', 'house_number', 'type', 'title', 'description', 'status', 'transaction', 'rental_period', 'legal', 'direction', 'project_hint', 'province_code', 'ward_code', 'apartment_number', 'segment_from', 'segment_to', 'land_use'):
        if field in subject and subject[field] is not None and not isinstance(subject[field], str):
            raise PortalError('Thông tin địa chỉ, loại tài sản và mô tả cần là văn bản.')
    if subject.get('status') not in (None, 'Bán', 'Cho thuê') or subject.get('transaction') not in (None, 'sale', 'rent'):
        raise PortalError('Nhu cầu tài sản cần là mua bán hoặc cho thuê hợp lệ.')
    if subject.get('rental_period') not in (None, 'month', 'day', 'year'):
        raise PortalError('Kỳ thuê cần là tháng, ngày hoặc năm.')
    if subject.get('price') is not None:
        from homenest.portal.services.catalog import number
        asking = number(subject['price'])
        if type(subject['price']) not in (int, float) or asking is None or asking > 1e16:
            raise PortalError('Giá chào cần là số không âm hợp lệ.')
    from homenest.government_land.government_land_price import validate_government_context
    try:
        if 'government_context' in subject:
            subject['government_context'] = validate_government_context(subject['government_context'])
    except ValueError as error:
        raise PortalError(str(error)) from error
    if 'micro_features' in subject:
        from homenest.valuation.micro_location_engine import normalize_micro_features
        try:
            subject = {**subject, 'micro_features': normalize_micro_features(subject['micro_features'])}
        except ValueError as error:
            raise PortalError(str(error)) from error
    if request.mode == 'ml':
        if demo_dataset_id:
            raise PortalError('Kho demo chỉ dùng phương pháp mô phỏng; không gửi dữ liệu demo vào model thực.')
        from homenest.data.gateway import gateway, provenance
        from homenest.valuation.ml.gateway import ModelInputError
        from homenest.valuation.ml.client import MLPredictionAPIError
        try:
            result = gateway.predict(subject)
        except ModelInputError as error:
            raise PortalError(str(error), 422) from error
        except MLPredictionAPIError as error:
            raise PortalError(str(error), 503) from error
        result['provenance'] = provenance(record if subject.get('listing_id') else subject)
    elif request.mode == 'basic':
        if subject.get('status') == 'Cho thuê' or subject.get('transaction') == 'rent':
            raise PortalError('Định giá trung vị cơ bản chỉ hỗ trợ mua bán. Chọn định giá vi mô cho tài sản cho thuê.')
        if errors := validate_subject(subject):
            raise PortalError('; '.join(errors.values()))
        result = estimate([row for row in catalog if row.get('id') != subject.get('listing_id')],
                          subject['location'], subject['type'], subject['area'])
        result.update(method='comparable-median-v1', status='ok' if result['samples'] else 'insufficient_data',
            source='Danh mục tin chào bán demo HomeNest' if demo_dataset_id else 'Danh mục tin chào bán công khai HomeNest',
            generated_at=utc_now(),
            features_used=['location', 'type', 'area'],
            unsupported_features=[key for key, value in (subject.get('micro_features') or {}).items() if value is not None],
            limitations=['Trung vị giá chào của tin tương đồng; không phải giá giao dịch hoặc chứng thư thẩm định.',
                         'Khoảng giá mẫu không phải khoảng tin cậy đã hiệu chỉnh.'])
        result['sources'] = [{'kind': 'catalog_asking_price', 'listing_id': row.get('id'),
                              'observed_at': row.get('updated_at') or row.get('created_at'),
                              **({'demo_dataset_id': demo_dataset_id} if demo_dataset_id else {})}
                             for row in result['samples'][:100]]
        if demo_dataset_id:
            result.update(data_mode='demo', demo_dataset_id=demo_dataset_id, disclaimer=DEMO_DISCLAIMER)
    else:
        micro_fields = {'listing_id', 'location', 'province', 'ward', 'street', 'house_number', 'type', 'area',
                        'status', 'transaction', 'rental_period', 'latitude', 'longitude', 'micro_features',
                        'province_code', 'ward_code'}
        try:
            result = micro_callback({key: value for key, value in subject.items() if key in micro_fields}, principal)
        except (OSError, RuntimeError) as error:
            logger.exception('Valuation engine unavailable')
            raise PortalError(INSUFFICIENT_MESSAGE, 503) from error
    result = checked_result(result, subject['area'])
    if demo_dataset_id:
        result.update(data_mode='demo', demo_dataset_id=demo_dataset_id, disclaimer=DEMO_DISCLAIMER)
    else:
        result.setdefault('data_mode', 'real')
    government = ({'status': 'not_available_in_demo', 'price_per_m2': None,
                   'message': 'Tra cứu dữ liệu Nhà nước bị tắt trong kho demo cô lập.'}
                  if demo_dataset_id else government_reference(subject))
    return {'mode': request.mode, 'subject': subject, 'result': safe_result(result),
            'government_land': government, 'schema_version': 1,
            'listing_created_at': listing_created_at,
            'training_allowed': False,
            'data_mode': 'demo' if demo_dataset_id else 'real',
            'demo_mode': demo_dataset_id is not None,
            'demo_dataset_id': demo_dataset_id,
            'demo_disclaimer': DEMO_DISCLAIMER if demo_dataset_id else None}
