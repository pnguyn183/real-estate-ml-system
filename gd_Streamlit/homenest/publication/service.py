"""Server-owned publication assessment and administrator decisions."""

from datetime import datetime, timezone
from contextlib import contextmanager
from collections.abc import Mapping
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
import threading
import time

from filelock import FileLock, Timeout

from homenest.paths import PROJECT_ROOT
from homenest.data import storage
from homenest.data.gateway import load_properties
from homenest.publication.reference_store import PublicationReferenceStore
from homenest.publication.duplicate_history import remember_submission, review_own_history
from homenest.publication.review_agent import REVIEW_SCHEMA_VERSION


REVIEW_TIMEOUT_SECONDS = 30
_workers = {}
_workers_lock = threading.Lock()


class PublicationRejectedError(ValueError):
    def __init__(self, report):
        self.report = report
        super().__init__(report.get('message') or 'Giá của bạn chưa hợp lệ theo quy tắc đăng tin.')


def _micro_evidence_path(data_path=None):
    configured = os.environ.get('HOMENEST_MICRO_LOCATION_DB')
    directory = Path(os.environ['HOMENEST_DATA_DIR']) if os.environ.get('HOMENEST_DATA_DIR') else Path(data_path or storage.DATA_FILE).parent
    return Path(configured) if configured else directory / 'micro_location.sqlite3'


def prepare_review_snapshot(record, snapshot, *, data_path=None, micro_store=None):
    """Bind private verified facts to this property; ignore uploaded trust flags."""
    from homenest.valuation.micro_location_store import MicroLocationStore, MicroLocationStoreError, property_fingerprint
    evidence, status = {}, 'missing'
    path = _micro_evidence_path(data_path)
    if micro_store is not None or path.is_file():
        try:
            store = micro_store or MicroLocationStore(path)
            entry = store.verified_feature_snapshot().get(str(record.get('id')), {})
            if entry and entry.get('record_fingerprint') == property_fingerprint(record):
                evidence, status = entry.get('features', {}), 'available'
        except (MicroLocationStoreError, OSError, ValueError, sqlite3.Error):
            status = 'unavailable'
    return {**snapshot, 'verified_micro_features': evidence, 'micro_evidence_status': status}


@contextmanager
def locked_micro_evidence(record):
    """Serialize verification/revocation against an administrator's commit."""
    from homenest.valuation.micro_location_store import MicroLocationStore
    store = MicroLocationStore(_micro_evidence_path())
    with store._connection() as connection:
        connection.execute('BEGIN IMMEDIATE')
        yield prepare_review_snapshot(record, {}, micro_store=store)


def request_publication_recheck(listing_id, *, actor, role, expected_fingerprint):
    if role != 'Admin' or not isinstance(actor, str) or not actor.strip():
        raise PermissionError('Chỉ quản trị viên đã xác thực mới được yêu cầu rà soát lại.')
    with storage.transaction('properties'):
        records = load_properties()
        record = next((item for item in records if item.get('id') == listing_id), None)
        if record is None or record.get('publication_status') != 'pending_price_review':
            raise ValueError('Chỉ rà soát lại tin đang chờ admin duyệt.')
        if not expected_fingerprint or _object(record.get('pricing_review')).get('fingerprint') != expected_fingerprint:
            raise ValueError('Hồ sơ đã thay đổi; hãy tải lại trước khi yêu cầu rà soát.')
        if _object(record.get('publication_review_job')).get('status') in {'queued', 'reviewing'}:
            raise ValueError('Hệ thống đang xử lý tin này. Hãy chờ kết quả.')
        queued = queue_publication(record)
        queued['publication_review_job']['requested_by'] = actor.strip()
        storage.save_properties([queued if item.get('id') == listing_id else item for item in records])
    ensure_publication_worker()
    return queued


def assess_publication(record, snapshot=None):
    from homenest.publication.review_agent import analyze_publication
    try:
        snapshot = snapshot if snapshot is not None else PublicationReferenceStore().snapshot(context=record)
        report = analyze_publication(record, prepare_review_snapshot(record, snapshot))
    except (OSError, sqlite3.Error, ValueError) as error:
        raise storage.DataStoreError('Chưa đọc được dữ liệu rà soát giá. Tin chưa được công khai; vui lòng thử lại sau.') from error
    if not isinstance(report, dict) or report.get('decision') not in {'passed', 'rejected', 'needs_review'}:
        raise storage.DataStoreError('Kết quả rà soát giá chưa hợp lệ. Tin chưa được công khai.')
    return {**report, 'reference_revision': snapshot['revision'],
            'checked_at': datetime.now(timezone.utc).isoformat()}


@contextmanager
def publication_assessment(record):
    # Call inside the properties transaction. No network work occurs here.
    try:
        with PublicationReferenceStore().locked_snapshot(context=record) as snapshot:
            yield assess_publication(record, snapshot)
    except (sqlite3.Error, OSError) as error:
        raise storage.DataStoreError('Chưa khóa được bảng giá để rà soát. Tin chưa được công khai; vui lòng thử lại.') from error


def set_publication_result(record, report):
    if report.get('decision') not in {'passed', 'rejected', 'needs_review'}:
        raise ValueError('Kết quả rà soát tin đăng chưa hợp lệ.')
    stamp = datetime.now(timezone.utc).isoformat()
    result = {**record, 'pricing_review': report,
              'publication_status': 'pending_price_review',
              'publication_review_job': {'status': 'completed', 'finished_at': stamp,
                                         'timeout_seconds': REVIEW_TIMEOUT_SECONDS,
                                         'record_fingerprint': report.get('record_fingerprint')}}
    # A previous administrative approval never survives changed listing facts.
    result.pop('admin_price_decision', None)
    result.pop('published_at', None)
    return result


def _stamp():
    return datetime.now(timezone.utc).isoformat()


def _fingerprint(record):
    from homenest.publication.price_review import listing_price_fingerprint
    return listing_price_fingerprint(record)


def _valid_core(record):
    from homenest.publication.review_agent import valid_core_listing
    return valid_core_listing(record)


def _object(value):
    return value if isinstance(value, dict) else {}


def auto_publication_blockers(record):
    """Reasons a reviewed listing may NOT be published without an administrator."""
    report = _object(record.get('pricing_review'))
    duplicate = _object(record.get('duplicate_review'))
    reasons = []
    if not _valid_core(record) or report.get('invalid_core_fields'):
        reasons.append('Giá, diện tích hoặc loại tin chưa hợp lệ.')
    if _object(report.get('publication_gate')).get('status') == 'blocked':
        reasons.append('Giá không hợp lý theo nguồn đối chiếu đã xác minh.')
    if report.get('price_flag') == 'unusual' or _object(report.get('market_check')).get('status') == 'unusual':
        reasons.append('Giá chào khác thường so với thị trường hoặc bảng giá đất Nhà nước.')
    if duplicate.get('status') != 'clear':
        reasons.append('Có dấu hiệu đăng lại hoặc chưa kiểm tra được lịch sử đăng tin.')
    if report.get('fingerprint') is None or report.get('record_fingerprint') != _fingerprint(record):
        reasons.append('Kết quả rà soát không khớp nội dung tin hiện tại.')
    return reasons


DECISIVE_RATIO = 4.0   # catalogue AND land table both say the price is 4x off: an input error
TYPO_RATIO = 10.0      # 10x off the median of the same ward alone: almost surely a typo (extra/missing zeros)


def auto_decision(record, mode):
    """What the agent may decide by itself: ('approve'|'request_changes'|None, reasons).

    None means the case is not clear enough and waits for an administrator. 'auto_decide'
    only acts with evidence: it publishes when a market or land-table reference exists and
    nothing is unusual, and sends a listing back only when the price is grossly wrong
    (10x off the ward median, or 4x off by both the catalogue and the land table).
    Duplicates and stale reviews always wait for a person.
    """
    blockers = auto_publication_blockers(record)
    if mode == 'auto_when_clear':
        return ('approve', []) if not blockers else (None, blockers)
    if mode != 'auto_decide':
        return None, []
    report = _object(record.get('pricing_review'))
    if _object(record.get('duplicate_review')).get('status') != 'clear':
        return None, ['Có dấu hiệu đăng lại hoặc chưa kiểm tra được lịch sử đăng tin.']
    if report.get('fingerprint') is None or report.get('record_fingerprint') != _fingerprint(record):
        return None, ['Kết quả rà soát không khớp nội dung tin hiện tại.']
    gate = _object(report.get('publication_gate'))
    if not _valid_core(record) or report.get('invalid_core_fields'):
        return 'request_changes', ['Giá, diện tích hoặc loại tin chưa hợp lệ.']
    if gate.get('status') == 'blocked':
        return 'request_changes', [str(gate.get('reason') or 'Giá không hợp lý theo nguồn đối chiếu đã xác minh.')]
    check = _object(report.get('market_check'))
    land = _object(report.get('government_evidence'))
    flags = [str(flag) for flag in (check.get('flags') or [])]
    unusual = report.get('price_flag') == 'unusual' or check.get('status') == 'unusual'
    catalog = _object(check.get('catalog'))
    try:
        unit = float(record['price']) / float(record['area'])
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return None, ['Chưa tính được đơn giá.']
    ratio = unit / float(catalog['unit_price_vnd_m2']) if catalog.get('unit_price_vnd_m2') else None
    has_land = land.get('status') == 'matched' and bool(land.get('high_vnd_m2'))
    if unusual:
        land_high = has_land and unit > float(land['high_vnd_m2']) * DECISIVE_RATIO
        floor = _object(land.get('comparison')).get('lowest_position_vnd_m2')
        land_low = has_land and bool(floor) and unit < float(floor)
        typo = (ratio is not None and catalog.get('scope') == 'phường/xã'
                and (ratio >= TYPO_RATIO or ratio <= 1 / TYPO_RATIO))
        agree = ratio is not None and ((ratio >= DECISIVE_RATIO and land_high)
                                       or (ratio <= 1 / DECISIVE_RATIO and land_low))
        if typo or agree:
            return 'request_changes', flags or ['Giá chào lệch rất xa mặt bằng khu vực.']
        return None, flags or ['Giá chào khác thường, cần quản trị viên xem xét.']
    if not catalog and not has_land:
        return None, ['Chưa có đủ tin cùng khu vực hoặc bảng giá đất để hệ thống tự kết luận.']
    return 'approve', []


def _auto_request_changes(record, reasons):
    stamp = _stamp()
    report = _object(record.get('pricing_review'))
    reason = ('HomeNest tự động trả lại tin để bạn kiểm tra giá: ' + ' '.join(reasons)
              + ' Nếu giá nhập nhầm, hãy sửa và gửi lại; nếu giá đúng, hãy ghi rõ lý do trong mô tả rồi gửi lại '
              'để quản trị viên xem.')[:2000]
    audit = {'decision': 'request_changes', 'actor': 'system:auto-decide', 'reviewed_at': stamp, 'reason': reason,
             'review_fingerprint': report.get('fingerprint'), 'reference_revision': report.get('reference_revision'),
             'duplicate_fingerprint': _object(record.get('duplicate_review')).get('fingerprint'),
             'duplicate_confirmed': False, 'duplicate_resolution': None, 'automatic': True}
    history = record.get('publication_history') if isinstance(record.get('publication_history'), list) else []
    result = {**record, 'publication_status': 'changes_requested', 'updated_at': stamp,
              'admin_price_decision': audit, 'publication_history': [*history[-19:], audit],
              'auto_publication': {'status': 'changes_requested', 'checked_at': stamp, 'reasons': reasons}}
    result.pop('published_at', None)
    return result


def _auto_publish(record):
    stamp = _stamp()
    report = _object(record.get('pricing_review'))
    audit = {'decision': 'approve', 'actor': 'system:auto-publish', 'reviewed_at': stamp,
             'reason': 'Hệ thống tự đăng: dữ liệu hợp lệ, giá không bất thường, không nghi đăng lại.',
             'review_fingerprint': report.get('fingerprint'), 'reference_revision': report.get('reference_revision'),
             'duplicate_fingerprint': _object(record.get('duplicate_review')).get('fingerprint'),
             'duplicate_confirmed': False, 'duplicate_resolution': None, 'automatic': True}
    history = record.get('publication_history') if isinstance(record.get('publication_history'), list) else []
    return {**record, 'publication_status': 'published', 'published_at': stamp, 'updated_at': stamp,
            'admin_price_decision': audit, 'publication_history': [*history[-19:], audit],
            'auto_publication': {'status': 'published', 'checked_at': stamp, 'reasons': []}}


def queue_publication(record):
    """Prepare a private durable job; caller commits this record before waking worker."""
    if not isinstance(record, dict) or not _valid_core(record):
        raise ValueError('Giá, diện tích và loại tin cần hợp lệ trước khi gửi bài đăng.')
    stamp, fingerprint, identifier = _stamp(), _fingerprint(record), secrets.token_urlsafe(18)
    queued_fingerprint = hashlib.sha256((fingerprint + identifier).encode()).hexdigest()
    result = {**record, 'submitted_at': stamp, 'publication_status': 'pending_price_review',
              'publication_review_job': {'status': 'queued', 'queued_at': stamp,
                  'timeout_seconds': REVIEW_TIMEOUT_SECONDS, 'record_fingerprint': fingerprint, 'job_id': identifier},
              'pricing_review': {'decision': 'needs_review', 'fingerprint': queued_fingerprint,
                  'record_fingerprint': fingerprint, 'reference_revision': None,
                  'review_schema_version': REVIEW_SCHEMA_VERSION,
                  'publication_gate': {'status': 'review', 'reason': 'Hệ thống đang chờ rà soát nguồn giá.'},
                  'advisory_only': True, 'recommendation': 'insufficient_data',
                  'summary': 'Đã nhận tin. Hệ thống đang chờ rà soát dữ kiện và nguồn giá để gửi nhận xét cho admin.',
                  'message': 'Tin đang chờ agent rà soát và admin phê duyệt; chưa công khai.',
                  'reasons': [], 'warnings': [], 'checks': [], 'government_candidates': [],
                  'verification_needed': [], 'invalid_core_fields': False},
              'duplicate_review': {'status': 'pending', 'matches': [], 'candidate_count': 0}}
    result.pop('admin_price_decision', None)
    result.pop('published_at', None)
    result.pop('auto_publication', None)
    return result


def _failed_report(record, *, revision=None, message=None):
    stamp = _stamp()
    fingerprint = _fingerprint(record)
    token = json.dumps([fingerprint, revision, stamp[:10], 'review_failed'])
    return {'decision': 'needs_review', 'fingerprint': hashlib.sha256(token.encode()).hexdigest(),
            'record_fingerprint': fingerprint, 'reference_revision': revision, 'checked_at': stamp,
            'review_schema_version': REVIEW_SCHEMA_VERSION,
            'publication_gate': {'status': 'review' if _valid_core(record) else 'blocked',
                                 'reason': 'Cần admin xác minh dữ liệu trước khi quyết định.'},
            'advisory_only': True, 'recommendation': 'insufficient_data', 'invalid_core_fields': not _valid_core(record),
            'summary': message or 'Hệ thống chưa hoàn tất rà soát trong thời gian cho phép. Tin vẫn riêng tư để admin kiểm tra thủ công.',
            'message': 'Chưa hoàn tất rà soát; admin cần đối chiếu hồ sơ và nguồn giá trước khi quyết định.',
            'reasons': [], 'warnings': [], 'checks': [], 'government_candidates': [],
            'verification_needed': ['Kiểm tra thủ công hồ sơ, vị trí và nguồn giá; kết quả agent chưa đầy đủ.']}


@contextmanager
def _job_records(path):
    """Bind a worker batch to its actual data file, independent of global reruns."""
    lock = storage._file_lock(path)
    try:
        lock.acquire(timeout=10)
    except (Timeout, OSError) as error:
        raise storage.DataStoreError('Chưa khóa được hàng chờ rà soát tin đăng.') from error
    try:
        # Starting a worker must never initialize a sample catalog.
        records = (storage._read_json(path, list, record_type=Mapping) if path.is_file() else [])
        yield [storage.normalize_property(record) for record in records]
    finally:
        lock.release()


def _claim_next_job(path):
    with _job_records(path) as records:
        for index, record in enumerate(records):
            job = _object(record.get('publication_review_job'))
            if record.get('publication_status') != 'pending_price_review':
                continue
            previous = _object(record.get('pricing_review'))
            # Additively migrate old pending rows and recover unqueued changes.
            # Public legacy listings are never altered by this worker.
            if (job.get('status') not in {'queued', 'reviewing', 'completed', 'failed'}
                    or (job.get('status') in {'completed', 'failed'}
                        and (previous.get('record_fingerprint') != _fingerprint(record)
                             or previous.get('review_schema_version') != REVIEW_SCHEMA_VERSION))):
                if _valid_core(record):
                    record = queue_publication(record)
                    job = record['publication_review_job']
                else:
                    report = _failed_report(record)
                    records[index] = {**record, 'pricing_review': report,
                        'publication_review_job': {'status': 'failed', 'finished_at': _stamp(),
                            'timeout_seconds': REVIEW_TIMEOUT_SECONDS,
                            'record_fingerprint': _fingerprint(record)}}
                    storage._save_json(path, records)
                    continue
            if job.get('status') not in {'queued', 'reviewing'}:
                continue
            # The cross-process worker lock proves a previous reviewing lease
            # is orphaned, so recovery need not wait for a fake progress timer.
            if job.get('record_fingerprint') != _fingerprint(record):
                if _valid_core(record):
                    record = queue_publication(record)
                    job = record['publication_review_job']
                else:
                    job = {**job, 'record_fingerprint': _fingerprint(record), 'job_id': secrets.token_urlsafe(18)}
            attempts = job.get('attempts', 0)
            attempts = attempts if type(attempts) is int and 0 <= attempts < 100000 else 0
            claim = {**record, 'publication_review_job': {**job, 'status': 'reviewing',
                      'started_at': _stamp(), 'attempts': attempts + 1}}
            records[index] = claim
            storage._save_json(path, records)
            return claim
    return None


def _run_analysis(record, snapshot, timeout):
    payload = json.dumps({'record': record, 'snapshot': snapshot}, ensure_ascii=True, allow_nan=False)
    result = subprocess.run([sys.executable, '-m', 'homenest.publication.review_agent'],
                            input=payload, capture_output=True, text=True, encoding='utf-8',
                            timeout=max(.01, timeout), check=True, cwd=PROJECT_ROOT,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if len(result.stdout) > 2_000_000:
        raise ValueError('Analysis output exceeded limit')
    report = json.loads(result.stdout)
    if (not isinstance(report, dict) or report.get('decision') not in {'passed', 'rejected', 'needs_review'}
            or report.get('record_fingerprint') != _fingerprint(record)
            or not isinstance(report.get('fingerprint'), str)):
        raise ValueError('Invalid agent result')
    return report


def process_pending_publications(*, limit=5):
    """Claim/recover durable jobs and review outside all property/reference locks."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('Số tin rà soát mỗi lượt cần từ 1 đến 100.')
    data_path = Path(storage.DATA_FILE).resolve()
    directory = data_path.parent
    directory.mkdir(parents=True, exist_ok=True)
    lock = FileLock(str(directory / '.publication-agent-worker.lock'))
    try:
        lock.acquire(timeout=0)
    except Timeout:
        return 0
    completed = 0
    try:
        for _ in range(limit):
            if Path(storage.DATA_FILE).resolve() != data_path:
                break
            record = _claim_next_job(data_path)
            if record is None:
                break
            started, snapshot, failed = time.monotonic(), None, False
            duplicate = {'status': 'needs_admin_review', 'matches': [], 'candidate_count': 0,
                         'history_available': False, 'verification_needed': ['Cần kiểm tra lịch sử bài đăng thủ công.']}
            try:
                remember_submission(record, data_path=data_path)
                with _job_records(data_path) as current_records:
                    observed_records = list(current_records)
                duplicate = review_own_history(record, observed_records, data_path=data_path)
                snapshot = PublicationReferenceStore(data_path.parent / 'publication_references.sqlite3').snapshot(context=record)
                remaining = REVIEW_TIMEOUT_SECONDS - (time.monotonic() - started)
                if remaining <= 0:
                    raise TimeoutError('Review deadline exceeded')
                report = _run_analysis(record, prepare_review_snapshot(record, snapshot, data_path=data_path), remaining)
            except (storage.DataStoreError, OSError, ValueError, sqlite3.Error, subprocess.SubprocessError, TimeoutError):
                failed = True
                report = _failed_report(record, revision=snapshot.get('revision') if snapshot else None)
            elapsed = round(time.monotonic() - started, 3)
            if Path(storage.DATA_FILE).resolve() != data_path:
                break
            with _job_records(data_path) as records:
                current = next((item for item in records if item.get('id') == record.get('id')), None)
                if (current is None or current.get('publication_status') != 'pending_price_review'
                        or _object(current.get('publication_review_job')).get('job_id') != record['publication_review_job'].get('job_id')
                        or _fingerprint(current) != _fingerprint(record)):
                    continue  # Edited/deleted/replaced jobs never receive old results.
                job = {**current['publication_review_job'], 'status': 'failed' if failed else 'completed',
                       'finished_at': _stamp(), 'elapsed_seconds': elapsed}
                if failed:
                    job['error'] = 'Chưa hoàn tất rà soát tự động. Admin cần kiểm tra thủ công hoặc yêu cầu rà soát lại.'
                updated = {**current, 'pricing_review': report, 'publication_review_job': job,
                           'duplicate_review': duplicate}
                mode = _object(_object(snapshot).get('policy')).get('publication_mode', 'manual') if snapshot else 'manual'
                if not failed and mode in ('auto_when_clear', 'auto_decide'):
                    verdict, reasons = auto_decision(updated, mode)
                    if verdict == 'approve':
                        updated = _auto_publish(updated)
                    elif verdict == 'request_changes':
                        updated = _auto_request_changes(updated, reasons)
                    else:
                        updated['auto_publication'] = {'status': 'held', 'checked_at': _stamp(), 'reasons': reasons}
                storage._save_json(data_path, [updated if item.get('id') == updated['id'] else item for item in records])
                completed += 1
    finally:
        lock.release()
    return completed


def ensure_publication_worker():
    """Start one lightweight daemon per process/data directory; safe to call on rerun."""
    path = Path(storage.DATA_FILE).resolve()
    with _workers_lock:
        existing = _workers.get(str(path))
        if existing is not None and existing['thread'].is_alive() and not existing['stop'].is_set():
            return existing
        stop = threading.Event()

        def work():
            while not stop.is_set() and Path(storage.DATA_FILE).resolve() == path:
                # API/web may both host a worker; the file lock serializes jobs.
                try:
                    process_pending_publications(limit=3)
                except (storage.DataStoreError, OSError, ValueError, sqlite3.Error):
                    pass  # Preserve queue; next pass recovers after transient I/O.
                stop.wait(1)

        thread = threading.Thread(target=work, name='homenest-publication-agent', daemon=True)
        handle = {'thread': thread, 'stop': stop, 'data_path': str(path)}
        _workers[str(path)] = handle
        thread.start()
        return handle


def stop_publication_worker(handle):
    if isinstance(handle, dict) and isinstance(handle.get('stop'), threading.Event):
        handle['stop'].set()
        handle['thread'].join(timeout=.2)


def decide_pending_publication(listing_id, *, decision, reason, actor, role, expected_fingerprint,
                               duplicate_confirmed=False):
    from homenest.publication.price_review import listing_price_fingerprint
    if role != 'Admin' or not isinstance(actor, str) or not actor.strip():
        raise PermissionError('Chỉ quản trị viên đã xác thực mới được duyệt tin.')
    if decision not in {'approve', 'reject', 'request_changes'} or type(duplicate_confirmed) is not bool:
        raise ValueError('Quyết định duyệt tin không hợp lệ.')
    if (not isinstance(reason, str) or not 10 <= len(reason.strip()) <= 2000
            or any(ord(char) < 32 and char not in '\n\t' for char in reason)):
        raise ValueError('Nhập lý do duyệt hoặc từ chối từ 10 đến 2.000 ký tự.')
    # Analyze the immutable snapshot before entering commit locks. The locks
    # below only validate versions and atomically save the administrator action.
    initial_records = load_properties()
    initial = next((item for item in initial_records if item.get('id') == listing_id), None)
    if initial is None or initial.get('publication_status') != 'pending_price_review':
        raise ValueError('Tin không còn trong hàng chờ. Hãy tải lại trước khi duyệt.')
    previous = _object(initial.get('pricing_review'))
    if (_object(initial.get('publication_review_job')).get('status') in {'queued', 'reviewing'}):
        raise ValueError('Hệ thống đang rà soát tin. Hãy chờ kết quả trước khi phê duyệt.')
    if (not isinstance(expected_fingerprint, str) or not expected_fingerprint
            or previous.get('fingerprint') != expected_fingerprint
            or previous.get('record_fingerprint') != listing_price_fingerprint(initial)):
        raise ValueError('Thông tin tin đăng đã thay đổi. Hãy rà soát lại trước khi duyệt.')
    if decision == 'approve' and not _valid_core(initial):
        raise ValueError('Giá hoặc diện tích không hợp lệ; cần sửa tin trước khi duyệt.')
    snapshot = PublicationReferenceStore().snapshot(context=initial)
    failed = _object(initial.get('publication_review_job')).get('status') == 'failed'
    report = (previous if failed and previous.get('reference_revision') == snapshot['revision']
              and previous.get('review_schema_version') == REVIEW_SCHEMA_VERSION
              else assess_publication(initial, snapshot))
    stale = False
    with storage.transaction('properties'):
        records = load_properties()
        current = next((item for item in records if item.get('id') == listing_id), None)
        if current is None or current.get('publication_status') != 'pending_price_review':
            raise ValueError('Tin không còn trong hàng chờ. Hãy tải lại trước khi duyệt.')
        if (_object(current.get('pricing_review')).get('fingerprint') != expected_fingerprint
                or listing_price_fingerprint(current) != listing_price_fingerprint(initial)):
            raise ValueError('Thông tin tin đăng đã thay đổi. Hãy rà soát lại trước khi duyệt.')
        duplicate = review_own_history(current, records)
        old_duplicate = _object(current.get('duplicate_review'))
        duplicate_changed = (duplicate.get('fingerprint') != old_duplicate.get('fingerprint')
            and (bool(old_duplicate.get('fingerprint')) or duplicate.get('status') == 'needs_admin_review'))
        with PublicationReferenceStore().locked_snapshot(context=current) as current_snapshot, locked_micro_evidence(current) as micro_snapshot:
            from homenest.national_price.national_price_agent import micro_evidence_fingerprint
            if (report.get('micro_evidence_fingerprint') is not None and
                    report['micro_evidence_fingerprint'] != micro_evidence_fingerprint(micro_snapshot)):
                raise ValueError('Bằng chứng vị trí vừa thay đổi. Hãy kiểm tra lại và xem hồ sơ mới trước khi duyệt.')
            if current_snapshot['revision'] != snapshot['revision']:
                raise ValueError('Nguồn giá vừa thay đổi trong lúc duyệt. Hãy tải lại và rà soát trước khi xác nhận.')
            if report['fingerprint'] != expected_fingerprint or duplicate_changed:
                updated = {**current, 'pricing_review': report, 'duplicate_review': duplicate,
                           'publication_review_job': {**_object(current.get('publication_review_job')),
                               'status': 'completed', 'finished_at': _stamp()}}
                stale = True
            else:
                if decision == 'approve' and _object(report.get('publication_gate')).get('status') == 'blocked':
                    raise ValueError('Giá không hợp lý theo nguồn đối chiếu phù hợp. Cần sửa giá hoặc căn cứ và rà soát lại trước khi phê duyệt.')
                duplicate_case = duplicate.get('status') == 'needs_admin_review'
                if decision == 'approve' and duplicate_case and duplicate_confirmed is not True:
                    raise ValueError('Tin trùng lịch sử cần admin đối chiếu bài gốc và xác nhận lý do cho phép đăng lại.')
                stamp = datetime.now(timezone.utc).isoformat()
                audit = {'decision': decision, 'reason': reason.strip(), 'actor': actor.strip(),
                         'reviewed_at': stamp, 'review_fingerprint': report['fingerprint'],
                         'reference_revision': report['reference_revision'],
                         'duplicate_fingerprint': duplicate.get('fingerprint'),
                         'duplicate_confirmed': bool(duplicate_case and duplicate_confirmed),
                         'duplicate_resolution': ('allowed_repost' if decision == 'approve' else decision)
                                                 if duplicate_case else None}
                history = current.get('publication_history', [])
                history = history if isinstance(history, list) else []
                updated = {**current, 'pricing_review': report, 'duplicate_review': duplicate, 'admin_price_decision': audit,
                           'publication_status': {'approve': 'published', 'reject': 'price_rejected',
                                                  'request_changes': 'changes_requested'}[decision],
                           'publication_history': [*history[-19:], audit], 'updated_at': stamp}
                if decision == 'approve':
                    updated['published_at'] = stamp
                else:
                    updated.pop('published_at', None)
            storage.save_properties([updated if item.get('id') == listing_id else item for item in records])
    if stale:
        raise ValueError('Nguồn giá hoặc chính sách đã thay đổi, hoặc lịch sử đăng tin có bằng chứng mới. '
                         'Kết quả rà soát đã được cập nhật; hãy kiểm tra và xác nhận lại quyết định.')
    return updated
