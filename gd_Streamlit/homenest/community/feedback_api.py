"""Authenticated satisfaction API, kept independent of the application module."""

import logging
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator

from homenest.community import feedback_store as store


logger = logging.getLogger(__name__)


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    request_id: str = Field(min_length=36, max_length=36)
    rating: int = Field(ge=1, le=5)
    category: Literal['', 'general', 'interface', 'agent', 'data', 'performance', 'other'] = ''
    comment: str = Field(default='', max_length=2000)

    @field_validator('request_id')
    @classmethod
    def valid_request_id(cls, value):
        if str(UUID(value)) != value.lower():
            raise ValueError('Mã yêu cầu phản hồi chưa hợp lệ.')
        return value.lower()

    @field_validator('comment')
    @classmethod
    def valid_comment(cls, value):
        if '\x00' in value:
            raise ValueError('Nội dung phản hồi chứa ký tự không hợp lệ.')
        return value


class FeedbackStatusRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    status: Literal['new', 'reviewed']


class FeedbackHeartbeatRequest(BaseModel):
    """Only the authenticated server clock is accepted as usage evidence."""
    model_config = ConfigDict(extra='forbid', strict=True)


def create_feedback_router(current_principal, require_roles, actor_id, *, notify_callback=None,
                           mail_status_callback=None):
    router = APIRouter(prefix='/api/v1', tags=['feedback'])

    def notify(item):
        if notify_callback is not None:
            try:
                notify_callback(item)
            except Exception:
                # The durable outbox retains pending work. Delivery must never
                # turn a successfully persisted rating into a failed request.
                logger.warning('Feedback notification delivery did not complete; feedback_id=%s', item['id'])

    @router.get('/feedback/status')
    def feedback_status(principal: Annotated[dict, Depends(current_principal)]):
        require_roles(principal, 'User', 'Manager')
        return store.get_feedback_status(actor_id(principal))

    @router.post('/feedback/heartbeat')
    def heartbeat_feedback(request: FeedbackHeartbeatRequest,
                           principal: Annotated[dict, Depends(current_principal)]):
        require_roles(principal, 'User', 'Manager')
        return store.heartbeat_feedback(actor_id(principal))

    @router.post('/feedback', status_code=201)
    def submit_feedback(request: FeedbackRequest, principal: Annotated[dict, Depends(current_principal)]):
        require_roles(principal, 'User', 'Manager')
        try:
            result = store.submit_feedback(actor_id(principal), **request.model_dump())
        except store.FeedbackConflictError as error:
            raise HTTPException(409, str(error)) from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        if result['created']:
            notify(result['feedback'])
            result['feedback'] = store.get_feedback(result['feedback']['id'])
        # A replay may happen after an administrator has reviewed the item.
        # Return a receipt, without reviewer identities or internal mail state.
        result['feedback'] = {key: result['feedback'][key] for key in
                              ('id', 'rating', 'category', 'comment', 'created_at')}
        return result

    @router.post('/feedback/snooze')
    def snooze_feedback(principal: Annotated[dict, Depends(current_principal)]):
        require_roles(principal, 'User', 'Manager')
        return store.snooze_feedback(actor_id(principal))

    @router.get('/admin/feedback')
    def admin_feedback(principal: Annotated[dict, Depends(current_principal)],
                       page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
                       page_size: Annotated[int, Query(ge=1, le=100)] = 20,
                       rating: Annotated[int | None, Query(ge=1, le=5)] = None,
                       status: Literal['new', 'reviewed'] | None = None,
                       query: Annotated[str, Query(max_length=200)] = ''):
        require_roles(principal, 'Admin')
        result = store.list_feedback(page=page, page_size=page_size, rating=rating, status=status, query=query)
        result['email_configuration'] = (mail_status_callback() if mail_status_callback else
            {'configured': False, 'enabled': False, 'provider': 'gmail', 'recipient_masked': '', 'sender_masked': ''})
        return result

    @router.post('/admin/feedback/{identifier}/status')
    def update_feedback(identifier: str, request: FeedbackStatusRequest,
                        principal: Annotated[dict, Depends(current_principal)]):
        require_roles(principal, 'Admin')
        try:
            return store.update_feedback_status(identifier, status=request.status, actor=actor_id(principal))
        except LookupError as error:
            raise HTTPException(404, str(error)) from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @router.post('/admin/feedback/{identifier}/email-retry')
    def retry_feedback_email(identifier: str, principal: Annotated[dict, Depends(current_principal)]):
        require_roles(principal, 'Admin')
        try:
            item = store.get_feedback(identifier)
            notify(item)
            return {'item': store.get_feedback(identifier)}
        except LookupError as error:
            raise HTTPException(404, str(error)) from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    return router
