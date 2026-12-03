"""Actual joblib + live loopback ML HTTP + temporary HomeNest SQLite.

The independent test inputs are fixtures, not a verified market dataset. MongoDB
is not mocked or contacted by this suite; no live training-data claim is made.
"""
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import time
from uuid import uuid4

import pytest
import requests

from homenest.valuation.ml.export_runtime import export_root, verify_export, MODEL_SHA256, VERSION
from tests.test_customer_portal_api import portal, no_background, BASE

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (export_root() / 'model/price_model.joblib').exists(),
                                reason='Requires the user-supplied trusted model export')


@pytest.fixture(scope='module')
def live_ml(tmp_path_factory):
    temporary = tmp_path_factory.mktemp('export-ml-http')
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    token = secrets.token_urlsafe(48)
    environment = {**os.environ, 'AUTH_SECRET_KEY': secrets.token_urlsafe(48),
        'AUTH_USERS_PATH': str(temporary / 'ml-users.json'), 'HOMENEST_ML_SERVICE_TOKEN': token,
        'MODEL_PATH': str(export_root() / 'model/price_model.joblib'),
        'HOMENEST_MODEL_EXPORT_DIR': str(export_root()), 'PYTHONUTF8': '1'}
    with (temporary / 'service.log').open('w', encoding='utf-8') as log:
        process = subprocess.Popen([sys.executable, 'scripts/run_export_ml.py', '--port', str(port)],
            cwd=ROOT, env=environment, stdout=log, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        base = f'http://127.0.0.1:{port}'
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    pytest.fail('ML exited: ' + (temporary / 'service.log').read_text(encoding='utf-8'))
                try:
                    if requests.get(base + '/ready', timeout=1).status_code == 200:
                        break
                except requests.RequestException:
                    pass
                time.sleep(.1)
            else:
                pytest.fail('ML readiness timed out')
            yield base, token
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)


def test_checksum_rejects_modified_executable_source_before_loading(tmp_path):
    target = tmp_path / 'export'
    shutil.copytree(export_root(), target)
    assert verify_export(target)['version'] == VERSION
    path = target / 'src/modeling/price_model.py'
    path.write_bytes(path.read_bytes() + b'\n# changed\n')
    with pytest.raises(RuntimeError, match='SHA-256 mismatch'):
        verify_export(target)


def test_real_model_health_lineage_prediction_and_batch(live_ml):
    base, token = live_ml
    headers = {'Authorization': 'Bearer ' + token}
    health = requests.get(base + '/ready', timeout=10).json()
    assert health['status'] == 'ready'
    assert health['model_metadata']['version'] == VERSION
    assert health['model_metadata']['artifact_sha256'] == MODEL_SHA256
    info = requests.get(base + '/model/info', headers=headers, timeout=10)
    assert info.status_code == 200
    assert info.json()['training_sample_count'] == 5247
    sample = json.loads((export_root() / 'sample_input.json').read_text(encoding='utf-8'))
    predicted = requests.post(base + '/predict', json=sample, headers=headers, timeout=10)
    assert predicted.status_code == 200, predicted.text
    result = predicted.json()
    assert result['model_version'] == VERSION
    assert result['predicted_price_vnd'] == pytest.approx(1496114158.7086177, rel=1e-6)
    assert result['price_per_m2_vnd'] * sample['area_m2'] == pytest.approx(result['predicted_price_vnd'])
    batch = requests.post(base + '/predict/batch', headers=headers, timeout=10,
        json={'properties': [sample, {**sample, 'listing_type': 'rent'}], 'include_confidence': True})
    assert batch.status_code == 200, batch.text
    assert batch.json()['successful_count'] == 1
    assert batch.json()['failures'][0]['input_index'] == 1


def test_service_key_does_not_authorize_account_admin_or_home_token(live_ml):
    base, token = live_ml
    sample = json.loads((export_root() / 'sample_input.json').read_text(encoding='utf-8'))
    assert requests.post(base + '/predict', json=sample, timeout=5).status_code == 401
    assert requests.post(base + '/predict', json=sample, timeout=5,
        headers={'Authorization': 'Bearer HomeNest-user-token'}).status_code == 401
    assert requests.get(base + '/auth/users', timeout=5,
        headers={'Authorization': 'Bearer ' + token}).status_code == 401


def test_home_api_to_live_model_history_and_private_listing(portal, live_ml, monkeypatch):
    client, headers, records, _ = portal
    base, token = live_ml
    monkeypatch.setenv('ML_PREDICTION_API_URL', base)
    monkeypatch.setenv('HOMENEST_ML_SERVICE_TOKEN', token)
    response = client.post(BASE + '/valuation-previews', headers=headers['alice'],
        json={'mode': 'ml', 'subject': {'listing_id': 1}})
    assert response.status_code == 201, response.text
    preview = response.json()['preview']
    assert preview['result']['method'] == 'export-price-model'
    assert preview['result']['price'] > 0
    assert preview['result']['model']['model_version'] == VERSION
    saved = client.post(BASE + '/valuations', headers=headers['alice'],
        json={'preview_id': preview['id'], 'request_id': str(uuid4())})
    assert saved.status_code == 201
    identifier = saved.json()['valuation']['id']
    assert client.get(BASE + '/valuations/' + identifier, headers=headers['bob']).status_code == 404
    assert client.post(BASE + '/valuation-previews', headers=headers['bob'],
        json={'mode': 'ml', 'subject': {'listing_id': 4}}).status_code == 404
    report = client.post(BASE + '/comparison', headers=headers['alice'],
        json={'listing_ids': [1, 6], 'include_ml': True}).json()
    assert report['same_price_unit'] is False
    assert report['ml_estimates']['1']['price'] > 0
    assert report['ml_estimates']['6']['price'] is None
    dossier = client.post('/api/v1/admin/listings/4/ml-review', headers=headers['admin'])
    assert dossier.status_code == 200, dossier.text
    assert dossier.json()['advisory_only'] is True
    from homenest.data import storage
    assert storage.load_properties() == records
