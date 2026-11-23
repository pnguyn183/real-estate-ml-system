"""Government lookup uses isolated, explicitly fictional fixtures, never real prices."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import base64
import csv
import io
import json
import sqlite3

import pytest

from homenest.government_land.government_land_import import (DocumentMetadata, ROW_FIELDS, extract_document,
    normalize_government_rows, price_in_vnd, extraction_workbook)
from homenest.government_land.government_land_store import GovernmentLandStore
from homenest.government_land.government_land_price import lookup_government_land, validate_government_context
from homenest.listings.listing_address import wards_for_province
from homenest.listings.publication_review_agent import analyze_publication
from homenest.listings.publication_price_review import listing_price_fingerprint
from tests.test_customer_portal_api import portal, no_background

NOW=datetime(2026,11,17,3,tzinfo=timezone.utc)
WARD=wards_for_province('79')[0]
SOURCE='https://tphcm.chinhphu.vn/van-ban-dieu-hanh/4856.htm'
BASE='/api/v1/admin/price-agent/government'
CONFIRM={key:True for key in ['document_verified','rows_verified','rules_verified','administrative_mapping_verified','validity_verified']}


def metadata(**changes):
    return {'document_number':'87/2025/NQ-HĐND','title':'TEST FIXTURE ONLY – NOT A REAL LAND PRICE',
        'province_code':'79','issued_on':'2025-12-26','effective_from':'2026-01-01','source_url':SOURCE,
        'ruleset':'hcm87_standard_nonagricultural_v1',**changes}


def raw_row(**changes):
    return {'province_code':'79','ward_code':WARD.code,'street':'Đường thử nghiệm riêng',
        'segment_from':'Trọn đường','segment_to':'Trọn đường','land_type':'residential','position_code':'VT1',
        'price':'30.000','unit':'1000VND/m2','source_page':'21','conditions':'standard',**changes}


def csv_bytes(rows):
    output=io.StringIO(newline='')
    writer=csv.DictWriter(output,fieldnames=ROW_FIELDS)
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode('utf-8')


def subject(**changes):
    return {'id':1,'title':'TEST SUBJECT ONLY','type':'Đất nền','status':'Bán','price':10_000_000_000,
        'area':100.0,'land_area_m2':100.0,'price_scope':'land_only','area_basis':'land',
        'province_code':'79','province':'Thành phố Hồ Chí Minh','ward_code':WARD.code,'ward':WARD.name,
        'street':'Đường thử nghiệm riêng','segment_from':'Trọn đường','segment_to':'Trọn đường',
        'land_use':'residential','access_type':'frontage','terrain':'flat','road_surface':'paved','disadvantages':[],
        'government_context':{'administrative_system':'current_2025','depth_m':0.0,'standard_case':True,'road_surface':'paved','price_currency':'VND'},**changes}


def activate(store,document,**changes):
    args={'actor':'admin@example.test','expected_checksum':document['checksum'],
        'expected_revision':store.references.snapshot(now=NOW)['revision'],'confirmations':CONFIRM,
        'validity_source_url':SOURCE,'validity_note':'TEST FIXTURE validity review; not production evidence.','now':NOW}
    args.update(changes)
    return store.activate(document['id'],**args)


@pytest.fixture
def documents(tmp_path):
    store=GovernmentLandStore(tmp_path/'publication_references.sqlite3')
    staged=store.stage(csv_bytes([raw_row()]),'test.csv',metadata(),actor='admin@example.test',now=NOW)
    return store,staged


def lookup(store,record=None,now=NOW):
    record=record or subject()
    return lookup_government_land(record,store.references.snapshot(now=now,context=record),now=now)


def test_staged_data_is_not_evidence_and_activation_keeps_original(documents):
    store,document=documents
    assert document['status']=='staged'
    assert document['extraction']['sources_verified'] is False
    assert lookup(store)['status']=='insufficient_data'
    original=store.source_bytes(document['id'])[0]
    activate(store,document)
    report=lookup(store)
    assert report['price_per_m2']==30_000_000
    assert report['land_position']=='VT1'
    assert report['comparison']['ratio']==pytest.approx(100/30)
    assert report['comparison']['market_anomaly'] is None
    assert store.source_bytes(document['id'])[0]==original
    assert report['location_verification']=='declared'
    from homenest.national_price.national_price_agent import national_coverage
    coverage=national_coverage([],government=store.references.snapshot(now=NOW)['government_land'],now=NOW)
    assert coverage['government_rows']==coverage['versioned_government_rows']==1
    assert coverage['provinces_with_evidence']==1 and not coverage['nationwide_complete']


@pytest.mark.parametrize('width,position,factor',[(5,'VT2',.5),(4.999,'VT3',.4),(3,'VT3',.4),(2.999,'VT4',.32)])
def test_alley_position_boundaries_use_document_rules_only(documents,width,position,factor):
    store,document=documents
    activate(store,document)
    result=lookup(store,subject(access_type='alley',alley_width_m=width))
    assert result['land_position']==position
    assert result['price_per_m2']==pytest.approx(30_000_000*factor)
    assert result['rules'][0]['clause']


def test_depth_and_unpaved_adjustments_are_traceable_and_not_inferred(documents):
    store,document=documents
    activate(store,document)
    base=subject(access_type='alley',alley_width_m=5.0)
    context=base['government_context']
    at_100={**base,'government_context':{**context,'depth_m':100.0,'road_surface':'unpaved'}}
    assert lookup(store,at_100)['price_per_m2']==30_000_000*.5*.9*.8
    under={**base,'government_context':{**context,'depth_m':99.99}}
    assert lookup(store,under)['price_per_m2']==30_000_000*.5
    absent={**base,'latitude':10.7,'longitude':106.7,'alley_depth_m':150.0,
        'government_context':{**context,'depth_m':None}}
    assert lookup(store,absent)['price_per_m2'] is None
    assert 'government_depth_m' in lookup(store,absent)['missing_fields']


@pytest.mark.parametrize('changes',[
    {'segment_from':'Một đoạn khác'}, {'land_use':'agricultural'}, {'ward_code':'00004','ward':'Phường Ba Đình'},
    {'province':'Hà Nội'}, {'ward':'Phường tên cũ chưa đối chiếu'},
    {'government_context':{'administrative_system':'legacy'}},
    {'government_context':{'administrative_system':'current_2025','standard_case':False}},
    {'government_context':{'administrative_system':'current_2025','standard_case':True,'depth_m':0,'position_code':'VT4'}},
])
def test_unknown_address_position_type_and_legacy_are_not_guessed(documents,changes):
    store,document=documents
    activate(store,document)
    result=lookup(store,subject(**changes))
    assert result['status']=='insufficient_data'
    assert result['price_per_m2'] is None


def test_expired_future_and_amended_documents_are_not_used(documents):
    store,document=documents
    activate(store,document)
    assert lookup(store,now=NOW+timedelta(days=31))['price_per_m2'] is None
    revision=store.references.snapshot(now=NOW)['revision']
    store.review_validity(document['id'],actor='admin',expected_revision=revision,legal_status='amended',source_url=SOURCE,
        note='TEST ONLY amendment needs a newly checked version.',now=NOW)
    assert lookup(store)['price_per_m2'] is None
    assert 'sửa đổi' in lookup(store)['explanation']
    future=store.stage(csv_bytes([raw_row()]),'future.csv',metadata(effective_from='2027-01-01',ruleset='explicit_positions'),actor='admin',now=NOW)
    activate(store,future)
    assert lookup(store)['price_per_m2'] is None
    expired=store.stage(csv_bytes([raw_row()]),'expired.csv',metadata(effective_to='2026-01-31'),actor='admin',now=NOW)
    with pytest.raises(ValueError,match='hết hiệu lực'):
        activate(store,expired)


def test_versions_are_immutable_and_overlapping_rows_are_ambiguous(documents):
    store,first=documents
    activate(store,first)
    second=store.stage(csv_bytes([raw_row(price='40.000')]),'next.csv',metadata(),actor='admin',now=NOW)
    activate(store,second)
    assert lookup(store)['status']=='insufficient_data'
    assert 'nhiều phiên bản' in lookup(store)['explanation']
    third=store.stage(csv_bytes([raw_row(price='50.000')]),'third.csv',metadata(),actor='admin',now=NOW)
    activate(store,third,replace_ids=[first['id'],second['id']])
    assert lookup(store)['price_per_m2']==50_000_000
    assert store.get(first['id'])['extraction']['rows'][0]['price_vnd_per_m2']==30_000_000
    with pytest.raises(ValueError,match='phiên bản mới'):
        store.replace_staged_rows(third['id'],[raw_row()],expected_checksum=third['checksum'],actor='admin',now=NOW)


def test_future_document_cannot_archive_a_current_price_table(documents):
    store,current=documents
    activate(store,current)
    future=store.stage(csv_bytes([raw_row()]),'future.csv',
        metadata(effective_from='2027-01-01',ruleset='explicit_positions'),actor='admin',now=NOW)
    with pytest.raises(ValueError,match='Chưa đến ngày hiệu lực'):
        activate(store,future,replace_ids=[current['id']])
    assert store.get(current['id'])['status']=='active'
    assert lookup(store)['price_per_m2']==30_000_000


def test_required_verifications_and_revision_cannot_be_forged(documents):
    store,document=documents
    with pytest.raises(ValueError):
        activate(store,document,confirmations={**CONFIRM,'rules_verified':False})
    with pytest.raises(ValueError,match='thay đổi'):
        activate(store,document,expected_revision=999)
    with pytest.raises(ValueError):
        store.replace_staged_rows(document['id'],[raw_row(source_verified=True)],expected_checksum=document['checksum'],actor='admin',now=NOW)
    assert lookup(store)['price_per_m2'] is None


def test_buildings_and_rent_never_get_false_land_comparisons(documents):
    store,document=documents
    activate(store,document)
    house=lookup(store,subject(type='Nhà phố',price_scope='whole_property'))
    assert house['price_per_m2']==30_000_000
    assert house['comparison']['status']=='not_comparable'
    assert house['comparison']['ratio'] is None
    for changed in ({'type':'Căn hộ'},{'status':'Cho thuê','rental_period':'month'}):
        result=lookup(store,subject(**changed))
        assert result['status']=='not_applicable' and result['price_per_m2'] is None


@pytest.mark.parametrize('bad',[0,-1,float('nan'),float('inf'),True])
def test_invalid_money_or_area_never_produces_a_price(documents,bad):
    store,document=documents
    activate(store,document)
    for field in ('price','area'):
        result=lookup(store,subject(**{field:bad}))
        assert result['status']=='invalid_input' and result['price_per_m2'] is None


def test_high_government_difference_does_not_block_without_market_evidence(documents):
    store,document=documents
    activate(store,document)
    record=subject(price=100_000_000_000)
    report=analyze_publication(record,store.references.snapshot(now=NOW,context=record),now=NOW)
    assert report['government_price']['status']=='matched'
    assert report['government_price']['comparison']['ratio']>30
    assert report['market_price']['status']=='insufficient_data'
    assert report['publication_gate']['status']=='review'
    assert report['decision']=='needs_review'
    assert report['advisory_only'] is True
    wrong_units=lookup(store,subject(price=10))
    assert wrong_units['status']=='matched' and wrong_units['warnings']
    assert wrong_units['comparison']['status']=='price_unit_needs_confirmation'
    assert wrong_units['comparison']['ratio'] is None


def test_government_fields_bind_review_fingerprint_and_cannot_self_verify():
    record=subject()
    before=listing_price_fingerprint(record)
    record['government_context']['depth_m']=100.0
    assert listing_price_fingerprint(record)!=before
    for forged in ({'verified':True},{'price_currency':'million_VND'},{'depth_m':float('nan')}):
        with pytest.raises(ValueError):
            validate_government_context(forged)


def test_units_and_explicit_positions_are_deterministic():
    assert price_in_vnd('30.000','1000VND/m2')==30_000_000
    assert price_in_vnd('30.000.000','VND/m2')==30_000_000
    assert price_in_vnd(30000,'1000VND/m2')==30_000_000
    for value,unit in [('30.5','1000VND/m2'),('30,000','unknown'),(float('inf'),'VND/m2'),(True,'VND/m2')]:
        with pytest.raises(ValueError):
            price_in_vnd(value,unit)


def test_explicit_agricultural_position_uses_its_exact_row(tmp_path):
    store=GovernmentLandStore(tmp_path/'refs.sqlite3')
    document=store.stage(csv_bytes([raw_row(land_type='perennial',position_code='VT2')]),
        'agriculture.csv',metadata(ruleset='explicit_positions'),actor='admin',now=NOW)
    activate(store,document)
    original=subject()
    result=lookup(store,subject(land_use='perennial',government_context={
        **original['government_context'],'position_code':'VT2'}))
    assert result['price_per_m2']==30_000_000  # No non-agricultural .5 multiplier.
    assert result['rules'][0]['factor']=='1'
    assert lookup(store,subject(land_use='perennial'))['status']=='insufficient_data'


def test_csv_excel_pdf_and_mapping_round_trip(tmp_path):
    from openpyxl import Workbook,load_workbook
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas
    meta=DocumentMetadata(**metadata())
    extraction=extract_document(csv_bytes([raw_row()]),'test.csv',meta)
    assert extraction['row_count']==1 and extraction['sources_verified'] is False
    xlsx=extraction_workbook(extraction)
    excel=extract_document(xlsx,'test.xlsx',meta)
    assert excel['rows'][0]['price_vnd_per_m2']==30_000_000
    literal=deepcopy(extraction)
    literal['pages']=[{'page':1,'text':'=Text extracted from a document, not an Excel formula'}]
    assert extract_document(extraction_workbook(literal),'literal.xlsx',meta)['row_count']==1
    output=io.BytesIO()
    pdf=canvas.Canvas(output)
    pdf.drawString(40,700,'TEST FIXTURE ONLY - official-style PDF requires human row mapping')
    pdf.save()
    extracted_pdf=extract_document(output.getvalue(),'source.pdf',meta)
    assert extracted_pdf['page_count']==1
    assert extracted_pdf['extraction_status']=='needs_mapping'
    assert extracted_pdf['row_count']==0
    assert 'TEST FIXTURE' in extracted_pdf['pages'][0]['text']
    store=GovernmentLandStore(tmp_path/'references.sqlite3')
    staged=store.stage(output.getvalue(),'source.pdf',metadata(),actor='admin',now=NOW)
    mapped=store.replace_staged_rows(staged['id'],[raw_row()],expected_checksum=staged['checksum'],actor='admin',now=NOW)
    assert mapped['extraction']['row_count']==1
    assert store.references.snapshot(now=NOW)['government_land']['rows']==[]


def test_legacy_mapping_and_formula_excel_are_not_implicitly_trusted():
    from openpyxl import Workbook
    meta=DocumentMetadata(**metadata())
    with pytest.raises(ValueError,match='Địa giới cũ'):
        normalize_government_rows([raw_row(administrative_system='legacy_mapped')],meta)
    mapped=normalize_government_rows([raw_row(administrative_system='legacy_mapped',legacy_province='Địa phương trước sáp nhập',
        legacy_ward='Địa danh cũ trong văn bản',mapping_source_url=SOURCE,mapping_note='TEST ONLY mapping evidence')],meta)
    assert mapped[0]['legacy_ward']=='Địa danh cũ trong văn bản'
    workbook=Workbook()
    workbook.active.append(list(ROW_FIELDS))
    workbook.active.append(['=1+1'])
    data=io.BytesIO()
    workbook.save(data)
    with pytest.raises(ValueError,match='công thức'):
        extract_document(data.getvalue(),'formula.xlsx',meta)
    for invalid in [b'[{"price":1,"price":2}]',b'[NaN]',b'{"rows":[]}']:
        with pytest.raises(ValueError):
            extract_document(invalid,'invalid.json',meta)


def test_api_rbac_preview_sanitization_and_no_publication_side_effect(portal):
    client,headers,records,_=portal
    assert client.get(BASE+'/documents').status_code==401
    assert client.get(BASE+'/documents',headers=headers['alice']).status_code==403
    body={'filename':'source.csv','content_base64':base64.b64encode(csv_bytes([raw_row()])).decode(),'metadata':metadata()}
    assert client.post(BASE+'/documents',json=body,headers=headers['alice']).status_code==403
    staged=client.post(BASE+'/documents',json=body,headers=headers['admin'])
    assert staged.status_code==201,staged.text
    document=staged.json()['document']
    revision=client.get(BASE+'/documents',headers=headers['admin']).json()['reference_revision']
    activation={'expected_checksum':document['checksum'],'expected_revision':revision,'confirmations':CONFIRM,
        'validity_source_url':SOURCE,'validity_note':'TEST ONLY source and validity review.'}
    assert client.post(BASE+f"/documents/{document['id']}/activate",json=activation,headers=headers['alice']).status_code==403
    active=client.post(BASE+f"/documents/{document['id']}/activate",json=activation,headers=headers['admin'])
    assert active.status_code==200,active.text
    payload={key:value for key,value in subject().items() if key not in {'id','title'}}
    assert client.post('/api/v1/customer/government-price-check',json=payload).status_code==401
    response=client.post('/api/v1/customer/government-price-check',json=payload,headers=headers['alice'])
    assert response.status_code==200,response.text
    assert response.json()['government_price']['price_per_m2']==30_000_000
    for internal in ['fingerprint','verified_by','audit','source_blob','pricing_review']:
        assert internal not in response.text
    assert client.post('/api/v1/customer/government-price-check',json={**payload,'publication_status':'published'},headers=headers['alice']).status_code==422
    assert client.post('/api/v1/customer/government-price-check',json={**payload,'listing_id':4},headers=headers['bob']).status_code==404
    from homenest.data.storage import load_properties
    assert load_properties()==records
    pdf=client.get(BASE+f"/documents/{document['id']}/workbook",headers=headers['admin'])
    assert pdf.status_code==200 and pdf.content[:2]==b'PK'
    assert client.get(BASE+f"/documents/{document['id']}/source",headers=headers['alice']).status_code==403


def test_snapshot_version_checks_do_not_destroy_legacy_references(documents):
    store,document=documents
    from tests.test_publication_service import importable_reference
    store.references.import_rows([importable_reference()],actor='admin',verify_sources=True,now=NOW)
    activate(store,document)
    assert store.references.list_references(now=NOW)[0]['reference_id']=='government-1'
    with sqlite3.connect(store.path) as connection:
        assert connection.execute('SELECT version FROM government_land_schema').fetchone()[0]==1
        actions=[row[0] for row in connection.execute('SELECT action FROM publication_reference_audit')]
    assert 'activate_government_document' in actions


def test_parser_timeout_keeps_source_without_usable_rows(tmp_path,monkeypatch):
    import subprocess
    def timed_out(*args,**kwargs):
        raise subprocess.TimeoutExpired('pdf-parser',32)
    monkeypatch.setattr(subprocess,'run',timed_out)
    content=b'%PDF-TEST ONLY timeout fixture'
    store=GovernmentLandStore(tmp_path/'refs.sqlite3')
    staged=store.stage(content,'slow.pdf',metadata(),actor='admin',now=NOW)
    assert staged['status']=='staged'
    assert staged['extraction']['row_count']==0
    assert '32 giây' in staged['extraction']['issues'][0]
    assert store.source_bytes(staged['id'])[0]==content
    with pytest.raises(ValueError,match='không có dòng giá'):
        activate(store,staged)


def test_source_checker_rejects_html_in_place_of_pdf_and_external_redirect(monkeypatch):
    from homenest.government_land.government_land_sources import _check_source,check_official_sources
    import requests
    class Reply:
        status_code=200
        headers={}
        encoding='utf-8'
        def __enter__(self): return self
        def __exit__(self,*args): return False
        def raise_for_status(self): pass
        def iter_content(self,*args): return iter([b'<html>Unknow Server</html>'])
    called=[]
    def get(url,**kwargs):
        called.append(url)
        return Reply()
    monkeypatch.setattr(requests,'get',get)
    result=check_official_sources()
    assert len(called)==4 and not result['auto_verified']
    assert all(not item['reachable'] and not item['verified_current_legal_status'] for item in result['items'])
    class Redirect(Reply):
        status_code=302
        headers={'Location':'http://127.0.0.1/private'}
    monkeypatch.setattr(requests,'get',lambda *args,**kwargs:Redirect())
    unsafe=_check_source({'url':SOURCE,'name':'test','kind':'pdf'})
    assert 'danh sách' in unsafe['note'] and not unsafe['reachable']


def test_api_invalid_numbers_units_strict_confirmations_and_listing_context(portal):
    client,headers,records,_=portal
    payload={key:value for key,value in subject().items() if key not in {'id','title'}}
    path='/api/v1/customer/government-price-check'
    for field in ['price','area']:
        for value in [0,-1,float('nan'),float('inf'),True]:
            body=json.dumps({**payload,field:value})
            response=client.post(path,content=body,headers={**headers['alice'],'Content-Type':'application/json'})
            assert response.status_code==422,response.text
    response=client.post(path,json={**payload,'government_context':{'price_currency':'USD'}},headers=headers['alice'])
    assert response.status_code==422
    response=client.post(path,json={**payload,'listing_id':1,'price':1},headers=headers['alice'])
    assert response.status_code==200
    assert response.json()['listing_price']==records[0]['price']
    store=GovernmentLandStore()
    staged=store.stage(csv_bytes([raw_row()]),'strict.csv',metadata(),actor='admin')
    response=client.post(BASE+'/documents/'+staged['id']+'/activate',headers=headers['admin'],json={
        'expected_revision':0,'expected_checksum':staged['checksum'],'confirmations':{**CONFIRM,'validity_verified':'true'},
        'validity_source_url':SOURCE,'validity_note':'TEST ONLY strict confirmation.'})
    assert response.status_code==422


def test_new_government_version_and_edited_context_invalidate_admin_review(portal):
    from datetime import datetime,timezone
    from homenest.data import storage
    from homenest.listings import publication_service as service
    client,headers,records,_=portal
    record=subject(id=4,user_id='alice@example.test')
    pending=service.set_publication_result(record,service.assess_publication(record))
    storage.save_properties([pending])
    def decide(row):
        return service.decide_pending_publication(4,decision='approve',actor='admin@example.test',role='Admin',
            reason='TEST ONLY administrator reviewed source and listing.',expected_fingerprint=row['pricing_review']['fingerprint'])
    store=GovernmentLandStore()
    document=store.stage(csv_bytes([raw_row()]),'new-version.csv',metadata(),actor='admin')
    activate(store,document,now=datetime.now(timezone.utc))
    with pytest.raises(ValueError,match='đã thay đổi'):
        decide(pending)
    refreshed=storage.load_properties()[0]
    assert refreshed['publication_status']=='pending_price_review'
    assert refreshed['pricing_review']['government_price']['status']=='matched'
    changed=deepcopy(refreshed)
    changed['government_context']['depth_m']=100.0
    storage.save_properties([changed])
    with pytest.raises(ValueError,match='thay đổi'):
        decide(refreshed)
    queued=service.queue_publication(changed)
    storage.save_properties([queued])
    assert service.process_pending_publications(limit=1)==1
    updated=storage.load_properties()[0]
    assert updated['publication_status']=='pending_price_review'
    assert updated['pricing_review']['government_price']['price_per_m2']==27_000_000
    assert decide(updated)['publication_status']=='published'
