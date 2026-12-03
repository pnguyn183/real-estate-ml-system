"""Independent valuation, failure handling and handoff; temporary fixtures only."""
from copy import deepcopy
import json
import sqlite3
from unittest.mock import patch

import pytest

from homenest.data import storage
from homenest.portal.schemas import PreviewRequest
from homenest.portal.repositories.store import PortalError
from homenest.portal.services.valuation import create_snapshot, checked_result, INSUFFICIENT_MESSAGE, GOVERNMENT_MISSING_MESSAGE
from homenest.portal.services.valuation_handoff import listing_draft
from tests.test_customer_portal_api import portal, no_background, BASE
from tests.test_government_land_price import (documents, activate, subject as government_subject, NOW)
from homenest.government_land.government_land_price import lookup_government_land
from homenest.listings.listing_address import compose_address
from homenest.publication.visibility import public_listings
from scripts.seed_homenest_demo import DATASET_ID, build_listings
from tests.api_patch import patch_api


def subject(**changes):
    return {'type': 'Nhà phố', 'area': 100.0, 'province_code': '79', 'ward_code': '26737',
            'province': 'Thành phố Hồ Chí Minh', 'ward': 'Phường Tân Định', 'status': 'Bán', **changes}


def request(client, headers, values, mode='micro'):
    # Explicit body supports testing non-finite numeric JSON without httpx coercion.
    return client.post(BASE + '/valuation-previews', content=json.dumps({'mode': mode, 'subject': values}),
                       headers={**headers['alice'], 'Content-Type': 'application/json'})


def test_independent_valuation_uses_real_comparables_and_does_not_create_listing(portal):
    client, headers, _, _ = portal
    before = deepcopy(storage.load_properties())
    response = request(client, headers, subject())
    assert response.status_code == 201, response.text
    preview = response.json()['preview']
    result = preview['result']
    assert 'listing_id' not in preview['subject']
    assert result['price'] == pytest.approx(5_250_000_000)
    assert result['unit_price_vnd_m2'] == pytest.approx(52_500_000)
    assert result['status'] == 'baseline_fallback'
    assert result['sample_count'] == 3
    assert result['features_used'] == []
    assert result['model']['used'] is False
    assert preview['government_land']['price_per_m2'] is None
    assert preview['government_land']['message'] == GOVERNMENT_MISSING_MESSAGE
    assert preview['training_allowed'] is False
    assert storage.load_properties() == before


@pytest.mark.parametrize('mode', ['micro', 'basic'])
@pytest.mark.parametrize('area', [0, -1, None, True, '', 'abc', '100 m²', '1,2,3', float('nan'), float('inf'), -float('inf')])
def test_invalid_area_is_rejected_in_vietnamese(portal, mode, area):
    client, headers, _, _ = portal
    response = request(client, headers, subject(area=area, location='Khu vực kiểm thử'), mode)
    assert response.status_code == 422, response.text
    assert 'Traceback' not in response.text
    assert any(word in response.json()['detail'].casefold() for word in ('diện tích', 'hữu hạn'))


@pytest.mark.parametrize('changes', [{'type': 'Lâu đài'}, {'type': ''}, {'type': None},
    {'ward_code': '00000'}, {'province_code': '01'}, {'ward': 'Phường Sài Gòn'},
    {'transaction': 'rent'}, {'government_context': {'standard_case': 'yes'}}])
def test_unsupported_or_inconsistent_subject_is_rejected(portal, changes):
    client, headers, _, _ = portal
    assert request(client, headers, subject(**changes)).status_code == 422


@pytest.mark.parametrize('field', ['area', 'type'])
def test_required_field_missing(portal, field):
    client, headers, _, _ = portal
    values = subject()
    values.pop(field)
    assert request(client, headers, values).status_code == 422


def test_location_required_and_units_normalized(portal):
    client, headers, _, _ = portal
    assert request(client, headers, {'type': 'Nhà phố', 'area': 100}).status_code == 422
    result = request(client, headers, subject(area='100.5', street='  Đường   kiểm thử ')).json()['preview']
    assert result['subject']['area'] == 100.5
    assert result['subject']['street'] == 'Đường kiểm thử'


@pytest.mark.parametrize('invalid', [None, {}, {'status': 'ok', 'price': -1, 'unit_price': 10},
    {'status': 'ok', 'price': float('nan'), 'unit_price': 10},
    {'status': 'ok', 'price': float('inf'), 'unit_price': 10},
    {'status': 'ok', 'price': 1000, 'unit_price': 99},
    {'status': 'ok', 'price': 10**400, 'unit_price': 10**398}])
def test_invalid_engine_price_never_reaches_user(invalid):
    with pytest.raises(PortalError, match='chưa đủ dữ liệu') as error:
        checked_result(invalid, 100)
    assert error.value.status == 503


def test_no_model_or_comparables_produces_no_price(portal):
    client, headers, _, _ = portal
    storage.save_properties([])
    result = request(client, headers, subject()).json()['preview']['result']
    assert result['status'] == 'insufficient_data'
    assert all(result.get(key) is None for key in ['price', 'unit_price_vnd_m2', 'low', 'high'])
    assert INSUFFICIENT_MESSAGE in result['explanations']


def test_optional_government_store_failure_does_not_break_price(portal, monkeypatch):
    client, headers, _, _ = portal
    monkeypatch.setattr('homenest.publication.reference_store.PublicationReferenceStore.snapshot',
                        lambda *a, **kw: (_ for _ in ()).throw(sqlite3.DatabaseError('PRIVATE-TECHNICAL-ERROR')))
    response = request(client, headers, subject())
    assert response.status_code == 201
    preview = response.json()['preview']
    assert preview['result']['price'] > 0
    assert preview['government_land']['status'] == 'unavailable'
    assert 'PRIVATE-TECHNICAL-ERROR' not in response.text


def test_engine_unavailable_has_safe_error():
    def unavailable(*args):
        raise RuntimeError('PRIVATE-MODEL-PATH')
    with pytest.raises(PortalError) as error:
        create_snapshot(PreviewRequest(mode='micro', subject=subject()), {}, [], unavailable)
    assert error.value.status == 503
    assert str(error.value) == INSUFFICIENT_MESSAGE


def test_model_result_has_no_invented_interval():
    result = checked_result({'status': 'validated_model', 'price': 1000, 'unit_price_vnd_m2': 10,
        'low': 500, 'high': 2000, 'samples': [{}, {}]}, 100)
    assert result['low'] is result['high'] is None
    single = checked_result({'status': 'ok', 'price': 1000, 'unit_price': 10,
        'low': 1000, 'high': 1000, 'samples': [{}]}, 100)
    assert single['low'] is single['high'] is None


def test_verified_government_quote_requires_no_asking_price(documents):
    store, document = documents
    activate(store, document)
    record = government_subject()
    record.pop('price')
    quote = lookup_government_land(record, store.references.snapshot(now=NOW, context=record),
                                   now=NOW, require_asking_price=False)
    assert quote['status'] == 'matched'
    assert quote['price_per_m2'] == 30_000_000  # isolated fictional fixture
    assert quote['comparison']['ratio'] is None
    assert lookup_government_land(record, store.references.snapshot(now=NOW), now=NOW)['status'] == 'invalid_input'


def test_government_reference_does_not_change_market_price(portal):
    client, headers, _, _ = portal
    baseline = request(client, headers, subject()).json()['preview']['result']['price']
    with patch('homenest.portal.services.valuation.government_reference', return_value={
            'status': 'matched', 'price_per_m2': 1_000_000}):
        result = request(client, headers, subject()).json()['preview']
    assert result['result']['price'] == baseline
    assert result['government_land']['price_per_m2'] == 1_000_000


def test_handoff_copies_only_property_facts_and_never_approval_or_price():
    original = subject(title='Tài sản của tôi', price=9_000_000_000, listing_id=7, id=7,
        user_id='someone-else', publication_status='published', images=['not-my-image.jpg'],
        micro_features={'access_type': 'alley', 'alley_width_m': 3.5, 'flood_risk': 'low'})
    draft = listing_draft(original)
    assert draft['area'] == 100
    assert draft['access_type'] == 'alley'
    assert draft['alley_width_m'] == 3.5
    assert draft['price'] == 0
    assert not {'id', 'listing_id', 'user_id', 'publication_status', 'images', 'flood_risk'} & draft.keys()
    assert original['price'] == 9_000_000_000


def test_user_cannot_inject_publication_or_valuation_result(portal):
    client, headers, _, _ = portal
    for field in ['publication_status', 'user_id', 'predicted_price_vnd', 'result']:
        assert request(client, headers, subject(**{field: 'published'})).status_code == 422
    assert client.post(BASE + '/listings/4/publish', json={}, headers=headers['alice']).status_code == 404


def test_invalid_engine_result_is_a_safe_api_error(portal, monkeypatch):
    client, headers, _, _ = portal
    monkeypatch.setattr('homenest.api.valuation.value_micro_location', lambda *args, **kwargs: {
        'status': 'validated_model', 'price': -100, 'unit_price_vnd_m2': -1})
    response = request(client, headers, subject())
    assert response.status_code == 503
    assert response.json()['detail'] == INSUFFICIENT_MESSAGE
    assert 'Traceback' not in response.text


def test_single_comparable_has_no_price_interval(portal):
    client, headers, records, _ = portal
    storage.save_properties(records[:1])
    result = request(client, headers, subject()).json()['preview']['result']
    assert result['price'] > 0
    assert result['sample_count'] == 1
    assert result['low'] is result['high'] is None


def test_verified_government_and_market_quotes_remain_separate_in_saved_result(portal, documents):
    from uuid import uuid4
    client, headers, records, _ = portal
    store, document = documents
    activate(store, document)
    values = government_subject()
    values = {key: values[key] for key in ('type', 'status', 'area', 'province_code', 'province', 'ward_code',
              'ward', 'street', 'segment_from', 'segment_to', 'land_use', 'government_context')}
    values['micro_features'] = {'access_type': 'frontage'}
    for row in records[:3]:
        row.update(type=values['type'], province=values['province'], province_code=values['province_code'],
                   ward=values['ward'], ward_code=values['ward_code'], street=values['street'])
        canonical = compose_address(row)
        row.update(location=canonical, address=canonical, canonical_address=canonical)
    storage.save_properties(records[:3])
    response = request(client, headers, values)
    assert response.status_code == 201, response.text
    preview = response.json()['preview']
    assert preview['government_land']['status'] == 'matched'
    assert preview['government_land']['price_per_m2'] == 30_000_000
    assert preview['result']['price'] == pytest.approx(5_250_000_000)
    saved = client.post(BASE + '/valuations', json={'preview_id': preview['id'], 'request_id': str(uuid4())},
                        headers=headers['alice']).json()['valuation']
    assert saved['government_land'] == preview['government_land']


def test_isolated_demo_rental_listing_900001_uses_only_demo_comparables_and_saves_mode(
        portal, tmp_path, monkeypatch):
    client, headers, _, _ = portal
    production_file = storage.DATA_FILE
    production_snapshot = production_file.read_bytes()
    data_dir = tmp_path / 'homenest_demo'
    data_dir.mkdir()
    records = build_listings()
    (data_dir / 'properties.json').write_text(json.dumps(records), encoding='utf-8')
    (data_dir / 'demo_manifest.json').write_text(json.dumps({
        'dataset_id': DATASET_ID, 'synthetic': True, 'isolated': True,
        'data_dir': str(data_dir.resolve()), 'listing_count': len(records),
    }), encoding='utf-8')
    monkeypatch.setattr(storage, 'DATA_DIR', data_dir)
    monkeypatch.setattr(storage, 'DATA_FILE', data_dir / 'properties.json')
    monkeypatch.setenv('HOMENEST_DATA_DIR', str(data_dir))
    monkeypatch.setenv('HOMENEST_DEMO_MODE', '1')
    monkeypatch.delenv('HOMENEST_MICRO_LOCATION_DB', raising=False)
    monkeypatch.setattr('homenest.portal.services.valuation.government_reference',
                        lambda subject: pytest.fail('Demo valuation must not read production references'))

    response = request(client, headers, {'listing_id': 900001}, mode='micro')
    assert response.status_code == 201, response.text
    preview = response.json()['preview']
    result = preview['result']
    assert preview['subject']['status'] == 'Cho thuê'
    assert preview['subject']['transaction'] == 'rent'
    assert preview['subject']['rental_period'] == 'month'
    assert preview['data_mode'] == 'demo'
    assert preview['demo_dataset_id'] == DATASET_ID
    assert preview['training_allowed'] is False
    assert preview['government_land']['status'] == 'not_available_in_demo'
    assert result['status'] == 'micro_comparables'
    assert result['data_mode'] == 'demo'
    assert result['method'] == 'demo-building-median-v1'
    assert result['comparison_level'] == 'same_building'
    assert result['input_count'] == len(public_listings(records))
    assert result['candidate_count'] == result['sample_count'] == 4
    assert result['transaction'] == 'rent'
    assert result['price_period'] == 'month'
    assert result['price'] == pytest.approx(11_412_500)
    assert result['unit_price_vnd_m2'] == pytest.approx(207_500)
    assert 900001 not in {row['id'] for row in result['samples']}
    assert all(row['transaction'] == 'rent' and row['rental_period'] == 'month'
               for row in result['samples'])
    assert result['excluded']['self_listing'] == 1
    assert 'DỮ LIỆU DEMO' in result['disclaimer']

    saved_response = client.post(BASE + '/valuations', json={
        'preview_id': preview['id'], 'request_id': 'f636cc50-7f6b-4e8d-90f2-4c7694d98ef4',
    }, headers=headers['alice'])
    assert saved_response.status_code == 201, saved_response.text
    saved = saved_response.json()['valuation']
    assert saved['data_mode'] == 'demo'
    assert saved['demo_dataset_id'] == DATASET_ID
    assert saved['training_allowed'] is False
    assert production_file.read_bytes() == production_snapshot

    injected = request(client, headers, {'listing_id': 900001, 'demo_dataset_id': DATASET_ID}, mode='micro')
    assert injected.status_code == 422
