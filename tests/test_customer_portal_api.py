"""Real HomeNest auth/API/SQLite integration. All data stays in tmp_path."""
from copy import deepcopy
from datetime import datetime, timezone
import io
import sqlite3
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

import api
from tests.api_patch import monkeypatch_api
from homenest.auth import auth_store
from homenest.auth.auth_store import AccountStore
from homenest.auth.internal_auth import issue_token
from homenest.data import storage
from homenest.portal.repositories.store import CustomerStore, PortalError
from homenest.portal.schemas import SearchFilters
from homenest.portal.services.catalog import matching_listings, public_catalog
from homenest.listings.listing_address import address_catalog_metadata

BASE = '/api/v1/customer'


@pytest.fixture
def portal(tmp_path, monkeypatch):
    for key, path in {'DATA_DIR': tmp_path, 'DATA_FILE': tmp_path/'properties.json',
        'USERS_FILE': tmp_path/'users.json', 'MESSAGES_FILE': tmp_path/'messages.json',
        'FORUM_FILE': tmp_path/'forum.json', 'IMAGES_DIR': tmp_path/'images'}.items():
        monkeypatch.setattr(storage, key, path)
    storage.IMAGES_DIR.mkdir()
    monkeypatch.setenv('HOMENEST_DATA_DIR', str(tmp_path))
    monkeypatch.delenv('HOMENEST_MICRO_LOCATION_DB', raising=False)
    monkeypatch.setenv('AUTH_JWT_SECRET', 'customer-tests-only-key-which-is-longer-than-32-bytes')
    monkeypatch.setattr(auth_store, 'PBKDF2_ITERATIONS', 1000)
    accounts = AccountStore(tmp_path/'accounts.sqlite3')
    monkeypatch_api(monkeypatch, 'AccountStore', lambda: accounts)
    headers = {}
    for name, role in [('alice', 'User'), ('bob', 'User'), ('admin', 'Admin'), ('manager', 'Manager')]:
        user = accounts.create_account(f'{name}@example.test', name.title(), 'Test-Password-123', role)
        headers[name] = {'Authorization': 'Bearer ' + issue_token(user)['access_token']}
    now = datetime.now(timezone.utc).isoformat()
    canonical_address = 'Phường Tân Định, Thành phố Hồ Chí Minh'
    records = [{
        'id': index, 'property_uid': 'stable-property-' + str(index), 'title': f'Căn nhà kiểm thử thực {index}',
        'location': canonical_address, 'canonical_address': canonical_address,
        'address_catalog_version': address_catalog_metadata()['dataset_version'],
        'address_resolution_status': 'catalog_verified',
        'type': 'Nhà phố', 'status': 'Bán',
        'price': 4_000_000_000 + index*100_000_000, 'area': 80.0, 'bedrooms': 2, 'bathrooms': 1,
        'province': 'Thành phố Hồ Chí Minh', 'province_code': '79', 'ward': 'Phường Tân Định', 'ward_code': '26737',
        'publication_status': 'published', 'user_id': 'bob@example.test', 'created_at': now,
        'updated_at': now, 'contact': 'Public listing contact', 'description': 'Tài sản phục vụ kiểm thử độc lập',
        'pricing_review': {'secret': 'PRIVATE-EVIDENCE'}, 'audit_token': 'PRIVATE-AUDIT',
        'micro_location_evidence': {'secret': 'PRIVATE-REFERENCE'},
    } for index in range(1, 4)]
    records += [dict(records[0], id=4, property_uid='pending', publication_status='pending_price_review', user_id='alice@example.test'),
                dict(records[0], id=5, property_uid='synthetic', is_synthetic=True),
                dict(records[0], id=6, property_uid='rent', status='Cho thuê', rental_period='month', price=20_000_000)]
    storage.save_properties(records)
    records = storage.load_properties()
    storage.save_users({})
    storage.save_messages([])
    monkeypatch.setattr('homenest.valuation.micro_location_engine._optional_model', lambda subject: {'available': False})
    with TestClient(api.app, raise_server_exceptions=True) as client:
        # Prevent external/background work via the lifespan fixture below.
        yield client, headers, records, accounts


@pytest.fixture(autouse=True)
def no_background(monkeypatch):
    monkeypatch.setattr('homenest.publication.service.ensure_publication_worker', lambda: None)
    monkeypatch.setattr('homenest.integrity.service.ensure_integrity_monitor', lambda: None)


def post(client, headers, path, data, actor='alice'):
    return client.post(BASE+path, json=data, headers=headers[actor])


def preview(client, headers, **changes):
    payload = {'mode': 'basic', 'subject': {'location': 'Phường Tân Định, Thành phố Hồ Chí Minh', 'type': 'Nhà phố', 'area': 80, 'title': 'Nhà riêng của tôi'}}
    payload.update(changes)
    response = post(client, headers, '/valuation-previews', payload)
    assert response.status_code == 201, response.text
    return response.json()['preview']


def saved(client, headers):
    result = preview(client, headers)
    response = post(client, headers, '/valuations', {'preview_id': result['id'], 'request_id': str(uuid4())})
    assert response.status_code == 201, response.text
    return response.json()['valuation']


def test_auth_rbac_and_no_admin_decision_endpoint(portal):
    client, headers, _, _ = portal
    for path in ['/valuations', '/saved-searches', '/notifications', '/contacts', '/my-listings', '/reports']:
        assert client.get(BASE+path).status_code == 401
        assert client.get(BASE+path, headers=headers['admin']).status_code == 403
    assert client.get(BASE+'/admin/reports', headers=headers['alice']).status_code == 403
    assert client.get('/api/v1/admin/users', headers=headers['alice']).status_code == 403
    assert post(client, headers, '/listings/4/publish', {'publication_status': 'published'}).status_code == 404


def test_public_catalog_and_ownership_projections_do_not_leak_audit(portal):
    client, headers, records, _ = portal
    response = post(client, headers, '/listings/search', {})
    assert response.status_code == 200
    assert {row['id'] for row in response.json()['items']} == {1,2,3,6}
    for private in ['PRIVATE', 'pricing_review', 'audit_token', 'micro_location_evidence', 'property_uid', 'user_id']:
        assert private not in response.text
    assert client.get(BASE+'/listings/4', headers=headers['bob']).status_code == 404
    own = client.get(BASE+'/my-listings', headers=headers['alice']).json()['items']
    assert [row['id'] for row in own] == [4]
    assert 'pricing_review' not in own[0]
    assert storage.load_properties() == records


def test_search_validation_catalog_filters_and_units(portal):
    client, headers, records, _ = portal
    assert post(client, headers, '/listings/search', {'min_price': 10}).status_code == 422
    assert post(client, headers, '/listings/search', {'province_code': '99'}).status_code == 422
    assert post(client, headers, '/listings/search', {'province_code': '01', 'ward_code': '26740'}).status_code == 422
    matches = matching_listings(records, SearchFilters(transaction='sale', min_price=4.15e9, bedrooms=2, bathrooms=1, min_area=70))
    assert {row['id'] for row in matches} == {2,3}
    assert [row['id'] for row in matching_listings(records, SearchFilters(transaction='rent', rental_period='day'))] == []


def test_listing_search_backend_is_legacy_by_default_and_test_only(portal, monkeypatch):
    client, headers, _, _ = portal
    for key in ('HOMENEST_CUSTOMER_LISTINGS_BACKEND', 'HOMENEST_DATA_TARGET',
                'HOMENEST_DATABASE_URL'):
        monkeypatch.delenv(key, raising=False)
    legacy = post(client, headers, '/listings/search', {})
    assert legacy.status_code == 200

    monkeypatch.setenv('HOMENEST_CUSTOMER_LISTINGS_BACKEND', 'postgresql')
    monkeypatch.setenv('HOMENEST_DATA_TARGET', 'development')
    monkeypatch.setenv(
        'HOMENEST_DATABASE_URL',
        'postgresql://test:opaque@127.0.0.1:55432/homenest_dev',
    )
    rejected = post(client, headers, '/listings/search', {})
    assert rejected.status_code == 503
    assert rejected.json()['detail'] == 'Tìm kiếm PostgreSQL hiện chỉ được phép dùng cơ sở dữ liệu TEST.'


def test_test_only_listing_search_can_shadow_or_return_postgres_page(portal, monkeypatch):
    client, headers, records, _ = portal
    postgres_records = [row for row in records if row['id'] in {1, 2, 3, 6}]

    def fake_search(repository, filters, *, page, page_size):
        matches = matching_listings(postgres_records, SearchFilters(**filters))
        offset = (page - 1) * page_size
        return matches[offset:offset + page_size], len(matches)

    monkeypatch.setattr(
        'shared_data.repository.SharedDataRepository.search_public_listings', fake_search
    )
    monkeypatch.setenv('HOMENEST_DATA_TARGET', 'test')
    monkeypatch.setenv(
        'HOMENEST_DATABASE_URL',
        'postgresql://test:opaque@127.0.0.1:55433/homenest_test',
    )
    legacy = post(client, headers, '/listings/search', {'transaction': 'sale'})
    assert legacy.status_code == 200

    monkeypatch.setenv('HOMENEST_CUSTOMER_LISTINGS_BACKEND', 'shadow')
    shadow = post(client, headers, '/listings/search', {'transaction': 'sale'})
    assert shadow.status_code == 200
    assert shadow.json() == legacy.json()

    monkeypatch.setenv('HOMENEST_CUSTOMER_LISTINGS_BACKEND', 'postgresql')
    switched = post(client, headers, '/listings/search', {'transaction': 'sale'})
    assert switched.status_code == 200
    assert switched.json() == legacy.json()


def test_comparison_permissions_limit_and_rental_units(portal):
    client, headers, _, _ = portal
    for ids in ([1,2,3,4,6], [1,1], [1,4], [1,5], [999]):
        assert post(client, headers, '/comparison', {'listing_ids': ids}).status_code in {404,422}
    assert post(client, headers, '/comparison', {'listing_ids': [1,6]}).json()['same_price_unit'] is False
    assert post(client, headers, '/comparison', {'listing_ids': [1,2]}).json()['same_price_unit'] is True


def test_history_ownership_snapshot_and_idempotency(portal):
    client, headers, records, _ = portal
    result = preview(client, headers)
    key = str(uuid4())
    body = {'preview_id': result['id'], 'request_id': key}
    assert post(client, headers, '/valuations', body, 'bob').status_code == 404
    first = post(client, headers, '/valuations', body).json()['valuation']
    assert post(client, headers, '/valuations', body).json()['valuation'] == first
    path = BASE+'/valuations/'+first['id']
    for method, suffix in [('get', ''), ('get', '/pdf'), ('delete', '')]:
        assert getattr(client, method)(path+suffix, headers=headers['bob']).status_code == 404
    assert client.get(BASE+'/valuations', headers=headers['bob']).json()['items'] == []
    assert first['result'] == result['result']
    assert first['training_allowed'] is False
    storage.save_properties([dict(row, price=9_000_000_000) for row in records])
    assert client.get(path, headers=headers['alice']).json()['valuation'] == first
    new = preview(client, headers)
    assert new['result']['price'] != first['result']['price']
    assert post(client, headers, '/valuations', {'preview_id': new['id'], 'request_id': key}).status_code == 409
    assert client.delete(path, headers=headers['alice']).status_code == 200
    assert client.get(path, headers=headers['alice']).status_code == 404


def test_untrusted_prices_evidence_and_identity_cannot_be_submitted(portal):
    client, headers, _, _ = portal
    result = preview(client, headers)
    body = {'preview_id': result['id'], 'request_id': str(uuid4()), 'price': 1, 'owner': 'bob'}
    assert post(client, headers, '/valuations', body).status_code == 422
    assert post(client, headers, '/valuation-previews', {'mode': 'micro', 'subject': {'_server_record': {'verified': True}}}).status_code == 422
    overridden = preview(client, headers, subject={'listing_id': 1, 'area': 1, 'price': 1, 'status': 'Cho thuê'})
    assert overridden['subject']['area'] == 80
    assert overridden['subject']['price'] == 4_100_000_000
    assert 'PRIVATE' not in str(overridden)


def test_insufficient_data_and_micro_baseline_are_explicit(portal):
    client, headers, records, _ = portal
    missing = preview(client, headers, subject={'location': 'Nơi chưa có mẫu', 'type': 'Nhà phố', 'area': 80})
    assert missing['result']['status'] == 'insufficient_data'
    assert missing['result']['price'] is None
    micro = preview(client, headers, mode='micro', subject={'listing_id': 1})
    assert micro['result']['status'] == 'baseline_fallback'
    assert micro['result']['method'] == 'comparable-median-v1'
    assert micro['result']['model']['used'] is False
    storage.save_properties([])
    micro = preview(client, headers, mode='micro', subject={'type': 'Nhà phố', 'area': 80, 'location': 'Không có mẫu'})
    assert micro['result']['status'] == 'insufficient_data'
    assert micro['result']['price'] is None


def test_saved_search_ownership_update_and_notification_dedup(portal):
    client, headers, records, _ = portal
    body = {'name': 'Mua nhà', 'filters': {'transaction': 'sale', 'property_type': 'Nhà phố'}}
    response = post(client, headers, '/saved-searches', body)
    assert response.status_code == 201, response.text
    identifier = response.json()['search']['id']
    assert post(client, headers, '/saved-searches/'+identifier, body, 'bob').status_code == 404
    assert client.delete(BASE+'/saved-searches/'+identifier, headers=headers['bob']).status_code == 404
    assert client.get(BASE+'/saved-searches', headers=headers['bob']).json()['items'] == []
    post(client, headers, '/notifications/refresh', {})
    assert client.get(BASE+'/notifications', headers=headers['alice']).json()['items'] == []
    records.append(dict(records[0], id=7, property_uid='new-advert', title='Tin mới phù hợp thực tế'))
    records.append(dict(records[0], id=8, property_uid='new-pending', publication_status='pending_price_review'))
    storage.save_properties(records)
    for _ in range(3):
        assert post(client, headers, '/notifications/refresh', {}).status_code == 200
    items = client.get(BASE+'/notifications', headers=headers['alice']).json()['items']
    assert len(items) == 1 and items[0]['listing_id'] == 7
    endpoint = f"/notifications/{identifier}/{items[0]['listing_key']}/read"
    assert post(client, headers, endpoint, {}, 'bob').status_code == 404
    assert post(client, headers, endpoint, {}).status_code == 200
    assert client.get(BASE+'/notifications', headers=headers['alice']).json()['items'][0]['is_read'] == 1
    storage.save_properties([dict(row, publication_status='price_rejected') if row['id']==7 else row for row in records])
    assert client.get(BASE+'/notifications', headers=headers['alice']).json()['items'] == []
    updated = post(client, headers, '/saved-searches/'+identifier, {'name': 'Nhà thuê', 'filters': {'transaction': 'rent'}})
    assert updated.status_code == 200
    assert client.delete(BASE+'/saved-searches/'+identifier, headers=headers['alice']).status_code == 200
    with sqlite3.connect(storage.DATA_DIR/'customer_portal.sqlite3') as db:
        assert db.execute('SELECT count(*) FROM customer_matches').fetchone()[0] == 0


def test_report_rate_limit_idempotency_and_admin_queue_are_read_only(portal):
    client, headers, records, _ = portal
    body = {'listing_id': 1, 'category': 'price', 'content': 'Thông tin cần được kiểm tra lại', 'request_id': str(uuid4())}
    result = post(client, headers, '/reports', body)
    assert result.status_code == 201
    assert post(client, headers, '/reports', body).json()['report']['id'] == result.json()['report']['id']
    assert post(client, headers, '/reports', dict(body, request_id=str(uuid4()))).json()['report']['id'] == result.json()['report']['id']
    assert post(client, headers, '/reports', dict(body, publication_status='price_rejected')).status_code == 422
    for index in range(4):
        assert post(client, headers, '/reports', dict(body, content=f'Phản ánh độc lập số {index}', request_id=str(uuid4()))).status_code == 201
    assert post(client, headers, '/reports', dict(body, content='Yêu cầu vượt giới hạn cho phép', request_id=str(uuid4()))).status_code == 429
    queue = client.get(BASE+'/admin/reports', headers=headers['admin'])
    assert queue.status_code == 200 and len(queue.json()['items']) == 5
    assert storage.load_properties() == records
    assert client.get(BASE+'/reports', headers=headers['bob']).json()['items'] == []


def test_contacts_are_durable_scoped_and_do_not_invent_workflow(portal):
    client, headers, records, _ = portal
    body = {'request_id': str(uuid4()), 'listing_id': 1, 'subject': 'Hỏi thêm về tài sản', 'content': 'Tôi muốn trao đổi thời gian xem nhà.'}
    first = post(client, headers, '/contacts', body)
    assert first.status_code == 201, first.text
    assert post(client, headers, '/contacts', body).json()['message']['id'] == first.json()['message']['id']
    assert len(storage.load_messages()) == 1
    assert client.get(BASE+'/contacts', headers=headers['bob']).json()['items'][0]['direction'] == 'received'
    assert client.get(BASE+'/contacts', headers=headers['manager']).json()['items'] == []
    assert 'bob@example.test' not in first.text
    assert post(client, headers, '/contacts', dict(body, request_id=str(uuid4()), listing_id=4), 'bob').status_code == 404
    assert post(client, headers, '/contacts', dict(body, request_id=str(uuid4()), listing_id=None)).status_code == 201
    assert storage.load_messages()[-1]['to'] == 'support'
    assert storage.load_properties() == records


def test_pdf_uses_original_snapshot_and_vietnamese(portal, monkeypatch):
    client, headers, records, _ = portal
    snapshot = saved(client, headers)
    from homenest.portal.services.reports import font_path
    assert font_path().name == 'DejaVuSans.ttf'
    storage.save_properties([])
    monkeypatch.setattr('homenest.portal.services.valuation.estimate', lambda *args: pytest.fail('PDF must never revalue'))
    response = client.get(BASE+'/valuations/'+snapshot['id']+'/pdf', headers=headers['alice'])
    assert response.status_code == 200, response.text
    assert response.headers['cache-control'] == 'no-store'
    reader = PdfReader(io.BytesIO(response.content))
    text = '\n'.join(page.extract_text() for page in reader.pages)
    assert 'Báo cáo giá tham khảo' in text
    assert 'Nhà riêng của tôi' in text
    assert snapshot['id'] in text
    assert snapshot['result']['generated_at'] in text
    assert f"{snapshot['result']['price']:,.0f}".replace(',', '.') in text
    assert 'PRIVATE' not in text
    assert 'không phải chứng thư' in text


def test_database_migration_preserves_rows_and_rejects_future_version(tmp_path):
    path = tmp_path/'portal.sqlite3'
    store = CustomerStore(path)
    preview = store.preview('verified-owner', {'subject': {}, 'result': {}})
    assert CustomerStore(path).get('verified-owner', 'preview', preview['id']) == preview
    with sqlite3.connect(path) as connection:
        assert connection.execute('PRAGMA user_version').fetchone()[0] == 1
        connection.execute('PRAGMA user_version=99')
    with pytest.raises(PortalError) as error:
        store.list('verified-owner', 'preview')
    assert error.value.status == 503


def test_disabled_or_revoked_session_loses_customer_access(portal):
    client, headers, _, accounts = portal
    snapshot = saved(client, headers)
    accounts.change_own_password('alice@example.test', 'Test-Password-123', 'New-Test-Password-456', session_version=0)
    assert client.get(BASE+'/valuations/'+snapshot['id'], headers=headers['alice']).status_code == 401


def test_labeled_and_builtin_demo_inventory_is_excluded():
    assert public_catalog(storage.default_properties()) == []
    base = {'id':1, 'title':'Real separate property', 'area':80, 'price':1e9, 'status':'Bán'}
    for fields in ({'is_demo':True}, {'is_synthetic':True}, {'test_fixture':True}, {'source_type':'review_fixture'}, {'data_source':'demo'}):
        assert public_catalog([dict(base, **fields)]) == []


def test_legacy_valuation_and_batch_share_safe_inventory(portal):
    client, headers, _, _ = portal
    subject = {'location':'Phường Tân Định, Thành phố Hồ Chí Minh', 'type':'Nhà phố', 'area':80}
    response = client.post('/api/v1/valuations', json=subject, headers=headers['alice'])
    assert response.status_code == 200
    assert {row['id'] for row in response.json()['samples']} == {1,2,3}
    assert 'PRIVATE' not in response.text
    batch = client.post('/api/v1/valuations/batch', json={'subjects':[subject]}, headers=headers['manager'])
    assert batch.status_code == 200
    assert batch.json()['results'][0]['Số mẫu'] == 3
    assert client.get('/health').json()['capabilities']['customer_portal'] is True
    rental = client.post('/api/v1/valuations', json={**subject, 'status':'Cho thuê'}, headers=headers['alice'])
    assert rental.status_code == 422


def method_comparison(client, headers, subject, actor='alice'):
    return client.post(BASE + '/valuation-methods', json={'subject': subject}, headers=headers[actor])


def stored_previews():
    path = storage.DATA_DIR / 'customer_portal.sqlite3'
    if not path.exists():
        return 0
    with sqlite3.connect(path) as db:
        return db.execute("SELECT COUNT(*) FROM customer_documents WHERE kind='preview'").fetchone()[0]


def test_method_comparison_runs_each_engine_and_reports_ml_outage(portal, monkeypatch):
    client, headers, _, _ = portal
    monkeypatch.delenv('HOMENEST_ML_SERVICE_TOKEN', raising=False)
    subject = {'location': 'Phường Tân Định, Thành phố Hồ Chí Minh', 'province_code': '79',
               'ward_code': '26737', 'type': 'Nhà phố', 'area': 80, 'status': 'Bán'}
    before = stored_previews()
    response = method_comparison(client, headers, subject)
    assert response.status_code == 200, response.text
    methods = response.json()['methods']
    assert set(methods) == {'ml', 'basic', 'micro'}
    # The ML service is not configured: the error is explicit and no price is invented.
    assert 'result' not in methods['ml']
    assert 'ML' in methods['ml']['error']
    basic = methods['basic']['result']
    assert basic['method'] == 'comparable-median-v1'
    assert basic['sample_count'] == 3
    assert basic['price'] == pytest.approx(80 * 4_200_000_000 / 80)
    assert 'result' in methods['micro'] or 'error' in methods['micro']
    assert stored_previews() == before


def test_method_comparison_keeps_rentals_out_of_sale_only_engines(portal):
    client, headers, _, _ = portal
    subject = {'location': 'Phường Tân Định, Thành phố Hồ Chí Minh', 'type': 'Nhà phố', 'area': 80,
               'status': 'Cho thuê', 'transaction': 'rent', 'rental_period': 'month'}
    methods = method_comparison(client, headers, subject).json()['methods']
    assert methods['ml'] == {'error': 'Phương pháp này chỉ hỗ trợ giá bán.'}
    assert methods['basic'] == {'error': 'Phương pháp này chỉ hỗ trợ giá bán.'}
    assert 'micro' in methods


def test_method_comparison_requires_a_customer_account(portal):
    client, headers, _, _ = portal
    subject = {'location': 'Phường Tân Định, Thành phố Hồ Chí Minh', 'type': 'Nhà phố', 'area': 80}
    assert client.post(BASE + '/valuation-methods', json={'subject': subject}).status_code == 401
    assert method_comparison(client, headers, subject, actor='admin').status_code == 403


def test_method_comparison_rejects_invalid_subjects_per_method(portal):
    client, headers, _, _ = portal
    methods = method_comparison(client, headers, {'type': 'Nhà phố', 'area': -5}).json()['methods']
    assert all('error' in outcome for outcome in methods.values())
