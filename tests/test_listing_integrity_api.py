from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from homenest.listings import listing_integrity_service
from homenest.listings.listing_integrity_api import create_integrity_router


def build_client():
    def current_principal(request: Request):
        return {'role': request.headers.get('x-role', 'User'), 'username': 'fixture-admin'}

    def require_roles(principal, *roles):
        if principal.get('role') not in roles:
            raise HTTPException(status_code=403, detail='Admin role required.')

    app = FastAPI()
    app.include_router(create_integrity_router(
        current_principal, require_roles, lambda principal: principal['username']
    ))
    return TestClient(app)


def test_summary_and_review_use_admin_auth_and_selected_source(monkeypatch):
    seen = {}

    def summary(*, source):
        seen['summary_source'] = source
        return {'source': source, 'summary': {}}

    def review(group_id, *, source, **decision):
        seen['review'] = (group_id, source, decision)
        return {'group_id': group_id, 'source': source}

    monkeypatch.setattr(listing_integrity_service, 'integrity_summary', summary)
    monkeypatch.setattr(listing_integrity_service, 'review_integrity_group', review)
    client = build_client()

    denied = client.get('/api/v1/admin/duplicates/summary?source=pipeline')
    assert denied.status_code == 403
    assert 'summary_source' not in seen

    headers = {'x-role': 'Admin'}
    response = client.get('/api/v1/admin/duplicates/summary?source=pipeline', headers=headers)
    assert response.status_code == 200
    assert response.json()['source'] == 'pipeline'
    assert seen['summary_source'] == 'pipeline'

    payload = {
        'action': 'LINK_AS_DUPLICATE',
        'note': 'TEST ONLY: đối chiếu bằng chứng của nhóm.',
        'expected_fingerprint': 'a' * 64,
        'expected_review_version': 0,
        'canonical_key': 'pipeline:listing-1',
        'resolved_conflict_codes': ['area_difference'],
        'idempotency_key': 'fixture-review-token',
    }
    response = client.post(
        '/api/v1/admin/duplicates/groups/DG-test/review?source=pipeline',
        headers=headers,
        json=payload,
    )
    assert response.status_code == 200
    group_id, source, decision = seen['review']
    assert (group_id, source) == ('DG-test', 'pipeline')
    assert decision['resolved_conflict_codes'] == ['area_difference']


def test_invalid_source_and_extra_review_fields_are_rejected():
    client = build_client()
    headers = {'x-role': 'Admin'}

    invalid_source = client.get('/api/v1/admin/duplicates/summary?source=external')
    assert invalid_source.status_code == 422

    payload = {
        'action': 'MARK_AS_NOT_DUPLICATE',
        'note': 'TEST ONLY: không trùng sau khi đối chiếu.',
        'expected_fingerprint': 'a' * 64,
        'expected_review_version': 0,
        'idempotency_key': 'fixture-review-token',
        'role': 'Admin',
    }
    invalid_body = client.post(
        '/api/v1/admin/duplicates/groups/DG-test/review?source=catalog',
        headers=headers,
        json=payload,
    )
    assert invalid_body.status_code == 422
