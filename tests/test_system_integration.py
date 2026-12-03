"""Contracts for selecting he, preserving configuration and sharing Docker data."""
import importlib.util
from pathlib import Path
import sys

import pytest
from ruamel.yaml import YAML

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'gd_Streamlit'))
from homenest import paths
from homenest.valuation.ml import export_runtime

spec = importlib.util.spec_from_file_location('integrated_system_launcher', ROOT / 'scripts/run_system.py')
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


def test_initializer_preserves_home_keys_and_is_idempotent(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(launcher, 'ROOT', tmp_path)
    (tmp_path / '.env.example').write_text((ROOT / '.env.example').read_text(encoding='utf-8'), encoding='utf-8')
    home = tmp_path / 'gd_Streamlit'
    home.mkdir()
    key = 'test-existing-home-signing-key-at-least-32-bytes'
    (home / '.env').write_text('AUTH_JWT_SECRET=' + key + '\n', encoding='utf-8')
    launcher.initialize_environment()
    first = (tmp_path / '.env').read_bytes()
    launcher.initialize_environment()
    assert (tmp_path / '.env').read_bytes() == first
    settings = launcher.env_entries(first.decode('utf-8'))
    assert settings['AUTH_JWT_SECRET'][1] == key
    assert settings['AUTH_SECRET_KEY'][1] != settings['HOMENEST_ML_SERVICE_TOKEN'][1]
    assert all(len(settings[name][1]) >= 32 for name in ('AUTH_SECRET_KEY', 'HOMENEST_ML_SERVICE_TOKEN'))
    assert key not in capsys.readouterr().out


def test_pinned_export_and_original_artifact_still_match():
    metadata = export_runtime.verify_export()
    assert metadata['version'] == export_runtime.VERSION
    assert export_runtime.export_root() == ROOT / export_runtime.EXPORT_NAME


def test_docker_pipeline_and_home_share_mongo_and_review_data():
    yaml = YAML(typ='safe')
    home = yaml.load((ROOT / 'compose.yaml').read_text(encoding='utf-8'))
    pipeline = yaml.load((ROOT / 'real-estate-ml-system/docker-compose.yml').read_text(encoding='utf-8'))
    api = home['services']['homenest-api']
    web = home['services']['homenest-web']
    trainer = pipeline['services']['trainer']
    assert api['environment']['MONGO_URI'] == trainer['environment']['MONGO_URI']
    assert api['environment']['ML_PREDICTION_API_URL'] == 'http://homenest-ml:8010'
    assert web['environment']['VALUATION_API_URL'] == 'http://homenest-api:8000'
    assert 'homenest_data:/app/data' in api['volumes']
    assert 'homenest_data:/app/data' in web['volumes']
    assert 'homenest_data:/app/homenest-data' in trainer['volumes']
    assert trainer['environment']['HOMENEST_DATA_DIR'] == '/app/homenest-data'
    assert home['services']['homenest-ml']['ports'] != pipeline['services']['api']['ports']
    assert home['include'][0]['path'] == './real-estate-ml-system/docker-compose.yml'
    assert 'frontend' in pipeline['services']
