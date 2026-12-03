"""Bounded admin review orchestration and versioned, atomic decision history."""

from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
from itertools import islice
import json
import re

from filelock import Timeout

from homenest.data import storage
from homenest.data.gateway import load_properties
from homenest.listings.listing_review import (LOCAL_TIME, REVIEW_VERSION, _time, build_market_context,
                            compare_pair, normalize_listing)


MAX_SCAN_RECORDS = 500
MAX_INPUT_RECORDS = 5000
MAX_CASES = 100
DECISIONS = {'confirmed_duplicate', 'different_properties', 'needs_verification'}


class StaleReviewError(ValueError):
    """The evidence changed after the administrator opened the case."""


def _digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                             default=str, allow_nan=False).encode('utf-8')).hexdigest()


def _version(record):
    # Normalization has already validated numbers. Do not hash contacts or images
    # into the public report; retain only their one-way evidence fingerprint.
    raw = record.get('raw') or {}
    return _digest({field: record.get(field) for field in (
        'key', 'title', 'type', 'status', 'price', 'area', 'address', 'location',
        'street', 'district', 'province', 'latitude', 'longitude', 'observed_at',
        'url', 'source', 'rental_period',
    )} | {'evidence': sha256(json.dumps({key: raw.get(key) for key in (
        'description', 'contact', 'phone', 'contact_phone', 'images', 'image_hashes',
        'unit', 'unit_number', 'apartment_number', 'is_synthetic', 'source_type',
        'generated_by', 'training_excluded', 'validation_errors',
    )}, ensure_ascii=False, sort_keys=True, default=str).encode('utf-8')).hexdigest()})


def _snapshot(records):
    """Bound input consumption and quarantine conflicting identities explicitly."""
    selected, conflicts = {}, set()
    rejected = consumed = 0
    for raw in islice(iter(records), MAX_INPUT_RECORDS + 1):
        consumed += 1
        if consumed > MAX_INPUT_RECORDS:
            break
        try:
            record = normalize_listing(raw)
            version = _version(record)
        except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
            rejected += 1
            continue
        key = record['key']
        if key in conflicts:
            rejected += 1
            continue
        if key in selected and _version(selected[key]) != version:
            # A repeated key must not silently choose whichever record happened
            # to arrive last. Its meaning is ambiguous until the source is fixed.
            selected.pop(key)
            conflicts.add(key)
            rejected += 2
        else:
            selected[key] = record
    return selected, rejected, len(conflicts), consumed > MAX_INPUT_RECORDS


def scan_listings(records, *, references=(), now=None):
    """Recompute findings from source records; never reuse a price conclusion."""
    moment = now or datetime.now(timezone.utc)
    if not isinstance(moment, datetime):
        raise ValueError('Thời điểm rà soát phải là ngày giờ hợp lệ.')
    moment = (moment.replace(tzinfo=LOCAL_TIME) if moment.tzinfo is None else moment).astimezone(timezone.utc)
    catalog, rejected, conflicts, input_truncated = _snapshot(records)
    extras, extra_rejected, extra_conflicts, extras_truncated = _snapshot(references)
    # Retain posted-user subjects before external evidence. A full module-data
    # batch must never evict the entire local catalog merely by being newer.
    def ordered(records):
        # Canonical tie order keeps A/B sides and evidence fingerprints stable
        # when database iteration order changes. Dates compare as instants,
        # including sources that use different UTC offsets.
        by_key = sorted(records, key=lambda record: record['key'])
        return sorted(by_key, key=lambda record: _time(record.get('observed_at'))
                      or datetime.min.replace(tzinfo=timezone.utc), reverse=True)

    ordered_catalog = ordered(catalog.values())
    ordered_extras = ordered(record for key, record in extras.items() if key not in catalog)
    material = ordered_catalog + ordered_extras
    truncated = len(material) > MAX_SCAN_RECORDS or input_truncated or extras_truncated
    material = material[:MAX_SCAN_RECORDS]
    evidence_version = _digest([REVIEW_VERSION, sorted((r['key'], _version(r)) for r in material)])
    cases = []
    context = build_market_context(material)
    pairs = context['pairs']
    pairs.sort(key=lambda pair: pair['score'], reverse=True)
    for pair in pairs[:MAX_CASES]:
        identifiers = sorted((pair['left']['key'], pair['right']['key']))
        case_id = _digest(identifiers)[:24]
        assessment = compare_pair(pair, material, now=moment, context=context)
        fingerprint = _digest([evidence_version, identifiers, pair['score'], pair['reasons'],
                               public_report(assessment)])
        cases.append({'case_id': case_id, 'fingerprint': fingerprint,
                      **pair, **assessment, 'duplicate_reasons': pair['reasons']})
    cases.sort(key=lambda case: (bool(case.get('more_suspicious_key')),
                                case.get('unit_gap_pct') or 0, case['score']), reverse=True)
    return {'generated_at': moment.isoformat(), 'scanned_count': len(material),
            'rejected_count': rejected + extra_rejected,
            'identity_conflict_count': conflicts + extra_conflicts,
            'input_truncated': input_truncated or extras_truncated,
            'truncated': truncated, 'limit': MAX_SCAN_RECORDS,
            'cases_truncated': len(pairs) > MAX_CASES, 'total_pairs': len(pairs),
            'evidence_version': evidence_version, 'cases': cases,
            'method': 'evidence-review-v3'}


def _history_path():
    # Derive from DATA_FILE so all UI/API workers and isolated tests agree.
    return storage.DATA_FILE.with_name('listing_review_decisions.json')


def _valid_decision_fields(*, case_id, fingerprint, actor, decision, note):
    return (isinstance(case_id, str) and re.fullmatch(r'[0-9a-f]{24}', case_id) is not None
            and isinstance(fingerprint, str) and re.fullmatch(r'[0-9a-f]{64}', fingerprint) is not None
            and isinstance(actor, str) and 0 < len(actor.strip()) <= 320
            and isinstance(decision, str) and decision in DECISIONS
            and isinstance(note, str) and len(note) <= 2000)


def _read_history(path):
    history = storage._read_json(path, list, record_type=dict) if path.exists() else []
    for entry in history:
        try:
            valid = _valid_decision_fields(**{key: entry.get(key) for key in
                                             ('case_id', 'fingerprint', 'actor', 'decision', 'note')})
            created = entry.get('created_at')
            valid = valid and isinstance(created, str) and datetime.fromisoformat(created).tzinfo is not None
        except (TypeError, ValueError, OverflowError):
            valid = False
        if not valid:
            raise storage.DataStoreError('Lịch sử rà soát có bản ghi không hợp lệ; dữ liệu gốc được giữ nguyên. '
                                         'Hãy kiểm tra hoặc khôi phục từ bản sao lưu trước khi lưu tiếp.')
    return history


def decision_history():
    path = _history_path()
    try:
        with storage._file_lock(path).acquire(timeout=10):
            if not path.exists():
                return []
            return _read_history(path)
    except (OSError, Timeout) as error:
        raise storage.DataStoreError('Chưa đọc được lịch sử rà soát. Vui lòng thử lại.') from error


def attach_decisions(report):
    latest = {entry['case_id']: entry for entry in decision_history()}
    for case in report['cases']:
        previous = latest.get(case['case_id'])
        case['decision'] = previous if previous and previous['fingerprint'] == case['fingerprint'] else None
        case['previous_decision'] = previous if previous and case['decision'] is None else None
    return report


def save_decision(report, *, case_id, fingerprint, actor, decision, note=''):
    if not _valid_decision_fields(case_id=case_id, fingerprint=fingerprint, actor=actor,
                                  decision=decision, note=note):
        raise ValueError('Thông tin quyết định rà soát chưa hợp lệ.')
    case = next((case for case in report['cases'] if case['case_id'] == case_id), None)
    if case is None or case['fingerprint'] != fingerprint:
        raise StaleReviewError('Dữ liệu đã thay đổi. Hãy quét lại trước khi lưu quyết định.')
    entry = {'case_id': case_id, 'fingerprint': fingerprint, 'actor': actor.strip(),
             'decision': decision, 'note': note.strip(),
             'created_at': datetime.now(timezone.utc).isoformat()}
    path = _history_path()
    try:
        with storage._file_lock(path).acquire(timeout=10):
            history = _read_history(path)
            previous = next((item for item in reversed(history) if item['case_id'] == case_id), None)
            if previous and all(previous[key] == entry[key] for key in
                                ('case_id', 'fingerprint', 'actor', 'decision', 'note')):
                # A retried request or double click must not fabricate another
                # audit event. A changed actor, note or decision remains a new event.
                return previous
            history.append(entry)
            storage._save_json(path, history)
    except (OSError, Timeout) as error:
        raise storage.DataStoreError('Chưa lưu được quyết định rà soát. Vui lòng thử lại.') from error
    return entry


def public_report(report):
    """Drop raw payloads/contact fields before returning a report through API."""
    if isinstance(report, dict):
        return {key: public_report(value) for key, value in report.items()
                if key not in {'raw', 'contact', 'images', 'description'}}
    if isinstance(report, (list, tuple)):
        return [public_report(value) for value in report]
    return report


def save_catalog_decision(*, references=(), **decision):
    # Hold the catalog lock through comparison and decision persistence, so a
    # concurrent edit cannot slip between version validation and audit write.
    with storage.transaction('properties'):
        report = scan_listings(load_properties(), references=references)
        return save_decision(report, **decision)
