"""Customer namespace authenticated exclusively by HomeNest's existing dependency."""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from homenest.data.gateway import gateway, load_properties
from customer_portal.schemas import (SearchFilters, SavedSearchRequest, PreviewRequest,
    SaveValuationRequest, ComparisonRequest, ReportRequest, ContactRequest, MethodComparisonRequest)
from customer_portal.repositories.store import CustomerStore, PortalError
from customer_portal.services.catalog import (public_catalog, listing_payload, own_listing_payload,
    matching_listings, transaction_unit, real_listing)
from customer_portal.services.valuation import create_snapshot
from customer_portal.services.contacts import own_messages, send_contact
from customer_portal.services.reports import build_pdf


def create_customer_router(current_principal, require_roles, micro_callback):
    router = APIRouter(prefix='/api/v1/customer', tags=['Customer Portal'])

    def customer(principal=Depends(current_principal)):
        require_roles(principal, 'User', 'Manager')
        # Streamlit identifies OIDC accounts by sub, internal accounts by email (=sub).
        # Prefix personal persistence with issuer to prevent cross-provider collisions.
        subject, issuer = principal.get('sub'), principal.get('iss')
        if not isinstance(subject, str) or not subject.strip() or not isinstance(issuer, str) or not issuer.strip():
            raise HTTPException(401, 'Định danh tài khoản không hợp lệ.')
        return {'principal': principal, 'identity': subject, 'owner': issuer + '|' + subject}

    User = Annotated[dict, Depends(customer)]

    @router.post('/listings/search')
    def search(filters: SearchFilters, user: User, page: int = Query(1, ge=1), page_size: int = Query(9, ge=1, le=27)):
        records, total = gateway.listings.search(filters, page, page_size)
        return {'total': total, 'items': [listing_payload(row) for row in records]}

    @router.get('/listings/{listing_id}')
    def detail(listing_id: int, user: User):
        record = next((row for row in public_catalog(load_properties()) if row.get('id') == listing_id), None)
        if record is None:
            raise PortalError('Tin không còn công khai.', 404)
        return {'listing': listing_payload(record)}

    @router.get('/my-listings')
    def mine(user: User):
        return {'items': [own_listing_payload(row) for row in gateway.listings.owned(user['principal'])]}

    @router.post('/comparison')
    def comparison(request: ComparisonRequest, user: User):
        catalog = {row['id']: row for row in public_catalog(load_properties())}
        if any(identifier not in catalog for identifier in request.listing_ids):
            raise PortalError('Một tin đã bị gỡ hoặc chưa được công khai. Vui lòng chọn lại.', 404)
        records = [catalog[identifier] for identifier in request.listing_ids]
        estimates = {}
        ml_estimates = {}
        if request.include_ml:
            from homenest.valuation.ml_gateway import ModelInputError
            from homenest.valuation.ml_prediction_client import MLPredictionAPIError
            CustomerStore().check_rate(user['owner'], 'ml_comparison', 20)
            for record in records:
                try:
                    result = gateway.predict(record)
                    ml_estimates[str(record['id'])] = {key: result.get(key) for key in
                        ('price', 'generated_at', 'method', 'status', 'model', 'unit_price_vnd_m2')}
                except (ModelInputError, MLPredictionAPIError) as error:
                    ml_estimates[str(record['id'])] = {'price': None, 'status': 'unavailable', 'message': str(error)}
        for snapshot in gateway.valuations.history(user['principal']):
            identifier = snapshot['subject'].get('listing_id')
            if (identifier in request.listing_ids and str(identifier) not in estimates
                    and transaction_unit(snapshot['subject']) == transaction_unit(catalog[identifier])
                    and snapshot.get('listing_created_at') == catalog[identifier].get('created_at')
                    and all(snapshot['subject'].get(key) == catalog[identifier].get(key) for key in ('type', 'area', 'location'))):
                estimates[str(identifier)] = {key: snapshot['result'].get(key) for key in ('price', 'generated_at', 'method', 'status')}
        return {'items': [listing_payload(row) for row in records],
            'same_price_unit': len({transaction_unit(row) for row in records}) == 1,
            'estimates': estimates, 'ml_estimates': ml_estimates,
            'estimate_note': 'Giá ước tính lấy từ snapshot gần nhất do bạn lưu cho tin này, có thời điểm riêng.'}

    @router.post('/valuation-previews', status_code=201)
    def preview(request: PreviewRequest, user: User):
        store = CustomerStore()
        store.check_rate(user['owner'], 'preview', 60)
        snapshot = create_snapshot(request, user['principal'], load_properties(), micro_callback)
        return {'preview': store.preview(user['owner'], snapshot)}

    @router.post('/valuation-methods')
    def compare_methods(request: MethodComparisonRequest, user: User):
        """Run every applicable engine on the same subject. Nothing is stored."""
        store = CustomerStore()
        store.check_rate(user['owner'], 'method_comparison', 30)
        records = load_properties()
        rental = (request.subject.get('status') == 'Cho thuê' or request.subject.get('transaction') == 'rent')
        outcomes = {}
        for mode in ('ml', 'basic', 'micro'):
            if rental and mode in {'ml', 'basic'}:
                outcomes[mode] = {'error': 'Phương pháp này chỉ hỗ trợ giá bán.'}
                continue
            try:
                snapshot = create_snapshot(PreviewRequest(mode=mode, subject=request.subject),
                                           user['principal'], records, micro_callback)
                outcomes[mode] = {'result': snapshot['result']}
            except PortalError as error:
                outcomes[mode] = {'error': str(error), 'status': error.status}
            except HTTPException as error:
                outcomes[mode] = {'error': str(error.detail), 'status': error.status_code}
        return {'methods': outcomes}

    @router.post('/valuations', status_code=201)
    def save_valuation(request: SaveValuationRequest, user: User):
        return {'valuation': CustomerStore().save_valuation(user['owner'], request.preview_id, request.request_id)}

    @router.get('/valuations')
    def history(user: User, query: str = Query('', max_length=200), property_type: str = Query('', max_length=80)):
        store = CustomerStore()
        records = store.list(user['owner'], 'valuation')
        return {'items': [row for row in records if (not property_type or row['subject'].get('type') == property_type)
            and query.casefold() in str(row['subject']).casefold()], 'total': store.count(user['owner'], 'valuation'),
            'history_limit': 500}

    @router.get('/valuations/{identifier}')
    def history_detail(identifier: UUID, user: User):
        return {'valuation': CustomerStore().get(user['owner'], 'valuation', identifier)}

    @router.delete('/valuations/{identifier}')
    def delete_history(identifier: UUID, user: User):
        CustomerStore().delete(user['owner'], 'valuation', identifier)
        return {'deleted': True}

    @router.get('/valuations/{identifier}/pdf')
    def pdf(identifier: UUID, user: User):
        snapshot = CustomerStore().get(user['owner'], 'valuation', identifier)
        return Response(build_pdf(snapshot), media_type='application/pdf',
            headers={'Content-Disposition': f'attachment; filename="homenest-{identifier}.pdf"'})

    @router.get('/saved-searches')
    def searches(user: User):
        return {'items': CustomerStore().list(user['owner'], 'search')}

    def store_search(request, user, identifier=None):
        return {'search': CustomerStore().save_search(user['owner'], request.model_dump(),
            matching_listings(load_properties(), request.filters), identifier)}

    @router.post('/saved-searches', status_code=201)
    def add_search(request: SavedSearchRequest, user: User):
        return store_search(request, user)

    @router.post('/saved-searches/{identifier}')
    def edit_search(identifier: UUID, request: SavedSearchRequest, user: User):
        return store_search(request, user, identifier)

    @router.delete('/saved-searches/{identifier}')
    def delete_search(identifier: UUID, user: User):
        CustomerStore().delete(user['owner'], 'search', identifier)
        return {'deleted': True}

    @router.post('/notifications/refresh')
    def refresh(user: User):
        store, records = CustomerStore(), load_properties()
        matches = {row['id']: matching_listings(records, SearchFilters(**row['filters'])) for row in store.list(user['owner'], 'search')}
        store.refresh_notifications(user['owner'], matches)
        return {'refreshed': True}

    @router.get('/notifications')
    def notifications(user: User):
        store = CustomerStore()
        catalog = {store.listing_key(row): row for row in public_catalog(load_properties())}
        searches = {row['id']: row for row in store.list(user['owner'], 'search')}
        items = []
        for row in store.notifications(user['owner']):
            record, saved = catalog.get(row['listing_key']), searches.get(row['search_id'])
            # Withdrawn or edited/nonmatching listings disappear from notification text too.
            if record and saved and matching_listings([record], SearchFilters(**saved['filters'])):
                items.append({**row, 'title': record.get('title'), 'search_name': saved['name']})
        return {'items': items, 'email_enabled': False}

    @router.post('/notifications/{search_id}/{listing_key}/read')
    def read_notification(search_id: UUID, listing_key: str, user: User):
        if len(listing_key) != 64:
            raise PortalError('Mã thông báo không hợp lệ.')
        CustomerStore().mark_read(user['owner'], search_id, listing_key)
        return {'read': True}

    @router.post('/reports', status_code=201)
    def report(request: ReportRequest, user: User):
        if not any(row.get('id') == request.listing_id for row in public_catalog(load_properties())):
            raise PortalError('Tin không còn công khai để phản ánh.', 404)
        payload = request.model_dump(exclude={'request_id'})
        result = CustomerStore().report(user['owner'], payload, request.request_id)
        return {'report': {key: value for key, value in result.items() if key != 'fingerprint'}}

    @router.get('/reports')
    def reports(user: User):
        return {'items': [{key: value for key, value in row.items() if key != 'fingerprint'}
                          for row in CustomerStore().list(user['owner'], 'report')]}

    @router.get('/contacts')
    def contacts(user: User):
        return {'items': own_messages(user['identity'])}

    @router.post('/contacts', status_code=201)
    def contact(request: ContactRequest, user: User):
        try:
            return {'message': send_contact(user['identity'], request, CustomerStore())}
        except OSError as error:
            raise PortalError('Chưa gửi được yêu cầu. Nội dung chưa được lưu; vui lòng thử lại.', 503) from error

    @router.get('/admin/reports')
    def admin_reports(principal=Depends(current_principal)):
        require_roles(principal, 'Admin')
        return {'items': [{key: value for key, value in row.items() if key != 'fingerprint'}
                          for row in CustomerStore().admin_reports()]}

    return router
