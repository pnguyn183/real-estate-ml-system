"""Valuation, model status, micro-location and national price-review endpoints."""

import math
import os
import sqlite3
from datetime import datetime, timezone
from typing import Annotated, Any
from fastapi import Depends, HTTPException
from homenest.valuation.estimator import estimate
from homenest.valuation.prediction import estimate_batch, validate_subject
from homenest.valuation.micro_location_engine import (
    compare_micro_locations,
    location_feature_catalog,
    validate_micro_subject,
    value_micro_location)
from homenest.valuation.micro_location_store import MicroLocationStore, property_fingerprint
from homenest.publication.visibility import public_listings
from homenest.portal.services.catalog import (
    public_catalog,
    listing_payload,
    real_listing,
    active_demo_dataset_id)
from homenest.data.storage import DataStoreError, load_properties
from homenest.data.gateway import load_properties
from fastapi import APIRouter
from homenest.api.deps import current_principal, require_roles, actor_id
from homenest.api.models import (
    BatchRequest,
    MicroLocationValuationRequest,
    MicroLocationCompareRequest,
    MicroLocationEvidenceRequest,
    PriceReviewRecheckRequest,
    NationalPriceImportRequest)


router = APIRouter()


def is_comparable_listing(property_):
    from homenest.publication.visibility import is_public_listing
    if (not is_public_listing(property_) or not real_listing(property_) or property_.get('status') != 'Bán'
            or not str(property_.get('location', '')).strip()
            or not str(property_.get('type', '')).strip()):
        return False
    try:
        price = float(property_['price'])
        area = float(property_['area'])
    except (KeyError, TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(price) and math.isfinite(area) and price > 0 and area > 0



@router.get('/api/v1/model')
def model_info(principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Manager')
    return {
        'name': 'Comparable listing median',
        'version': 'comparable-median-v1',
        'type': 'deterministic-estimator',
        'ready': True,
        'features_used': ['location', 'property_type', 'area'],
        'limitations': [
            'Uses asking prices from the HomeNest catalog, not confirmed transactions.',
            'Additional property attributes are not used to adjust the estimate.',
            'The sample range is not a calibrated confidence interval.',
        ],
    }


@router.post('/api/v1/valuations')
def valuation(subject: dict[str, Any],
              principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'User', 'Manager')
    if errors := validate_subject(subject):
        raise HTTPException(422, detail=errors)
    result = estimate(public_catalog(load_properties(), require_id=False), subject['location'], subject['type'], float(subject['area']))
    result['samples'] = [{**listing_payload(row), 'unit_price': row['unit_price']} for row in result['samples']]
    demo_dataset_id = active_demo_dataset_id()
    return {**result, 'method': 'comparable-median-v1', 'source': 'HomeNest listing catalog',
            'generated_at': datetime.now(timezone.utc).isoformat(),
            'status': 'ok' if result['samples'] else 'insufficient_data',
            'data_mode': 'demo' if demo_dataset_id else 'real',
            'demo_dataset_id': demo_dataset_id,
            'demo': demo_dataset_id is not None,
            'disclaimer': ('DỮ LIỆU DEMO – KẾT QUẢ MÔ PHỎNG, KHÔNG PHẢI GIÁ THỊ TRƯỜNG THỰC TẾ.'
                           if demo_dataset_id else None)}


def _micro_location_context():
    demo_dataset_id = active_demo_dataset_id()
    properties = public_listings(load_properties())
    if demo_dataset_id:
        properties = [row for row in properties
                      if row.get('demo_dataset_id') == demo_dataset_id
                      and row.get('is_synthetic') is True
                      and row.get('source_type') == 'synthetic']

        def enrich(record):
            return {key: value for key, value in record.items() if key != 'micro_location_evidence'}
    else:
        evidence = MicroLocationStore().verified_feature_snapshot()

        def enrich(record):
            identifier = record.get('id')
            entry = evidence.get(str(identifier), {}) if type(identifier) is int and identifier > 0 else {}
            stored = entry.get('features', {}) if (
                entry and entry.get('record_fingerprint') == property_fingerprint(record)
            ) else {}
            return {**record, 'micro_location_evidence': stored}
    return properties, enrich, demo_dataset_id


def _resolve_micro_subject(payload, properties, enrich, demo_dataset_id=None):
    subject = dict(payload)
    listing_id = subject.get('listing_id')
    if listing_id is not None:
        if type(listing_id) is not int or listing_id <= 0:
            raise ValueError('Mã tin đăng cần là số nguyên dương.')
        record = next((item for item in properties
                       if type(item.get('id')) is int and item['id'] == listing_id), None)
        if (record is None or
                (demo_dataset_id is None and not real_listing(record)) or
                (demo_dataset_id is not None and (
                    record.get('demo_dataset_id') != demo_dataset_id
                    or record.get('is_synthetic') is not True
                    or record.get('source_type') != 'synthetic'
                ))):
            raise HTTPException(404, 'Không tìm thấy tin đăng công khai để định giá.')
        server_record = enrich(record)
        canonical = {
            field: record.get(field)
            for field in ('location', 'province', 'ward', 'street', 'house_number',
                          'type', 'area', 'status', 'rental_period', 'latitude', 'longitude')
        }
        subject = {**subject, **canonical, '_server_record': server_record}
        if record.get('demo_dataset_id'):
            subject['micro_features'] = dict(record.get('micro_features') or {})
    return validate_micro_subject(subject, allow_server_record=True)


@router.get('/api/v1/valuation/location-features')
def micro_location_features(principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'User', 'Manager')
    return location_feature_catalog()


@router.post('/api/v1/valuation/micro-location')
def micro_location_valuation(request: MicroLocationValuationRequest,
                             principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'User', 'Manager')
    properties, enrich, demo_dataset_id = _micro_location_context()
    try:
        subject = _resolve_micro_subject(request.subject, properties, enrich, demo_dataset_id)
        if (demo_dataset_id is None
                and os.environ.get('HOMENEST_GRAPH_CANDIDATES_ENABLED', '').casefold() == 'true'):
            from homenest.graph.relationship_graph import preselect_valuation_candidates
            properties = preselect_valuation_candidates(subject, properties)
        result = value_micro_location(subject, properties, verified_enricher=enrich,
                                      demo_dataset_id=demo_dataset_id)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return {**result, 'generated_at': datetime.now(timezone.utc).isoformat(),
            'demo': demo_dataset_id is not None,
            'disclaimer': ('DỮ LIỆU DEMO – KẾT QUẢ MÔ PHỎNG, KHÔNG PHẢI GIÁ THỊ TRƯỜNG THỰC TẾ.'
                           if demo_dataset_id else None)}


@router.post('/api/v1/valuation/compare')
def micro_location_compare(request: MicroLocationCompareRequest,
                           principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'User', 'Manager')
    if request.left.listing_id == request.right.listing_id:
        raise HTTPException(422, 'Chọn hai tin đăng khác nhau để so sánh.')
    properties, enrich, demo_dataset_id = _micro_location_context()
    try:
        left = _resolve_micro_subject(request.left.model_dump(), properties, enrich, demo_dataset_id)
        right = _resolve_micro_subject(request.right.model_dump(), properties, enrich, demo_dataset_id)
        result = compare_micro_locations(left, right, properties, verified_enricher=enrich,
                                         demo_dataset_id=demo_dataset_id)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return {**result, 'generated_at': datetime.now(timezone.utc).isoformat(),
            'demo': demo_dataset_id is not None,
            'disclaimer': ('DỮ LIỆU DEMO – KẾT QUẢ MÔ PHỎNG, KHÔNG PHẢI GIÁ THỊ TRƯỜNG THỰC TẾ.'
                           if demo_dataset_id else None)}


@router.post('/api/v1/admin/listings/{listing_id}/micro-location-features')
def verify_micro_location_features(listing_id: int, request: MicroLocationEvidenceRequest,
                                   principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    record = next((item for item in load_properties()
                   if type(item.get('id')) is int and item['id'] == listing_id), None)
    if record is None:
        raise HTTPException(404, 'Không tìm thấy tin đăng để xác minh dữ kiện.')
    try:
        return MicroLocationStore().save_verified_features(
            listing_id, request.features, request.sources, property_record=record,
            actor=actor_id(principal),
        )
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.get('/api/v1/admin/listings/{listing_id}/micro-location-features')
def list_micro_location_features(listing_id: int,
                                 principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    record = next((item for item in load_properties()
                   if type(item.get('id')) is int and item['id'] == listing_id), None)
    if record is None:
        raise HTTPException(404, 'Không tìm thấy tin đăng để xem dữ kiện xác minh.')
    store = MicroLocationStore()
    entry = store.verified_feature_snapshot().get(str(listing_id), {})
    features = entry.get('features', {}) if (
        entry and entry.get('record_fingerprint') == property_fingerprint(record)
    ) else {}
    return {'listing_id': listing_id, 'features': features,
            'audit': store.audit_history(listing_id)}


@router.delete('/api/v1/admin/listings/{listing_id}/micro-location-features/{feature}')
def revoke_micro_location_feature(listing_id: int, feature: str,
                                  principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    if not any(type(item.get('id')) is int and item['id'] == listing_id
               for item in load_properties()):
        raise HTTPException(404, 'Không tìm thấy tin đăng để thu hồi dữ kiện.')
    try:
        revoked = MicroLocationStore().deactivate_feature(
            listing_id, feature, actor=actor_id(principal),
        )
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return {'revoked': revoked}


@router.get('/api/v1/admin/price-agent/coverage')
def national_price_coverage(principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    from homenest.national_price.national_price_agent import national_coverage
    from homenest.publication.reference_store import PublicationReferenceStore
    try:
        store = PublicationReferenceStore()
        snapshot = store.snapshot()
        return national_coverage(store.list_references(include_inactive=True), snapshot['policy'],
                                 government=snapshot.get('government_land'))
    except (OSError, sqlite3.Error, ValueError) as error:
        raise DataStoreError('Chưa đọc được kho nguồn giá toàn quốc. Kiểm tra kho nguồn rồi thử lại.') from error


@router.get('/api/v1/admin/listings/{listing_id}/price-review')
def national_price_dossier(listing_id: int,
                           principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    from homenest.publication.service import assess_publication
    record = next((item for item in load_properties() if item.get('id') == listing_id), None)
    if record is None:
        raise HTTPException(404, 'Không tìm thấy tin đăng để rà soát giá.')
    return assess_publication(record)


@router.post('/api/v1/admin/listings/{listing_id}/ml-review')
def ml_price_review(listing_id: int, principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    from homenest.valuation.price_check_agent import inspect_price
    from homenest.valuation.ml.client import MLPredictionAPIError
    try:
        return inspect_price(listing_id, principal)
    except LookupError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except MLPredictionAPIError as error:
        raise HTTPException(503, str(error)) from error


@router.get('/api/v1/ml/status')
def ml_status(principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'User', 'Manager', 'Admin')
    import homenest.valuation.ml.client as ml_prediction_client
    try:
        status = ml_prediction_client.ready()
        metadata = status.get('model_metadata') or {}
        return {'status': status.get('status'), 'model_version': metadata.get('version'),
                'artifact_sha256': metadata.get('artifact_sha256')}
    except ml_prediction_client.MLPredictionAPIError as error:
        raise HTTPException(503, str(error)) from error


@router.post('/api/v1/admin/price-agent/import')
def national_price_import(request: NationalPriceImportRequest,
                           principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    from homenest.national_price.national_price_import import parse_national_pack
    from homenest.publication.reference_store import PublicationReferenceStore
    try:
        pack = parse_national_pack(request.content.encode('utf-8'), request.filename)
        result = {key: value for key, value in pack.items() if key != 'rows'}
        if request.apply:
            result['import_result'] = PublicationReferenceStore().import_national_rows(
                pack['rows'], actor=actor_id(principal), verify_sources=request.verify_sources)
            result['sources_verified'] = request.verify_sources
        return {**result, 'mode': 'applied' if request.apply else 'dry_run'}
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except (OSError, sqlite3.Error) as error:
        raise DataStoreError('Chưa ghi được gói nguồn giá. Không dùng gói lỗi để xét duyệt tin.') from error


@router.post('/api/v1/admin/listings/{listing_id}/price-review/recheck')
def national_price_recheck(listing_id: int, request: PriceReviewRecheckRequest,
                           principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    from homenest.publication.service import request_publication_recheck
    try:
        queued = request_publication_recheck(listing_id, actor=actor_id(principal), role='Admin',
                                             expected_fingerprint=request.expected_fingerprint)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    return {'listing_id': listing_id, 'status': queued['publication_review_job']['status'],
            'message': 'Đã chuyển tin vào hàng chờ Agent rà soát lại; chưa công khai.'}


@router.post('/api/v1/valuations/batch')
def batch(request: BatchRequest,
          principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Manager')
    demo_dataset_id = active_demo_dataset_id()
    return {'results': estimate_batch(public_catalog(load_properties(), require_id=False), request.subjects),
            'generated_at': datetime.now(timezone.utc).isoformat(),
            'data_mode': 'demo' if demo_dataset_id else 'real',
            'demo_dataset_id': demo_dataset_id,
            'demo': demo_dataset_id is not None,
            'disclaimer': ('DỮ LIỆU DEMO – KẾT QUẢ MÔ PHỎNG, KHÔNG PHẢI GIÁ THỊ TRƯỜNG THỰC TẾ.'
                           if demo_dataset_id else None)}
