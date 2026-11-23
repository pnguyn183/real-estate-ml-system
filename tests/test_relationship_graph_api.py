"""Real HomeNest auth on Graph endpoints, with temporary stores only."""
import hashlib
from pathlib import Path
import sqlite3

import pytest

from tests.test_customer_portal_api import portal,no_background
from homenest.graph.relationship_graph_service import analysis_snapshot,read_reference_snapshot
from homenest.graph.relationship_graph import GraphUnavailable
from homenest.data import storage

URL='/api/v1/admin/graph/snapshot'


def test_graph_requires_admin_before_any_source_access(portal,monkeypatch):
    client,headers,_,_=portal
    accessed=[]
    monkeypatch.setattr('homenest.graph.relationship_graph_service.analysis_snapshot',lambda **kw:accessed.append(kw))
    assert client.get(URL).status_code==401
    for role in ['alice','bob','manager']:
        assert client.get(URL,headers=headers[role]).status_code==403
    assert not accessed


def test_admin_demo_graph_has_only_safe_synthetic_data(portal):
    client,headers,_,_=portal
    response=client.get(URL,headers=headers['admin'])
    assert response.status_code==200,response.text
    result=response.json()
    assert result['synthetic'] is True
    assert result['summary']['listings']==63
    assert result['summary']['node_kinds']['PRICE_REFERENCE']==4
    assert 'PRIVATE' not in response.text
    assert 'review.example.test' not in response.text  # No poster emails or raw source listings.
    assert response.headers['Cache-Control']=='no-store'


def test_catalog_graph_can_include_pending_for_admin_without_leaking_raw_fields(portal):
    client,headers,_,_=portal
    response=client.get(URL+'?source=catalog',headers=headers['admin'])
    assert response.status_code==200,response.text
    result=response.json()
    ids={row['listing_id'] for row in result['nodes'] if row['kind']=='LISTING'}
    assert 4 in ids and 5 not in ids
    for secret in ['PRIVATE','bob@example.test','alice@example.test','user_id','contact','pricing_review']:
        assert secret not in response.text


@pytest.mark.parametrize('query',['source=invalid','hops=4','hops=-1','focus='+'x'*81])
def test_graph_query_validation(portal,query):
    client,headers,_,_=portal
    assert client.get(URL+'?'+query,headers=headers['admin']).status_code==422


def test_unknown_focus_and_unavailable_graph_have_safe_messages(portal,monkeypatch):
    client,headers,_,_=portal
    assert client.get(URL+'?focus=unknown',headers=headers['admin']).status_code==404
    def unavailable(**kw): raise GraphUnavailable('Graph chưa sẵn sàng.')
    monkeypatch.setattr('homenest.graph.relationship_graph_service.analysis_snapshot',unavailable)
    response=client.get(URL,headers=headers['admin'])
    assert response.status_code==503
    assert 'Traceback' not in response.text


def test_no_graph_write_or_arbitrary_query_endpoint_exists(portal):
    client,headers,_,_=portal
    assert client.post(URL,json={'cypher':'MATCH (n) DELETE n'},headers=headers['admin']).status_code==405


def test_snapshot_does_not_create_or_write_existing_store_files(portal):
    _,_,_,_=portal
    root=storage.DATA_DIR
    before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in root.iterdir() if p.is_file()}
    result=analysis_snapshot(source='catalog')
    assert result['reference_status']=='missing'
    after={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in root.iterdir() if p.is_file()}
    assert after==before


def test_optional_reference_store_errors_do_not_break_graph(portal,monkeypatch,tmp_path):
    path=tmp_path/'broken.sqlite3'
    path.write_bytes(b'not a database')
    monkeypatch.setattr('homenest.listings.publication_reference_store.database_path',lambda:path)
    assert read_reference_snapshot()==([], 'unavailable')
    assert analysis_snapshot(source='catalog')['summary']['listings']>0


def test_mongo_adapter_is_lazy_read_only_and_optional(portal,monkeypatch):
    from homenest.review.review_sources import ReviewSourceError
    def unavailable(**kwargs): raise ReviewSourceError('PRIVATE-MONGO-URI')
    monkeypatch.setattr('homenest.review.review_sources.load_pipeline_listings',unavailable)
    client,headers,_,_=portal
    response=client.get(URL+'?source=pipeline',headers=headers['admin'])
    assert response.status_code==503
    assert 'PRIVATE-MONGO-URI' not in response.text


def test_graph_valuation_flag_reuses_same_model_result(portal,monkeypatch):
    client,headers,_,_=portal
    subject={'type':'Nhà phố','area':100,'province':'Thành phố Hồ Chí Minh','ward':'Phường Tân Định'}
    monkeypatch.delenv('HOMENEST_GRAPH_CANDIDATES_ENABLED',raising=False)
    baseline=client.post('/api/v1/valuation/micro-location',json={'subject':subject},headers=headers['alice'])
    monkeypatch.setenv('HOMENEST_GRAPH_CANDIDATES_ENABLED','true')
    response=client.post('/api/v1/valuation/micro-location',json={'subject':subject},headers=headers['alice'])
    assert baseline.status_code==response.status_code==200
    for key in ['price','status','method','sample_count','features_used','sources','samples']:
        assert response.json()[key]==baseline.json()[key]
