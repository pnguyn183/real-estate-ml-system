import os
from unittest.mock import Mock, patch

import pytest

from homenest.valuation import ml_prediction_client as client


def _response(status_code, payload):
    response = Mock()
    response.status_code = status_code
    response.ok = 200 <= status_code < 300
    response.json.return_value = payload
    return response


def test_prediction_posts_the_property_body_with_only_the_ml_bearer_token():
    response = _response(200, {'predicted_price_vnd': 1_000_000_000})
    features = {'area_m2': 80, 'property_type': 'apartment'}
    with patch.dict(os.environ, {'ML_PREDICTION_API_URL': 'http://127.0.0.1:8010'}), \
            patch.object(client.requests, 'request', return_value=response) as request:
        assert client.predict_price(features, 'ml-session') == response.json.return_value
    request.assert_called_once_with(
        'POST', 'http://127.0.0.1:8010/predict', json=features,
        headers={'Accept': 'application/json', 'Authorization': 'Bearer ml-session'},
        timeout=(3, 20), allow_redirects=False,
    )


def test_admin_user_endpoints_quote_identifiers_and_send_ml_token():
    response = _response(200, {'id': 'user/one'})
    with patch.object(client.requests, 'request', return_value=response) as request:
        client.update_user_role('user/one', 'manager', 'admin-token')
    request.assert_called_once_with(
        'PATCH', 'http://127.0.0.1:8010/auth/users/user%2Fone/role',
        json={'role': 'manager'},
        headers={'Accept': 'application/json', 'Authorization': 'Bearer admin-token'},
        timeout=(3, 20), allow_redirects=False,
    )


def test_ml_api_403_is_reported_as_an_authorization_error():
    with patch.object(client.requests, 'request', return_value=_response(403, {'detail': 'forbidden'})):
        with pytest.raises(client.MLPredictionAPIError, match='chưa có quyền') as error:
            client.list_users('user-token')
    assert error.value.status_code == 403


def test_api_url_rejects_embedded_credentials_and_paths():
    for value in ('https://user:pass@example.test', 'http://example.test/api'):
        with patch.dict(os.environ, {'ML_PREDICTION_API_URL': value}):
            with pytest.raises(client.MLPredictionAPIError, match='URL gốc'):
                client.api_base_url()


def test_connection_failure_is_visible_and_chained():
    with patch.object(client.requests, 'request', side_effect=client.requests.ConnectionError):
        with pytest.raises(client.MLPredictionAPIError, match='Chưa kết nối') as error:
            client.health()
    assert isinstance(error.value.__cause__, client.requests.RequestException)
