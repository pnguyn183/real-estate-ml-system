"""Synthetic unit/temporary SQLite integration; no production store access."""
from copy import deepcopy
import math
from unittest.mock import patch
from uuid import uuid4

import pytest

from homenest.data.gateway import ListingRepository, TrainingFeatureRepository, ValuationRepository, provenance
from homenest.valuation.ml.export_runtime import MODEL_SHA256, VERSION
from homenest.valuation.ml.gateway import ModelInputError, model_features, predict_valuation
from homenest.valuation.ml.client import MLPredictionAPIError
from tests.test_customer_portal_api import portal, no_background, BASE


def subject(**changes):
    return {'type': 'Nhà phố', 'area': 100, 'status': 'Bán', 'province_code': '79',
            'ward_code': '26737', 'bedrooms': 2, 'bathrooms': 1, **changes}


def prediction(**changes):
    return {'predicted_price_vnd': 2e9, 'price_per_m2_vnd': 2e7,
            'model_version': VERSION, 'artifact_sha256': MODEL_SHA256,
            'prediction_date': '2026-11-21T10:00:00+00:00', **changes}


def test_adapter_factual_schema_no_price_no_invented_district_or_coordinates():
    record = subject(price=2e9, description='Nhà giá 2.000.000.000 và 2000000000')
    features = model_features(record)
    assert features['area_m2'] == 100
    assert features['bedroom_count'] == 2
    assert features['province_slug'] == 'ho-chi-minh'
    assert features['property_type'] == 'house'
    assert features['listing_type'] == 'sell'
    assert not {'price', 'price_vnd', 'latitude', 'longitude'} & features.keys()
    assert '2000000000' not in features['description']
    assert '2.000.000.000' not in features['description']
    # A client-supplied district is ignored; Phường Tân Định maps to Quận 1 by NQ 1685/NQ-UBTVQH15.
    assert model_features(subject(ward_code='26737', district_slug='quan-3'))['district_slug'] == 'quan-1'
    assert model_features(subject(district_slug='quan-3', district_mapping_status='verified'))['district_slug'] == 'quan-3'
    # Coordinates are validated but never sent: the model was trained without them.
    assert not {'latitude', 'longitude'} & model_features(subject(latitude=10.78, longitude=106.7)).keys()


@pytest.mark.parametrize('ward_code, province_slug, district_slug, recognized', [
    ('26740', 'ho-chi-minh', 'quan-1', True),        # Phường Sài Gòn
    ('26968', 'ho-chi-minh', 'tan-binh', True),      # Phường Tân Sơn Nhất
    ('25747', 'binh-duong', 'thu-dau-mot', True),    # Phường Thủ Dầu Một (former Bình Dương)
    ('26506', 'ba-ria-vung-tau', 'vung-tau', True),  # Phường Vũng Tàu (former Bà Rịa - Vũng Tàu)
    ('27676', 'ho-chi-minh', None, False),           # Xã Thạnh An: Cần Giờ is not in the training data
])
def test_current_hcm_ward_is_sent_as_old_province_and_district(ward_code, province_slug, district_slug, recognized):
    details = {}
    features = model_features(subject(ward_code=ward_code), details)
    assert features['province_slug'] == province_slug
    assert features.get('district_slug') == district_slug
    assert 'ward_slug' not in features
    assert details['location']['recognized'] is recognized
    assert ('1685/NQ-UBTVQH15' in details['location']['note']) is recognized


def test_different_hcm_wards_no_longer_share_one_model_input():
    inputs = {code: model_features(subject(ward_code=code)) for code in ('26740', '26968', '26824')}
    assert len({features['district_slug'] for features in inputs.values()}) == 3


def test_hcm_crosswalk_covers_every_current_ward_once():
    import json
    from homenest.listings.listing_address import wards_for_province
    from homenest.paths import PROJECT_ROOT
    payload = json.loads((PROJECT_ROOT / 'assets/data/legacy_districts_hcm_2025.json').read_text(encoding='utf-8'))
    assert payload['metadata']['model_sha256'] == MODEL_SHA256
    assert {row['ward_code'] for row in payload['wards']} == {unit.code for unit in wards_for_province('79')}
    assert len(payload['wards']) == 168


@pytest.mark.parametrize('changes', [dict(area=0), dict(area=True), dict(area=math.nan),
    dict(bedrooms=1.5), dict(latitude=91, longitude=100), dict(latitude=10),
    dict(status='Cho thuê'), dict(transaction='rent'), dict(type='Khác'), dict(is_synthetic=True),
    dict(is_demo=True), dict(source_type='fixture'), dict(province_slug='ha-noi')])
def test_adapter_rejects_invalid_conflicting_or_nonreal_inputs(changes):
    with pytest.raises(ModelInputError):
        model_features(subject(**changes))


def test_gateway_uses_service_credential_and_keeps_methods_separate(monkeypatch):
    monkeypatch.setenv('HOMENEST_ML_SERVICE_TOKEN', 'service-test-key-' * 3)
    with patch('homenest.valuation.ml.client.predict_price', return_value=prediction()) as call:
        result = predict_valuation(subject())
    assert call.call_args.args[1] == 'service-test-key-' * 3
    assert result['method'] == 'export-price-model'
    assert result['price'] == 2e9
    assert result['low'] is None and result['high'] is None
    assert result['model']['model_version'] == VERSION
    assert result['location_mapping']['legacy_district'] == 'Quận 1'


@pytest.mark.parametrize('changes', [dict(predicted_price_vnd=math.nan), dict(model_version='other'),
    dict(artifact_sha256='wrong'), dict(price_per_m2_vnd=999)])
def test_gateway_rejects_invalid_response_or_untrusted_model(monkeypatch, changes):
    monkeypatch.setenv('HOMENEST_ML_SERVICE_TOKEN', 'service-test-key-' * 3)
    with patch('homenest.valuation.ml.client.predict_price', return_value=prediction(**changes)):
        with pytest.raises(MLPredictionAPIError):
            predict_valuation(subject())


def test_training_repository_never_becomes_a_public_feed(monkeypatch):
    repository = TrainingFeatureRepository()
    with pytest.raises(PermissionError):
        repository.read(purpose='public_listings')
    monkeypatch.delenv('MONGO_URI', raising=False)
    with pytest.raises(RuntimeError, match='unknown'):
        repository.inspect()
    assert provenance({'id': 1}, kind='training_feature')['public'] is False


def test_public_catalog_quarantines_conflicting_ids_and_unapproved_external_sources():
    from homenest.portal.services.catalog import public_catalog
    first = dict(id=100, title='Temporary publication fixture', publication_status='published')
    second = dict(first, title='Conflicting listing identity')
    assert public_catalog([first, first]) == [first]
    assert public_catalog([first, second]) == []
    external = dict(first, source_type='external', source_url='https://example.test/listing')
    assert public_catalog([external]) == []
    assert public_catalog([dict(external, source_verification_status='verified',
        source_permission_status='research_approved', public_display_allowed=True)]) == []
    approved = dict(external, source_verification_status='verified',
                    source_permission_status='approved', public_display_allowed=True)
    assert public_catalog([approved]) == [approved]


def test_repository_visibility_and_personal_history_require_identity(portal):
    client, headers, records, _ = portal
    repo = ListingRepository()
    assert {r['id'] for r in repo.public()} == {1, 2, 3, 6}
    assert 4 not in {r['id'] for r in repo.visible({'sub': 'bob@example.test', 'app_role': 'User'})}
    with pytest.raises(PermissionError):
        ValuationRepository().history({'sub': 'alice'})
    with pytest.raises(PermissionError):
        repo.owned({})


def test_ml_snapshot_save_compare_and_owner_isolation(portal, monkeypatch):
    client, headers, records, _ = portal
    before = deepcopy(records)
    monkeypatch.setenv('HOMENEST_ML_SERVICE_TOKEN', 'service-test-key-' * 3)
    with patch('homenest.valuation.ml.client.predict_price',
               side_effect=lambda features, token: prediction(price_per_m2_vnd=2e9/features['area_m2'])):
        response = client.post(BASE + '/valuation-previews', headers=headers['alice'],
            json={'mode': 'ml', 'subject': subject()})
        assert response.status_code == 201, response.text
        preview = response.json()['preview']
        assert preview['result']['artifact_sha256'] == MODEL_SHA256
        assert preview['result']['provenance']['verification_status'] == 'unknown'
        saved = client.post(BASE + '/valuations', headers=headers['alice'],
            json={'preview_id': preview['id'], 'request_id': str(uuid4())})
        assert saved.status_code == 201, saved.text
        identifier = saved.json()['valuation']['id']
        assert client.get(BASE + '/valuations/' + identifier, headers=headers['bob']).status_code == 404
        report = client.post(BASE + '/comparison', headers=headers['alice'],
            json={'listing_ids': [1, 2], 'include_ml': True})
        assert report.status_code == 200, report.text
        assert report.json()['ml_estimates']['1']['method'] == 'export-price-model'
    from homenest.data import storage
    assert storage.load_properties() == before


def test_home_api_ml_errors_are_visible_and_admin_only(portal):
    client, headers, _, _ = portal
    assert client.post('/api/v1/admin/listings/1/ml-review', headers=headers['alice']).status_code == 403
    assert client.post('/api/v1/admin/listings/1/ml-review').status_code == 401
    with patch('homenest.valuation.ml.client.predict_price', side_effect=MLPredictionAPIError('Service unavailable')):
        result = client.post(BASE + '/valuation-previews', headers=headers['alice'],
            json={'mode': 'ml', 'subject': subject()})
        assert result.status_code in {503}, result.text
    forged = client.post(BASE + '/valuation-previews', headers=headers['alice'],
        json={'mode': 'ml', 'subject': subject(district_mapping_status='verified', district_slug='quan-1')})
    assert forged.status_code == 422


def test_other_provinces_use_the_old_unit_whose_code_the_ward_inherited():
    import json
    from homenest.paths import PROJECT_ROOT
    payload = json.loads((PROJECT_ROOT / 'assets/data/legacy_units_by_code_2025.json').read_text(encoding='utf-8'))
    current = json.loads((PROJECT_ROOT / 'assets/data/vn_administrative_units.json').read_text(encoding='utf-8'))
    expected = {w['code'] for p in current['provinces'] if p['code'] != '79' for w in p['wards']}
    assert {row['ward_code'] for row in payload['wards']} == expected
    assert payload['metadata']['model_sha256'] == MODEL_SHA256
    by_name = {(row['province_code'], row['ward_name']): row for row in payload['wards']}
    hoan_kiem = by_name[('01', 'Phường Hoàn Kiếm')]
    details = {}
    features = model_features(subject(province_code='01', ward_code=hoan_kiem['ward_code']), details)
    assert (features['province_slug'], features['district_slug']) == ('ha-noi', 'hoan-kiem')
    assert details['location']['recognized'] is True
    # Quy Nhơn is in Gia Lai since 07/2025 but the model learned it under Bình Định.
    quy_nhon = by_name[('52', 'Phường Quy Nhơn')]
    features = model_features(subject(province_code='52', ward_code=quy_nhon['ward_code']))
    assert (features['province_slug'], features['district_slug']) == ('binh-dinh', 'quy-nhon')
    # A same-named district of another province is not sent (Tân Phú, Đồng Nai ≠ Quận Tân Phú, HCM).
    assert not any(row['legacy_district_slug'] == 'tan-phu' and row['model_knows_district']
                   for row in payload['wards'] if row['legacy_province_slug'] != 'ho-chi-minh')
