"""Shared request dependencies: who is calling and what they may do."""

from typing import Annotated
from fastapi import Header, HTTPException
from homenest.auth.auth_store import AccountStore
from homenest.auth.identity import resolve_role
from homenest.auth.internal_auth import is_internal_token, verify_internal_token
from homenest.auth.oidc import role_settings_from_environment, verify_id_token
from homenest.recommendations.recommendation_preferences import normalize_recommendation_preferences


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
