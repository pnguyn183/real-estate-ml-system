"""Check final admin/member pages in Chrome at desktop and mobile widths.

Uses disposable accounts, data, services and browser profile. No real user
records are edited and screenshots never contain login credentials.
"""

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


async def review(web_url, debug_url, password, artifacts, quick=False):
    with urlopen(debug_url, timeout=3) as response:
        target = next(item for item in json.load(response) if item['type'] == 'page')
    geometry = {}
    async with connect(target['webSocketDebuggerUrl'], max_size=40_000_000) as connection:
        browser = BrowserCheck(connection)
        await browser.call('Page.enable')
        await browser.call('Network.enable')

        async def viewport(width):
            await browser.call('Emulation.setDeviceMetricsOverride', {
                'width': width, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': width < 640})
            await asyncio.sleep(.2)

        async def capture(stage):
            geometry[stage] = {}
            for width in (1440, 768, 390, 320):
                await viewport(width)
                await browser.js('document.querySelector("[data-testid=stMain]")?.scrollTo(0,0)')
                size = await browser.js('''(() => {const m=document.querySelector('[data-testid=stMain]');
                  return {viewport:document.documentElement.clientWidth,document:document.documentElement.scrollWidth,
                    main:m?.clientWidth,scroll:m?.scrollWidth,
                    h1:getComputedStyle(document.querySelector('h1')||document.body).color,
                    background:getComputedStyle(m||document.body).backgroundColor};})()''')
                geometry[stage][str(width)] = size
                if width == 1440:
                    geometry[stage]['styles'] = await browser.js('''(() => {
                      const inspect=e=>{const s=getComputedStyle(e),r=e.getBoundingClientRect();
                        return {tag:e.tagName,testid:e.getAttribute('data-testid'),text:e.innerText?.slice(0,90),
                          color:s.color,background:s.backgroundColor,opacity:s.opacity,display:s.display,
                          lineHeight:s.lineHeight,fontSize:s.fontSize,height:r.height,top:r.top,bottom:r.bottom,
                          ancestors:[...function*(n){for(let i=0;n&&i<5;i++,n=n.parentElement)yield n}(e)]
                            .map(n=>({tag:n.tagName,testid:n.getAttribute('data-testid'),opacity:getComputedStyle(n).opacity}))};};
                      return {role:[...document.querySelectorAll('.st-key-hn-header-role,.st-key-hn-header-role *')].map(inspect),
                        captions:[...document.querySelectorAll('[data-testid=stMain] [data-testid=stCaptionContainer] p')]
                          .filter(e=>e.getClientRects().length).slice(0,8).map(inspect)};})()''')
                    styles = geometry[stage]['styles']
                    roles = styles['role']
                    if roles and roles[0]['height']:
                        assert all(item['top'] >= roles[0]['top'] - 1 and item['bottom'] <= roles[0]['bottom'] + 1
                                   for item in roles), ('Clipped account role', roles)
                    assert all(ancestor['opacity'] == '1' for caption in styles['captions']
                               for ancestor in caption['ancestors']), ('Faded captions', stage, styles['captions'])
                await browser.screenshot(artifacts, f'{stage}-{width}')
                assert size['document'] <= size['viewport'] + 1, (stage, size)
                assert size['scroll'] <= size['main'] + 1, (stage, size)
            await viewport(1440)
            print('PASS responsive page: ' + stage, flush=True)

        try:
            await viewport(1440)
            await browser.call('Page.navigate', {'url': web_url})
            await browser.until('Boolean(document.querySelector(".st-key-landing_login"))')
            await browser.settled()
            await capture('landing')
            role_views = (
                ('admin', ['overview', 'integrity', 'duplicates', 'price_review', 'listings', 'accounts', 'reports', 'settings', 'account']),
                ('member', ['overview', 'recommendations', 'valuation', 'micro_valuation', 'services', 'design', 'forum', 'account']),
            ) if not quick else (('admin', ['integrity']), ('member', ['recommendations', 'valuation']))
            for role, views in role_views:
                await browser.call('Page.navigate', {'url': web_url + '/?view=login'})
                await browser.input('login_email', role + '@final-ui.example.test')
                await browser.input('login_password', password)
                await browser.click('account_login_submit')
                await browser.until('Boolean(document.querySelector(".st-key-header_account_menu"))')
                await browser.cookie(web_url)
                await browser.settled()
                for view in views:
                    await browser.call('Page.navigate', {'url': web_url + '/?view=' + view})
                    await browser.until('Boolean(document.querySelector(".st-key-header_account_menu"))')
                    await browser.settled()
                    await capture(role + '-' + view)
                    body = await browser.js('document.body.innerText')
                    assert 'Thử trợ lý với dữ liệu đồ thị' not in body
                    assert 'Dùng thử' not in body
                    if role == 'admin':
                        assert 'Tự động rà soát đang bật' in body, body[-1500:]
                    if role == 'admin' and view == 'integrity':
                        from homenest.data import storage
                        records = storage.load_properties()
                        records.append(dict(deepcopy(records[-1]), id=2001, title='Tin cập nhật từ phiên khác'))
                        storage.save_properties(records)
                        await browser.until('document.querySelector(".st-key-integrity_kpis [data-testid=stMetricValue]")'
                                            '?.innerText.trim()===' + json.dumps(str(len(records))))
                        await browser.settled()
                        await capture('admin-integrity-live')
                        print('PASS background scan and cross-session queue refresh without manual action', flush=True)
                await browser.click_selector('.st-key-header_account_menu [data-testid=stPopoverButton]')
                await browser.click('header_logout')
                await browser.cookie(web_url, False)
                await browser.settled()
            (artifacts / ('quick-geometry.json' if quick else 'geometry.json')).write_text(json.dumps(geometry, indent=2), encoding='utf-8')
        except BaseException:
            await browser.screenshot(artifacts, 'failure')
            (artifacts / 'failure.txt').write_text(str(await browser.js('document.body.innerText')), encoding='utf-8')
            raise
        finally:
            await browser.call('Browser.close')


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    artifacts = ROOT / '.ui-review' / 'final'
    artifacts.mkdir(parents=True, exist_ok=True)
    originals = {path: hashlib.sha256(path.read_bytes()).digest() for path in ROOT.iterdir()
                 if path.is_file() and (path.suffix in {'.json', '.sqlite3'} or path.name == '.env')}
    api_port, web_port, debug_port = free_ports(3)
    children = []
    with tempfile.TemporaryDirectory(prefix='homenest-final-ui-') as directory, ExitStack() as stack:
        fixture = Path(directory)
        # Set data isolation before importing any application module.
        os.environ.update(HOMENEST_DATA_DIR=str(fixture), AUTH_JWT_SECRET=secrets.token_urlsafe(48),
                          VALUATION_API_URL=f'http://127.0.0.1:{api_port}', HOMENEST_GMAIL_ENABLED='false',
                          HOMENEST_GEOCODER_URL=f'http://127.0.0.1:{api_port}/no-geocoder', PYTHONIOENCODING='utf-8')
        from homenest.data import storage
        from homenest.auth.auth_store import AccountStore
        from tests.test_review_service import property_pair
        password = secrets.token_urlsafe(24)
        store = AccountStore(fixture / 'accounts.sqlite3')
        store.create_account('admin@final-ui.example.test', 'Quản trị viên', password, 'Admin')
        store.create_account('member@final-ui.example.test', 'Thành viên HomeNest', password, 'User')
        records = deepcopy(storage.default_properties())
        for index, record in enumerate(property_pair()):
            records.append(dict(record, id=1001 + index, user_id='member@final-ui.example.test'))
        storage.save_properties(records)
        storage.save_users({'member@final-ui.example.test': {'full_name': 'Thành viên HomeNest', 'favorites': []}})
        storage.save_messages([])
        storage.save_forum_posts(storage.default_forum_posts())

        def launch(name, args):
            log = stack.enter_context((artifacts / (name + '.log')).open('w', encoding='utf-8'))
            child = subprocess.Popen(args, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                     creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            children.append(child)
            return child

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
            asyncio.run(review(web_url, debug_url, password, artifacts, quick='--quick' in sys.argv))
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
            print('PASS all fixture processes stopped; project data unchanged', flush=True)


if __name__ == '__main__':
    main()
