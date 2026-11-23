"""Conservative integrity boundary for training and dataset exports.

Raw/source records are never rewritten. The engine recomputes findings; uploaded
quality scores, canonical IDs and claimed administrator decisions are ignored.
Only version-matched server review state can release a duplicate hold.
"""

from collections.abc import Mapping
from collections import Counter
import hashlib
from itertools import islice
import json
import math

from agents.safety import real_records


class IntegrityTrainingError(ValueError):
    """An integrity scan did not cover the requested training material."""


_UNTRUSTED_FIELDS = {'_review_normalized', '_review_source', 'integrity_review',
    'listing_integrity', 'integrity_training_eligible', 'integrity_canonical_key',
    'integrity_group_id', 'integrity_split_group', 'integrity_quality_score'}


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True,
                                    default=str, allow_nan=False).encode()).hexdigest()


def _pipeline_wrapper(record, source):
    raw = {key: value for key, value in record.items()
           if key not in _UNTRUSTED_FIELDS and not str(key).startswith('integrity_')}
    return {'_review_normalized': True, 'source': source, 'raw': raw}


def bounded_training_records(records):
    """Consume only one more than the integrity limit so truncation is detectable."""
    from homenest.listings.listing_integrity_engine import MAX_INPUT_RECORDS
    return list(islice(iter(records), MAX_INPUT_RECORDS + 1))


def _metadata_group(record, fallback):
    # Conservative split-only grouping does not assert duplicate identity. It
    # keeps declared stable property IDs together even when evidence is weak.
    for field in ('property_uid', 'property_id', 'cadastral_id'):
        value = record.get(field)
        if isinstance(value, (str, int)) and not isinstance(value, bool) and str(value).strip():
            return 'declared-property:' + _digest([field, str(value).strip()])
    return fallback


def filter_integrity_training_records(records, *, source='mongo', now=None,
                                       review_states=None):
    """Return a derived candidate layer and aggregate audit without raw contact."""
    if source not in {'catalog', 'mongo', 'market'}:
        raise ValueError('Unsupported integrity training source.')
    from homenest.listings.listing_integrity_engine import (MAX_INPUT_RECORDS, scan_integrity,
                                          integrity_listing_fingerprint)
    from homenest.listings.listing_review import normalize_listing
    source_records = bounded_training_records(records)
    material = [dict(record) for record in source_records if isinstance(record, Mapping)]
    invalid_source_records = len(source_records) - len(material)
    real_material = real_records(material)
    policy_excluded_records = len(material) - len(real_material)
    wrapped = [_pipeline_wrapper(record, source) for record in real_material]
    scan = scan_integrity(wrapped, now=now)
    diagnostics = scan.get('diagnostics') or {}
    partial = bool(len(source_records) > MAX_INPUT_RECORDS or scan.get('truncated') or diagnostics.get('truncated') or
                   diagnostics.get('input_truncated') or diagnostics.get('partial_scan'))
    dispositions = scan.get('training_dispositions') or {}
    if review_states is None:
        from homenest.listings.listing_integrity_service import training_review_state
        review_states = training_review_state(report=scan,
                                              source='pipeline' if source == 'mongo' else 'catalog')
    states = review_states.get('groups', review_states) if isinstance(review_states, Mapping) else {}
    groups = scan.get('groups') or []
    memberships = {}
    for group in groups:
        for key in group.get('member_keys', []):
            memberships.setdefault(key, []).append(group)
    accepted, excluded = [], Counter()
    if invalid_source_records:
        excluded['invalid_source_record'] += invalid_source_records
    if policy_excluded_records:
        excluded['upstream_real_data_policy'] += policy_excluded_records
    seen_keys = set()
    for original, item in zip(real_material, wrapped):
        try:
            normalized = normalize_listing(item)
            key = normalized['key']
        except (ValueError, TypeError, KeyError, OverflowError):
            excluded['invalid_identity_or_record'] += 1
            continue
        disposition = dispositions.get(key, {})
        reasons = list(disposition.get('reason_codes') or [])
        eligible = disposition.get('eligible') is True
        base_eligible = disposition.get('base_eligible', disposition.get('eligible')) is True
        base_reasons = list(disposition.get('base_reason_codes', disposition.get('reason_codes')) or [])
        fingerprint = disposition.get('listing_fingerprint')
        split_group = _metadata_group(original, key)
        if partial:
            eligible = False
            reasons.append('integrity_scan_incomplete')
        if not fingerprint:
            eligible = False
            reasons.append('integrity_record_not_scanned')
        elif fingerprint != integrity_listing_fingerprint(item):
            eligible = False
            reasons.append('integrity_identity_version_mismatch')
        identity_valid = bool(fingerprint and fingerprint == integrity_listing_fingerprint(item))
        if memberships.get(key):
            eligible = base_eligible and not partial and identity_valid
            reasons = list(base_reasons) + (['integrity_scan_incomplete'] if partial else [])
            if not identity_valid:
                reasons.append('integrity_identity_version_mismatch')
        for group in memberships.get(key, []):
            state_entry = states.get(group['group_id'], {}) if isinstance(states, Mapping) else {}
            state = state_entry.get('review_state', state_entry) if isinstance(state_entry, Mapping) else None
            unresolved = state.get('unresolved_critical_conflicts') if isinstance(state, Mapping) else None
            if (not isinstance(state_entry, Mapping) or state_entry.get('fingerprint') != group.get('fingerprint')
                    or not isinstance(state, Mapping) or not isinstance(unresolved, list)):
                eligible = False
                reasons.append('unresolved_or_stale_integrity_group')
                continue
            if key in (state.get('excluded_keys') or []) or key in (state.get('verification_keys') or []):
                eligible = False
                reasons.append('admin_integrity_hold')
                continue
            separate = state.get('status') == 'not_duplicate' or state.get('action') == 'MARK_AS_NOT_DUPLICATE'
            linked = state.get('duplicate_confirmed') is True
            canonical = state.get('canonical_key')
            if linked and canonical:
                split_group = 'confirmed-property:' + str(group['group_id'])
                if key != canonical:
                    eligible = False
                    reasons.append('confirmed_duplicate_reference')
                elif unresolved:
                    eligible = False
                    reasons.append('unresolved_critical_conflict')
                else:
                    eligible = eligible and base_eligible
            elif separate:
                eligible = eligible and base_eligible
            else:
                eligible = False
                reasons.append('duplicate_group_not_resolved')
        if key in seen_keys:
            eligible = False
            reasons.append('repeated_source_identity')
        if eligible:
            seen_keys.add(key)
            accepted.append({**{field: value for field, value in original.items()
                                if field not in _UNTRUSTED_FIELDS and not str(field).startswith('integrity_')},
                'integrity_listing_key': key, 'integrity_listing_fingerprint': fingerprint,
                'integrity_split_group': split_group,
                'integrity_algorithm_version': scan.get('algorithm_version'),
                'integrity_snapshot_fingerprint': scan.get('snapshot_fingerprint'),
                'integrity_target_kind': original.get('price_kind') or 'asking_price'})
        else:
            excluded.update(set(reasons or ['not_integrity_candidate']))
    report = {'algorithm_version': scan.get('algorithm_version'), 'policy_version': scan.get('policy_version'),
        'snapshot_fingerprint': scan.get('snapshot_fingerprint'), 'input_records': len(source_records),
        'eligible_records': len(accepted), 'excluded_records': len(source_records) - len(accepted),
        'exclusion_reasons': dict(sorted(excluded.items())), 'group_count': len(groups),
        'scan_complete': not partial, 'input_record_count_is_capped': len(source_records) > MAX_INPUT_RECORDS,
        'raw_records_modified': False,
        'quality_score_is_price_evidence': False, 'target_kind_default': 'asking_price'}
    return accepted, report


def integrity_holdout_indices(records, *, seed=42, test_fraction=0.2):
    """Split by stable property identity and precise spatial cells when available."""
    import numpy as np
    from sklearn.model_selection import GroupShuffleSplit
    if not 0 < test_fraction < 1 or len(records) < 2:
        raise ValueError('Need at least two independent properties for a holdout.')
    coordinates = []
    for record in records:
        latitude = record.get('latitude', record.get('lat'))
        longitude = record.get('longitude', record.get('lon', record.get('lng')))
        precision = str(record.get('coordinate_precision') or '').casefold()
        accuracy = record.get('coordinate_accuracy_m')
        precise = (precision in {'exact', 'rooftop', 'parcel', 'entrance'}
                   or type(accuracy) in (int, float) and math.isfinite(accuracy) and accuracy <= 30)
        if (not precise or type(latitude) not in (int, float) or type(longitude) not in (int, float)
                or not math.isfinite(latitude) or not math.isfinite(longitude)
                or not -90 <= latitude <= 90 or not -180 <= longitude <= 180):
            coordinates = []
            break
        coordinates.append((float(latitude), float(longitude)))
    spatial = len(coordinates) == len(records)

    parent = list(range(len(records)))

    def find(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    owners = {}
    for index, record in enumerate(records):
        tokens = [_metadata_group(record, f'row:{index}')]
        if spatial:
            latitude, longitude = coordinates[index]
            tokens.append(f'spatial:{math.floor(latitude / 0.02)}:{math.floor(longitude / 0.02)}')
        for token in tokens:
            if token in owners:
                parent[find(index)] = find(owners[token])
            else:
                owners[token] = index
    groups = [str(find(index)) for index in range(len(records))]
    if len(set(groups)) < 2:
        raise ValueError('Need at least two independent property/spatial groups for a holdout.')
    train, test = next(GroupShuffleSplit(n_splits=1, test_size=test_fraction, random_state=seed).split(
        np.arange(len(records)), groups=groups))
    removed = 0
    if spatial:
        test_coordinates = [coordinates[index] for index in test]
        filtered_train = []
        for index in train:
            latitude, longitude = coordinates[index]
            too_close = False
            for test_latitude, test_longitude in test_coordinates:
                lat1, lat2 = math.radians(latitude), math.radians(test_latitude)
                delta_lat = lat2 - lat1
                delta_lon = math.radians(test_longitude - longitude)
                term = math.sin(delta_lat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2
                if 6_371_008.8 * 2 * math.asin(math.sqrt(min(1.0, term))) < 300:
                    too_close = True
                    break
            if too_close:
                removed += 1
            else:
                filtered_train.append(index)
        train = filtered_train
    if len(train) == 0 or len(test) == 0:
        raise ValueError('The spatial/property buffer leaves too few independent records for a holdout.')
    if set(groups[index] for index in train) & set(groups[index] for index in test):
        raise IntegrityTrainingError('Property groups overlap across the holdout.')
    return train, test, {'method': 'spatial_property_group_holdout' if spatial else 'property_group_shuffle',
        'random_state': seed, 'train_split_groups': len({groups[index] for index in train}),
        'test_split_groups': len({groups[index] for index in test}),
        'property_overlap': 0, 'spatial_validation': spatial,
        'spatial_cell_degrees': 0.02 if spatial else None,
        'buffer_m': 300 if spatial else None, 'buffer_removed_train_records': removed}
