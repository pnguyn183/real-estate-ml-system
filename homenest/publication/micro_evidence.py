"""Server-verified micro-location evidence used by the publication review agent."""
from collections.abc import Mapping
from datetime import datetime, timezone
import hashlib
import json

from homenest.valuation.micro_location_engine import FEATURE_SPECS, normalize_micro_features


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
