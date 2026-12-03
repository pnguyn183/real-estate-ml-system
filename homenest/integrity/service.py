"""Bounded background scans and administrator-only integrity review workflow."""

from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
import hashlib
from itertools import islice
import json
import logging
import math
from pathlib import Path
import subprocess
import sys
import threading
import time

from filelock import FileLock, Timeout

from homenest.paths import PROJECT_ROOT
from homenest.data import storage
from homenest.data.gateway import load_properties
from homenest.integrity.store import (ACTIONS, STATUSES, IntegrityStore, IntegrityStoreError,
    IntegrityNotFoundError, StaleIntegrityError, _admin, database_path, pending_state,
    public_value, safe_json)


StaleIntegrityReviewError = StaleIntegrityError
SCAN_TIMEOUT_SECONDS = 30
MAX_SCAN_INPUT = 20000  # matches homenest.integrity.engine.MAX_SCAN_RECORDS
MAX_CHILD_OUTPUT = 64 * 1024 * 1024  # about 1.3 KB of findings per listing at 20,000 listings
AUTO_SCAN_INTERVAL_SECONDS = 15
SOURCES = {'catalog', 'pipeline', 'combined', 'sample'}
UNIFIED_REVIEW_VERSION = 'unified-group-pair-v1'
_workers = {}
_workers_lock = threading.Lock()
_monitors = {}
_monitors_lock = threading.Lock()
_logger = logging.getLogger(__name__)


def _source(source):
    if not isinstance(source, str) or source not in SOURCES:
        raise ValueError('Nguồn quét cần là catalog, pipeline, combined hoặc sample.')
    return source


def _json_snapshot(value):
    """Quarantine non-JSON numeric values only in the private analysis copy."""
    if isinstance(value, Mapping):
        return {str(key): _json_snapshot(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_snapshot(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return '__invalid_nonfinite_number__'
    if isinstance(value, datetime):
        return value.isoformat()
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def source_fingerprint(records):
    values = [_json_snapshot(record) for record in islice(iter(records), MAX_SCAN_INPUT + 1)]
    encoded = sorted(safe_json(record) for record in values)
    return hashlib.sha256(safe_json(encoded).encode('utf-8')).hexdigest()


def _versions():
    from homenest.integrity.engine import ALGORITHM_VERSION, POLICY_VERSION
    return ALGORITHM_VERSION, POLICY_VERSION


def _source_records(source):
    _source(source)
    records, metadata = [], {'source': source, 'source_truncated': False}
    if source == 'sample':
        from homenest.review.review_sample_data import load_sample_records
        records = load_sample_records()
        metadata.update(sample_mode=True, sample_count=len(records))
    if source in {'catalog', 'combined'}:
        catalog = list(islice(iter(load_properties()), MAX_SCAN_INPUT + 1))
        metadata['catalog_count'] = len(catalog)
        metadata['source_truncated'] = len(catalog) > MAX_SCAN_INPUT
        records.extend(catalog)
    if source in {'pipeline', 'combined'}:
        from homenest.review.review_sources import MAX_SCAN_ROWS, load_pipeline_listings
        pipeline = load_pipeline_listings(limit=MAX_SCAN_ROWS, maximum=MAX_SCAN_ROWS)
        records.extend(pipeline['records'])
        metadata.update(pipeline_count=len(pipeline['records']), pipeline_fetched_at=pipeline['fetched_at'])
        metadata['source_truncated'] = metadata['source_truncated'] or bool(pipeline.get('truncated'))
    if len(records) > MAX_SCAN_INPUT:
        metadata['source_truncated'] = True
    return [_json_snapshot(record) for record in records[:MAX_SCAN_INPUT]], metadata


def _request_key(source, fingerprint, *, now=None):
    moment = now or datetime.now(timezone.utc)
    reference_revision = IntegrityStore().references(source)['revision'] if source != 'sample' else 0
    return hashlib.sha256(safe_json([source, fingerprint, *_versions(), UNIFIED_REVIEW_VERSION,
                                    reference_revision, moment.date().isoformat()]).encode()).hexdigest()


def request_integrity_scan(*, actor, role, source='catalog', force=False):
    actor = _admin(actor, role)
    source = _source(source)
    if type(force) is not bool:
        raise ValueError('Điều kiện quét lại chưa hợp lệ.')
    # Local capture is a short read; Mongo and pair analysis occur only in the
    # worker. The HTTP caller never supplies arbitrary source records.
    records = metadata = fingerprint = None
    if source in {'catalog', 'sample'}:
        if source == 'sample':
            # Only an explicit authenticated scan may initialize the optional
            # fixture source. Read-only routes never create or replace data.
            from homenest.review.review_sample_data import sample_data_dir, write_review_sample_dataset
            if not (sample_data_dir() / 'properties.json').is_file():
                write_review_sample_dataset()
        records, metadata = _source_records(source)
        fingerprint = source_fingerprint(records)
    request_key = _request_key(source, fingerprint or 'deferred-source-load')
    store = IntegrityStore()
    result = store.queue_job(source=source, actor=actor, request_key=request_key,
                             source_fingerprint=fingerprint, records=records,
                             metadata=metadata, force=force)
    # A fresh pipeline request must be able to see new records after completion.
    if source in {'pipeline', 'combined'} and result.get('reused') and result['status'] == 'completed':
        result = store.queue_job(source=source, actor=actor, request_key=request_key,
                                 records=None, metadata={}, force=True)
    ensure_integrity_worker()
    return result


def integrity_job(job_id):
    if not isinstance(job_id, str) or len(job_id) > 128:
        raise ValueError('Mã lượt quét chưa hợp lệ.')
    return IntegrityStore().job(job_id)


def _run_scan(records, *, timeout, sample_mode=False):
    process = subprocess.run([sys.executable, '-X', 'utf8', '-m',
                              'homenest.integrity.service', '--scan-child'],
        input=safe_json({'records': records, 'sample_mode': sample_mode}), capture_output=True, text=True, encoding='utf-8',
        timeout=max(.01, timeout), check=True, cwd=PROJECT_ROOT,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if len(process.stdout.encode('utf-8')) > MAX_CHILD_OUTPUT:
        raise ValueError('Kết quả quét vượt giới hạn cho phép.')
    report = json.loads(process.stdout)
    if (not isinstance(report, dict) or not isinstance(report.get('groups'), list)
            or not isinstance(report.get('snapshot_fingerprint'), str)
            or not isinstance(report.get('summary'), dict)):
        raise ValueError('Kết quả rà soát chưa hợp lệ.')
    return report


def process_integrity_jobs(*, limit=1, db_path=None):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('Số lượt quét cần từ 1 đến 100.')
    store = IntegrityStore(db_path)
    if not store.path.exists():
        return 0
    lock = FileLock(str(store.path.with_suffix('.worker.lock')))
    try:
        lock.acquire(timeout=0)
    except Timeout:
        return 0
    completed = 0
    try:
        for _ in range(limit):
            job = store.claim_job(stale_before=(datetime.now(timezone.utc) - timedelta(seconds=SCAN_TIMEOUT_SECONDS + 15)).isoformat())
            if job is None:
                break
            started = time.monotonic()
            try:
                if job.get('input_json') is not None:
                    records, metadata = json.loads(job['input_json']), json.loads(job['input_metadata'])
                else:
                    records, metadata = _source_records(job['source'])
                fingerprint = source_fingerprint(records)
                reference_set = store.references(job['source']) if job['source'] != 'sample' else {'records': [], 'revision': 0}
                report = _run_scan(records, timeout=SCAN_TIMEOUT_SECONDS - (time.monotonic() - started),
                                   sample_mode=job['source'] == 'sample')
                metadata.update(reference_revision=reference_set['revision'],
                                reference_count=len(reference_set['records']), unified_review_version=UNIFIED_REVIEW_VERSION)
                for group in report.get('groups', []):
                    group['engine_group_id'] = group['group_id']
                    group['group_id'] = job['source'] + ':' + group['group_id']
                    group['engine_fingerprint'] = group['fingerprint']
                    group['fingerprint'] = hashlib.sha256(safe_json([
                        group['fingerprint'], UNIFIED_REVIEW_VERSION, reference_set['revision'],
                        job['source'], report['snapshot_fingerprint'],
                    ]).encode()).hexdigest()
                for disposition in report.get('training_dispositions', {}).values():
                    disposition['group_ids'] = [job['source'] + ':' + identifier
                                                for identifier in disposition.get('group_ids', [])]
                    if disposition.get('group_id'):
                        disposition['group_id'] = job['source'] + ':' + disposition['group_id']
                report['source_metadata'] = metadata
                if metadata.get('source_truncated'):
                    report.setdefault('limitations', []).append('Nguồn chỉ được quét trong giới hạn; chưa bao phủ toàn bộ dữ liệu.')
                    report.setdefault('diagnostics', {})['source_truncated'] = True
                store.finish_job(job['job_id'], report, source_fingerprint=fingerprint,
                                 elapsed_seconds=round(time.monotonic() - started, 3),
                                 records=records, references=reference_set['records'])
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, RecursionError):
                store.fail_job(job['job_id'], elapsed_seconds=round(time.monotonic() - started, 3),
                    message='Chưa hoàn tất rà soát trong giới hạn. Dữ liệu gốc được giữ nguyên; admin có thể quét lại.')
            completed += 1
    finally:
        lock.release()
    return completed


def ensure_integrity_worker():
    path = database_path().resolve()
    with _workers_lock:
        current = _workers.get(str(path))
        if current and current['thread'].is_alive() and not current['stop'].is_set():
            return current
        event = threading.Event()
        def run():
            while not event.is_set() and database_path().resolve() == path:
                try:
                    process_integrity_jobs(db_path=path)
                except (IntegrityStoreError, OSError, ValueError):
                    pass
                event.wait(1.0)
        thread = threading.Thread(target=run, name='homenest-integrity-agent', daemon=True)
        result = {'thread': thread, 'stop': event, 'path': path}
        _workers[str(path)] = result
        thread.start()
        return result


def stop_integrity_worker(handle):
    if handle:
        handle['stop'].set()
        handle['thread'].join(timeout=2)


def ensure_integrity_monitor():
    """Keep catalog screening on, including when no admin has the page open.

    The request key includes source contents, policy versions and UTC date.
    Unchanged successful scans are reused across processes; failed scans are
    retried on the next pass. This service only creates review evidence.
    """
    path = database_path().resolve()
    data_path = Path(storage.DATA_FILE).resolve()
    with _monitors_lock:
        current = _monitors.get(str(path))
        if current and current['thread'].is_alive() and not current['stop'].is_set():
            return current
        event = threading.Event()
        worker = ensure_integrity_worker()

        def monitor():
            while (not event.is_set() and database_path().resolve() == path
                   and Path(storage.DATA_FILE).resolve() == data_path):
                try:
                    request_integrity_scan(actor='system:listing-integrity-agent', role='Admin', source='catalog')
                except (IntegrityStoreError, storage.DataStoreError, OSError, ValueError) as error:
                    _logger.warning('Automatic listing screening could not queue a scan: %s', type(error).__name__)
                event.wait(AUTO_SCAN_INTERVAL_SECONDS)

        thread = threading.Thread(target=monitor, name='homenest-integrity-monitor', daemon=True)
        handle = {'thread': thread, 'stop': event, 'path': path, 'worker': worker}
        _monitors[str(path)] = handle
        thread.start()
        return handle


def stop_integrity_monitor(handle):
    if handle:
        handle['stop'].set()
        handle['thread'].join(timeout=2)
        stop_integrity_worker(handle.get('worker'))


def _is_stale(snapshot):
    if snapshot is None:
        return False
    if snapshot['source'] in {'catalog', 'sample'}:
        records, _ = _source_records(snapshot['source'])
        if source_fingerprint(records) != snapshot['source_fingerprint']:
            return True
    reference_revision = IntegrityStore().references(snapshot['source'])['revision'] if snapshot['source'] != 'sample' else 0
    if reference_revision != snapshot.get('report', {}).get('source_metadata', {}).get('reference_revision', 0):
        return True
    generated = datetime.fromisoformat(snapshot['created_at'])
    return generated.date() != datetime.now(timezone.utc).date() or tuple(_versions()) != (
        snapshot['algorithm_version'], snapshot['policy_version'])


def _report(source='catalog'):
    _source(source)
    snapshot = IntegrityStore().latest_snapshot(source)
    if snapshot is None:
        return None, {'groups': [], 'summary': {}, 'listing_quality': {},
                      'training_dispositions': {}, 'limitations': ['Chưa có lượt quét hoàn tất cho nguồn này.']}
    report = snapshot['report']
    states = IntegrityStore().group_states(report.get('groups', []))
    for group in report.get('groups', []):
        group['review_state'] = states[group['group_id']]
    return snapshot, report


def _sample_manifest(report=None):
    """Expose the bounded, labeled fixture acceptance guide, never raw inputs."""
    from homenest.review.review_sample_data import load_sample_dataset, load_sample_evaluation, evaluate_sample_report
    dataset = load_sample_dataset()
    from homenest.listings.listing_review import normalize_listing
    from homenest.review.unified_review import _public_listing
    result = {'sample_dataset': dataset['metadata'], 'sample_scenarios': dataset['scenarios'],
              'sample_records': [{**_public_listing(normalize_listing(record)),
                  'sample_mode': True, 'is_synthetic': True, 'training_excluded': True}
                  for record in dataset['records']]}
    if report is not None:
        evaluation = evaluate_sample_report(dataset, report)
        evaluation['basis'] = 'current_snapshot'
        evaluation['generated_at'] = report.get('generated_at')
    else:
        evaluation = load_sample_evaluation()
        evaluation['basis'] = 'dataset_generation'
    result['sample_evaluation'] = {field: evaluation.get(field) for field in (
        'dataset_id', 'generated_at', 'scenario_count', 'matched_count', 'scenarios', 'basis')}
    return result


def integrity_summary(source='catalog'):
    snapshot, report = _report(source)
    states = [group['review_state'] for group in report.get('groups', [])]
    summary = {**report.get('summary', {}), 'groups_pending': sum(state['status'] in {'pending','verification_requested','manual_review'} for state in states),
        'groups_resolved': sum(state['status'] in {'resolved','excluded','not_duplicate'} for state in states)}
    result = {'summary': summary, 'latest_snapshot_id': snapshot['snapshot_id'] if snapshot else None,
            'snapshot_id': snapshot['snapshot_id'] if snapshot else None, 'source': source,
            'stale': _is_stale(snapshot), 'generated_at': report.get('generated_at'),
            'latest_job': IntegrityStore().latest_job(source), 'limitations': report.get('limitations', []),
            'automation': {'enabled': source == 'catalog', 'interval_seconds': AUTO_SCAN_INTERVAL_SECONDS}}
    if source == 'sample':
        try:
            result.update(_sample_manifest(report if snapshot else None))
        except (OSError, ValueError):
            result['sample_dataset'] = {'available': False}
    return result


OPEN_STATUSES = {'pending', 'verification_requested', 'manual_review'}
MEMBER_SOURCES = {'', 'catalog', 'homenest', 'member', 'user'}


def member_origin(member):
    """'member' for a listing posted in HomeNest, 'market' for collected web data."""
    source = member.get('source') if isinstance(member, Mapping) else None
    return 'member' if not isinstance(source, str) or source.strip().lower() in MEMBER_SOURCES else 'market'


def group_origin(group):
    origins = {member_origin(member) for member in group.get('members', [])}
    return 'mixed' if len(origins) > 1 else next(iter(origins), 'member')


def list_integrity_groups(*, source='catalog', page=1, page_size=20, status='all',
                          confidence='all', conflict='all', sort='priority', query='', origin='all'):
    if (type(page) is not int or page < 1 or type(page_size) is not int or not 1 <= page_size <= 100
            or origin not in {'all', 'member', 'market', 'mixed'}
            or status not in STATUSES | {'all', 'open'} or confidence not in {'all','high','medium','low','manual'}
            or sort not in {'priority','newest','confidence','members'} or not isinstance(query, str)
            or len(query) > 200 or not isinstance(conflict, str) or len(conflict) > 100):
        raise ValueError('Bộ lọc hoặc phân trang nhóm tin chưa hợp lệ.')
    snapshot, report = _report(source)
    groups = report.get('groups', [])
    if status == 'open':
        groups = [group for group in groups if group['review_state']['status'] in OPEN_STATUSES]
    elif status != 'all':
        groups = [group for group in groups if group['review_state']['status'] == status]
    if origin == 'member':
        groups = [group for group in groups if group_origin(group) in {'member', 'mixed'}]
    elif origin != 'all':
        groups = [group for group in groups if group_origin(group) == origin]
    if confidence != 'all':
        groups = [group for group in groups if group.get('duplicate_confidence', {}).get('level') == confidence]
    if conflict != 'all':
        groups = [group for group in groups if any(item.get('code') == conflict for item in group.get('conflicts', []))]
    if query.strip():
        from homenest.listings.listing_review import _norm
        needle = _norm(query)
        groups = [group for group in groups if needle in _norm(' '.join(str(member.get(field) or '')
            for member in group.get('members', []) for field in ('id','title','address','location','key')) + ' ' + group['group_id'])]
    if sort == 'newest':
        groups.sort(key=lambda group: group.get('detected_at', ''), reverse=True)
    elif sort == 'members':
        groups.sort(key=lambda group: (-len(group['member_keys']), group['group_id']))
    elif sort == 'confidence':
        groups.sort(key=lambda group: (-group.get('duplicate_confidence', {}).get('score', 0), group['group_id']))
    else:
        # Groups that contain a listing posted in HomeNest come first: only
        # those can be edited or taken down by the administrator.
        groups.sort(key=lambda group: (group_origin(group) == 'market',
                                      -sum(item.get('training_critical') is True for item in group.get('conflicts', [])),
                                      -group.get('duplicate_confidence', {}).get('score', 0), group['group_id']))
    return {'items': public_value(groups[(page-1)*page_size:page*page_size]), 'total': len(groups),
            'page': page, 'page_size': page_size, 'source': source,
            'snapshot_id': snapshot['snapshot_id'] if snapshot else None, 'stale': _is_stale(snapshot)}


def integrity_group(group_id, source='catalog'):
    snapshot, report = _report(source)
    group = next((group for group in report['groups'] if group['group_id'] == group_id), None)
    if group is None:
        raise IntegrityNotFoundError('Nhóm không nằm trong lượt quét mới nhất của nguồn đã chọn.')
    from homenest.review.unified_review import group_pair_dossier
    captured = IntegrityStore().snapshot_inputs(snapshot['snapshot_id'])
    dossier = group_pair_dossier(group,
        captured['records'] if captured else group.get('members', []),
        references=captured['references'] if captured else (), generated_at=report['generated_at'],
        captured_source=captured is not None, sample_mode=source == 'sample',
        snapshot_groups=report.get('groups', []), listing_quality=report.get('listing_quality', {}))
    if source == 'sample':
        manifest = _sample_manifest(report)
        member_ids = {str(member.get('id')) for member in group.get('members', [])}
        dossier['sample_dataset'] = manifest['sample_dataset']
        dossier['sample_scenarios'] = [scenario for scenario in manifest['sample_scenarios']
            if member_ids.intersection(str(value) for value in scenario.get('listing_ids', []))]
    elif group.get('engine_group_id'):
        archived = IntegrityStore().audit(group_id=group['engine_group_id'], source=source)['items']
        for action in archived:
            dossier['legacy_history']['items'].append({**action, 'archived': True,
                'decision': action['action'], 'decision_label': 'Kiểm duyệt trước khi hợp nhất · ' + action['action']})
    return public_value({**group, **dossier,
        'listing_quality': {key: report.get('listing_quality', {}).get(key, {}) for key in group['member_keys']},
        'snapshot_id': snapshot['snapshot_id'], 'source': source, 'sample_mode': source == 'sample',
        'stale': _is_stale(snapshot)})


def _validate_current(group, metadata):
    snapshot = IntegrityStore().latest_snapshot(metadata['source'])
    if snapshot is None or metadata['snapshot_id'] != snapshot['snapshot_id'] or _is_stale(snapshot):
        raise StaleIntegrityError('Nguồn tin hoặc phiên bản phân tích đã thay đổi. Quét lại trước khi quyết định.')
    if snapshot['source'] != 'catalog':
        # Revalidate external data on explicit mutation, never silently trust a
        # stale browser snapshot when the upstream source has changed.
        current, _ = _source_records(snapshot['source'])
        if source_fingerprint(current) != snapshot['source_fingerprint']:
            raise StaleIntegrityError('Nguồn pipeline đã thay đổi; hãy quét lại trước khi xác nhận.')


def review_integrity_group(group_id, *, source='catalog', **decision):
    _source(source)
    # Hold the local catalog transaction through validation and state commit.
    with storage.transaction('properties'):
        return IntegrityStore().review(group_id, source=source,
                                       validate_current=_validate_current, **decision)


def revert_integrity_action(action_id, *, source='catalog', **decision):
    _source(source)
    with storage.transaction('properties'):
        return IntegrityStore().revert(action_id, source=source,
                                       validate_current=_validate_current, **decision)


def integrity_audit(*, page=1, page_size=20, group_id=None, source='catalog'):
    _source(source)
    return IntegrityStore().audit(page=page, page_size=page_size, group_id=group_id, source=source)


def integrity_export(source='catalog'):
    snapshot, report = _report(source)
    return public_value({**report, 'snapshot_id': snapshot['snapshot_id'] if snapshot else None,
                         'source': source, 'stale': _is_stale(snapshot)})


def integrity_references(source='catalog'):
    _source(source)
    references = IntegrityStore().references(source)
    return {key: references.get(key) for key in ('source', 'revision', 'count', 'updated_by', 'updated_at')}


def replace_integrity_references(*, source='catalog', actor, role, expected_revision, filename=None, content=None, clear=False):
    actor = _admin(actor, role)
    _source(source)
    if source == 'sample':
        raise ValueError('Bộ tình huống kiểm thử dùng nguồn đối chứng riêng; không nhập nguồn thị trường thật vào bộ mẫu.')
    if clear is not True:
        from homenest.review.review_sources import parse_market_upload, ReviewSourceError, MAX_BYTES
        if (not isinstance(filename, str) or not 1 <= len(filename) <= 200
                or not isinstance(content, str) or len(content.encode('utf-8')) > MAX_BYTES):
            raise ValueError('Tệp đối chứng UTF-8 cần nhỏ hơn hoặc bằng 2 MB và có tên hợp lệ.')
        try:
            records = parse_market_upload(content.encode('utf-8'), filename)
        except ReviewSourceError as error:
            raise ValueError(str(error)) from error
    else:
        records = []
    IntegrityStore().replace_references(records, source=source, actor=actor, expected_revision=expected_revision)
    # The reference mutation is durable even if a temporary source failure
    # prevents queueing. Metadata/summary clearly show the stale generation.
    try:
        job = request_integrity_scan(actor=actor, role=role, source=source)
    except (storage.DataStoreError, OSError, ValueError, RuntimeError):
        job = None
    return {**integrity_references(source), 'latest_job': job}


def training_review_state(report=None, *, source='catalog'):
    """No raw import can assert a persisted administrator decision."""
    snapshot, saved = _report(source)
    groups = report.get('groups', []) if isinstance(report, Mapping) else saved.get('groups', [])
    saved_groups = {group.get('engine_group_id', group['group_id']): group
                    for group in saved.get('groups', [])}
    states = {}
    stale = source == 'sample' or _is_stale(snapshot)
    if (isinstance(report, Mapping) and report.get('snapshot_fingerprint')
            and report['snapshot_fingerprint'] != saved.get('snapshot_fingerprint')):
        stale = True
    if source != 'sample' and not stale:
        for group in groups:
            identifier = group.get('engine_group_id', group['group_id'])
            previous = saved_groups.get(identifier)
            expected = group.get('engine_fingerprint', group['fingerprint'])
            if previous and previous.get('engine_fingerprint', previous['fingerprint']) == expected:
                states[identifier] = {'fingerprint': expected, 'review_state': previous['review_state']}
    return {'snapshot_id': snapshot['snapshot_id'] if snapshot else None, 'source': source,
            'algorithm_version': saved.get('algorithm_version'), 'policy_version': saved.get('policy_version'),
            'stale': stale, 'groups': states,
            'listing_fingerprints': {key: detail.get('listing_fingerprint') for key, detail in saved.get('training_dispositions', {}).items()}}


def _child_main():
    from homenest.integrity.engine import scan_integrity
    request = json.load(sys.stdin)
    records = request['records']
    sample_mode = request.get('sample_mode') is True
    if sample_mode:
        from homenest.review.review_sample_data import sample_analysis_records
        records = sample_analysis_records(records)
    result = scan_integrity(records)
    if sample_mode:
        for disposition in result.get('training_dispositions', {}).values():
            disposition['eligible'] = disposition['base_eligible'] = False
            disposition['reason_codes'] = sorted(set(disposition.get('reason_codes', []) + ['isolated_sample_dataset']))
            disposition['base_reason_codes'] = sorted(set(disposition.get('base_reason_codes', []) + ['isolated_sample_dataset']))
        result['summary']['training_eligible_count'] = 0
        result['sample_mode'] = True
    json.dump(result, sys.stdout, ensure_ascii=True, allow_nan=False)


if __name__ == '__main__' and sys.argv[1:] == ['--scan-child']:
    _child_main()
