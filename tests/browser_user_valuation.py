"""Opt-in responsive check of the real valuation view/engines on disposable data."""
import asyncio
from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.request import urlopen

from websockets.asyncio.client import connect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.browser_account_settings import BrowserCheck
from tests.browser_delete_security import chrome_binary, free_ports, ready

HARNESS = '''
import sys
from pathlib import Path
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4
import streamlit as st
from homenest.data import storage
from homenest.portal import valuation_view as view
from homenest.portal.schemas import PreviewRequest
from homenest.portal.services.valuation import create_snapshot
from homenest.valuation.micro_location_engine import value_micro_location
st.set_page_config(layout='wide')
now = datetime.now(timezone.utc).isoformat()
records = [dict(id=i, property_uid='responsive-test-'+str(i), title='Temporary UI property '+str(i),
    type='Nhà phố', status='Bán', area=100.0, price=i*1000000000, publication_status='published',
    location='Phường Tân Định, Thành phố Hồ Chí Minh', province='Thành phố Hồ Chí Minh',
    ward='Phường Tân Định', created_at=now) for i in (1,2,3)]
if 'cp_value_area' not in st.session_state:
    st.session_state._cp_value_mode = 'micro'
    st.session_state._cp_value_subject = dict(type='Nhà phố', area=100.0,
        province='Thành phố Hồ Chí Minh', ward='Phường Tân Định')
def preview(path, payload):
    snapshot = create_snapshot(PreviewRequest(**payload), {}, records,
        lambda subject, principal: value_micro_location(subject, records, model_predictor=lambda _: {'available':False}))
    return {'preview':dict(snapshot, id=str(uuid4()))}
view.client.post = preview
def heading(title, description, symbol):
    st.title(title)
    st.caption(description)
def navigate(page):
    st.session_state.destination = page
view.render_valuation(records, SimpleNamespace(heading=heading, navigate=navigate))
'''


async def review(web_url, debug_url, artifacts):
    with urlopen(debug_url, timeout=2) as response:
        target = next(item for item in json.load(response) if item['type'] == 'page')
    geometry = {}
    async with connect(target['webSocketDebuggerUrl'], max_size=30_000_000) as connection:
        browser = BrowserCheck(connection)
        await browser.call('Page.enable')
        await browser.call('Network.enable')
        await browser.call('Network.setBlockedURLs', {'urls': ['https://*']})
        await browser.call('Page.navigate', {'url': web_url})
        await browser.until('Boolean(document.querySelector(".st-key-cp_value_estimate"))')
        await browser.settled()
        await browser.click('cp_value_estimate')
        await browser.until('Boolean(document.querySelector(".st-key-cp_value_sell"))')
        await browser.settled()
        assert await browser.js('document.body.innerText.includes("2,00 tỷ đồng")')
        assert await browser.js('document.body.innerText.includes("Chưa có dữ liệu giá đất Nhà nước đã xác minh")')
        for width in (1440, 768, 390, 320):
            await browser.call('Emulation.setDeviceMetricsOverride', {
                'width': width, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': width <= 640})
            await asyncio.sleep(.2)
            await browser.js('document.querySelector(".st-key-cp_value_sell").scrollIntoView({block:"center"})')
            size = await browser.js('''(() => {
              const m=document.querySelector('[data-testid=stMain]');
              return {viewport:document.documentElement.clientWidth, document:document.documentElement.scrollWidth,
                main:m.clientWidth, mainScroll:m.scrollWidth,
                metrics:[...document.querySelectorAll('[data-testid=stMetricValue]')]
                  .map(e=>({width:e.clientWidth,scroll:e.scrollWidth,text:e.innerText}))};})()''')
            assert size['document'] <= size['viewport'] + 1, size
            assert size['mainScroll'] <= size['main'] + 1, size
            assert all(item['scroll'] <= item['width'] + 1 for item in size['metrics']), size
            geometry[str(width)] = size
            await browser.screenshot(artifacts, 'user-valuation-' + str(width))
    return geometry


def main():
    artifacts = ROOT / 'artifacts' / 'user-valuation-ui'
    artifacts.mkdir(parents=True, exist_ok=True)
    web_port, debug_port = free_ports(2)
    web_url, debug_url = f'http://127.0.0.1:{web_port}', f'http://127.0.0.1:{debug_port}/json'
    def stop(process):
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
    with tempfile.TemporaryDirectory(prefix='homenest-user-value-ui-') as folder, ExitStack() as stack:
        temporary = Path(folder)
        harness = temporary / 'valuation_harness.py'
        harness.write_text('import sys\nsys.path.insert(0, ' + repr(str(ROOT)) + ')\n' + HARNESS, encoding='utf-8')
        environment = {**os.environ, 'HOMENEST_DATA_DIR': str(temporary), 'PYTHONUTF8': '1'}
        log = stack.enter_context((temporary / 'services.log').open('w', encoding='utf-8'))
        flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        web = subprocess.Popen([sys.executable, '-X', 'utf8', '-m', 'streamlit', 'run', str(harness),
            '--server.port', str(web_port), '--server.address', '127.0.0.1', '--server.headless', 'true',
            '--server.fileWatcherType', 'none', '--browser.gatherUsageStats', 'false'],
            cwd=ROOT, env=environment, stdout=log, stderr=subprocess.STDOUT, creationflags=flags)
        stack.callback(stop, web)
        ready(web_url + '/_stcore/health', web)
        chrome = subprocess.Popen([chrome_binary(None), '--headless=new', '--disable-gpu', '--no-sandbox',
            '--no-first-run', '--no-default-browser-check', '--remote-allow-origins=*',
            '--remote-debugging-port=' + str(debug_port), '--user-data-dir=' + str(temporary / 'chrome-profile'),
            'about:blank'], stdout=log, stderr=subprocess.STDOUT, creationflags=flags)
        stack.callback(stop, chrome)
        ready(debug_url, chrome)
        try:
            geometry = asyncio.run(review(web_url, debug_url, artifacts))
            (artifacts / 'geometry.json').write_text(json.dumps(geometry, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps({'ok': True, 'widths': list(geometry), 'artifacts': str(artifacts)}))
        except Exception:
            log.flush()
            print((temporary / 'services.log').read_text(encoding='utf-8'), file=sys.stderr)
            raise


if __name__ == '__main__':
    main()
