"""Opt-in responsive browser check with mocked services and a disposable profile.

Run: venv/Scripts/python.exe tests/browser_micro_location.py
No project account, property store, SMTP or geocoder is opened by this harness.
"""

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
        await browser.until('Boolean(document.querySelector(".st-key-micro_estimate"))')
        await browser.settled()
        await browser.click('micro_estimate')
        await browser.until('Boolean(document.querySelector(".st-key-micro_result_card"))')
        await browser.settled()
        for width in (1440, 768, 390, 320):
            await browser.call('Emulation.setDeviceMetricsOverride', {
                'width': width, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': width <= 640})
            await asyncio.sleep(.2)
            await browser.js('document.querySelector(".st-key-micro_result_card").scrollIntoView({block:"center"})')
            size = await browser.js('''(() => {
              const m=document.querySelector('[data-testid=stMain]');
              return {viewport:document.documentElement.clientWidth,
                document:document.documentElement.scrollWidth,main:m.clientWidth,mainScroll:m.scrollWidth,
                metrics:[...document.querySelectorAll('[data-testid=stMetricValue]')]
                  .map(e=>({width:e.clientWidth,scroll:e.scrollWidth,text:e.innerText}))};})()''')
            assert size['document'] <= size['viewport'] + 1, size
            assert size['mainScroll'] <= size['main'] + 1, size
            assert all(item['scroll'] <= item['width'] + 1 for item in size['metrics']), size
            geometry[str(width)] = size
            await browser.screenshot(artifacts, 'micro-location-result-' + str(width))
        await browser.call('Emulation.setDeviceMetricsOverride', {
            'width': 1440, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': False})
        await browser.tab('So sánh hai tài sản')
        await browser.click('micro_compare')
        await browser.until('document.body.innerText.includes("Chênh lệch đơn giá ước tính")')
        await browser.settled()
        assert await browser.js('document.body.innerText.includes("Không chứng minh riêng một yếu tố")')
        await browser.screenshot(artifacts, 'micro-location-comparison-1440')
        assert not await browser.js('Boolean(document.querySelector("[data-testid=stException]"))')
    return geometry


def main():
    artifacts = ROOT / 'artifacts' / 'micro-location-ui'
    artifacts.mkdir(parents=True, exist_ok=True)
    web_port, debug_port = free_ports(2)
    web_url, debug_url = f'http://127.0.0.1:{web_port}', f'http://127.0.0.1:{debug_port}/json'
    processes = []
    def stop(process):
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
    try:
        with tempfile.TemporaryDirectory(prefix='homenest-micro-ui-') as folder, ExitStack() as stack:
            temporary = Path(folder)
            harness = temporary / 'micro_ui_harness.py'
            # Reuse the committed test fixtures; only the in-memory callbacks run.
            harness.write_text(
                'import sys\n'
                f'sys.path.insert(0, {str(ROOT)!r})\n'
                'import streamlit as st\n'
                'from homenest.valuation import micro_location_view as view\n'
                'from tests.test_micro_location_ui import listing, result\n'
                'st.set_page_config(layout="wide")\n'
                'st.session_state.setdefault("micro_listing", 1)\n'
                'view.api_bearer_token=lambda: "disposable-token"\n'
                'view.geocode_address=lambda query: []\n'
                'view.micro_location_valuation=lambda *a, **kw: result(price=123456789012345, unit_price_vnd_m2=1543209862654)\n'
                'view.compare_micro_locations=lambda *a, **kw: {"left":result(), "right":result(),'
                '"comparison":{"unit_price_difference_vnd_m2":0, "feature_differences":[], "causal":False}}\n'
                'view.render_micro_location([listing(1), listing(2)])\n', encoding='utf-8')
            streamlit_log = stack.enter_context((temporary / 'streamlit.log').open('w', encoding='utf-8'))
            chrome_log = stack.enter_context((temporary / 'chrome.log').open('w', encoding='utf-8'))
            flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
            streamlit = subprocess.Popen([
                sys.executable, '-X', 'utf8', '-m', 'streamlit', 'run', str(harness),
                '--server.port', str(web_port), '--server.address', '127.0.0.1',
                '--server.headless', 'true', '--server.fileWatcherType', 'none',
                '--browser.gatherUsageStats', 'false'], cwd=ROOT,
                stdout=streamlit_log, stderr=subprocess.STDOUT, creationflags=flags)
            processes.append(streamlit)
            stack.callback(stop, streamlit)
            ready(web_url + '/_stcore/health', streamlit)
            chrome = subprocess.Popen([
                chrome_binary(None), '--headless=new', '--disable-gpu', '--disable-software-rasterizer',
                '--no-sandbox', '--no-first-run',
                '--no-default-browser-check', '--remote-allow-origins=*',
                '--remote-debugging-port=' + str(debug_port),
                '--user-data-dir=' + str(temporary / 'chrome-profile'), 'about:blank'],
                stdout=chrome_log, stderr=subprocess.STDOUT, creationflags=flags)
            processes.append(chrome)
            stack.callback(stop, chrome)
            ready(debug_url, chrome)
            try:
                geometry = asyncio.run(review(web_url, debug_url, artifacts))
                (artifacts / 'geometry.json').write_text(json.dumps(geometry, ensure_ascii=False, indent=2), encoding='utf-8')
                print(json.dumps({'ok': True, 'widths': list(geometry), 'artifacts': str(artifacts)}, ensure_ascii=False))
            except Exception:
                streamlit_log.flush()
                print((temporary / 'streamlit.log').read_text(encoding='utf-8'), file=sys.stderr)
                raise
            finally:
                for process in reversed(processes):
                    if process.poll() is None:
                        process.terminate()
                for process in reversed(processes):
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=10)
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()


if __name__ == '__main__':
    main()
