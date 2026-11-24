"""Sign-up, sign-in, browser sessions and the signed-in member's own account."""

from typing import Annotated
from fastapi import BackgroundTasks, Depends, HTTPException
from starlette.requests import Request
from homenest.auth.auth_store import AccountStore, validate_contact_email
from homenest.auth.internal_auth import issue_token
from homenest.data.storage import load_users, save_users, transaction
from homenest.recommendations.recommendation_preferences import normalize_recommendation_preferences
from homenest.auth.registration_verification_api import (
    RegistrationVerification,
    RegistrationResend,
    start_registration,
    resend_registration,
    verify_registration)
from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field
from homenest.api.deps import (
    current_principal,
    require_roles,
    account_error,
    identity_user,
    require_internal_account,
    account_settings_profile)
from homenest.api.models import (
    RegisterRequest,
    LoginRequest,
    BrowserSessionRequest,
    ProfileRequest,
    AccountSettingsRequest,
    AccountSessionConfirmation,
    AccountPasswordRequest)


router = APIRouter()


@router.post('/api/v1/auth/register', status_code=202)
def register(request: RegisterRequest, http_request: Request, background_tasks: BackgroundTasks):
    return start_registration(request.model_dump(), http_request, background_tasks,
        account_factory=AccountStore, users_transaction=transaction, load_profiles=load_users)


@router.post('/api/v1/auth/register/resend')
def resend_signup_code(request: RegistrationResend, http_request: Request, background_tasks: BackgroundTasks):
    return resend_registration(request.challenge_id, http_request, background_tasks,
        account_factory=AccountStore, users_transaction=transaction, load_profiles=load_users)


@router.post('/api/v1/auth/register/verify', status_code=201)
def verify_signup_code(request: RegistrationVerification, http_request: Request):
    user = verify_registration(request.challenge_id, request.code, http_request,
        account_factory=AccountStore, users_transaction=transaction,
        load_profiles=load_users, persist_profiles=save_users)
    return {**identity_user(user), **issue_token(user, session_version=0)}


@router.post('/api/v1/auth/login')
def login(request: LoginRequest):
    store = AccountStore()
    authenticated = store.authenticate_session(request.email, request.password)
    if authenticated is None:
        raise HTTPException(401, "Email hoặc mật khẩu không chính xác.",
                            headers={'WWW-Authenticate': 'Bearer'})
    user, session_version = authenticated
    return {**identity_user(user), **issue_token(user, session_version=session_version)}


class GoogleLoginRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    id_token: str = Field(min_length=20, max_length=8192)


@router.post('/api/v1/auth/google')
def login_with_google(request: GoogleLoginRequest):
    """Exchange a verified Google ID token for an ordinary HomeNest session."""
    from homenest.auth.google_login import google_account, verify_google_id_token
    identity = verify_google_id_token(request.id_token)
    store = AccountStore()
    try:
        user, session_version, created = google_account(identity, store=store, users_transaction=transaction,
                                                        load_profiles=load_users, persist_profiles=save_users)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return {**identity_user(user), **issue_token(user, session_version=session_version or 0), 'created': created}


@router.get('/api/v1/auth/me')
def account_identity(principal: Annotated[dict, Depends(current_principal)]):
    if principal.get('iss') == 'homenest-internal':
        return {'user': identity_user(AccountStore().get_user(principal['email']))}
    return {'user': {
        'email': str(principal.get('email') or principal['sub']),
        'full_name': str(principal.get('name') or principal.get('email') or principal['sub']),
        'role': principal['app_role'],
        'is_active': True,
    }}


@router.post('/api/v1/auth/browser-session')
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


@router.post('/api/v1/auth/browser-session/restore')
def restore_browser_session(request: BrowserSessionRequest):
    try:
        user, session_version, expires_at = AccountStore().restore_browser_session(request.browser_session)
    except ValueError as error:
        raise HTTPException(401, 'Phiên đăng nhập không hợp lệ hoặc đã hết hạn.') from error
    return {**identity_user(user), **issue_token(user, session_version=session_version, expires_at=expires_at)}


@router.post('/api/v1/auth/browser-session/revoke')
def revoke_browser_session(request: BrowserSessionRequest):
    try:
        AccountStore().revoke_browser_session(request.browser_session)
    except ValueError as error:
        raise HTTPException(401, 'Phiên đăng nhập không hợp lệ hoặc đã hết hạn.') from error
    return {'revoked': True}


@router.post('/api/v1/auth/profile')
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


@router.get('/api/v1/account/settings')
def get_own_account_settings(principal: Annotated[dict, Depends(current_principal)]):
    require_internal_account(principal)
    user = AccountStore().get_user(principal['email'])
    if user is None or not user['is_active']:
        raise HTTPException(401, 'Phiên đăng nhập đã hết hiệu lực. Vui lòng đăng nhập lại.')
    return {'user': identity_user(user),
            'profile': account_settings_profile(user, load_users().get(user['email'], {}))}


@router.post('/api/v1/account/settings')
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


@router.post('/api/v1/account/password')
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


@router.post('/api/v1/account/sessions/revoke')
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
