"""Opt-in real API reload smoke with disposable sources, data and a simulated web process.

Run: venv/Scripts/python.exe tests/smoke_run_local_reload.py
Uses a disposable free port. No real account, SMTP or geocoder is contacted.
"""

from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
from unittest.mock import patch

import requests


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import run_local


def main():
    for output in (sys.stdout, sys.stderr):
        if hasattr(output, 'reconfigure'):
            output.reconfigure(encoding='utf-8')
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    base_url = f'http://127.0.0.1:{port}'
    originals = {path: hashlib.sha256(path.read_bytes()).digest()
                 for path in ROOT.iterdir() if path.is_file()
                 and (path.name in {'.env', '.env.graph-demo', 'users.json', 'properties.json', 'messages.json', 'forum.json'}
                      or '.sqlite3' in path.name)}
    real_popen = subprocess.Popen
    owned = []
    with tempfile.TemporaryDirectory(prefix='homenest-real-reload-') as directory, ExitStack() as stack:
        fixture = Path(directory)
        for source in ROOT.glob('*.py'):
            shutil.copy2(source, fixture / source.name)
        shutil.copytree(ROOT / 'assets', fixture / 'assets')
        (fixture / '.streamlit').mkdir()
        shutil.copy2(ROOT / '.streamlit/config.toml', fixture / '.streamlit/config.toml')
        data = fixture / 'data'
        data.mkdir()
        for name, value in (('users.json', {}), ('properties.json', []), ('messages.json', []), ('forum.json', [])):
            (data / name).write_text(json.dumps(value), encoding='utf-8')
        environment = {**os.environ, 'HOMENEST_DATA_DIR': str(data), 'AUTH_JWT_SECRET': secrets.token_urlsafe(48),
                       'HOMENEST_GMAIL_ENABLED': 'false', 'HOMENEST_GMAIL_APP_PASSWORD': '',
                       'HOMENEST_GEOCODER_URL': base_url + '/no-geocoder',
                       'PYTHONPATH': '', 'PYTHONIOENCODING': 'utf-8'}
        environment.pop('VALUATION_API_URL', None)
        stack.enter_context(patch.dict(os.environ, environment, clear=True))
        from homenest.auth.auth_store import AccountStore
        store = AccountStore(data / 'accounts.sqlite3')
        email, password = 'reload-fixture@example.test', secrets.token_urlsafe(24)
        store.create_user(email, 'Reload fixture', password)

        class FakeWeb:
            returncode = None
            stage = 0
            token = None
            failure = None

            def poll(self):
                if self.returncode is not None:
                    return self.returncode
                try:
                    if self.stage == 0:
                        login = requests.post(base_url + '/api/v1/auth/login',
                                              json={'email': email, 'password': password}, timeout=(2, 8))
                        assert login.status_code == 200, 'Initial real API login failed'
                        self.token = login.json()['access_token']
                        self.save('Quận 7', 15_000_000)
                        (fixture / 'reload_smoke_marker.py').write_text('# Trigger the owned backend reload.\n', encoding='utf-8')
                        self.stage = 1
                        return None
                    assert len(owned) == 2 and owned[0].poll() is not None, 'Owned API was not restarted'
                    assert owned[0].pid != owned[1].pid, 'Reload did not replace the real process'
                    identity = requests.get(base_url + '/api/v1/auth/me',
                                            headers={'Authorization': 'Bearer ' + self.token}, timeout=(2, 8))
                    assert identity.status_code == 200, 'Existing login token did not survive API reload'
                    self.save('Quận 1', 20_000_000)
                    self.stage, self.returncode = 2, 0
                except Exception as error:
                    self.failure, self.returncode = error, 1
                return self.returncode

            def save(self, district, budget):
                response = requests.post(base_url + '/api/v1/account/settings', json={
                    'full_name': 'Reload fixture', 'city': 'TP.HCM', 'purpose': 'rent',
                    'recommendation_preferences': {'district': district, 'budget_max': budget,
                                                   'property_types': ['Căn hộ'], 'transaction': 'rent'},
                }, headers={'Authorization': 'Bearer ' + self.token}, timeout=(2, 8))
                assert response.status_code == 200, 'Saving preferences through the real API failed'
                preferences = response.json()['profile']['recommendation_preferences']
                assert preferences['district'] == district and preferences['budget_max'] == budget, 'Saved criteria differ'

            def terminate(self):
                self.returncode = 1

            kill = terminate

            def wait(self, timeout=None):
                return self.returncode

        frontend = FakeWeb()
        log = stack.enter_context((fixture / 'api.log').open('w', encoding='utf-8'))

        def launch(command, **kwargs):
            if command[1:3] == ['-m', 'streamlit']:
                assert kwargs['env']['VALUATION_API_URL'] == base_url
                return frontend
            assert command[1:4] == ['-m', 'uvicorn', 'api:app'], 'Unexpected subprocess requested'
            isolated_command = list(command)
            isolated_command[isolated_command.index('--port') + 1] = str(port)
            child = real_popen(isolated_command, **kwargs, stdout=log, stderr=subprocess.STDOUT,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            owned.append(child)
            return child

        try:
            with patch.object(run_local, 'wait_for_web'), \
                    patch.object(run_local, 'ensure_port_available'), \
                    patch.object(run_local.subprocess, 'Popen', side_effect=launch):
                # The managed-URL selection is covered separately. Exercise real
                # process ownership/reload here on a disposable port, never 8000.
                with run_local.runner_guard(fixture) as acquired:
                    assert acquired, 'Disposable runner lock is unexpectedly busy'
                    result = run_local.run_services(fixture, base_url, True,
                                                    ['--server.port', '8501'], 8501)
            assert frontend.failure is None, str(frontend.failure)
            assert result == 0 and frontend.stage == 2, 'The smoke did not finish both API save stages'
            assert len(owned) == 2 and all(child.poll() is not None for child in owned), 'Launcher left an owned API running'
            profile = json.loads((data / 'users.json').read_text(encoding='utf-8'))[email]
            assert profile['recommendation_preferences']['district'] == 'Quận 1'
            assert profile['recommendation_preferences']['budget_max'] == 20_000_000
            print('PASS real API login/save -> source edit -> owned process restart -> same-token save.', flush=True)
            print('PASS both owned APIs stopped; saved criteria persisted across reload.', flush=True)
        finally:
            # Fallback cleanup is scoped strictly to Popen handles created here.
            for child in reversed(owned):
                run_local.stop_owned_process(child)
            for path, digest in originals.items():
                assert path.exists() and hashlib.sha256(path.read_bytes()).digest() == digest, 'Project data/config changed: ' + path.name
            print('PASS real project data/config hashes unchanged; no SMTP or geocoder used.', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
