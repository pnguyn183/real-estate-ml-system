"""Administrator endpoints: user accounts, catalogue review and import status."""

from typing import Annotated
from fastapi import Depends, HTTPException
from homenest.auth.auth_store import AccountStore
from homenest.data.storage import (
    load_forum_posts,
    load_messages,
    load_properties,
    load_users,
    save_users,
    transaction)
from homenest.data.gateway import load_properties
from homenest.review.review_service import attach_decisions, public_report, scan_listings
from fastapi import APIRouter
from homenest.api.deps import current_principal, require_roles, actor_id, account_error, managed_user
from homenest.api.models import (
    ListingReviewDecisionRequest,
    AdminCreateUserRequest,
    AdminUpdateUserRequest,
    AdminStatusRequest,
    AdminPasswordRequest)


router = APIRouter()


@router.get('/api/v1/admin/listing-review')
def admin_listing_review(principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    return public_report(attach_decisions(scan_listings(load_properties())))


@router.post('/api/v1/admin/listing-review/decisions', status_code=201)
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


@router.get('/api/v1/admin/external-data/status')
def admin_external_data_status(principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    return read_external_import_status()


@router.get('/api/v1/admin/users')
def admin_users(principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    return {'users': AccountStore().list_users()}


@router.get('/api/v1/admin/users/{email:path}')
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


@router.post('/api/v1/admin/users', status_code=201)
def admin_create_user(request: AdminCreateUserRequest,
                      principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    try:
        user = AccountStore().create_account(request.email, request.full_name,
                                             request.password, 'User', actor=actor_id(principal))
    except ValueError as error:
        raise account_error(error) from error
    return {'user': user}


@router.post('/api/v1/admin/users/{email:path}/update')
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


@router.post('/api/v1/admin/users/{email:path}/status')
def admin_user_status(email: str, request: AdminStatusRequest,
                      principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    try:
        user = AccountStore().set_user_status(email, request.is_active, request.reason,
                                              actor=actor_id(principal))
    except (LookupError, PermissionError, ValueError) as error:
        raise account_error(error) from error
    return {'user': user}


@router.post('/api/v1/admin/users/{email:path}/password')
def admin_user_password(email: str, request: AdminPasswordRequest,
                        principal: Annotated[dict, Depends(current_principal)]):
    require_roles(principal, 'Admin')
    try:
        user = AccountStore().reset_user_password(email, request.password, request.reason,
                                                  actor=actor_id(principal))
    except (LookupError, PermissionError, ValueError) as error:
        raise account_error(error) from error
    return {'user': user}
