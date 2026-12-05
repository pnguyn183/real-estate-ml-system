"""Copy crawled market listings from the pipeline's MongoDB into the HomeNest catalogue.

Each imported record is a *market reference*: it keeps its source name and original link,
carries no seller phone number or hot-linked photos, and is shown to members as
"Tin tham khảo thị trường". Running the script again updates records by their source URL
instead of duplicating them, and never touches listings posted by HomeNest members.

    python scripts/import_market_listings.py            # import / refresh now
    python scripts/import_market_listings.py --dry-run  # only report what would change

The HomeNest API also runs ``sync_once`` in the background every 30 minutes when
MONGO_URI is configured (see ``start_market_sync``).
"""
from __future__ import annotations

import os
from datetime import datetime, timezone

import logging
import threading

from homenest.data import storage
from homenest.listings.listing_address import address_catalog_metadata, resolve_province, resolve_ward
from homenest.valuation.ml.legacy_location import current_province_code

_logger = logging.getLogger(__name__)

TYPE_LABELS = {'apartment': 'Căn hộ', 'house': 'Nhà phố', 'land': 'Đất nền',
               'villa_townhouse': 'Biệt thự'}
SOURCE_LABELS = {'alonhadat': 'Alonhadat', 'homedy': 'Homedy', 'guland': 'Guland'}
# The owner approved showing crawled listings publicly *with* source and link (thread 23/11/2026).
PERMISSION_BASIS = 'Hiển thị kèm tên nguồn và liên kết tin gốc; không sao chép ảnh và số điện thoại.'
MARKET_FIELDS = ('market_reference', 'source', 'source_label', 'source_url')


def _number(value):
    return value if type(value) in (int, float) and value > 0 else None


def _usable(doc):
    return (doc.get('is_synthetic') is not True and doc.get('training_excluded') is not True
            and doc.get('extraction_status') == 'valid' and doc.get('is_price_anomaly') is not True
            and doc.get('listing_type') in {'sell', 'rent'}
            and _number(doc.get('price_vnd')) and _number(doc.get('area_m2'))
            and (doc.get('source_url') or doc.get('url')) and doc.get('title'))


def _address(doc):
    province = resolve_province(doc.get('province'))
    if province is None and isinstance(doc.get('province_slug'), str):
        # A pre-07/2025 province (e.g. "Bình Dương") was merged whole into one current province.
        province = resolve_province(current_province_code(doc['province_slug']))
    current = doc.get('address_current') or doc.get('address_raw') or ''
    # Prefer the post-2025 ward named in the current address over the legacy one.
    parts = [part.strip() for part in str(current).split(',')]
    candidates = [part for part in parts if part.startswith(('Phường', 'Xã', 'Đặc khu'))] + [doc.get('ward')]
    ward = None
    for candidate in candidates if province else []:
        if candidate and (ward := resolve_ward(province.code, candidate)):
            break
    resolved = {}
    if province and ward:
        resolved = {'address_catalog_version': address_catalog_metadata()['dataset_version'],
                    'address_resolution_status': 'resolved'}
    return {
        **resolved,
        'province': province.name if province else doc.get('province'),
        'province_code': province.code if province else None,
        'ward': ward.name if ward else doc.get('ward'),
        'ward_code': ward.code if ward else None,
        'street': doc.get('street') or '',
        'location': ' '.join(str(current).replace(' ,', ',').split()) or (province.name if province else ''),
    }


def to_listing(doc, identifier):
    source = str(doc.get('source') or 'web').casefold()
    moment = doc.get('crawl_timestamp') or doc.get('scraped_at') or datetime.now(timezone.utc).isoformat()
    record = {
        'id': identifier,
        'title': ' '.join(str(doc['title']).split())[:200],
        'type': TYPE_LABELS.get(doc.get('property_type'), 'Khác'),
        'status': 'Bán' if doc['listing_type'] == 'sell' else 'Cho thuê',
        'price': int(doc['price_vnd']),
        'area': float(doc['area_m2']),
        'bedrooms': int(doc['bedroom_count']) if _number(doc.get('bedroom_count')) else 0,
        'bathrooms': int(doc['bathroom_count']) if _number(doc.get('bathroom_count')) else 0,
        'description': str(doc.get('description') or '')[:4000],
        'legal': doc.get('legal') or None,
        'frontage': doc.get('front_width_m'),
        'road_width': doc.get('road_width_m'),
        'images': [], 'contact': '', 'user_id': None, 'rating': 0, 'reviews': [],
        'created_at': moment, 'published_at': moment, 'updated_at': doc.get('updated_at') or moment,
        'publication_status': 'published', 'visibility': 'public',
        'market_reference': True, 'source_type': 'scraped', 'source': source,
        'source_label': SOURCE_LABELS.get(source, source.title()),
        'source_url': doc.get('source_url') or doc.get('url'),
        'source_listing_id': doc.get('source_listing_id'),
        'source_verification_status': 'verified', 'source_permission_status': 'approved',
        'public_display_allowed': True, 'source_permission_basis': PERMISSION_BASIS,
        **_address(doc),
    }
    if doc.get('listing_type') == 'rent':
        record['rental_period'] = 'month'
    return record


def merge(existing, docs):
    """Return (records, added, updated). Member listings are kept exactly as they are."""
    by_url = {r.get('source_url'): r for r in existing if r.get('market_reference') and r.get('source_url')}
    next_id = max([r['id'] for r in existing if type(r.get('id')) is int] + [0]) + 1
    added = updated = 0
    for doc in docs:
        url = doc.get('source_url') or doc.get('url')
        if url in by_url:
            old = by_url[url]
            fresh = to_listing(doc, old['id'])
            fresh['created_at'] = old.get('created_at', fresh['created_at'])
            fresh['published_at'] = old.get('published_at', fresh['published_at'])
            if any(old.get(k) != fresh.get(k) for k in ('price', 'area', 'title', 'description', 'location',
                                                         'province_code', 'ward_code', 'address_catalog_version')):
                old.clear()
                old.update(fresh)
                updated += 1
        else:
            record = to_listing(doc, next_id)
            existing.append(record)
            by_url[url] = record
            next_id += 1
            added += 1
    return existing, added, updated


def fetch_documents(mongo_uri, database):
    from pymongo import MongoClient
    with MongoClient(mongo_uri, serverSelectionTimeoutMS=5000) as client:
        return [doc for doc in client[database]['training_features'].find({}, {'raw_data': 0})
                if _usable(doc)]


def sync_once(mongo_uri=None, database=None, *, dry_run=False):
    """Import/refresh market listings once; returns (usable, added, updated, total)."""
    mongo_uri = mongo_uri or os.environ.get('MONGO_URI', 'mongodb://127.0.0.1:27017/')
    database = database or os.environ.get('MONGO_DB', 'real_estate_db')
    docs = fetch_documents(mongo_uri, database)
    # Hold the catalogue lock for the whole read-merge-write so member edits are never lost.
    with storage.transaction('properties'):
        records, added, updated = merge(storage.load_properties(), docs)
        if not dry_run and (added or updated):
            storage.save_properties(records)
    return len(docs), added, updated, len(records)


def start_market_sync(interval_minutes=None):
    """Background refresh while the API runs. Disabled when MONGO_URI is not set."""
    if not os.environ.get('MONGO_URI', '').strip():
        return None
    minutes = float(interval_minutes or os.environ.get('HOMENEST_MARKET_SYNC_MINUTES', 30))
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            try:
                usable, added, updated, total = sync_once()
                _logger.info('market sync: %s usable, %s added, %s updated, %s total',
                             usable, added, updated, total)
            except Exception as error:  # Mongo down or catalogue busy: try again next round
                _logger.warning('market sync skipped: %s', error)
            stop.wait(minutes * 60)

    thread = threading.Thread(target=loop, name='homenest-market-sync', daemon=True)
    thread.start()
    return stop


def stop_market_sync(handle):
    if handle is not None:
        handle.set()
