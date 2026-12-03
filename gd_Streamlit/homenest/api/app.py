"""HomeNest API application: middleware, error handling and route assembly."""

import os
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from starlette.requests import Request
from homenest.auth.auth_store import AccountStore
from homenest.valuation.micro_location_store import MicroLocationStoreError
from homenest.data.storage import DataStoreError, load_properties
from homenest.data.gateway import load_properties
from homenest.api import accounts, admin, valuation
from homenest.api.deps import current_principal, require_roles, actor_id
from homenest.api.models import MicroLocationValuationRequest
from homenest.api.valuation import is_comparable_listing
from homenest.community.feedback_api import create_feedback_router
from homenest.community.feedback_mail import deliver_feedback_notification, mail_configuration
from homenest.auth.password_reset_api import create_password_reset_router
from homenest.integrity.api import create_integrity_router
from homenest.portal.api import create_customer_router
from homenest.portal.repositories.store import PortalError
from homenest.graph.relationship_graph_api import create_relationship_graph_router
from homenest.government_land.government_land_api import create_government_land_router


@asynccontextmanager
async def application_lifespan(application):
    from homenest.publication.service import ensure_publication_worker, stop_publication_worker
    from homenest.integrity.service import ensure_integrity_monitor, stop_integrity_monitor
    from homenest.data.market_import import start_market_sync, stop_market_sync
    worker = ensure_publication_worker()
    integrity_monitor = ensure_integrity_monitor()
    market_sync = start_market_sync()
    try:
        yield
    finally:
        stop_market_sync(market_sync)
        stop_integrity_monitor(integrity_monitor)
        stop_publication_worker(worker)


app = FastAPI(title='HomeNest API', version='1.0.0', lifespan=application_lifespan,
              description='Tài khoản, quản trị người dùng và ước tính giá bất động sản HomeNest.')


@app.middleware('http')
async def protect_private_responses(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith('/api/v1/'):
        # Reports, personal data and login tokens must not survive in browser
        # caches or shared reverse proxies after an administrator signs out.
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Pragma'] = 'no-cache'
        response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


@app.exception_handler(DataStoreError)
async def data_store_error_handler(request: Request, error: DataStoreError):
    return JSONResponse(status_code=503, content={'detail': str(error)})


@app.exception_handler(MicroLocationStoreError)
async def micro_location_store_error_handler(request: Request, error: MicroLocationStoreError):
    return JSONResponse(status_code=503, content={'detail': str(error)})


@app.exception_handler(RequestValidationError)
async def safe_validation_error_handler(request: Request, error: RequestValidationError):
    # Raw inputs may include passwords, private coordinates or non-finite JSON
    # numbers. Echoing them exposes secrets and can break JSON error encoding.
    details = [{key: item[key] for key in ('loc', 'msg', 'type') if key in item}
               for item in error.errors()]
    return JSONResponse(status_code=422, content={'detail': details},
                        headers={'Cache-Control': 'no-store'})



@app.get('/health')
def health():
    properties = load_properties()
    comparable_count = sum(is_comparable_listing(property_) for property_ in properties)
    return {
        'status': 'ok',
        'service': 'homenest-valuation',
        'instance_id': os.environ.get('HOMENEST_RUN_INSTANCE'),
        'version': '1.0.0',
        'api_ready': True,
        'capabilities': {'account_settings': True, 'recommendation_preferences': True,
                         'micro_location_valuation': True, 'national_price_agent': True,
                         'listing_integrity_automation': True, 'unified_listing_review': True,
                         'customer_portal': True},
        'estimator_ready': True,
        'catalog_ready': bool(properties),
        'comparable_listing_count': comparable_count,
        'method': 'comparable-median-v1',
    }


app.include_router(accounts.router)
app.include_router(admin.router)
app.include_router(valuation.router)


# The feedback router receives the same authentication checks as other APIs.

app.include_router(create_feedback_router(
    current_principal, require_roles, actor_id,
    notify_callback=deliver_feedback_notification, mail_status_callback=mail_configuration))


app.include_router(create_password_reset_router(lambda: AccountStore()))

app.include_router(create_integrity_router(current_principal, require_roles, actor_id))



@app.exception_handler(PortalError)
async def customer_portal_error_handler(request: Request, error: PortalError):
    return JSONResponse(status_code=error.status, content={'detail': str(error)},
                        headers={'Cache-Control': 'no-store'})


def customer_micro_valuation(subject, principal):
    return valuation.micro_location_valuation(MicroLocationValuationRequest(subject=subject), principal)


app.include_router(create_customer_router(current_principal, require_roles, customer_micro_valuation))

app.include_router(create_relationship_graph_router(current_principal, require_roles))

app.include_router(create_government_land_router(current_principal, require_roles))
