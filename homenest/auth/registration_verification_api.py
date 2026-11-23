"""HTTP helpers for the public registration email-verification gate."""

import hashlib
import hmac
import logging
import sqlite3

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from homenest.auth import internal_auth
from homenest.auth import registration_mail
from homenest.auth.registration_verification_store import (RegistrationVerificationStore,
    RegistrationInvalidError, RegistrationDuplicateError, RegistrationRateLimitError,
    profile_email_exists)


logger = logging.getLogger(__name__)
_HANDLE_PATTERN = r'^[A-Za-z0-9_-]{43}$'
_NOTICE = ('HomeNest đã tiếp nhận yêu cầu gửi mã xác nhận đăng ký gồm 6 chữ số. '
           'Vui lòng kiểm tra hộp thư và mục thư rác. Mã có hiệu lực trong 10 phút.')


class RegistrationVerification(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    challenge_id: str = Field(pattern=_HANDLE_PATTERN, min_length=43, max_length=43)
    code: str = Field(pattern=r'^[0-9]{6}$', min_length=6, max_length=6)


class RegistrationResend(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    challenge_id: str = Field(pattern=_HANDLE_PATTERN, min_length=43, max_length=43)


def _client_key(request):
    peer = request.client.host if request.client is not None else 'unknown'
    return hmac.new(internal_auth._signing_secret(),
                    b'registration-client\0' + peer.encode('utf-8'), hashlib.sha256).hexdigest()


def _service_ready():
    internal_auth.ensure_configured()
    if not registration_mail.registration_mail_configured():
        raise HTTPException(503, 'Xác thực email đăng ký chưa sẵn sàng. '
                            'Vui lòng liên hệ quản trị viên hoặc thử lại sau.')


def _http_error(error):
    if isinstance(error, RegistrationRateLimitError):
        return HTTPException(429, str(error), headers={'Retry-After': str(error.retry_after)})
    if isinstance(error, RegistrationDuplicateError):
        return HTTPException(409, str(error))
    if isinstance(error, RegistrationInvalidError):
        return HTTPException(400, str(error))
    if isinstance(error, ValueError):
        return HTTPException(422, str(error))
    return HTTPException(503, 'Dịch vụ xác thực đăng ký tạm thời chưa sẵn sàng. Vui lòng thử lại sau.')


def _deliver_challenge(verification, challenge):
    delivered = False
    try:
        delivered = registration_mail.send_registration_code(challenge['email'], challenge['code'],
                                                               expires_in=challenge['expires_in'])
    except Exception:
        logger.warning('Registration verification email delivery did not complete.')
    try:
        verification.mark_delivery(challenge['challenge_id'], bool(delivered))
    except Exception:
        logger.warning('Registration verification delivery status could not be recorded.')


def _public_receipt(challenge):
    return {'message': _NOTICE, 'challenge_id': challenge['challenge_id'],
            'expires_in': challenge['expires_in'], 'resend_after': challenge['resend_after']}


def start_registration(payload, request, background_tasks, *, account_factory, users_transaction, load_profiles):
    _service_ready()
    try:
        verification = RegistrationVerificationStore(account_factory())
        with users_transaction('users'):
            if profile_email_exists(load_profiles(), payload['email']):
                raise RegistrationDuplicateError()
            challenge = verification.request(payload, _client_key(request))
    except (ValueError, RegistrationRateLimitError, sqlite3.Error, OSError) as error:
        raise _http_error(error) from error
    background_tasks.add_task(_deliver_challenge, verification, challenge)
    return _public_receipt(challenge)


def resend_registration(challenge_id, request, background_tasks, *, account_factory,
                        users_transaction, load_profiles):
    _service_ready()
    try:
        verification = RegistrationVerificationStore(account_factory())
        with users_transaction('users'):
            challenge = verification.resend(challenge_id, _client_key(request))
            if profile_email_exists(load_profiles(), challenge['email']):
                verification.mark_delivery(challenge['challenge_id'], False)
                raise RegistrationDuplicateError()
    except (ValueError, RegistrationRateLimitError, sqlite3.Error, OSError) as error:
        raise _http_error(error) from error
    background_tasks.add_task(_deliver_challenge, verification, challenge)
    return _public_receipt(challenge)


def verify_registration(challenge_id, code, request, *, account_factory,
                        users_transaction, load_profiles, persist_profiles):
    internal_auth.ensure_configured()
    try:
        verification = RegistrationVerificationStore(account_factory())
        with users_transaction('users'):
            def save_profile(profile):
                users = load_profiles()
                if profile_email_exists(users, profile['email']):
                    raise RegistrationDuplicateError()
                users[profile['email']] = profile
                persist_profiles(users)

            return verification.verify(challenge_id, code, _client_key(request), persist_profile=save_profile)
    except (ValueError, RegistrationRateLimitError, sqlite3.Error, OSError) as error:
        raise _http_error(error) from error
