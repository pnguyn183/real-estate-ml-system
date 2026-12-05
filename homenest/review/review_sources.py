"""Bounded, read-only evidence adapters for the administrator review agent.

Search results are links for verification. They are never converted into numeric
market comparables; those must come from explicit, dated structured records.
"""

from __future__ import annotations

import csv
import importlib
import io
import ipaddress
import json
import math
import os
import re
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import requests


MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 500
MAX_SCAN_ROWS = 20000  # the listing-integrity agent reads the whole crawled catalogue
MARKET_DOMAINS = ('batdongsan.com.vn', 'homedy.com', 'alonhadat.com.vn', 'guland.vn')
TAVILY_ENDPOINT = 'https://api.tavily.com/search'
LOCAL_TIME = timezone(timedelta(hours=7))
DATE_FIELDS = ('observed_at', 'posted_at', 'scraped_at', 'crawl_timestamp',
               'created_at', 'updated_at')
_NUMBER = re.compile(r'\+?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\Z')
SYNTHETIC_SOURCES = ('synthetic', 'stress_agent', 'stress', 'test')


class ReviewSourceError(RuntimeError):
    """An actionable source error that never includes credentials or raw input."""


def _synthetic(record):
    # Keep the UI adapter independent from optional pipeline packages while
    # honoring the same explicit synthetic provenance boundary.
    return (record.get('is_synthetic') in (True, 'true', 'True', 1)
            or record.get('source_type') in SYNTHETIC_SOURCES
            or record.get('generated_by') == 'stress_agent'
            or str(record.get('url') or '').startswith('https://synthetic.invalid/'))


def _normalize(record, source):
    # Mongo support remains optional for ordinary app startup.
    from homenest.listings.listing_review import normalize_listing
    # Source provenance is assigned by this adapter, never by uploaded content.
    record = {key: value for key, value in record.items()
              if key not in {'_review_normalized', '_review_source'}}
    return normalize_listing(record, source=source)


def _utc_now():
    return datetime.now(timezone.utc)


def _safe_url(value, *, search=False):
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value or len(value) > 2000 or re.search(r'[\s\\\x00-\x1f\x7f]', value):
        return None
    try:
        parts = urlsplit(value)
        host = (parts.hostname or '').casefold().rstrip('.')
        if (parts.scheme not in ({'https'} if search else {'http', 'https'})
                or parts.username is not None or parts.password is not None
                or not host or '.' not in host or parts.port not in {None, 80, 443}
                or not re.fullmatch(r'[a-z0-9.-]+', host) or '..' in host
                or host.endswith(('.localhost', '.local', '.internal'))):
            return None
        try:
            if not ipaddress.ip_address(host).is_global:
                return None
        except ValueError:
            pass
        if search and not any(host == domain or host.endswith('.' + domain)
                              for domain in MARKET_DOMAINS):
            return None
    except (TypeError, ValueError):
        return None
    return value


def load_pipeline_listings(limit=MAX_ROWS, *, maximum=MAX_ROWS):
    """Read real records, including flagged records, from the feature collection.

    Interactive pages keep the 500-row ceiling; the integrity scan passes ``maximum=MAX_SCAN_ROWS``.
    """
    if maximum not in {MAX_ROWS, MAX_SCAN_ROWS}:
        raise ReviewSourceError('Giới hạn đọc MongoDB không hợp lệ.')
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= maximum:
        raise ReviewSourceError(f'Số tin cần tải phải từ 1 đến {maximum}.')
    uri = os.environ.get('MONGO_URI', '').strip()
    if not uri:
        raise ReviewSourceError('Chưa cấu hình MONGO_URI để đọc dữ liệu từ module data.')
    try:
        MongoClient = importlib.import_module('pymongo').MongoClient
    except ImportError as error:
        raise ReviewSourceError('Chưa cài pymongo. Cài thư viện này để đọc module data MongoDB.') from error

    # Anomalies and records excluded from model training remain reviewable.
    query = {'is_synthetic': {'$nin': [True, 'true', 'True', 1]},
             'source_type': {'$nin': list(SYNTHETIC_SOURCES)},
             'generated_by': {'$ne': 'stress_agent'},
             'url': {'$not': {'$regex': r'^https://synthetic\.invalid/'}}}
    fields = (
        'id', 'title', 'description', 'type', 'property_type', 'status',
        'transaction_type', 'listing_type', 'location', 'address', 'address_raw',
        'street', 'street_name', 'province', 'province_slug', 'city', 'district',
        'district_slug', 'ward', 'ward_slug', 'price', 'price_vnd', 'area', 'area_m2',
        'bedrooms', 'bedroom_count', 'bathrooms', 'bathroom_count', 'latitude',
        'longitude', 'lat', 'lon', 'lng', 'contact', 'phone', 'images', 'source',
        'url', 'source_url', 'canonical_url', 'source_listing_id', 'listing_id',
        'observed_at', 'posted_at', 'scraped_at', 'crawl_timestamp', 'created_at',
        'updated_at', 'is_synthetic', 'source_type', 'generated_by',
        'is_price_anomaly', 'listing_review_status', 'is_model_candidate',
        'validation_errors', 'training_excluded', 'price_anomaly_reason', 'project_hint', 'legal',
        'furniture', 'road_width_m', 'front_width_m', 'floor_count',
        'rental_period', 'rent_period', 'price_period', 'unit_number',
        'apartment_number', 'unit', 'image_hashes', 'contact_phone',
    )
    projection = {field: 1 for field in fields}
    projection['_id'] = 0
    try:
        from homenest.data.gateway import gateway
        raw = gateway.training.review_snapshot(query, projection, limit=limit, client_factory=MongoClient)
        truncated = len(raw) > limit
        records = [_normalize(record, 'mongo') for record in raw[:limit]
                   if isinstance(record, Mapping) and not _synthetic(record)]
        return {'records': records, 'truncated': truncated, 'source': 'MongoDB',
                'fetched_at': _utc_now().isoformat()}
    except Exception as error:
        raise ReviewSourceError('Không đọc được MongoDB. Kiểm tra kết nối, quyền đọc và cấu hình module data.') from error


def _positive_number(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError('giá và diện tích phải là số dương hữu hạn')
    if isinstance(value, str):
        value = value.strip()
        if not _NUMBER.fullmatch(value):
            raise ValueError('giá dùng VNĐ và diện tích dùng m², chỉ nhập số không có dấu phân cách hoặc đơn vị')
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        raise ValueError('giá và diện tích phải là số dương hữu hạn') from None
    if not math.isfinite(number) or number <= 0:
        raise ValueError('giá và diện tích phải là số dương hữu hạn')
    return number


def _numeric_alias(record, *fields):
    values = [_positive_number(record[field]) for field in fields
              if field in record and record[field] not in ('', None)]
    if not values:
        raise ValueError('thiếu giá VNĐ hoặc diện tích m²')
    if any(value != values[0] for value in values[1:]):
        raise ValueError('các trường giá hoặc diện tích mâu thuẫn nhau')
    return values[0]


def _observed_at(record, now):
    dates = []
    for field in DATE_FIELDS:
        value = record.get(field)
        if value in ('', None):
            continue
        if not isinstance(value, str):
            raise ValueError('ngày nguồn phải theo định dạng ISO, ví dụ 2026-10-30T09:00:00+07:00')
        try:
            stamp = datetime.fromisoformat(value.strip().replace('Z', '+00:00'))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=LOCAL_TIME)
            stamp = stamp.astimezone(timezone.utc)
        except (TypeError, ValueError, OverflowError):
            raise ValueError('ngày nguồn không hợp lệ') from None
        if stamp > now:
            raise ValueError('ngày nguồn không được nằm trong tương lai')
        dates.append(stamp)
    if not dates:
        raise ValueError('thiếu observed_at hoặc ngày đăng/thu thập nguồn')
    return dates[0].isoformat()


def _no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key] = value
    return result


def _upload_rows(content, filename):
    if not isinstance(content, bytes) or len(content) > MAX_BYTES:
        raise ReviewSourceError('Tệp đối chứng phải nhỏ hơn hoặc bằng 2 MB.')
    try:
        text = content.decode('utf-8-sig')
    except UnicodeError as error:
        raise ReviewSourceError('Tệp phải dùng mã hóa UTF-8.') from error
    suffix = str(filename).lower().rsplit('.', 1)[-1]
    try:
        if suffix == 'json':
            def invalid_constant(_value):
                raise ValueError('nonfinite JSON number')
            rows = json.loads(text, object_pairs_hook=_no_duplicate_keys,
                              parse_constant=invalid_constant)
            if not isinstance(rows, list):
                raise ValueError('not a list')
        elif suffix == 'csv':
            reader = csv.DictReader(io.StringIO(text, newline=''), strict=True)
            if not reader.fieldnames:
                raise ValueError('no headers')
            names = [field.strip() for field in reader.fieldnames]
            if not all(names) or len(set(names)) != len(names):
                raise ValueError('invalid headers')
            reader.fieldnames = names
            rows = []
            for row in reader:
                if None in row or any(value is None for value in row.values()):
                    raise ValueError('inconsistent columns')
                rows.append(row)
                if len(rows) > MAX_ROWS:
                    break
        else:
            raise ReviewSourceError('Chỉ hỗ trợ tệp đối chứng .json hoặc .csv.')
    except (ValueError, TypeError, csv.Error, RecursionError) as error:
        raise ReviewSourceError('Tệp JSON/CSV không hợp lệ. Kiểm tra danh sách bản ghi, cột và số liệu nguồn.') from error
    if not rows or len(rows) > MAX_ROWS:
        raise ReviewSourceError('Tệp đối chứng cần có từ 1 đến 500 bản ghi.')
    return rows


def parse_market_upload(content: bytes, filename: str):
    """Validate the entire upload before returning any normalized comparables."""
    rows = _upload_rows(content, filename)
    records, errors = [], []
    now = _utc_now()
    for number, row in enumerate(rows, 1):
        try:
            if not isinstance(row, Mapping):
                raise ValueError('bản ghi phải là đối tượng có tên trường')
            if _synthetic(row):
                raise ValueError('không dùng dữ liệu giả lập làm đối chứng thị trường')
            price = _numeric_alias(row, 'price_vnd', 'price')
            area = _numeric_alias(row, 'area_m2', 'area')
            if not math.isfinite(price / area):
                raise ValueError('đơn giá trên m² không hợp lệ')
            urls = [row[field] for field in ('url', 'source_url', 'canonical_url')
                    if row.get(field) not in ('', None)]
            if not urls or any(_safe_url(value) is None for value in urls):
                raise ValueError('cần URL nguồn HTTP/HTTPS hợp lệ, không chứa tài khoản hoặc mật khẩu')
            record = dict(row, price_vnd=price, price=price, area_m2=area, area=area,
                          url=urls[0], source_url=urls[0], observed_at=_observed_at(row, now))
            normalized = _normalize(record, 'market')
            if not normalized.get('type') or not normalized.get('status'):
                raise ValueError('thiếu hoặc không nhận diện được loại bất động sản và nhu cầu bán/thuê')
            if normalized['status'] == 'Cho thuê' and not normalized.get('rental_period'):
                raise ValueError('tin thuê cần rental_period là month, day hoặc year')
            records.append(normalized)
        except (TypeError, ValueError, KeyError) as error:
            # Only adapter-owned errors are exposed, never the uploaded row.
            reason = str(error) if type(error) is ValueError else 'bản ghi chưa đúng định dạng'
            errors.append(f'Dòng {number}: {reason[:180]}.')
    if errors:
        details = ' '.join(errors[:10])
        if len(errors) > 10:
            details += f' Và {len(errors) - 10} dòng khác chưa hợp lệ.'
        raise ReviewSourceError('Chưa nhập dữ liệu đối chứng. ' + details)
    return records


def _query_text(value):
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return ''
    return ' '.join(re.sub(r'[\x00-\x1f\x7f]', ' ', str(value)).split())[:150]


def search_market_sources(subject):
    """Find verification links without inferring prices from search snippets."""
    key = os.environ.get('TAVILY_API_KEY', '').strip()
    if not key:
        raise ReviewSourceError('Chưa cấu hình TAVILY_API_KEY để tra cứu nguồn thị trường bên ngoài.')
    if not isinstance(subject, Mapping):
        raise ReviewSourceError('Cần chọn một tin có loại bất động sản và địa chỉ để tra cứu.')
    kind = _query_text(subject.get('type') or subject.get('property_type'))
    status = _query_text(subject.get('status') or subject.get('transaction_type'))
    street = _query_text(subject.get('street') or subject.get('street_name'))
    location = _query_text(subject.get('location') or subject.get('address') or subject.get('address_raw'))
    if not kind or not location:
        raise ReviewSourceError('Tin cần có loại bất động sản và địa chỉ để tra cứu nguồn thị trường.')
    query = ' '.join(filter(None, ('giá bất động sản', kind, status, street, location)))[:600]
    response = None
    try:
        response = requests.post(
            TAVILY_ENDPOINT, headers={'Authorization': f'Bearer {key}', 'Accept': 'application/json'},
            json={'query': query, 'max_results': 5, 'search_depth': 'basic',
                  'include_answer': False, 'include_domains': list(MARKET_DOMAINS)},
            timeout=(3, 15), allow_redirects=False, stream=True,
        )
        if not 200 <= response.status_code < 300:
            raise ReviewSourceError('Dịch vụ tra cứu chưa sẵn sàng. Kiểm tra cấu hình hoặc thử lại sau.')
        body = bytearray()
        for chunk in response.iter_content(chunk_size=65536):
            if not chunk:
                continue
            body.extend(chunk)
            if len(body) > MAX_BYTES:
                raise ReviewSourceError('Kết quả tra cứu vượt giới hạn 2 MB. Hãy thử lại với địa chỉ cụ thể hơn.')
        payload = json.loads(body.decode('utf-8'))
        if not isinstance(payload, Mapping) or not isinstance(payload.get('results'), list):
            raise ValueError('invalid search payload')
        result, seen = [], set()
        for item in payload['results'][:20]:
            if not isinstance(item, Mapping):
                continue
            url = _safe_url(item.get('url'), search=True)
            if url is None or url in seen:
                continue
            seen.add(url)
            result.append({'title': str(item.get('title') or 'Nguồn tham khảo')[:200],
                           'url': url, 'content': str(item.get('content') or '')[:1000]})
            if len(result) == 5:
                break
        return result
    except ReviewSourceError:
        raise
    except (requests.RequestException, ValueError, UnicodeError, TypeError) as error:
        raise ReviewSourceError('Không tra cứu được nguồn thị trường. Vui lòng thử lại sau.') from error
    finally:
        if response is not None:
            try:
                response.close()
            except Exception:
                pass
