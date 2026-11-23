"""Disposable real-browser administrator evidence and responsive layout check.

All services and identity use in-memory fixtures; no application store is read.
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
from tests.browser_publication_price import choose, number, pointer, text
from tests.test_national_price_ui import HARNESS


async def expand(browser):
    await browser.js('document.querySelectorAll("details:not([open]) > summary").forEach(e=>e.click())')
    await asyncio.sleep(.2)


async def review(web_url, debug_url, artifacts):
    with urlopen(debug_url, timeout=2) as response:
        target = next(item for item in json.load(response) if item['type'] == 'page')
    geometry = {}
    async with connect(target['webSocketDebuggerUrl'], max_size=30_000_000) as connection:
        browser = BrowserCheck(connection)
        await browser.call('Page.enable')
        await browser.call('Network.enable')
        await browser.call('Network.setBlockedURLs', {'urls': ['https://*']})
        await browser.call('Emulation.setDeviceMetricsOverride', {
            'width': 1440, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': False})
        await browser.call('Page.navigate', {'url': web_url})
        await browser.until('Boolean(document.querySelector(".st-key-national_fact_10_fields"))')
        await browser.settled()
        await expand(browser)
        await number(browser, 'national_fact_10_alley_width_m', 0)
        await text(browser, 'national_fact_10_source_title', 'TEST FIXTURE ONLY — không phải giá thực')
        await text(browser, 'national_fact_10_reference', 'Hồ sơ mô phỏng dùng kiểm tra bố cục và xác minh dữ kiện')
        await pointer(browser, 'document.querySelector(".st-key-national_fact_10_confirmed label")')
        await browser.click('national_fact_10_save')
        await browser.until('document.body.innerText.includes("Cần nhập đầy đủ các dữ kiện")')
        assert not await browser.js('document.body.innerText.includes("TEST_SAVE ")')
        await expand(browser)
        await choose(browser, 'national_fact_10_car_access', 'Không')
        await browser.click('national_fact_10_save')
        await browser.until('document.body.innerText.includes("TEST_SAVE ")')
        saved_text = await browser.js('[...document.querySelectorAll("[data-testid=stText]")].find(e=>e.innerText.startsWith("TEST_SAVE ")).innerText')
        saved = json.loads(saved_text.removeprefix('TEST_SAVE '))
        assert saved['payload']['features'] == {'car_access': False, 'alley_width_m': 0.0}, saved
        assert saved['token'] == 'disposable-session-token'
        await expand(browser)
        for width in (1440, 768, 390, 320):
            await browser.call('Emulation.setDeviceMetricsOverride', {
                'width': width, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': width <= 640})
            await asyncio.sleep(.2)
            for stage, expression in (
                ('dossier', 'document.querySelector(".st-key-national-agent-dossier")'),
                ('coverage', 'document.querySelector(".st-key-national_source_upload")'),
                ('fact-editor', 'document.querySelector(".st-key-national_fact_10_fields")'),
            ):
                await browser.js('(' + expression + ').scrollIntoView({block:"start"})')
                size = await browser.js('''(() => {
                  const m=document.querySelector('[data-testid=stMain]');
                  return {viewport:document.documentElement.clientWidth,
                    document:document.documentElement.scrollWidth,main:m.clientWidth,mainScroll:m.scrollWidth,
                    metrics:[...document.querySelectorAll('[data-testid=stMetricValue]')]
                      .map(e=>({width:e.clientWidth,scroll:e.scrollWidth,text:e.innerText}))};})()''')
                assert size['document'] <= size['viewport'] + 1, (stage, size)
                assert size['mainScroll'] <= size['main'] + 1, (stage, size)
                assert all(item['scroll'] <= item['width'] + 1 for item in size['metrics']), (stage, size)
                geometry[f'{stage}-{width}'] = size
                await browser.screenshot(artifacts, f'national-agent-{stage}-{width}')
        assert not await browser.js('Boolean(document.querySelector("[data-testid=stException]"))')
    return geometry


def main():
    artifacts = ROOT / 'artifacts' / 'national-price-agent-ui'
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

    with tempfile.TemporaryDirectory(prefix='homenest-national-ui-') as folder, ExitStack() as stack:
        temporary = Path(folder)
        harness = temporary / 'national_ui_harness.py'
        browser_harness = HARNESS.replace("st.set_page_config(layout='wide')", 
            "st.set_page_config(layout='wide')\nst.session_state.setdefault('national_fact_10_fields', ['car_access', 'alley_width_m'])")
        harness.write_text('import sys\n' + f'sys.path.insert(0, {str(ROOT)!r})\n' + browser_harness, encoding='utf-8')
        streamlit_log = stack.enter_context((temporary / 'streamlit.log').open('w', encoding='utf-8'))
        chrome_log = stack.enter_context((temporary / 'chrome.log').open('w', encoding='utf-8'))
        flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        streamlit = subprocess.Popen([
            sys.executable, '-X', 'utf8', '-m', 'streamlit', 'run', str(harness),
            '--server.port', str(web_port), '--server.address', '127.0.0.1',
            '--server.headless', 'true', '--server.fileWatcherType', 'none',
            '--browser.gatherUsageStats', 'false'], cwd=ROOT,
            stdout=streamlit_log, stderr=subprocess.STDOUT, creationflags=flags)
        stack.callback(stop, streamlit)
        ready(web_url + '/_stcore/health', streamlit)
        chrome = subprocess.Popen([
            chrome_binary(None), '--headless=new', '--disable-gpu', '--disable-software-rasterizer',
            '--no-sandbox', '--no-first-run', '--no-default-browser-check', '--remote-allow-origins=*',
            '--remote-debugging-port=' + str(debug_port),
            '--user-data-dir=' + str(temporary / 'chrome-profile'), 'about:blank'],
            stdout=chrome_log, stderr=subprocess.STDOUT, creationflags=flags)
        stack.callback(stop, chrome)
        ready(debug_url, chrome)
        try:
            geometry = asyncio.run(review(web_url, debug_url, artifacts))
            (artifacts / 'geometry.json').write_text(json.dumps(geometry, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps({'ok': True, 'widths': [1440, 768, 390, 320], 'artifacts': str(artifacts)}, ensure_ascii=False))
        except Exception:
            streamlit_log.flush()
            print((temporary / 'streamlit.log').read_text(encoding='utf-8'), file=sys.stderr)
            raise


if __name__ == '__main__':
    main()
