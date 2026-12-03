"""Pure Graph tests; fixtures are temporary software cases, not market evidence."""
from copy import deepcopy
from datetime import datetime, timezone
import json

import pytest

from homenest.graph.relationship_graph import (RelationshipGraph, build_relationship_graph,
    preselect_valuation_candidates, GraphUnavailable, MAX_RECORDS)
from homenest.graph.relationship_graph_demo import build_relationship_demo
from homenest.valuation.micro_location_engine import value_micro_location
from tests import test_publication_price_review as price_fixtures

NOW = datetime(2026,11,18,3,tzinfo=timezone.utc)


def listing(identifier, **changes):
    return {'id':identifier, 'title':f'Temporary independent property {identifier}',
        'type':'Nhà phố','status':'Bán','price':5_000_000_000,'area':100.0,
        'province':'Thành phố Hồ Chí Minh','ward':'Phường Tân Định','street':'Đường kiểm thử',
        'house_number':str(100+identifier),'location':'Phường Tân Định, Thành phố Hồ Chí Minh',
        'address':f'{100+identifier} Đường kiểm thử, Phường Tân Định, Thành phố Hồ Chí Minh',
        'user_id':f'private-owner-{identifier}@example.test','contact':f'000 {identifier:010d}',
        'description':f'Independent temporary property record {identifier} for unit testing.',
        'created_at':NOW.isoformat(),'publication_status':'published',**changes}


def pair_records():
    left = listing(1)
    right = listing(2,house_number=left['house_number'],address=left['address'],price=7e9,area=120)
    return [left,right,listing(3)]


def kinds(index,kind):
    return [(a,b,d) for a,b,d in index.graph.edges(data=True) if d['kind']==kind]


def test_typed_nodes_edges_are_idempotent_and_observations_remain_separate():
    rows=pair_records()
    index=build_relationship_graph(rows+[deepcopy(rows[0])],now=NOW)
    assert len(index.records)==3
    assert len(kinds(index,'DESCRIBES'))==3
    assert len(set(index.properties.values()))==3
    assert {d['kind'] for _,d in index.graph.nodes(data=True)}=={'USER','LISTING','PROPERTY','LOCATION','PROPERTY_TYPE'}
    before=index.graph.number_of_edges()
    a,b,d=kinds(index,'DESCRIBES')[0]
    index.edge(a,b,'DESCRIBES',basis=['listing_record'])
    assert index.graph.number_of_edges()==before
    assert not any(data['verified'] for _,_,data in index.graph.edges(data=True))


def test_duplicate_relations_reuse_existing_evidence_and_keep_conflicts():
    index=build_relationship_graph(pair_records(),now=NOW)
    links=kinds(index,'POSSIBLE_DUPLICATE')
    assert len(links)==1
    assert links[0][2]['basis']
    assert links[0][2]['score_is_probability'] is False
    codes={c['code'] for group in index.groups for c in group['conflicts']}
    assert 'price_difference' in codes or 'concurrent_price_conflict' in codes
    assert any('area' in code for code in codes)
    assert all(group['requires_admin_review'] for group in index.groups)


def test_different_apartment_units_in_same_building_do_not_merge():
    left=listing(1,type='Căn hộ',building_id='A',unit_number='A0801')
    right=listing(2,type='Căn hộ',building_id='A',unit_number='A0802',house_number=left['house_number'],address=left['address'])
    index=build_relationship_graph([left,right],now=NOW)
    assert not kinds(index,'POSSIBLE_DUPLICATE')
    assert len(set(index.properties.values()))==2
    assert kinds(index,'SIMILAR_TO')


def test_transitive_component_is_not_verified_physical_identity():
    index=RelationshipGraph(now=NOW)
    for name in ['a','b','c']:
        index.node(name,'LISTING',name)
    index.edge('a','b','POSSIBLE_DUPLICATE',basis=['test_evidence'],status='candidate')
    index.edge('b','c','POSSIBLE_DUPLICATE',basis=['test_evidence'],status='candidate')
    component=index.duplicate_components()[0]
    assert component['complete_link'] is False
    assert component['physical_identity_verified'] is False
    assert component['status']=='candidate_only'


def test_geography_is_scoped_and_missing_places_do_not_become_shared_nodes():
    rows=[listing(1),listing(2,province='Thành phố Hà Nội'),
          listing(3,province='',ward='',street='',location='')]
    index=build_relationship_graph(rows,now=NOW)
    wards=[node for node,data in index.graph.nodes(data=True) if data.get('scope')=='ward']
    assert len(wards)==2
    assert not kinds(index,'SIMILAR_TO') or all(
        index.graph.nodes[a].get('property_type')==index.graph.nodes[b].get('property_type') for a,b,_ in kinds(index,'SIMILAR_TO'))
    last=next(node for node,row in index.records.items() if row['id']==3)
    assert index.locations[index.properties[last]] is None


def test_nearby_and_micro_features_are_declared_not_alley_route_evidence():
    a=listing(1,latitude=10.8,longitude=106.7,micro_features={'access_type':'alley','alley_width_m':3.0})
    b=listing(2,latitude=10.8001,longitude=106.7001,micro_features={'access_type':'alley','alley_width_m':3.0})
    index=build_relationship_graph([a,b],now=NOW)
    assert kinds(index,'NEARBY')[0][2]['distance_m']>0
    assert kinds(index,'SIMILAR_MICRO_FEATURES')[0][2]['status']=='declared_match'
    b['map_location_approximate']=True
    assert not kinds(build_relationship_graph([a,b],now=NOW),'NEARBY')


def test_similarity_respects_type_transaction_rental_period_and_area_basis():
    rows=[listing(1),listing(2,type='Căn hộ'),listing(3,status='Cho thuê',rental_period='month'),
          listing(4,area=500),listing(5,area_basis='land'),listing(6,area_basis='floor')]
    index=build_relationship_graph(rows,now=NOW)
    reverse={prop:row['id'] for node,prop in index.properties.items() for row in [index.records[node]]}
    pairs={frozenset((reverse[a],reverse[b])) for a,b,_ in kinds(index,'SIMILAR_TO')}
    assert not any(frozenset(pair) in pairs for pair in [(1,2),(1,3),(1,4),(5,6)])


def test_export_redacts_users_contacts_descriptions_and_internal_reports():
    row=listing(1,user_id='SECRET-OWNER',contact='SECRET-PHONE',description='SECRET-DESCRIPTION',
        pricing_review={'token':'SECRET-AUDIT'},micro_location_evidence={'secret':'SECRET-PROVENANCE'})
    before=deepcopy(row)
    index=build_relationship_graph([row],now=NOW)
    payload=json.dumps(index.serialize(),ensure_ascii=False,allow_nan=False)
    for token in ['SECRET-OWNER','SECRET-PHONE','SECRET-DESCRIPTION','SECRET-AUDIT','SECRET-PROVENANCE']:
        assert token not in payload
    assert row==before
    first=next(node for node,data in index.graph.nodes(data=True) if data['kind']=='USER')
    second=next(node for node,data in build_relationship_graph([row],now=NOW).graph.nodes(data=True) if data['kind']=='USER')
    assert first!=second  # HMAC identities are not linkable between snapshots.


def test_synthetic_demo_stays_excluded_from_real_graph_and_valuation():
    dataset=build_relationship_demo(now=NOW)
    original=deepcopy(dataset)
    index=build_relationship_graph(dataset['records'],references=dataset['references'],demo=True,now=NOW)
    result=index.serialize()
    assert result['synthetic'] and result['training_excluded']
    assert all(node['synthetic'] for node in result['nodes'])
    assert all(edge['synthetic'] and edge['verified'] is False for edge in result['relationships'])
    assert not kinds(index,'SUPPORTED_BY_REFERENCE')
    assert not kinds(index,'ADMINISTRATIVE_REFERENCE')
    assert kinds(index,'POSSIBLE_DUPLICATE') and kinds(index,'SIMILAR_TO') and kinds(index,'SIMILAR_MICRO_FEATURES')
    assert all(not node['source_verified'] for node in result['nodes'] if node['kind']=='PRICE_REFERENCE')
    assert not build_relationship_graph(dataset['records'],now=NOW).records
    with pytest.raises(ValueError,match='demo'):
        index.candidates({'type':'Nhà phố','area':100,'location':'test'})
    assert dataset==original


def test_demo_mode_cannot_relabel_unmarked_real_records():
    with pytest.raises(ValueError):
        build_relationship_graph([listing(1)],demo=True,now=NOW)


def test_reference_support_comes_from_existing_price_gate_not_graph_similarity():
    record=price_fixtures.subject()
    refs=[price_fixtures.land_market(i) for i in (1,2,3)]
    refs.append(price_fixtures.reference())
    index=build_relationship_graph([record],references=refs,now=price_fixtures.NOW)
    assert len(kinds(index,'SUPPORTED_BY_REFERENCE'))==3
    assert len(kinds(index,'ADMINISTRATIVE_REFERENCE'))==1
    for _,node,_ in kinds(index,'SUPPORTED_BY_REFERENCE'):
        assert index.graph.nodes[node]['source_kind']=='market'
        assert index.graph.nodes[node]['asset_verified'] is False
    refs[0]['source_verified']=False
    index=build_relationship_graph([record],references=refs,now=price_fixtures.NOW)
    assert len(kinds(index,'SUPPORTED_BY_REFERENCE'))==2


def test_invalid_or_conflicting_reference_ids_are_not_overwritten_as_verified():
    record=price_fixtures.subject()
    a=price_fixtures.land_market(1)
    index=build_relationship_graph([record],references=[a,{**a,'price_vnd_per_m2':1}],now=price_fixtures.NOW)
    assert not kinds(index,'SUPPORTED_BY_REFERENCE')
    assert not any(data['kind']=='PRICE_REFERENCE' for _,data in index.graph.nodes(data=True))


@pytest.mark.parametrize('structured',[True,False])
def test_graph_candidates_preserve_price_model_results_and_source_order(structured):
    rows=pair_records()+[listing(4,type='Căn hộ'),listing(5,province='Thành phố Hà Nội',location='Hà Nội')]
    subject={'type':'Nhà phố','area':100,'location':rows[0]['location']}
    if structured:
        subject.update(province=rows[0]['province'],ward=rows[0]['ward'])
    before=deepcopy(rows)
    selected=preselect_valuation_candidates(subject,rows)
    assert [r['id'] for r in selected]==[1,2,3]
    predictor=lambda _: {'available':False}
    baseline=value_micro_location(subject,rows,now=NOW,model_predictor=predictor)
    with_graph=value_micro_location(subject,selected,now=NOW,model_predictor=predictor)
    for field in ['price','unit_price_vnd_m2','low','high','status','method','sample_count','features_used','samples']:
        assert with_graph[field]==baseline[field],field
    assert rows==before


def test_incomplete_graph_and_missing_library_fall_back_to_original_catalog(monkeypatch):
    rows=[listing(i) for i in range(1,MAX_RECORDS+2)]
    subject={'type':'Nhà phố','area':100,'location':rows[0]['location']}
    assert preselect_valuation_candidates(subject,rows)==rows
    def missing():
        raise GraphUnavailable('not installed')
    monkeypatch.setattr('homenest.graph.relationship_graph.networkx_module',missing)
    assert preselect_valuation_candidates(subject,rows[:3])==rows[:3]


def test_bad_source_identity_causes_valuation_fallback_and_diagnostics():
    rows=[listing(1),listing(1,area=999)]
    index=build_relationship_graph(rows,now=NOW)
    assert index.diagnostics['identity_collision_count']==1
    subject={'type':'Nhà phố','area':100,'location':rows[0]['location']}
    assert preselect_valuation_candidates(subject,rows)==rows


def test_focus_is_bounded_and_never_has_dangling_relationships():
    dataset=build_relationship_demo(now=NOW)
    index=build_relationship_graph(dataset['records'],references=dataset['references'],demo=True,now=NOW)
    focus=next(iter(index.records))
    result=index.serialize(focus=focus,hops=2,max_nodes=12,max_edges=20)
    identifiers={row['id'] for row in result['nodes']}
    assert focus in identifiers
    assert len(identifiers)<=12 and len(result['relationships'])<=20
    assert all(edge['start'] in identifiers and edge['end'] in identifiers for edge in result['relationships'])
    with pytest.raises(LookupError): index.serialize(focus='missing')
    with pytest.raises(ValueError): index.serialize(hops=9)
