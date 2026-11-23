"""Real browser check for the unified dossier and isolated realistic samples."""

import asyncio
from contextlib import ExitStack
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
from urllib.request import urlopen

from websockets.asyncio.client import connect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.browser_account_settings import BrowserCheck
from tests.browser_delete_security import chrome_binary, free_ports, ready
from tests.browser_publication_price import choose, pointer, text


async def review(web_url, debug_url, password, artifacts):
    from homenest.data import storage
    from homenest.listings.listing_integrity_store import IntegrityStore
    from homenest.review.review_sample_data import load_sample_scenarios

    scenarios = {item['id']: item for item in load_sample_scenarios()}
    original_catalog = deepcopy(storage.load_properties())
    geometry = {}
    with urlopen(debug_url, timeout=3) as response:
        target = next(item for item in json.load(response) if item['type'] == 'page')
    async with connect(target['webSocketDebuggerUrl'], max_size=40_000_000) as connection:
        browser = BrowserCheck(connection)
        await browser.call('Page.enable')
        await browser.call('Network.enable')

        async def capture(stage, selector=None):
            geometry[stage] = {}
            for width in (1440, 768, 390, 320):
                await browser.call('Emulation.setDeviceMetricsOverride', {
                    'width': width, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': width < 640})
                await asyncio.sleep(.2)
                await browser.js('document.querySelector("[data-testid=stMain]")?.scrollTo(0,0)')
                if selector:
                    await browser.js('document.querySelector(' + json.dumps(selector) + ')?.scrollIntoView({block:"start"})')
                size = await browser.js('''(() => {const m=document.querySelector('[data-testid=stMain]');
                  return {viewport:document.documentElement.clientWidth,document:document.documentElement.scrollWidth,
                    main:m?.clientWidth,scroll:m?.scrollWidth};})()''')
                geometry[stage][str(width)] = size
                await browser.screenshot(artifacts, stage + '-' + str(width))
                assert size['document'] <= size['viewport'] + 1 and size['scroll'] <= size['main'] + 1, (stage, size)
            await browser.call('Emulation.setDeviceMetricsOverride', {
                'width': 1440, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': False})
            print('PASS responsive: ' + stage, flush=True)

        async def scenario(code):
            await choose(browser, 'integrity_sample_scenario', code + ' · ' + scenarios[code]['title'])
            await browser.settled()

        try:
            await browser.call('Page.navigate', {'url': web_url + '/?view=login'})
            await browser.input('login_email', 'admin@unified-ui.example.test')
            await browser.input('login_password', password)
            await browser.click('account_login_submit')
            await browser.until('Boolean(document.querySelector(".st-key-header_account_menu"))')
            await browser.cookie(web_url)
            await browser.settled()
            await browser.call('Page.navigate', {'url': web_url + '/?view=duplicates'})
            await browser.until('new URL(location.href).searchParams.get("view")==="integrity"')
            await browser.until('Boolean(document.querySelector(".st-key-integrity_review_save"))')
            await browser.settled()
            assert not await browser.js('Boolean(document.querySelector(".st-key-nav_duplicates"))')
            assert await browser.js('document.querySelector(".st-key-nav_integrity")?.innerText.includes("Rà soát tin đăng")')
            assert await browser.js('document.querySelectorAll(".st-key-integrity_review_save").length===1')
            await capture('catalog-dossier')
            print('PASS one menu and canonical dossier through legacy bookmark', flush=True)

            await browser.click('integrity_open_samples')
            await browser.until('Boolean(document.querySelector(".st-key-integrity_sample_scenario"))')
            await browser.settled()
            await scenario('S01')
            await browser.until('Boolean(document.querySelector(".st-key-integrity_review_save"))')
            await capture('sample-scenarios', '.st-key-integrity_sample_workspace')
            await capture('sample-evidence', '.st-key-integrity_pair_listing_A')
            await browser.tab('Giá & nguồn so sánh')
            await browser.until('document.body.innerText.includes("Giá của hai tin so với nguồn độc lập")')
            await browser.settled()
            await capture('sample-price', '.st-key-integrity_detail_tabs')

            await scenario('S14')
            await browser.until('Boolean(document.querySelector(".st-key-integrity_pair_next button"))')
            await choose(browser, 'integrity_action', 'Yêu cầu xác minh nhóm')
            await browser.settled()
            note = 'Đã đối chiếu nguồn và địa chỉ; cần xác minh người đăng trước khi liên kết cả nhóm.'
            await text(browser, 'integrity_note', note, textarea=True)
            await browser.click('integrity_pair_next')
            await browser.settled()
            assert await browser.js('document.querySelector(".st-key-integrity_note textarea")?.value') == note
            print('PASS switching pairs preserves an unsubmitted group decision draft', flush=True)
            await pointer(browser, 'document.querySelector(".st-key-integrity_confirmed label")')
            await browser.click('integrity_review_save')
            await browser.until('document.body.innerText.includes("Đã ghi quyết định")')
            await browser.settled()
            audit = IntegrityStore().audit(source='sample')
            assert audit['total'] == 1, audit
            assert IntegrityStore().audit(source='catalog')['total'] == 0
            assert storage.load_properties() == original_catalog
            await capture('sample-decision', '.st-key-integrity_decision_panel')
            print('PASS sample decision writes one isolated audit and preserves real catalog', flush=True)

            await scenario('S06')
            await browser.until('document.body.innerText.includes("Tin gốc trong tình huống")')
            await browser.settled()
            assert not await browser.js('Boolean(document.querySelector(".st-key-integrity_review_save"))')
            for identifier in scenarios['S06']['listing_ids']:
                assert await browser.js('Boolean(document.querySelector(' + json.dumps('.st-key-integrity_sample_record_' + str(identifier)) + '))')
            await capture('sample-negative-control', '.st-key-integrity_sample_workspace')
            print('PASS distinct-unit negative case displays original records without inventing a review group', flush=True)

            await browser.click('integrity_open_catalog')
            await browser.until('Boolean(document.querySelector(".st-key-integrity_review_save"))')
            await browser.settled()
            assert not await browser.js('Boolean(document.querySelector(".st-key-integrity_sample_workspace"))')
            assert IntegrityStore().audit(source='catalog')['total'] == 0
            assert storage.load_properties() == original_catalog
            (artifacts / 'geometry.json').write_text(json.dumps(geometry, indent=2), encoding='utf-8')
            print('PASS returning to live source keeps sample outcomes separate', flush=True)
        except BaseException:
            await browser.screenshot(artifacts, 'failure')
            (artifacts / 'failure.txt').write_text(str(await browser.js('document.body.innerText')), encoding='utf-8')
            raise
        finally:
            await browser.call('Browser.close')


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    artifacts = ROOT / '.ui-review' / 'unified-review'
    artifacts.mkdir(parents=True, exist_ok=True)
    originals = {path: hashlib.sha256(path.read_bytes()).digest() for path in ROOT.iterdir()
                 if path.is_file() and (path.suffix in {'.json', '.sqlite3'} or path.name == '.env')}
    api_port, web_port, debug_port = free_ports(3)
    children = []
    with tempfile.TemporaryDirectory(prefix='homenest-unified-ui-') as directory, ExitStack() as stack:
        fixture = Path(directory)
        os.environ.update(HOMENEST_DATA_DIR=str(fixture), AUTH_JWT_SECRET=secrets.token_urlsafe(48),
                          HOMENEST_REVIEW_SAMPLE_DIR=str(fixture / 'samples'),
                          VALUATION_API_URL=f'http://127.0.0.1:{api_port}', HOMENEST_GMAIL_ENABLED='false',
                          HOMENEST_GEOCODER_URL=f'http://127.0.0.1:{api_port}/no-geocoder', PYTHONIOENCODING='utf-8')
        from homenest.data import storage
        from homenest.auth.auth_store import AccountStore
        from homenest.review.review_sample_data import write_review_sample_dataset
        from tests.test_review_service import property_pair
        password = secrets.token_urlsafe(24)
        AccountStore(fixture / 'accounts.sqlite3').create_account('admin@unified-ui.example.test', 'Quản trị viên', password, 'Admin')
        storage.save_properties(property_pair())
        storage.save_users({})
        storage.save_messages([])
        storage.save_forum_posts([])
        write_review_sample_dataset()

        def launch(name, command):
            log = stack.enter_context((artifacts / (name + '.log')).open('w', encoding='utf-8'))
            process = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            children.append(process)
            return process

        try:
            backend = launch('api', [sys.executable, '-m', 'uvicorn', 'api:app', '--host', '127.0.0.1', '--port', str(api_port)])
            ready(f'http://127.0.0.1:{api_port}/health', backend)
            web_url = f'http://127.0.0.1:{web_port}'
            web = launch('web', [sys.executable, '-m', 'streamlit', 'run', 'web.py', '--server.address', '127.0.0.1',
                                '--server.port', str(web_port), '--server.headless', 'true', '--server.fileWatcherType', 'none'])
            ready(web_url + '/_stcore/health', web)
            debug_url = f'http://127.0.0.1:{debug_port}/json'
            chrome = launch('chrome', [chrome_binary(None), '--headless=new', '--disable-gpu', '--no-sandbox',
                                      '--no-first-run', '--remote-debugging-port=' + str(debug_port),
                                      '--user-data-dir=' + str(fixture / 'chrome'), 'about:blank'])
            ready(debug_url, chrome)
            asyncio.run(review(web_url, debug_url, password, artifacts))
        finally:
            for child in reversed(children):
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait(timeout=5)
            for path, digest in originals.items():
                assert path.exists() and hashlib.sha256(path.read_bytes()).digest() == digest, path.name
            print('PASS fixture services stopped; project JSON/SQLite/config unchanged', flush=True)


if __name__ == '__main__':
    main()
