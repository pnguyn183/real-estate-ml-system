"""Anonymous password recovery with uniform receipts and out-of-band codes."""

import hashlib
import hmac
import logging
import sqlite3
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.requests import Request

from homenest.auth.auth_store import validate_contact_email, validate_password
from homenest.auth import internal_auth
from homenest.auth import password_reset_mail
from homenest.auth import password_reset_store


logger = logging.getLogger(__name__)
_HANDLE_PATTERN = r'^[A-Za-z0-9_-]{43}$'
_NOTICE = ('Nếu email đã được đăng ký và tài khoản còn hoạt động, HomeNest sẽ gửi mã xác minh. '
           'Vui lòng kiểm tra hộp thư và mục thư rác.')


class _RecoveryRoute(APIRoute):
    """Keep password and code input values out of validation-error payloads."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def safe_handler(request):
            try:
                return await handler(request)
            except RequestValidationError as error:
                details = [{key: item[key] for key in ('loc', 'msg', 'type') if key in item}
                           for item in error.errors()]
                return JSONResponse(status_code=422, content={'detail': details},
                                    headers={'Cache-Control': 'no-store'})
            except (sqlite3.Error, OSError):
                return JSONResponse(status_code=503, content={
                    'detail': 'Dịch vụ khôi phục mật khẩu tạm thời chưa sẵn sàng. Vui lòng thử lại sau.'},
                    headers={'Cache-Control': 'no-store'})

        return safe_handler


class RecoveryRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    email: str = Field(min_length=3, max_length=254)

    @field_validator('email')
    @classmethod
    def valid_email(cls, value):
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError('Vui lòng nhập địa chỉ email hợp lệ.')
        normalized = validate_contact_email(value).casefold()
        if not normalized:
            raise ValueError('Vui lòng nhập địa chỉ email hợp lệ.')
        return normalized


class RecoveryVerification(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    challenge_id: str = Field(pattern=_HANDLE_PATTERN, min_length=43, max_length=43)
    code: str = Field(pattern=r'^[0-9]{6}$', min_length=6, max_length=6)


class RecoveryConfirmation(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    reset_token: str = Field(pattern=_HANDLE_PATTERN, min_length=43, max_length=43)
    new_password: str = Field(min_length=12, max_length=128)

    @field_validator('new_password')
    @classmethod
    def valid_password(cls, value):
        validate_password(value)
        return value


def _client_key(request):
    # Forwarded headers are controlled by callers unless the deployment's
    # trusted proxy has already validated them. Use the ASGI peer address only.
    peer = request.client.host if request.client is not None else 'unknown'
    return hmac.new(internal_auth._signing_secret(),
                    b'password-reset-client\x00' + peer.encode('utf-8'), hashlib.sha256).hexdigest()


def _deliver_challenge(recovery, challenge):
    delivered = False
    try:
        if challenge.get('email') and challenge.get('code'):
            delivered = password_reset_mail.send_password_reset_code(
                challenge['email'], challenge['code'], expires_in=challenge['expires_in'])
    except Exception:
        # No raw SMTP error, account address or recovery code belongs in logs.
        logger.warning('Password recovery email delivery did not complete.')
    try:
        recovery.mark_delivery(challenge['challenge_id'], bool(delivered))
    except Exception:
        # Verification remains closed unless delivery was recorded successfully.
        logger.warning('Password recovery delivery status could not be recorded.')


def _recovery_error(error):
    if isinstance(error, password_reset_store.RecoveryRateLimitError):
        return HTTPException(429, str(error), headers={'Retry-After': str(error.retry_after)})
    return HTTPException(400, str(error))


def create_password_reset_router(account_store_factory):
    router = APIRouter(prefix='/api/v1/auth/password-reset', tags=['password-recovery'],
                       route_class=_RecoveryRoute)

    def recovery_store():
        internal_auth.ensure_configured()
        return password_reset_store.PasswordResetStore(account_store_factory())

    @router.post('/request')
    def request_recovery(body: RecoveryRequest, request: Request, background_tasks: BackgroundTasks):
        internal_auth.ensure_configured()
        # Check global service availability before any account lookup so missing
        # Gmail setup cannot become an email-existence oracle.
        if not password_reset_mail.sender_configured():
            raise HTTPException(503, 'Khôi phục mật khẩu qua email chưa sẵn sàng. '
                                'Vui lòng liên hệ quản trị viên hoặc thử lại sau.')
        recovery = recovery_store()
        try:
            challenge = recovery.request(body.email, _client_key(request))
        except (password_reset_store.RecoveryInvalidError,
                password_reset_store.RecoveryRateLimitError) as error:
            raise _recovery_error(error) from error
        # Sending starts after the HTTP body is sent, for a consistent response
        # path for active, unknown and disabled accounts. The stored challenge
        # cannot verify until SMTP success is recorded by this task.
        background_tasks.add_task(_deliver_challenge, recovery, challenge)
        return {'message': _NOTICE, 'challenge_id': challenge['challenge_id'],
                'expires_in': challenge['expires_in'], 'retry_after': challenge['retry_after']}

    @router.post('/verify')
    def verify_recovery(body: RecoveryVerification, request: Request):
        recovery = recovery_store()
        try:
            grant = recovery.verify(body.challenge_id, body.code, _client_key(request))
        except (password_reset_store.RecoveryInvalidError,
                password_reset_store.RecoveryRateLimitError) as error:
            raise _recovery_error(error) from error
        return {'reset_token': grant['reset_token'], 'expires_in': grant['expires_in']}

    @router.post('/confirm')
    def confirm_recovery(body: RecoveryConfirmation, request: Request):
        recovery = recovery_store()
        try:
            recovery.reset(body.reset_token, body.new_password, _client_key(request))
        except (password_reset_store.RecoveryInvalidError,
                password_reset_store.RecoveryRateLimitError) as error:
            raise _recovery_error(error) from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        return {'success': True, 'message': 'Mật khẩu đã được thay đổi. Vui lòng đăng nhập lại.'}

    return router
