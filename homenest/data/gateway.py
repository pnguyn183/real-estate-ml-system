"""HomeNest's common read gateway over existing business stores.

Internal readers retain moderation snapshots; public projections and personal
ownership checks remain in their existing services. Training is read-only and
has no conversion into public listing inventory.
"""
from __future__ import annotations

import os
import json
from collections.abc import Mapping

from homenest.data import storage


def provenance(record, *, kind='listing'):
    from homenest.portal.services.catalog import real_listing
    from homenest.listings.publication_visibility import is_public_listing
    non_real = not real_listing(record)
    return {
        'source': record.get('source') or ('homenest' if record.get('user_id') else 'unknown'),
        'source_id': str(record.get('source_record_id') or record.get('source_listing_id') or record.get('id') or ''),
        'updated_at': record.get('updated_at') or record.get('observed_at') or record.get('created_at'),
        'data_type': 'demo_or_synthetic' if non_real else record.get('dataset_type', 'unverified'),
        'verification_status': record.get('source_verification_status', 'unknown'),
        'permission_status': record.get('source_permission_status', 'unknown'),
        'schema_version': record.get('schema_version'), 'kind': kind,
        'public': is_public_listing(record) and not non_real if kind == 'listing' else False,
        'crosswalk': {k: str(record[k]) for k in ('source_listing_id', 'source_record_id', 'original_record_id',
                      'property_uid') if record.get(k) is not None},
    }


class ListingRepository:
    def snapshot(self, *, max_records=5001, max_bytes=12 * 1024 * 1024):
        """Bounded audit/graph snapshot without initializing a missing store."""
        if not storage.DATA_FILE.is_file():
            return []
        with storage.DATA_FILE.open('rb') as handle:
            content = handle.read(max_bytes + 1)
        if len(content) > max_bytes:
            raise ValueError('Listing snapshot exceeds the read limit')
        records = json.loads(content.decode('utf-8-sig'))
        if not isinstance(records, list) or any(not isinstance(r, Mapping) for r in records):
            raise ValueError('Listing snapshot must contain objects')
        return records[:max_records]

    def search(self, filters, page=1, page_size=9):
        if type(page) is not int or page < 1 or type(page_size) is not int or not 1 <= page_size <= 27:
            raise ValueError('Invalid listing pagination')
        return _listing_search(filters, page, page_size)

    def all(self):
        """Internal business read. Callers must enforce their server-side role."""
        return storage.load_properties()

    def public(self, records=None):
        from homenest.portal.services.catalog import public_catalog
        return public_catalog(self.all() if records is None else records)

    def visible(self, principal):
        from homenest.listings.publication_visibility import can_view_listing
        records = self.all()
        public = self.public(records)
        return [r for r in records if can_view_listing(r, viewer_id=principal.get('sub'),
            role=principal.get('app_role')) and (r in public or principal.get('app_role') == 'Admin'
            or r.get('user_id') == principal.get('sub') and bool(principal.get('sub')))]

    def owned(self, principal):
        identity = principal.get('sub')
        if not isinstance(identity, str) or not identity or principal.get('app_role') not in {'User', 'Manager', 'Admin'}:
            raise PermissionError('Authenticated listing owner required')
        from homenest.portal.services.catalog import real_listing
        return [r for r in self.all() if r.get('user_id') == identity and real_listing(r)
                and type(r.get('id')) is int and r['id'] > 0]

    def get_public(self, identifier):
        return next((r for r in self.public() if r.get('id') == identifier), None)

    def map_points(self):
        from homenest.listings.property_map import listing_coordinates
        return [{**r, 'latitude': point[0], 'longitude': point[1]} for r in self.public()
                if (point := listing_coordinates(r)) is not None]


class TrainingFeatureRepository:
    """Bounded, non-public, read-only Mongo feature access; never seeds a store."""
    def _settings(self):
        uri = os.environ.get('MONGO_URI', '').strip()
        if not uri:
            raise RuntimeError('MONGO_URI is not configured; training data availability is unknown')
        return uri, os.environ.get('MONGO_DB', 'real_estate_db'), os.environ.get('MONGO_FEATURE_COLLECTION', 'training_features')

    def inspect(self):
        from pymongo import MongoClient
        uri, database, collection = self._settings()
        with MongoClient(uri, serverSelectionTimeoutMS=2000, connectTimeoutMS=2000, socketTimeoutMS=3000) as client:
            client.admin.command('ping')
            names = client[database].list_collection_names()
            return {'database': database, 'collections': sorted(names), 'collection': collection,
                    'count': client[database][collection].count_documents({}) if collection in names else 0,
                    'exists': collection in names, 'public': False}

    def review_snapshot(self, query, projection, *, limit, client_factory):
        """Internal evidence may include anomalies; never used as public inventory."""
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError('Review read limit must be between 1 and 500')
        uri, database, collection = self._settings()
        client = client_factory(uri, serverSelectionTimeoutMS=3000, connectTimeoutMS=3000,
                                socketTimeoutMS=3000, appname='HomeNestAdminReview')
        try:
            return list(client[database][collection].find(query, projection).sort(
                [('scraped_at', -1), ('_id', -1)]).limit(limit + 1))
        finally:
            client.close()

    def read(self, *, purpose, limit=200):
        if purpose not in {'internal_analysis', 'inference_input_audit'}:
            raise PermissionError('Training features cannot be used as a public listing feed')
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError('Feature read limit must be between 1 and 500')
        from pymongo import MongoClient
        from homenest.portal.services.catalog import real_listing
        uri, database, collection = self._settings()
        with MongoClient(uri, serverSelectionTimeoutMS=2000, socketTimeoutMS=3000) as client:
            # Permission alone is not enough: require row provenance and quality.
            query = {'is_model_candidate': True, 'source_verification_status': 'verified',
                     'source_permission_status': {'$in': ['approved', 'research_approved']},
                     'training_excluded': {'$ne': True}, 'duplicate_status': {'$ne': 'duplicate'}}
            return [r for r in client[database][collection].find(query, {'_id': 0}).limit(limit)
                    if real_listing(r)]


class ValuationRepository:
    def _owner(self, principal):
        issuer, subject = principal.get('iss'), principal.get('sub')
        if not all(isinstance(v, str) and v.strip() for v in (issuer, subject)):
            raise PermissionError('Authenticated valuation owner required')
        return issuer + '|' + subject

    def history(self, principal):
        from homenest.portal.repositories.store import CustomerStore
        return CustomerStore().list(self._owner(principal), 'valuation')


class HomeNestDataGateway:
    def __init__(self):
        self.listings = ListingRepository()
        self.training = TrainingFeatureRepository()
        self.valuations = ValuationRepository()

    def predict(self, record):
        from homenest.valuation.ml_gateway import predict_valuation
        return predict_valuation(record)


gateway = HomeNestDataGateway()


def load_properties():
    """Compatibility entry for existing server/UI/agent read paths."""
    return gateway.listings.all()


from fastapi import HTTPException
from homenest.portal.services.catalog import matching_listings
from shared_data.config import SharedDataConfigurationError, database_settings
from shared_data.db import DatabaseTargetError
from shared_data.repository import SharedDataRepository
import logging
_logger = logging.getLogger(__name__)

def _listing_backend():
    backend = os.environ.get("HOMENEST_CUSTOMER_LISTINGS_BACKEND", "legacy").strip()
    if backend == "legacy":
        return backend, None
    if backend not in {"shadow", "postgresql"}:
        raise HTTPException(503, "Cấu hình nguồn tìm kiếm tin đăng không hợp lệ.")
    try:
        settings = database_settings()
    except SharedDataConfigurationError as error:
        raise HTTPException(
            503, "Nguồn tìm kiếm PostgreSQL chưa được cấu hình an toàn."
        ) from error
    if settings.target != "test":
        raise HTTPException(
            503, "Tìm kiếm PostgreSQL hiện chỉ được phép dùng cơ sở dữ liệu TEST."
        )
    return backend, settings

def _listing_search(filters, page, page_size):
    backend, settings = _listing_backend()
    offset = (page - 1) * page_size
    if backend == "legacy":
        legacy = matching_listings(gateway.listings.all(), filters)
        return legacy[offset:offset + page_size], len(legacy)

    try:
        import psycopg
    except ModuleNotFoundError as error:
        raise HTTPException(503, "Thành phần PostgreSQL chưa được cài đặt.") from error
    try:
        records, total = SharedDataRepository(settings).search_public_listings(
            filters.model_dump(), page=page, page_size=page_size
        )
    except (psycopg.Error, DatabaseTargetError) as error:
        raise HTTPException(
            503, "Không thể đọc tin đăng từ cơ sở dữ liệu TEST an toàn."
        ) from error

    matched = matching_listings(records, filters)
    if len(matched) != len(records):
        raise HTTPException(
            503, "Truy vấn PostgreSQL trả về bản ghi không khớp quy tắc công khai."
        )
    if backend == "shadow":
        legacy = matching_listings(gateway.listings.all(), filters)
        expected = [row.get("id") for row in legacy[offset:offset + page_size]]
        observed = [row.get("id") for row in matched]
        _logger.info(
            "Customer listing shadow comparison: parity=%s legacy_total=%d "
            "postgresql_total=%d",
            expected == observed and len(legacy) == total,
            len(legacy),
            total,
        )
        return legacy[offset:offset + page_size], len(legacy)
    return matched, total
