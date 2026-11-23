"""Always-on screening queues real data, reuses evidence and recovers failures."""

import asyncio
import threading
import time

from homenest.listings import listing_integrity_service as service
from homenest.listings.listing_integrity_engine import scan_integrity
from homenest.listings.listing_integrity_store import IntegrityStore
from homenest.data import storage


def isolate(monkeypatch, tmp_path):
    monkeypatch.setenv('HOMENEST_INTEGRITY_DB', str(tmp_path / 'integrity.sqlite3'))
    monkeypatch.setattr(storage, 'DATA_FILE', tmp_path / 'properties.json')
    storage.save_properties([])


def test_requests_reuse_completed_scans_and_retry_failed_or_changed_data(monkeypatch, tmp_path):
    isolate(monkeypatch, tmp_path)
    monkeypatch.setattr(service, 'ensure_integrity_worker', lambda: None)
    monkeypatch.setattr(service, '_run_scan', lambda records, **_: scan_integrity(records))
    request = lambda: service.request_integrity_scan(actor='system:listing-integrity-agent', role='Admin')
    first = request()
    assert request()['job_id'] == first['job_id']
    assert service.process_integrity_jobs() == 1
    assert request()['job_id'] == first['job_id']
    assert service.integrity_summary()['automation']['enabled'] is True
    storage.save_properties([{'id': 1, 'title': 'New real listing', 'price': 2000000000, 'area': 80}])
    changed = request()
    assert changed['job_id'] != first['job_id']

    def fail(*args, **kwargs):
        raise RuntimeError('Transient scan failure')

    monkeypatch.setattr(service, '_run_scan', fail)
    service.process_integrity_jobs()
    assert IntegrityStore().job(changed['job_id'])['status'] == 'failed'
    retry = request()
    assert retry['job_id'] != changed['job_id']
    monkeypatch.setattr(service, '_run_scan', lambda records, **_: scan_integrity(records))
    service.process_integrity_jobs()
    assert IntegrityStore().job(retry['job_id'])['status'] == 'completed'
    assert service.integrity_summary()['stale'] is False


def test_monitor_starts_once_retries_and_stops_cleanly(monkeypatch, tmp_path):
    isolate(monkeypatch, tmp_path)
    monkeypatch.setattr(service, 'ensure_integrity_worker', lambda: None)
    monkeypatch.setattr(service, 'AUTO_SCAN_INTERVAL_SECONDS', .01)
    recovered = threading.Event()
    calls = []

    def request(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise storage.DataStoreError('Temporarily unavailable')
        recovered.set()

    monkeypatch.setattr(service, 'request_integrity_scan', request)
    monitor = service.ensure_integrity_monitor()
    try:
        assert service.ensure_integrity_monitor() is monitor
        assert recovered.wait(3), 'Monitor failed to recover after transient storage error'
        assert all(call == {'actor': 'system:listing-integrity-agent', 'role': 'Admin', 'source': 'catalog'}
                   for call in calls)
    finally:
        service.stop_integrity_monitor(monitor)
    assert not monitor['thread'].is_alive()


def test_monitor_scans_catalog_without_opening_admin_page(monkeypatch, tmp_path):
    isolate(monkeypatch, tmp_path)
    monkeypatch.setattr(service, 'AUTO_SCAN_INTERVAL_SECONDS', .05)
    monitor = service.ensure_integrity_monitor()
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            summary = service.integrity_summary()
            if summary.get('latest_snapshot_id'):
                break
            time.sleep(.05)
        assert summary.get('latest_snapshot_id'), 'Automatic scan did not complete'
        assert summary['latest_job']['requested_by'] == 'system:listing-integrity-agent'
        assert summary['latest_job']['status'] == 'completed'
        assert storage.load_properties() == []
    finally:
        service.stop_integrity_monitor(monitor)


def test_api_lifespan_owns_both_background_services(monkeypatch):
    import api
    from homenest.listings import publication_service
    calls = []
    monkeypatch.setattr(publication_service, 'ensure_publication_worker', lambda: calls.append('publication-start') or 'publication')
    monkeypatch.setattr(publication_service, 'stop_publication_worker', lambda handle: calls.append(handle + '-stop'))
    monkeypatch.setattr(service, 'ensure_integrity_monitor', lambda: calls.append('integrity-start') or 'integrity')
    monkeypatch.setattr(service, 'stop_integrity_monitor', lambda handle: calls.append(handle + '-stop'))

    async def exercise():
        async with api.application_lifespan(api.app):
            assert calls == ['publication-start', 'integrity-start']

    asyncio.run(exercise())
    assert calls == ['publication-start', 'integrity-start', 'integrity-stop', 'publication-stop']
