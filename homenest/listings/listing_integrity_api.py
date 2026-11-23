"""Authenticated API adapter for the independent listing-integrity workflow."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field


class IntegrityScanRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    source: Literal['catalog', 'pipeline', 'combined', 'sample'] = 'catalog'
    force: bool = False


class IntegrityReviewRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    action: Literal['KEEP_CANONICAL', 'LINK_AS_DUPLICATE', 'REQUEST_VERIFICATION',
                    'EXCLUDE_FROM_TRAINING', 'MARK_AS_NOT_DUPLICATE', 'NEEDS_MANUAL_REVIEW']
    note: str = Field(min_length=10, max_length=2000)
    expected_fingerprint: str = Field(pattern=r'^[0-9a-f]{64}$')
    expected_review_version: int = Field(ge=0)
    canonical_key: str | None = Field(default=None, min_length=1, max_length=512)
    resolved_conflict_codes: list[str] = Field(default_factory=list, max_length=50)
    idempotency_key: str = Field(min_length=8, max_length=128, pattern=r'^[A-Za-z0-9_-]+$')


class IntegrityRevertRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    note: str = Field(min_length=10, max_length=2000)
    expected_review_version: int = Field(ge=0)
    idempotency_key: str = Field(min_length=8, max_length=128, pattern=r'^[A-Za-z0-9_-]+$')


class IntegrityReferenceRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    filename: str = Field(min_length=1, max_length=200)
    content: str = Field(max_length=2 * 1024 * 1024)
    expected_revision: int = Field(ge=0)


def create_integrity_router(current_principal, require_roles, actor_id):
    router = APIRouter(prefix='/api/v1/admin/duplicates', tags=['Listing Integrity Agent'])

    def authorize(principal):
        require_roles(principal, 'Admin')

    def call(function, *args, **kwargs):
        try:
            return function(*args, **kwargs)
        except PermissionError as error:
            raise HTTPException(403, str(error)) from error
        except LookupError as error:
            raise HTTPException(404, 'Không tìm thấy hồ sơ hoặc lượt xử lý.') from error
        except ValueError as error:
            # Explicit stale exception is checked by name to avoid eagerly
            # loading workers or opening any data store during API startup.
            status = 409 if type(error).__name__ in {'StaleIntegrityReviewError', 'StaleIntegrityError', 'IntegrityConflictError'} else 422
            raise HTTPException(status, str(error)) from error
        except RuntimeError as error:
            raise HTTPException(503, 'Chưa truy cập được hồ sơ kiểm tra toàn vẹn. Tin gốc được giữ nguyên; hãy thử lại.') from error

    @router.get('/summary')
    def summary(principal=Depends(current_principal),
                source: Annotated[Literal['catalog', 'pipeline', 'combined', 'sample'], Query()] = 'catalog'):
        authorize(principal)
        from homenest.listings.listing_integrity_service import integrity_summary
        return call(integrity_summary, source=source)

    @router.get('/groups')
    def groups(principal=Depends(current_principal), page: Annotated[int, Query(ge=1)] = 1,
               page_size: Annotated[int, Query(ge=1, le=100)] = 20,
               source: Annotated[Literal['catalog', 'pipeline', 'combined', 'sample'], Query()] = 'catalog',
               status: Annotated[str, Query(max_length=40)] = 'all',
               confidence: Annotated[str, Query(max_length=40)] = 'all',
               conflict: Annotated[str, Query(max_length=80)] = 'all',
               query: Annotated[str, Query(max_length=200)] = '',
               sort: Annotated[str, Query(max_length=40)] = 'priority'):
        authorize(principal)
        from homenest.listings.listing_integrity_service import list_integrity_groups
        return call(list_integrity_groups, source=source, page=page, page_size=page_size, status=status,
                    confidence=confidence, conflict=conflict, sort=sort, query=query)

    @router.get('/references')
    def references(principal=Depends(current_principal),
                   source: Annotated[Literal['catalog', 'pipeline', 'combined', 'sample'], Query()] = 'catalog'):
        authorize(principal)
        from homenest.listings.listing_integrity_service import integrity_references
        return call(integrity_references, source=source)

    @router.post('/references')
    def import_references(request: IntegrityReferenceRequest, principal=Depends(current_principal),
                          source: Annotated[Literal['catalog', 'pipeline', 'combined', 'sample'], Query()] = 'catalog'):
        authorize(principal)
        from homenest.listings.listing_integrity_service import replace_integrity_references
        return call(replace_integrity_references, source=source, **request.model_dump(),
                    actor=actor_id(principal), role='Admin')

    @router.delete('/references')
    def clear_references(principal=Depends(current_principal),
                         expected_revision: Annotated[int, Query(ge=0)] = 0,
                         source: Annotated[Literal['catalog', 'pipeline', 'combined', 'sample'], Query()] = 'catalog'):
        authorize(principal)
        from homenest.listings.listing_integrity_service import replace_integrity_references
        return call(replace_integrity_references, source=source, expected_revision=expected_revision,
                    actor=actor_id(principal), role='Admin', clear=True)

    @router.get('/groups/{group_id}')
    def detail(group_id: str, principal=Depends(current_principal),
               source: Annotated[Literal['catalog', 'pipeline', 'combined', 'sample'], Query()] = 'catalog'):
        authorize(principal)
        from homenest.listings.listing_integrity_service import integrity_group
        return call(integrity_group, group_id, source=source)

    @router.post('/scan', status_code=202)
    def scan(request: IntegrityScanRequest, principal=Depends(current_principal)):
        authorize(principal)
        from homenest.listings.listing_integrity_service import request_integrity_scan
        return call(request_integrity_scan, **request.model_dump(), actor=actor_id(principal), role='Admin')

    @router.get('/jobs/{job_id}')
    def job(job_id: str, principal=Depends(current_principal)):
        authorize(principal)
        from homenest.listings.listing_integrity_service import integrity_job
        return call(integrity_job, job_id)

    @router.post('/groups/{group_id}/review')
    def review(group_id: str, request: IntegrityReviewRequest, principal=Depends(current_principal),
               source: Annotated[Literal['catalog', 'pipeline', 'combined', 'sample'], Query()] = 'catalog'):
        authorize(principal)
        from homenest.listings.listing_integrity_service import review_integrity_group
        return call(review_integrity_group, group_id, source=source, **request.model_dump(),
                    actor=actor_id(principal), role='Admin')

    @router.get('/audit-logs')
    def audit(principal=Depends(current_principal), page: Annotated[int, Query(ge=1)] = 1,
              page_size: Annotated[int, Query(ge=1, le=100)] = 20,
              group_id: Annotated[str | None, Query(max_length=128)] = None,
              source: Annotated[Literal['catalog', 'pipeline', 'combined', 'sample'], Query()] = 'catalog'):
        authorize(principal)
        from homenest.listings.listing_integrity_service import integrity_audit
        return call(integrity_audit, page=page, page_size=page_size, group_id=group_id, source=source)

    @router.post('/actions/{action_id}/revert')
    def revert(action_id: str, request: IntegrityRevertRequest, principal=Depends(current_principal),
               source: Annotated[Literal['catalog', 'pipeline', 'combined', 'sample'], Query()] = 'catalog'):
        authorize(principal)
        from homenest.listings.listing_integrity_service import revert_integrity_action
        return call(revert_integrity_action, action_id, source=source, **request.model_dump(),
                    actor=actor_id(principal), role='Admin')

    @router.get('/export')
    def export(principal=Depends(current_principal),
               source: Annotated[Literal['catalog', 'pipeline', 'combined', 'sample'], Query()] = 'catalog'):
        authorize(principal)
        from homenest.listings.listing_integrity_service import integrity_export
        return call(integrity_export, source=source)

    return router
