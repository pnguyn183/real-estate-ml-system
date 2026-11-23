"""HomeNest valuation API. Catalog stays on the server, never supplied by callers."""
import math
import os
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated, Any, Literal

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator
from starlette.requests import Request

from homenest.auth.auth_store import AccountStore, validate_contact_email
from homenest.valuation.estimator import estimate
from homenest.auth.identity import resolve_role
from homenest.auth.internal_auth import (ensure_configured, is_internal_token, issue_token,
                           verify_internal_token)
from homenest.auth.oidc import role_settings_from_environment, verify_id_token
from homenest.valuation.prediction import estimate_batch, validate_subject
from homenest.valuation.micro_location_engine import (compare_micro_locations, location_feature_catalog,
                                   validate_micro_subject, value_micro_location)
from homenest.valuation.micro_location_store import (MicroLocationStore, MicroLocationStoreError,
                                  property_fingerprint)
from homenest.listings.publication_visibility import public_listings
from customer_portal.services.catalog import (public_catalog, listing_payload, real_listing,
                                               active_demo_dataset_id)
from homenest.data.storage import (DataStoreError, load_forum_posts, load_messages, load_properties,
                     load_users, save_users, transaction)
from homenest.data.gateway import load_properties
from homenest.review.review_service import (StaleReviewError, attach_decisions, public_report,
                            save_catalog_decision, scan_listings)
from homenest.auth.registration_profile import (normalize_registration_phone, normalize_registration_city,
                                  normalize_registration_purpose, normalize_registration_bio)
from homenest.recommendations.recommendation_preferences import normalize_recommendation_preferences
from homenest.auth.registration_verification_api import (RegistrationVerification, RegistrationResend,
    start_registration, resend_registration, verify_registration)

@asynccontextmanager
async def application_lifespan(application):
    from homenest.listings.publication_service import ensure_publication_worker, stop_publication_worker
    from homenest.listings.listing_integrity_service import ensure_integrity_monitor, stop_integrity_monitor
    worker = ensure_publication_worker()
    integrity_monitor = ensure_integrity_monitor()
    try:
        yield
    finally:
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


def current_principal(authorization: Annotated[str | None, Header()] = None):
    scheme, _, token = (authorization or '').partition(' ')
    if scheme.casefold() != 'bearer' or not token:
        raise HTTPException(401, 'Cần đăng nhập để sử dụng API.',
                            headers={'WWW-Authenticate': 'Bearer'})
    if is_internal_token(token):
        return verify_internal_token(token, AccountStore())
    claims = verify_id_token(token)
    return {
        **claims,
        'app_role': resolve_role(claims, **role_settings_from_environment()),
    }


def require_roles(principal, *roles):
    if principal['app_role'] not in roles:
        raise HTTPException(403, 'Tài khoản không có quyền thực hiện thao tác này.')


def is_comparable_listing(property_):
    from homenest.listings.publication_visibility import is_public_listing
    if (not is_public_listing(property_) or not real_listing(property_) or property_.get('status') != 'Bán'
            or not str(property_.get('location', '')).strip()
            or not str(property_.get('type', '')).strip()):
        return False
    try:
        price = float(property_['price'])
        area = float(property_['area'])
    except (KeyError, TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(price) and math.isfinite(area) and price > 0 and area > 0


class BatchRequest(BaseModel):
    subjects: list[dict[str, Any]] = Field(min_length=1, max_length=500)


class MicroLocationValuationRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    subject: dict[str, Any] = Field(min_length=1, max_length=32)


class MicroLocationListingReference(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    listing_id: int = Field(gt=0)


class MicroLocationCompareRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    left: MicroLocationListingReference
    right: MicroLocationListingReference


class MicroLocationEvidenceRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    features: dict[str, Any] = Field(min_length=1, max_length=18)
    sources: dict[str, dict[str, Any]] = Field(min_length=1, max_length=18)


class PriceReviewRecheckRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_fingerprint: str = Field(min_length=1, max_length=128)


class NationalPriceImportRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    filename: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=20 * 1024 * 1024)
    apply: bool = False
    verify_sources: bool = False


class ListingReviewDecisionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    case_id: str = Field(pattern=r'^[0-9a-f]{24}$')
    fingerprint: str = Field(pattern=r'^[0-9a-f]{64}$')
    decision: Literal['confirmed_duplicate', 'different_properties', 'needs_verification']
    note: str = Field(default='', max_length=2000)


class AccountCredentialsRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    email: str = Field(min_length=3, max_length=254)
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=12, max_length=128)


class RegisterRequest(AccountCredentialsRequest):
    phone: str
    city: str
    purpose: str
    bio: str

    @field_validator('phone', 'city', 'purpose', 'bio', mode='before')
    @classmethod
    def complete_profile(cls, value, info):
        normalizers = {
            'phone': normalize_registration_phone,
            'city': normalize_registration_city,
            'purpose': normalize_registration_purpose,
            'bio': normalize_registration_bio,
        }
        return normalizers[info.field_name](value)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class BrowserSessionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    # Validate all credential shapes uniformly as 401, including missing/null.
    browser_session: Any = None


class AdminCreateUserRequest(AccountCredentialsRequest):
    model_config = ConfigDict(extra='forbid')


class AdminUpdateUserRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    full_name: str = Field(min_length=1, max_length=120)
    phone: str = Field(default='', max_length=30)
    bio: str = Field(default='', max_length=2000)
    admin_note: str = Field(default='', max_length=2000)


class AdminStatusRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    is_active: StrictBool
    reason: str = Field(default='', max_length=1000)


class AdminPasswordRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    password: str = Field(min_length=12, max_length=128)
    reason: str = Field(min_length=1, max_length=1000)


class ProfileRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    full_name: str = Field(min_length=1, max_length=120)
    phone: str = Field(default='', max_length=30)
    bio: str = Field(default='', max_length=2000)
    contact_email: str = Field(default='', max_length=254)


class AccountSettingsRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    full_name: str = Field(min_length=1, max_length=120)
    phone: str = Field(default='', max_length=30)
    contact_email: str = Field(default='', max_length=254)
    bio: str = Field(default='', max_length=2000)
    city: str = ''
    purpose: str = ''
    default_listing_status: Literal['Bán', 'Cho thuê'] = 'Bán'
    page_size: int = 9
    header_background: Literal['default', 'cover', 'solid'] = 'cover'
    recommendation_preferences: dict[str, Any] = Field(default_factory=dict)

    @field_validator('recommendation_preferences', mode='before')
    @classmethod
    def valid_recommendation_preferences(cls, value):
        if value is None:
            raise ValueError('Tùy chọn gợi ý phải là một đối tượng dữ liệu hợp lệ.')
        return normalize_recommendation_preferences(value)

    @field_validator('city', 'purpose', mode='before')
    @classmethod
    def optional_signup_profile(cls, value, info):
        if isinstance(value, str):
            value = value.strip()
            if not value:
                return ''
        normalizer = normalize_registration_city if info.field_name == 'city' else normalize_registration_purpose
        return normalizer(value)

    @field_validator('page_size')
    @classmethod
    def supported_page_size(cls, value):
        if value not in {9, 18, 27}:
            raise ValueError('Số tin mỗi trang phải là 9, 18 hoặc 27.')
        return value


class AccountSessionConfirmation(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    current_password: str = Field(min_length=1, max_length=128)


class AccountPasswordRequest(AccountSessionConfirmation):
    new_password: str = Field(min_length=12, max_length=128)


def account_error(error):
    if isinstance(error, LookupError):
        return HTTPException(404, str(error))
    if isinstance(error, PermissionError):
        return HTTPException(403, str(error))
    return HTTPException(409 if 'đã được đăng ký' in str(error) else 422, str(error))


def managed_user(store, email):
    user = store.get_user(email)
    if user is None:
        raise HTTPException(404, 'Không tìm thấy tài khoản User này.')
    if user['role'] != 'User':
        raise HTTPException(403, 'Chỉ được quản lý tài khoản có vai trò User.')
    return user


def actor_id(principal):
    return str(principal.get('email') or principal.get('sub') or 'unknown')


def identity_user(user):
    return {key: value for key, value in user.items() if key != 'admin_note'}


def require_internal_account(principal):
    require_roles(principal, 'User', 'Manager', 'Admin')
    if principal.get('iss') != 'homenest-internal':
        raise HTTPException(403, 'Cài đặt này dành cho tài khoản đăng nhập bằng email/mật khẩu. '
                            'Vui lòng quản lý tài khoản OIDC tại nhà cung cấp đăng nhập.')


def account_settings_profile(user, profile):
    status = profile.get('default_listing_status')
    page_size = profile.get('page_size')
    background = profile.get('header_background')
    recommendation_fields = {}
    if 'recommendation_preferences' in profile:
        try:
            preferences = normalize_recommendation_preferences(profile['recommendation_preferences'])
        except ValueError:
            preferences = normalize_recommendation_preferences(None)
        recommendation_fields['recommendation_preferences'] = preferences
    return {
        'full_name': user['full_name'],
        'phone': str(profile.get('phone') or ''),
        'contact_email': str(profile.get('email', user['email']) or ''),
        'bio': str(profile.get('bio') or ''),
        **{field: str(profile.get(field) or '') for field in ('city', 'purpose') if field in profile},
        **recommendation_fields,
        'default_listing_status': status if status in ('Bán', 'Cho thuê') else 'Bán',
        'page_size': page_size if type(page_size) is int and page_size in {9, 18, 27} else 9,
        'header_background': background if background in ('default', 'cover', 'solid') else 'cover',
        'avatar_image': str(profile.get('avatar_image') or ''),
        'cover_image': str(profile.get('cover_image') or ''),
    }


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


@app.post('/api/v1/auth/register', status_code=202)
def register(request: RegisterRequest, http_request: Request, background_tasks: BackgroundTasks):
    return start_registration(request.model_dump(), http_request, background_tasks,
        account_factory=AccountStore, users_transaction=transaction, load_profiles=load_users)


@app.post('/api/v1/auth/register/resend')
def resend_signup_code(request: RegistrationResend, http_request: Request, background_tasks: BackgroundTasks):
    return resend_registration(request.challenge_id, http_request, background_tasks,
        account_factory=AccountStore, users_transaction=transaction, load_profiles=load_users)


@app.post('/api/v1/auth/register/verify', status_code=201)
def verify_signup_code(request: RegistrationVerification, http_request: Request):
    user = verify_registration(request.challenge_id, request.code, http_request,
        account_factory=AccountStore, users_transaction=transaction,
        load_profiles=load_users, persist_profiles=save_users)
    return {**identity_user(user), **issue_token(user, session_version=0)}


@app.post('/api/v1/auth/login')
def login(request: LoginRequest):
    store = AccountStore()
    authenticated = store.authenticate_session(request.email, request.password)
    if authenticated is None:
        raise HTTPException(401, "Email hoặc mật khẩu không chính xác.",
                            headers={'WWW-Authenticate': 'Bearer'})
    user, session_version = authenticated
    return {**identity_user(user), **issue_token(user, session_version=session_version)}


@app.get('/api/v1/auth/me')
def account_identity(principal: Annotated[dict, Depends(current_principal)]):
    if principal.get('iss') == 'homenest-internal':
        return {'user': identity_user(AccountStore().get_user(principal['email']))}
    return {'user': {
        'email': str(principal.get('email') or principal['sub']),
        'full_name': str(principal.get('name') or principal.get('email') or principal['sub']),
        'role': principal['app_role'],
        'is_active': True,
    }}


@app.post('/api/v1/auth/browser-session')
def create_browser_session(principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'User', 'Manager', 'Admin')
    if principal.get('iss') != 'homenest-internal':
        raise HTTPException(403, 'Phiên trình duyệt chỉ dành cho tài khoản đăng nhập bằng email/mật khẩu.')
    try:
        return AccountStore().create_browser_session(
            principal['email'], principal.get('session_version', 0), principal['exp'],
        )
    except ValueError as error:
        raise HTTPException(401, 'Phiên đăng nhập không hợp lệ hoặc đã hết hạn.') from error


@app.post('/api/v1/auth/browser-session/restore')
def restore_browser_session(request: BrowserSessionRequest):
    try:
        user, session_version, expires_at = AccountStore().restore_browser_session(request.browser_session)
    except ValueError as error:
        raise HTTPException(401, 'Phiên đăng nhập không hợp lệ hoặc đã hết hạn.') from error
    return {**identity_user(user), **issue_token(user, session_version=session_version, expires_at=expires_at)}


@app.post('/api/v1/auth/browser-session/revoke')
def revoke_browser_session(request: BrowserSessionRequest):
    try:
        AccountStore().revoke_browser_session(request.browser_session)
    except ValueError as error:
        raise HTTPException(401, 'Phiên đăng nhập không hợp lệ hoặc đã hết hạn.') from error
    return {'revoked': True}


@app.post('/api/v1/auth/profile')
def update_account_profile(request: ProfileRequest,
                           principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'User', 'Manager')
    if principal.get('iss') != 'homenest-internal':
        raise HTTPException(403, 'Hồ sơ này chỉ dành cho tài khoản đăng nhập bằng email/mật khẩu.')
    store = AccountStore()
    email = principal['email']
    try:
        contact_email = validate_contact_email(request.contact_email)
        profile = {'full_name': request.full_name.strip(), 'phone': request.phone.strip(),
                   'bio': request.bio.strip(), 'email': contact_email}
        with transaction('users'):
            users = load_users()
            users[email] = {**users.get(email, {}), **profile}
            user = store.update_profile(email, request.full_name, persist_profile=lambda: save_users(users))
    except (LookupError, PermissionError, ValueError) as error:
        raise account_error(error) from error
    except OSError as error:
        raise HTTPException(503, 'Không thể lưu hồ sơ cá nhân. Vui lòng thử lại.') from error
    return {'user': identity_user(user), 'profile': profile}


@app.get('/api/v1/account/settings')
def get_own_account_settings(principal: Annotated[dict, Depends(current_principal)]):
    require_internal_account(principal)
    user = AccountStore().get_user(principal['email'])
    if user is None or not user['is_active']:
        raise HTTPException(401, 'Phiên đăng nhập đã hết hiệu lực. Vui lòng đăng nhập lại.')
    return {'user': identity_user(user),
            'profile': account_settings_profile(user, load_users().get(user['email'], {}))}


@app.post('/api/v1/account/settings')
def update_own_account_settings(request: AccountSettingsRequest,
                                principal: Annotated[dict, Depends(current_principal)]):
    require_internal_account(principal)
    store = AccountStore()
    email = principal['email']
    try:
        profile = {
            'full_name': request.full_name.strip(), 'phone': request.phone.strip(),
            'email': validate_contact_email(request.contact_email), 'bio': request.bio.strip(),
            'default_listing_status': request.default_listing_status, 'page_size': request.page_size,
            'header_background': request.header_background,
            **{field: getattr(request, field) for field in ('city', 'purpose')
               if field in request.model_fields_set},
            **({'recommendation_preferences': request.recommendation_preferences}
               if 'recommendation_preferences' in request.model_fields_set else {}),
        }
        with transaction('users'):
            users = load_users()
            previous = users.get(email, {})
            if ('city' in request.model_fields_set
                    and 'recommendation_preferences' not in request.model_fields_set
                    and request.city.casefold() != ' '.join(str(previous.get('city') or '').split()).casefold()
                    and 'recommendation_preferences' in previous):
                try:
                    preferences = normalize_recommendation_preferences(previous['recommendation_preferences'])
                except ValueError:
                    preferences = normalize_recommendation_preferences(None)
                # An existing map centre belongs to the previous city. Keep the
                # other preferences and ask the member to confirm a new point.
                profile['recommendation_preferences'] = {**preferences, 'latitude': None, 'longitude': None}
            users[email] = {**users.get(email, {}), **profile}
            user = store.update_own_settings(
                email, request.full_name, session_version=principal.get('session_version', 0),
                persist_profile=lambda: save_users(users),
            )
    except PermissionError as error:
        raise HTTPException(401, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except OSError as error:
        raise HTTPException(503, 'Chưa lưu được cài đặt tài khoản. Vui lòng thử lại.') from error
    return {'user': identity_user(user), 'profile': account_settings_profile(user, users[email])}


@app.post('/api/v1/account/password')
def change_own_account_password(request: AccountPasswordRequest,
                                principal: Annotated[dict, Depends(current_principal)]):
    require_internal_account(principal)
    try:
        AccountStore().change_own_password(
            principal['email'], request.current_password, request.new_password,
            session_version=principal.get('session_version', 0),
        )
    except PermissionError as error:
        raise HTTPException(401, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return {'changed': True}


@app.post('/api/v1/account/sessions/revoke')
def revoke_own_account_sessions(request: AccountSessionConfirmation,
                                principal: Annotated[dict, Depends(current_principal)]):
    require_internal_account(principal)
    try:
        AccountStore().revoke_own_sessions(
            principal['email'], request.current_password,
            session_version=principal.get('session_version', 0),
        )
    except PermissionError as error:
        raise HTTPException(401, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return {'revoked': True}


@app.get('/api/v1/admin/listing-review')
def admin_listing_review(principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    return public_report(attach_decisions(scan_listings(load_properties())))


@app.post('/api/v1/admin/listing-review/decisions', status_code=201)
def admin_listing_review_decision(request: ListingReviewDecisionRequest,
                                 principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    raise HTTPException(410, 'Luồng kết luận từng cặp đã được hợp nhất. '
                        'Mở hồ sơ kiểm duyệt và ghi quyết định tại /api/v1/admin/duplicates/groups/{group_id}/review.')


def read_external_import_status():
    from shared_data.config import SharedDataConfigurationError
    from shared_data.external_data import ExternalDataRepository

    try:
        return ExternalDataRepository().read_admin_status()
    except SharedDataConfigurationError as error:
        raise HTTPException(
            503,
            'Sổ theo dõi dữ liệu ngoài chỉ khả dụng trên shared-data TEST được cô lập.',
        ) from error


@app.get('/api/v1/admin/external-data/status')
def admin_external_data_status(principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    return read_external_import_status()


@app.get('/api/v1/admin/users')
def admin_users(principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    return {'users': AccountStore().list_users()}


@app.get('/api/v1/admin/users/{email:path}')
def admin_user_detail(email: str, principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    store = AccountStore()
    user = managed_user(store, email)
    email = user['email']
    profile = load_users().get(email, {})
    public_fields = {'id', 'title', 'type', 'location', 'price', 'area', 'bedrooms',
                     'bathrooms', 'status', 'description', 'contact', 'created_at',
                     'user_id', 'rating', 'reviews', 'images'}
    listings = [{key: value for key, value in listing.items() if key in public_fields}
                for listing in load_properties() if listing.get('user_id') == email]
    posts = load_forum_posts()
    return {
        'user': user,
        'profile': {'full_name': user['full_name'], 'email': str(profile.get('email', email)),
                    'phone': str(profile.get('phone', '')), 'bio': str(profile.get('bio', '')),
                    **{field: str(profile[field]) for field in ('city', 'purpose') if field in profile}},
        'activity': {
            'listing_count': len(listings),
            'sale_count': sum(item.get('status') == 'Bán' for item in listings),
            'rent_count': sum(item.get('status') == 'Cho thuê' for item in listings),
            'favorite_count': len(profile.get('favorites', [])),
            'forum_post_count': sum(post.get('author_id') == email for post in posts),
            'forum_comment_count': sum(comment.get('author_id') == email
                                      for post in posts for comment in post.get('comments', [])),
            'support_request_count': sum(message.get('from') == email and message.get('to') == 'support'
                                         for message in load_messages()),
        },
        'listings': listings,
        'audit': store.audit_history(email),
    }


@app.post('/api/v1/admin/users', status_code=201)
def admin_create_user(request: AdminCreateUserRequest,
                      principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    try:
        user = AccountStore().create_account(request.email, request.full_name,
                                             request.password, 'User', actor=actor_id(principal))
    except ValueError as error:
        raise account_error(error) from error
    return {'user': user}


@app.post('/api/v1/admin/users/{email:path}/update')
def admin_update_user(email: str, request: AdminUpdateUserRequest,
                      principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    store = AccountStore()
    user = managed_user(store, email)
    if not request.full_name.strip():
        raise HTTPException(422, 'Họ và tên không được để trống.')
    try:
        with transaction('users'):
            users = load_users()
            users[user['email']] = {
                **users.get(user['email'], {}), 'email': users.get(user['email'], {}).get('email', user['email']),
                'full_name': request.full_name.strip(), 'phone': request.phone.strip(),
                'bio': request.bio.strip(),
            }
            user = store.update_user(user['email'], request.full_name, request.admin_note,
                                     actor=actor_id(principal), changed_fields=('phone', 'bio'),
                                     persist_profile=lambda: save_users(users))
    except (LookupError, PermissionError, ValueError) as error:
        raise account_error(error) from error
    except OSError as error:
        raise HTTPException(503, 'Không thể lưu hồ sơ người dùng. Vui lòng thử lại.') from error
    return {'user': user}


@app.post('/api/v1/admin/users/{email:path}/status')
def admin_user_status(email: str, request: AdminStatusRequest,
                      principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    try:
        user = AccountStore().set_user_status(email, request.is_active, request.reason,
                                              actor=actor_id(principal))
    except (LookupError, PermissionError, ValueError) as error:
        raise account_error(error) from error
    return {'user': user}


@app.post('/api/v1/admin/users/{email:path}/password')
def admin_user_password(email: str, request: AdminPasswordRequest,
                        principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    try:
        user = AccountStore().reset_user_password(email, request.password, request.reason,
                                                  actor=actor_id(principal))
    except (LookupError, PermissionError, ValueError) as error:
        raise account_error(error) from error
    return {'user': user}


@app.get('/api/v1/model')
def model_info(principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Manager')
    return {
        'name': 'Comparable listing median',
        'version': 'comparable-median-v1',
        'type': 'deterministic-estimator',
        'ready': True,
        'features_used': ['location', 'property_type', 'area'],
        'limitations': [
            'Uses asking prices from the HomeNest catalog, not confirmed transactions.',
            'Additional property attributes are not used to adjust the estimate.',
            'The sample range is not a calibrated confidence interval.',
        ],
    }


@app.post('/api/v1/valuations')
def valuation(subject: dict[str, Any],
              principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'User', 'Manager')
    if errors := validate_subject(subject):
        raise HTTPException(422, detail=errors)
    result = estimate(public_catalog(load_properties(), require_id=False), subject['location'], subject['type'], float(subject['area']))
    result['samples'] = [{**listing_payload(row), 'unit_price': row['unit_price']} for row in result['samples']]
    demo_dataset_id = active_demo_dataset_id()
    return {**result, 'method': 'comparable-median-v1', 'source': 'HomeNest listing catalog',
            'generated_at': datetime.now(timezone.utc).isoformat(),
            'status': 'ok' if result['samples'] else 'insufficient_data',
            'data_mode': 'demo' if demo_dataset_id else 'real',
            'demo_dataset_id': demo_dataset_id,
            'demo': demo_dataset_id is not None,
            'disclaimer': ('DỮ LIỆU DEMO – KẾT QUẢ MÔ PHỎNG, KHÔNG PHẢI GIÁ THỊ TRƯỜNG THỰC TẾ.'
                           if demo_dataset_id else None)}


def _micro_location_context():
    demo_dataset_id = active_demo_dataset_id()
    properties = public_listings(load_properties())
    if demo_dataset_id:
        properties = [row for row in properties
                      if row.get('demo_dataset_id') == demo_dataset_id
                      and row.get('is_synthetic') is True
                      and row.get('source_type') == 'synthetic']

        def enrich(record):
            return {key: value for key, value in record.items() if key != 'micro_location_evidence'}
    else:
        evidence = MicroLocationStore().verified_feature_snapshot()

        def enrich(record):
            identifier = record.get('id')
            entry = evidence.get(str(identifier), {}) if type(identifier) is int and identifier > 0 else {}
            stored = entry.get('features', {}) if (
                entry and entry.get('record_fingerprint') == property_fingerprint(record)
            ) else {}
            return {**record, 'micro_location_evidence': stored}
    return properties, enrich, demo_dataset_id


def _resolve_micro_subject(payload, properties, enrich, demo_dataset_id=None):
    subject = dict(payload)
    listing_id = subject.get('listing_id')
    if listing_id is not None:
        if type(listing_id) is not int or listing_id <= 0:
            raise ValueError('Mã tin đăng cần là số nguyên dương.')
        record = next((item for item in properties
                       if type(item.get('id')) is int and item['id'] == listing_id), None)
        if (record is None or
                (demo_dataset_id is None and not real_listing(record)) or
                (demo_dataset_id is not None and (
                    record.get('demo_dataset_id') != demo_dataset_id
                    or record.get('is_synthetic') is not True
                    or record.get('source_type') != 'synthetic'
                ))):
            raise HTTPException(404, 'Không tìm thấy tin đăng công khai để định giá.')
        server_record = enrich(record)
        canonical = {
            field: record.get(field)
            for field in ('location', 'province', 'ward', 'street', 'house_number',
                          'type', 'area', 'status', 'rental_period', 'latitude', 'longitude')
        }
        subject = {**subject, **canonical, '_server_record': server_record}
        if record.get('demo_dataset_id'):
            subject['micro_features'] = dict(record.get('micro_features') or {})
    return validate_micro_subject(subject, allow_server_record=True)


@app.get('/api/v1/valuation/location-features')
def micro_location_features(principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'User', 'Manager')
    return location_feature_catalog()


@app.post('/api/v1/valuation/micro-location')
def micro_location_valuation(request: MicroLocationValuationRequest,
                             principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'User', 'Manager')
    properties, enrich, demo_dataset_id = _micro_location_context()
    try:
        subject = _resolve_micro_subject(request.subject, properties, enrich, demo_dataset_id)
        if (demo_dataset_id is None
                and os.environ.get('HOMENEST_GRAPH_CANDIDATES_ENABLED', '').casefold() == 'true'):
            from homenest.graph.relationship_graph import preselect_valuation_candidates
            properties = preselect_valuation_candidates(subject, properties)
        result = value_micro_location(subject, properties, verified_enricher=enrich,
                                      demo_dataset_id=demo_dataset_id)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return {**result, 'generated_at': datetime.now(timezone.utc).isoformat(),
            'demo': demo_dataset_id is not None,
            'disclaimer': ('DỮ LIỆU DEMO – KẾT QUẢ MÔ PHỎNG, KHÔNG PHẢI GIÁ THỊ TRƯỜNG THỰC TẾ.'
                           if demo_dataset_id else None)}


@app.post('/api/v1/valuation/compare')
def micro_location_compare(request: MicroLocationCompareRequest,
                           principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'User', 'Manager')
    if request.left.listing_id == request.right.listing_id:
        raise HTTPException(422, 'Chọn hai tin đăng khác nhau để so sánh.')
    properties, enrich, demo_dataset_id = _micro_location_context()
    try:
        left = _resolve_micro_subject(request.left.model_dump(), properties, enrich, demo_dataset_id)
        right = _resolve_micro_subject(request.right.model_dump(), properties, enrich, demo_dataset_id)
        result = compare_micro_locations(left, right, properties, verified_enricher=enrich,
                                         demo_dataset_id=demo_dataset_id)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return {**result, 'generated_at': datetime.now(timezone.utc).isoformat(),
            'demo': demo_dataset_id is not None,
            'disclaimer': ('DỮ LIỆU DEMO – KẾT QUẢ MÔ PHỎNG, KHÔNG PHẢI GIÁ THỊ TRƯỜNG THỰC TẾ.'
                           if demo_dataset_id else None)}


@app.post('/api/v1/admin/listings/{listing_id}/micro-location-features')
def verify_micro_location_features(listing_id: int, request: MicroLocationEvidenceRequest,
                                   principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    record = next((item for item in load_properties()
                   if type(item.get('id')) is int and item['id'] == listing_id), None)
    if record is None:
        raise HTTPException(404, 'Không tìm thấy tin đăng để xác minh dữ kiện.')
    try:
        return MicroLocationStore().save_verified_features(
            listing_id, request.features, request.sources, property_record=record,
            actor=actor_id(principal),
        )
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@app.get('/api/v1/admin/listings/{listing_id}/micro-location-features')
def list_micro_location_features(listing_id: int,
                                 principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    record = next((item for item in load_properties()
                   if type(item.get('id')) is int and item['id'] == listing_id), None)
    if record is None:
        raise HTTPException(404, 'Không tìm thấy tin đăng để xem dữ kiện xác minh.')
    store = MicroLocationStore()
    entry = store.verified_feature_snapshot().get(str(listing_id), {})
    features = entry.get('features', {}) if (
        entry and entry.get('record_fingerprint') == property_fingerprint(record)
    ) else {}
    return {'listing_id': listing_id, 'features': features,
            'audit': store.audit_history(listing_id)}


@app.delete('/api/v1/admin/listings/{listing_id}/micro-location-features/{feature}')
def revoke_micro_location_feature(listing_id: int, feature: str,
                                  principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    if not any(type(item.get('id')) is int and item['id'] == listing_id
               for item in load_properties()):
        raise HTTPException(404, 'Không tìm thấy tin đăng để thu hồi dữ kiện.')
    try:
        revoked = MicroLocationStore().deactivate_feature(
            listing_id, feature, actor=actor_id(principal),
        )
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return {'revoked': revoked}


@app.get('/api/v1/admin/price-agent/coverage')
def national_price_coverage(principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    from homenest.national_price.national_price_agent import national_coverage
    from homenest.listings.publication_reference_store import PublicationReferenceStore
    try:
        store = PublicationReferenceStore()
        snapshot = store.snapshot()
        return national_coverage(store.list_references(include_inactive=True), snapshot['policy'],
                                 government=snapshot.get('government_land'))
    except (OSError, sqlite3.Error, ValueError) as error:
        raise DataStoreError('Chưa đọc được kho nguồn giá toàn quốc. Kiểm tra kho nguồn rồi thử lại.') from error


@app.get('/api/v1/admin/listings/{listing_id}/price-review')
def national_price_dossier(listing_id: int,
                           principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    from homenest.listings.publication_service import assess_publication
    record = next((item for item in load_properties() if item.get('id') == listing_id), None)
    if record is None:
        raise HTTPException(404, 'Không tìm thấy tin đăng để rà soát giá.')
    return assess_publication(record)


@app.post('/api/v1/admin/listings/{listing_id}/ml-review')
def ml_price_review(listing_id: int, principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    from homenest.valuation.price_check_agent import inspect_price
    from homenest.valuation.ml_prediction_client import MLPredictionAPIError
    try:
        return inspect_price(listing_id, principal)
    except LookupError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except MLPredictionAPIError as error:
        raise HTTPException(503, str(error)) from error


@app.get('/api/v1/ml/status')
def ml_status(principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'User', 'Manager', 'Admin')
    from homenest.valuation import ml_prediction_client
    try:
        status = ml_prediction_client.ready()
        metadata = status.get('model_metadata') or {}
        return {'status': status.get('status'), 'model_version': metadata.get('version'),
                'artifact_sha256': metadata.get('artifact_sha256')}
    except ml_prediction_client.MLPredictionAPIError as error:
        raise HTTPException(503, str(error)) from error


@app.post('/api/v1/admin/price-agent/import')
def national_price_import(request: NationalPriceImportRequest,
                           principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    from homenest.national_price.national_price_import import parse_national_pack
    from homenest.listings.publication_reference_store import PublicationReferenceStore
    try:
        pack = parse_national_pack(request.content.encode('utf-8'), request.filename)
        result = {key: value for key, value in pack.items() if key != 'rows'}
        if request.apply:
            result['import_result'] = PublicationReferenceStore().import_national_rows(
                pack['rows'], actor=actor_id(principal), verify_sources=request.verify_sources)
            result['sources_verified'] = request.verify_sources
        return {**result, 'mode': 'applied' if request.apply else 'dry_run'}
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except (OSError, sqlite3.Error) as error:
        raise DataStoreError('Chưa ghi được gói nguồn giá. Không dùng gói lỗi để xét duyệt tin.') from error


@app.post('/api/v1/admin/listings/{listing_id}/price-review/recheck')
def national_price_recheck(listing_id: int, request: PriceReviewRecheckRequest,
                           principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    from homenest.listings.publication_service import request_publication_recheck
    try:
        queued = request_publication_recheck(listing_id, actor=actor_id(principal), role='Admin',
                                             expected_fingerprint=request.expected_fingerprint)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    return {'listing_id': listing_id, 'status': queued['publication_review_job']['status'],
            'message': 'Đã chuyển tin vào hàng chờ Agent rà soát lại; chưa công khai.'}


@app.post('/api/v1/valuations/batch')
def batch(request: BatchRequest,
          principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Manager')
    demo_dataset_id = active_demo_dataset_id()
    return {'results': estimate_batch(public_catalog(load_properties(), require_id=False), request.subjects),
            'generated_at': datetime.now(timezone.utc).isoformat(),
            'data_mode': 'demo' if demo_dataset_id else 'real',
            'demo_dataset_id': demo_dataset_id,
            'demo': demo_dataset_id is not None,
            'disclaimer': ('DỮ LIỆU DEMO – KẾT QUẢ MÔ PHỎNG, KHÔNG PHẢI GIÁ THỊ TRƯỜNG THỰC TẾ.'
                           if demo_dataset_id else None)}


# The feedback router receives the same authentication checks as other APIs.
from homenest.community.feedback_api import create_feedback_router
from homenest.community.feedback_mail import deliver_feedback_notification, mail_configuration

app.include_router(create_feedback_router(
    current_principal, require_roles, actor_id,
    notify_callback=deliver_feedback_notification, mail_status_callback=mail_configuration))

from homenest.auth.password_reset_api import create_password_reset_router

app.include_router(create_password_reset_router(lambda: AccountStore()))

from homenest.listings.listing_integrity_api import create_integrity_router
app.include_router(create_integrity_router(current_principal, require_roles, actor_id))

from customer_portal.api import create_customer_router
from customer_portal.repositories.store import PortalError


@app.exception_handler(PortalError)
async def customer_portal_error_handler(request: Request, error: PortalError):
    return JSONResponse(status_code=error.status, content={'detail': str(error)},
                        headers={'Cache-Control': 'no-store'})


def customer_micro_valuation(subject, principal):
    return micro_location_valuation(MicroLocationValuationRequest(subject=subject), principal)


app.include_router(create_customer_router(current_principal, require_roles, customer_micro_valuation))

from homenest.graph.relationship_graph_api import create_relationship_graph_router
app.include_router(create_relationship_graph_router(current_principal, require_roles))

from homenest.government_land.government_land_api import create_government_land_router
app.include_router(create_government_land_router(current_principal, require_roles))
