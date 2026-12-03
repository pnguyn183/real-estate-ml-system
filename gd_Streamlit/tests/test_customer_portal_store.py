"""Transaction, retry and snapshot edge cases independent of external services."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
import sqlite3
from uuid import uuid4

import pytest

from homenest.portal.repositories.store import CustomerStore, PortalError
from homenest.portal.editor_context import validate_context
from homenest.portal.services.valuation import safe_result
from homenest.portal.services.catalog import public_catalog


def test_concurrent_save_retries_create_one_snapshot(tmp_path):
    store = CustomerStore(tmp_path/'customer.sqlite3')
    preview = store.preview('issuer|alice', {'subject': {'area':80}, 'result': {'price':123}})
    request = str(uuid4())
    with ThreadPoolExecutor(max_workers=4) as pool:
        records = list(pool.map(lambda _: store.save_valuation('issuer|alice', preview['id'], request), range(8)))
    assert len({row['id'] for row in records}) == 1
    assert store.count('issuer|alice', 'valuation') == 1
    assert store.count('other-issuer|alice', 'valuation') == 0


def test_expired_preview_cannot_be_saved(tmp_path):
    store = CustomerStore(tmp_path/'customer.sqlite3')
    preview = store.preview('alice', {'subject': {}, 'result': {}})
    expired = (datetime.now(timezone.utc)-timedelta(days=2)).isoformat()
    with sqlite3.connect(store.path) as connection:
        connection.execute('UPDATE customer_documents SET created_at=? WHERE id=?', (expired, preview['id']))
    with pytest.raises(PortalError) as error:
        store.save_valuation('alice', preview['id'], str(uuid4()))
    assert error.value.status == 410
    assert store.count('alice', 'valuation') == 0


def test_rename_does_not_swallow_new_matches_and_concurrent_refresh_is_unique(tmp_path):
    store = CustomerStore(tmp_path/'customer.sqlite3')
    search = store.save_search('alice', {'name': 'Original', 'filters': {}}, [])
    record = {'id':1, 'property_uid':'stable-id', 'created_at':'2026-11-17'}
    store.save_search('alice', {'name':'Renamed', 'filters': {}}, [record], search['id'])
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _: store.refresh_notifications('alice', {search['id']:[record]}), range(8)))
    assert len(store.notifications('alice')) == 1
    assert store.notifications('bob') == []


def test_server_rejects_tampered_editor_context_and_never_verifies_declarations():
    base = dict(area_basis='land', access_type='alley', land_use=None, price_scope='whole_property',
        land_area_m2=80.0, alley_width_m=2.0, alley_depth_m=15.0, disadvantages=['flood_risk'])
    assert validate_context(base) == base
    assert 'verified' not in str(validate_context(base))
    for changed in ({'area_basis':'verified'}, {'alley_width_m':float('nan')}, {'disadvantages':['admin_approved']}, {'land_area_m2':True}):
        with pytest.raises(ValueError):
            validate_context(dict(base, **changed))


def test_result_projection_removes_internal_source_and_false_insufficient_prices():
    result = safe_result({'status':'insufficient_data', 'price':999, 'low':10, 'high':20,
        'samples': [{'id':1, 'contact':'personal', 'audit_token':'PRIVATE'}],
        'features': {'access_type': {'value':'alley', 'status':'declared',
            'source': {'kind':'listing_document', 'reference':'PRIVATE', 'verified_by':'admin', 'url':'file:///private.pdf'}}},
        'model': {'used':False, 'model_version':'not-actually-used', 'secret':'PRIVATE'}})
    assert result['price'] is None and result['low'] is None and result['high'] is None
    assert 'PRIVATE' not in str(result)
    assert 'personal' not in str(result)
    assert 'not-actually-used' not in str(result)


def test_missing_or_malformed_listing_identifiers_cannot_create_broken_customer_actions():
    assert public_catalog([{}, {'id':True}, {'id':'1'}, {'id':0}]) == []
