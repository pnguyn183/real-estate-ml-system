"""Contracts for running HomeNest (Streamlit) beside the React demo on one shared backend."""
import importlib.util
from pathlib import Path
import re
import sys
from types import SimpleNamespace

import pytest
from ruamel.yaml import YAML

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'gd_Streamlit'))
from homenest import paths
from homenest.valuation.ml import export_runtime

spec = importlib.util.spec_from_file_location('integrated_system_launcher', ROOT / 'scripts/run_system.py')
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


def load_compose(name):
    return YAML(typ='safe').load((ROOT / name).read_text(encoding='utf-8'))


def published_ports(services):
    ports = {}
    for name, service in services.items():
        for mapping in service.get('ports', []):
            text = re.sub(r'\$\{[A-Z_]+:-([^}]+)\}', r'\1', str(mapping))
            ports[int(text.split(':')[-2])] = name
    return ports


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


def test_pinned_export_is_the_backend_model_export(tmp_path):
    target = tmp_path / export_runtime.EXPORT_NAME
    metadata = launcher.prepare_export(target)
    assert metadata['version'] == export_runtime.VERSION
    assert launcher.prepare_export(target) == metadata  # Already verified: reused as is.
    checked_out = ROOT / 'model-export' / export_runtime.EXPORT_NAME
    for name in export_runtime.TRUSTED_FILES:
        # Same export as the backend directory; only git's line-ending normalization differs.
        assert (target / name).read_bytes().replace(b'\r\n', b'\n') == \
            (checked_out / name).read_bytes().replace(b'\r\n', b'\n')
    assert paths.PROJECT_ROOT == ROOT / 'gd_Streamlit'
    assert export_runtime.extracted_export_dir().is_relative_to(paths.PROJECT_ROOT / 'runtime')


def test_homenest_overlay_joins_the_backend_without_redefining_it():
    backend = load_compose('docker-compose.yml')
    home = load_compose('docker-compose.homenest.yml')
    services = home['services']
    assert set(services) == set(launcher.HOMENEST_SERVICES)
    assert not set(services) & set(backend['services'])
    assert 'include' not in home and 'name' not in home
    assert 'frontend' in backend['services']
    api, web, ml = services['homenest-api'], services['homenest-web'], services['homenest-ml']
    assert api['environment']['MONGO_URI'] == backend['services']['trainer']['environment']['MONGO_URI']
    assert 'mongodb' in api['depends_on']
    assert api['environment']['ML_PREDICTION_API_URL'] == 'http://homenest-ml:8010'
    assert web['environment']['VALUATION_API_URL'] == 'http://homenest-api:8000'
    assert 'homenest_data:/app/data' in api['volumes']
    assert 'homenest_data:/app/data' in web['volumes']
    export = f'./gd_Streamlit/runtime/model-export/{export_runtime.EXPORT_NAME}:/opt/export:ro'
    assert all(export in service['volumes'] for service in services.values())
    assert ml['build'] == {'context': './gd_Streamlit', 'dockerfile': 'Dockerfile.ml'}


def test_homenest_ports_do_not_collide_with_the_backend_or_react_demo():
    backend = published_ports(load_compose('docker-compose.yml')['services'])
    home = published_ports(load_compose('docker-compose.homenest.yml')['services'])
    assert not set(backend) & set(home)
    assert backend[3000] == 'frontend' and backend[8000] == 'api'
    assert home == {8011: 'homenest-ml', 8012: 'homenest-api', 8502: 'homenest-web'}


def test_launcher_manages_only_homenest_in_the_backend_project(monkeypatch):
    command = launcher.compose_command()
    assert '--project-name' not in command and '-p' not in command
    files = [Path(command[index + 1]).name for index, part in enumerate(command) if part == '--file']
    assert files == list(launcher.COMPOSE_FILES)
    calls = []
    monkeypatch.setattr(launcher.subprocess, 'run',
                        lambda arguments, **_: calls.append(arguments) or SimpleNamespace(returncode=0))
    monkeypatch.setattr(launcher, 'prepare_export', lambda target=None: {'version': export_runtime.VERSION})
    assert launcher.main(['up']) == 0
    assert launcher.main(['down']) == 0
    up, down = calls
    assert up[-4:] == ['--build', *launcher.HOMENEST_SERVICES]
    assert down[-6:] == ['rm', '--stop', '--force', *launcher.HOMENEST_SERVICES]
