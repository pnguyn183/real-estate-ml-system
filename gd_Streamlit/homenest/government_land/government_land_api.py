"""HomeNest-authenticated document workflow and public-safe price previews."""
import base64
import binascii
from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool
import sqlite3

from homenest.data import storage
from homenest.publication.reference_store import PublicationReferenceStore
from homenest.publication.visibility import can_view_listing
from homenest.government_land.government_land_import import DocumentMetadata, extraction_workbook, MAX_DOCUMENT_BYTES
from homenest.government_land.government_land_store import GovernmentLandStore
from homenest.government_land.government_land_price import validate_government_context
from homenest.government_land.government_land_sources import source_registry, check_official_sources

ADMIN_BASE='/api/v1/admin/price-agent/government'


class Contract(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False,str_strip_whitespace=True)


class DocumentUpload(Contract):
    filename:str=Field(min_length=1,max_length=200)
    content_base64:str=Field(min_length=1,max_length=MAX_DOCUMENT_BYTES*4//3+8)
    metadata:DocumentMetadata


class RowsRequest(Contract):
    rows:list[dict]=Field(max_length=20000)
    expected_checksum:str=Field(pattern=r'^[0-9a-f]{64}$')


class ActivationRequest(Contract):
    expected_checksum:str=Field(pattern=r'^[0-9a-f]{64}$')
    expected_revision:int=Field(ge=0,strict=True)
    confirmations:dict[str,StrictBool]
    validity_source_url:str=Field(max_length=2000)
    validity_note:str=Field(min_length=10,max_length=2000)
    legal_status:Literal['current']='current'
    replace_ids:list[UUID]=Field(default_factory=list,max_length=20)


class ValidityRequest(Contract):
    expected_revision:int=Field(ge=0,strict=True)
    legal_status:Literal['current','amended','repealed','unknown']
    source_url:str=Field(max_length=2000)
    note:str=Field(min_length=10,max_length=2000)


class PriceSubject(Contract):
    listing_id:int|None=Field(default=None,gt=0,strict=True)
    price:float=Field(gt=0,le=1e16,strict=True)
    area:float=Field(gt=0,le=1e9,strict=True)
    type:str=Field(min_length=1,max_length=80)
    status:Literal['Bán','Cho thuê']='Bán'
    rental_period:Literal['month','day','year']|None=None
    province_code:str=Field(default='',max_length=2)
    ward_code:str=Field(default='',max_length=5)
    province:str=Field(default='',max_length=120)
    ward:str=Field(default='',max_length=120)
    street:str=Field(default='',max_length=200)
    segment_from:str=Field(default='',max_length=200)
    segment_to:str=Field(default='',max_length=200)
    land_use:str|None=Field(default=None,max_length=80)
    land_area_m2:float|None=Field(default=None,gt=0,le=1e9,strict=True)
    area_basis:Literal['land','floor']|None=None
    price_scope:Literal['land_only','whole_property']|None=None
    access_type:Literal['frontage','alley']|None=None
    alley_width_m:float|None=Field(default=None,ge=0,le=1e6,strict=True)
    alley_depth_m:float|None=Field(default=None,ge=0,le=1e6,strict=True)
    alley_turns:int|None=Field(default=None,ge=0,le=1000,strict=True)
    terrain:Literal['flat','slope','low_lying']|None=None
    road_surface:Literal['paved','unpaved']|None=None
    disadvantages:list[str]|None=Field(default=None,max_length=20)
    government_context:dict=Field(default_factory=dict,max_length=6)


def create_government_land_router(current_principal,require_roles):
    router=APIRouter(tags=['Government land prices'])
    def admin(principal=Depends(current_principal)):
        require_roles(principal,'Admin')
        return str(principal.get('email') or principal['sub'])
    Admin=Annotated[str,Depends(admin)]
    def operation(callback):
        try:
            return callback()
        except (ValueError,UnicodeError,binascii.Error) as error:
            raise HTTPException(422,str(error)) from error
        except (sqlite3.Error,OSError) as error:
            raise HTTPException(503,'Kho bảng giá Nhà nước chưa sẵn sàng. Không dùng dữ liệu lỗi để quyết định công khai tin.') from error

    @router.get(ADMIN_BASE+'/sources')
    def sources(actor:Admin):
        return source_registry()

    @router.post(ADMIN_BASE+'/sources/check')
    def source_check(actor:Admin):
        return check_official_sources()

    @router.get(ADMIN_BASE+'/documents')
    def documents(actor:Admin):
        def load():
            store=GovernmentLandStore()
            return {'items':store.list_documents(),'reference_revision':store.references.snapshot()['revision']}
        return operation(load)

    @router.post(ADMIN_BASE+'/documents',status_code=201)
    def stage(request:DocumentUpload,actor:Admin):
        def save():
            content=base64.b64decode(request.content_base64,validate=True)
            if len(content)>MAX_DOCUMENT_BYTES:
                raise ValueError('Tài liệu vượt 16 MB.')
            return {'document':GovernmentLandStore().stage(content,request.filename,request.metadata.model_dump(mode='json'),actor=actor)}
        return operation(save)

    @router.get(ADMIN_BASE+'/documents/{identifier}')
    def document(identifier:UUID,actor:Admin):
        return operation(lambda:{'document':GovernmentLandStore().get(identifier)})

    @router.get(ADMIN_BASE+'/documents/{identifier}/source')
    def original(identifier:UUID,actor:Admin):
        content,filename=operation(lambda:GovernmentLandStore().source_bytes(identifier))
        suffix=filename.rsplit('.',1)[-1].casefold()
        suffix=suffix if suffix in {'pdf','xlsx','csv','json'} else 'bin'
        return Response(content,media_type='application/octet-stream',
            headers={'Content-Disposition':f'attachment; filename="government-{identifier}.{suffix}"'})

    @router.get(ADMIN_BASE+'/documents/{identifier}/workbook')
    def workbook(identifier:UUID,actor:Admin):
        content=operation(lambda:extraction_workbook(GovernmentLandStore().get(identifier)['extraction']))
        return Response(content,media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            headers={'Content-Disposition':f'attachment; filename="government-{identifier}.xlsx"'})

    @router.post(ADMIN_BASE+'/documents/{identifier}/rows')
    def mapped_rows(identifier:UUID,request:RowsRequest,actor:Admin):
        return operation(lambda:{'document':GovernmentLandStore().replace_staged_rows(identifier,request.rows,
            expected_checksum=request.expected_checksum,actor=actor)})

    @router.post(ADMIN_BASE+'/documents/{identifier}/activate')
    def activate(identifier:UUID,request:ActivationRequest,actor:Admin):
        return operation(lambda:{'document':GovernmentLandStore().activate(identifier,actor=actor,**request.model_dump())})

    @router.post(ADMIN_BASE+'/documents/{identifier}/validity')
    def validity(identifier:UUID,request:ValidityRequest,actor:Admin):
        return operation(lambda:{'document':GovernmentLandStore().review_validity(identifier,actor=actor,**request.model_dump())})

    @router.post('/api/v1/customer/government-price-check')
    def price_check(request:PriceSubject,principal:Annotated[dict,Depends(current_principal)]):
        require_roles(principal,'User','Manager')
        subject=request.model_dump(exclude={'listing_id'},exclude_none=True)
        try:
            validate_government_context(subject.get('government_context'))
        except ValueError as error:
            raise HTTPException(422,str(error)) from error
        if request.listing_id is not None:
            record=next((row for row in storage.load_properties() if row.get('id')==request.listing_id),None)
            if record is None or not can_view_listing(record,viewer_id=str(principal['sub']),role=principal['app_role']):
                raise HTTPException(404,'Không tìm thấy tin thuộc quyền xem.')
            # Listing facts cannot be replaced by client-side trust/price fields.
            subject=dict(record)
        def check():
            from homenest.publication.service import assess_publication
            from homenest.publication.price_conclusion import price_conclusion
            report=assess_publication(subject)
            return {'government_price':report['government_price'],'market_price':report['market_price'],
                'checked_at':report['checked_at'],'admin_review_required':True,
                'listing_price':subject.get('price'),'asking_unit_price':report.get('unit_price_vnd_m2'),
                'conclusion':price_conclusion(report)}
        return operation(check)

    return router
