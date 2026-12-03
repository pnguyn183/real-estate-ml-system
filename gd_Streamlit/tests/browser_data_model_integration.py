"""Actual Chrome -> Streamlit -> HomeNest HTTP -> exported model HTTP.

All accounts, inputs, JSON, SQLite and browser profile are disposable fixtures.
No HTTP/model response is mocked. Requires local Chrome and websockets.
"""
import asyncio
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
from unittest.mock import patch

import requests
from websockets.asyncio.client import connect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.browser_account_settings import BrowserCheck
from tests.browser_delete_security import chrome_binary, free_ports, ready
from homenest.valuation.ml.export_runtime import export_root, MODEL_SHA256, VERSION

HARNESS = '''
import os
from types import SimpleNamespace
import streamlit as st
from homenest.portal.valuation_view import render_valuation
st.set_page_config(layout='wide')
st.session_state.auth_mode = 'internal'
st.session_state.auth_token = os.environ['FIXTURE_HOMENEST_TOKEN']
if not st.session_state.get('_fixture_seeded'):
    st.session_state._cp_value_subject = dict(type='Nhà phố', area=100.0,
        province_code='79', ward_code='26737', status='Bán')
    st.session_state._cp_value_mode = 'ml'
    st.session_state._fixture_seeded = True
def heading(title, description, symbol):
    st.title(title)
    st.caption(description)
def navigate(page):
    st.session_state.destination = page
render_valuation([], SimpleNamespace(heading=heading, navigate=navigate))
'''


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)


async def review(web_url, debug_url, artifacts):
    target = next(item for item in requests.get(debug_url, timeout=3).json() if item['type'] == 'page')
    async with connect(target['webSocketDebuggerUrl'], max_size=30_000_000) as connection:
        browser = BrowserCheck(connection)
        await browser.call('Page.enable')
        await browser.call('Network.enable')
        await browser.call('Network.setBlockedURLs', {'urls': ['https://*']})
        await browser.call('Page.navigate', {'url': web_url})
        await browser.until('Boolean(document.querySelector(".st-key-cp_value_estimate"))')
        await browser.settled()
        await browser.click('cp_value_estimate')
        await browser.until('Boolean(document.querySelector(".st-key-cp_value_save"))')
        await browser.settled()
        body = await browser.js('document.body.innerText')
        assert VERSION in body and 'Giá dự đoán ML' in body, body
        assert not await browser.js('Boolean(document.querySelector("[data-testid=stException]"))')
        metrics = await browser.js('[...document.querySelectorAll("[data-testid=stMetricValue]")].map(e=>e.innerText)')
        assert len(metrics) >= 2, body
        widths = []
        for width in (1440, 390):
            await browser.call('Emulation.setDeviceMetricsOverride', {
                'width': width, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': width <= 640})
            await browser.settled()
            await browser.screenshot(artifacts, 'ml-export-' + str(width))
            widths.append(width)
        await browser.click('cp_value_save')
        await browser.settled()
        return {'browser': 'Chrome headless/CDP', 'model_version_visible': VERSION,
                'metric_values_visible': metrics, 'screenshot_widths': widths,
                'streamlit_exception_count': 0}


def main():
    artifacts = ROOT / 'artifacts' / 'data-model-ui'
    artifacts.mkdir(parents=True, exist_ok=True)
    ml_port, api_port, web_port, debug_port = free_ports(4)
    ml_url, api_url = f'http://127.0.0.1:{ml_port}', f'http://127.0.0.1:{api_port}'
    web_url, debug_url = f'http://127.0.0.1:{web_port}', f'http://127.0.0.1:{debug_port}/json'
    with tempfile.TemporaryDirectory(prefix='homenest-real-model-browser-') as folder, ExitStack() as stack:
        temporary = Path(folder)
        environment = {**os.environ, 'HOMENEST_DATA_DIR': folder,
            'AUTH_JWT_SECRET': secrets.token_urlsafe(48), 'AUTH_SECRET_KEY': secrets.token_urlsafe(48),
            'AUTH_USERS_PATH': str(temporary / 'ml-users.json'), 'PYTHONUTF8': '1',
            'HOMENEST_ML_SERVICE_TOKEN': secrets.token_urlsafe(48), 'ML_PREDICTION_API_URL': ml_url,
            'VALUATION_API_URL': api_url, 'HOMENEST_MODEL_EXPORT_DIR': str(export_root()),
            'MODEL_PATH': str(export_root() / 'model/price_model.joblib')}
        for filename, empty in (('properties.json', []), ('users.json', {}), ('messages.json', []), ('forum.json', [])):
            (temporary / filename).write_text(json.dumps(empty), encoding='utf-8')
        with patch.dict(os.environ, environment):
            from homenest.auth.auth_store import AccountStore
            from homenest.auth.internal_auth import issue_token
            user = AccountStore(temporary / 'accounts.sqlite3').create_account(
                'browser-ml@example.test', 'Disposable Browser Fixture', secrets.token_urlsafe(24), 'User')
            environment['FIXTURE_HOMENEST_TOKEN'] = issue_token(user)['access_token']
        harness = temporary / 'valuation_harness.py'
        harness.write_text('import sys\nsys.path.insert(0, ' + repr(str(ROOT)) + ')\n' + HARNESS, encoding='utf-8')
        log = stack.enter_context((temporary / 'services.log').open('w', encoding='utf-8'))
        flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0

        def launch(command):
            process = subprocess.Popen(command, cwd=ROOT, env=environment, stdout=log,
                                       stderr=subprocess.STDOUT, creationflags=flags)
            stack.callback(stop, process)
            return process

        ml = launch([sys.executable, 'scripts/run_export_ml.py', '--port', str(ml_port)])
        ready(ml_url + '/ready', ml)
        backend = launch([sys.executable, '-m', 'uvicorn', 'api:app', '--host', '127.0.0.1', '--port', str(api_port)])
        ready(api_url + '/health', backend)
        web = launch([sys.executable, '-m', 'streamlit', 'run', str(harness), '--server.port', str(web_port),
            '--server.address', '127.0.0.1', '--server.headless', 'true', '--server.fileWatcherType', 'none',
            '--browser.gatherUsageStats', 'false'])
        ready(web_url + '/_stcore/health', web)
        chrome = launch([chrome_binary(None), '--headless=new', '--disable-gpu', '--no-sandbox',
            '--no-first-run', '--no-default-browser-check', '--remote-allow-origins=*',
            '--remote-debugging-port=' + str(debug_port), '--user-data-dir=' + str(temporary / 'chrome'), 'about:blank'])
        ready(debug_url, chrome)
        try:
            result = asyncio.run(review(web_url, debug_url, artifacts))
            history = requests.get(api_url + '/api/v1/customer/valuations', timeout=5,
                headers={'Authorization': 'Bearer ' + environment['FIXTURE_HOMENEST_TOKEN']})
            assert history.status_code == 200, history.text
            snapshots = history.json()['items']
            assert len(snapshots) == 1
            snapshot = snapshots[0]
            assert snapshot['result']['artifact_sha256'] == MODEL_SHA256
            result.update(ok=True, saved_history_count=1, model_sha256=MODEL_SHA256,
                predicted_price_vnd=snapshot['result']['price'],
                scope='Actual model and HTTP services; disposable account/input; not a live market-database test')
            (artifacts / 'browser-report.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps(result, ensure_ascii=True))
        except Exception:
            log.flush()
            print((temporary / 'services.log').read_text(encoding='utf-8'), file=sys.stderr)
            raise


if __name__ == '__main__':
    main()
