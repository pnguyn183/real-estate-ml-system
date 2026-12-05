"""Opt-in member recommendation browser checks with disposable local services.

Run: venv/Scripts/python.exe tests/browser_recommendations.py [--chrome PATH]
No real geocoder or email is contacted; fixture preferences contain known points.
"""

import argparse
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
from unittest.mock import patch

from websockets.asyncio.client import connect


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.browser_account_settings import BrowserCheck
from tests.browser_delete_security import chrome_binary, free_ports, ready

MEMBER = 'recommendation-member@example.test'
OTHER = 'recommendation-other@example.test'


async def capture(browser, artifacts, name):
    geometry = {}
    target = '.st-key-hn-recommendations-home' if name == 'home' else '.st-key-hn-recommendation-preferences' if name == 'preferences' else None
    for width in (1440, 768, 390, 320):
        await browser.call('Emulation.setDeviceMetricsOverride', {
            'width': width, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': width <= 640})
        await asyncio.sleep(.2)
        await browser.js('window.scrollTo(0,0);document.querySelector("[data-testid=stMain]")?.scrollTo(0,0);'
                         'document.querySelector("[data-testid=stSidebarContent]")?.scrollTo(0,0)')
        if target:
            await browser.js('document.querySelector(' + json.dumps(target) + ')?.scrollIntoView({block:"start"})')
        dimensions = await browser.js('''(() => {
            const main=document.querySelector('[data-testid=stMain]');
            const viewport=document.documentElement.clientWidth;
            return {viewport,documentScroll:document.documentElement.scrollWidth,
              mainWidth:main?.clientWidth,mainScroll:main?.scrollWidth,
              overflowing:[...document.querySelectorAll('.st-key-hn-recommendations-home button,.st-key-hn-recommendations-page button,.st-key-hn-recommendation-preferences input,.st-key-hn-recommendation-preferences button,[class*=recommendations_information] [data-testid=stMetricValue]')]
                .filter(e=>e.getClientRects().length&&e.getBoundingClientRect().right>viewport+1)
                .map(e=>({tag:e.tagName,right:e.getBoundingClientRect().right})).slice(0,10)};})()''')
        geometry[str(width)] = dimensions
        await browser.screenshot(artifacts, f'recommendations-{name}-{width}')
        assert dimensions['documentScroll'] <= dimensions['viewport'] + 1, dimensions
        assert dimensions['mainScroll'] <= dimensions['mainWidth'] + 1, dimensions
        assert not dimensions['overflowing'], dimensions
    await browser.call('Emulation.setDeviceMetricsOverride', {
        'width': 1440, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': False})
    return geometry


async def review(web_url, debug_url, password, storage, other_profile, artifacts):
    with urlopen(debug_url, timeout=2) as response:
        target = next(item for item in json.load(response) if item['type'] == 'page')
    geometry = {}
    async with connect(target['webSocketDebuggerUrl'], max_size=30_000_000) as connection:
        browser = BrowserCheck(connection)

        async def ids(prefix):
            selector = '[class*="' + prefix + '_detail_"]'
            return await browser.js('[...document.querySelectorAll(' + json.dumps(selector) + ')].map(e=>e.className.match(/' + prefix + '_detail_(\\d+)/)?.[1]).filter(Boolean).sort()')

        async def private_url():
            url = await browser.js('location.href')
            assert all(value not in url for value in ('10.734', '106.719', 'Quận', MEMBER)), 'Private profile data appeared in URL'
            assert await browser.js('[...new URL(location.href).searchParams.keys()].every(key=>["view","id","back","topic"].includes(key))')

        try:
            for method in ('Page.enable', 'Network.enable', 'DOM.enable'):
                await browser.call(method)
            await browser.call('Emulation.setDeviceMetricsOverride', {
                'width': 1440, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': False})
            await browser.call('Page.navigate', {'url': web_url + '/?view=login'})
            await browser.input('login_email', MEMBER)
            await browser.input('login_password', password)
            await browser.click('account_login_submit')
            await browser.until('Boolean(document.querySelector(".st-key-home_recommendations_detail_201"))')
            await browser.cookie(web_url)
            await browser.settled()
            assert await ids('home_recommendations') == ['201', '207']
            information = await browser.js('document.querySelector(".st-key-home_recommendations_information").innerText')
            assert 'Tin bán: 2 tin · Giá chào trung vị 3,25 tỷ ₫' in information
            assert '1 tin khớp khu vực, chưa rõ khoảng cách' in information
            await private_url()
            geometry['home'] = await capture(browser, artifacts, 'home')
            print('PASS home chooses nearby and area-only matches; excludes distance, budget, type, transaction and own listings', flush=True)

            await browser.click('home_recommendations_more')
            await browser.until('new URL(location.href).searchParams.get("view")==="recommendations"')
            await browser.settled()
            assert await ids('personal_recommendations') == ['201', '207']
            assert await browser.js('document.querySelectorAll(".st-key-personal_recommendations_information [data-testid=stMetric]").length') == 3
            geometry['page'] = await capture(browser, artifacts, 'page')
            await browser.click('personal_recommendations_fav_201')
            await browser.settled()
            assert 201 in storage.load_users()[MEMBER]['favorites']
            await browser.click('personal_recommendations_detail_201')
            await browser.until('new URL(location.href).searchParams.get("view")==="detail"')
            await browser.settled()
            await browser.click('detail_back')
            await browser.until('Boolean(document.querySelector(".st-key-personal_recommendations_detail_201"))')
            await browser.settled()
            print('PASS More route, real detail/back and favorite callbacks', flush=True)

            await browser.click('personal_recommendations_preferences')
            await browser.until('new URL(location.href).searchParams.get("view")==="account" && Boolean(document.querySelector(".st-key-rec_pref_save"))')
            await browser.settled()
            assert await browser.js('[...document.querySelectorAll("[role=tab]")].find(e=>e.innerText.trim()==="Tùy chọn")?.getAttribute("aria-selected")') == 'true'
            await private_url()
            geometry['preferences'] = await capture(browser, artifacts, 'preferences')
            # Number inputs commit on real keyboard events; changing the DOM
            # value alone does not update the current Streamlit widget state.
            await browser.js('(() => {const e=document.querySelector(".st-key-rec_pref_budget_max input");'
                             'e.scrollIntoView({block:"center"});e.focus();e.select();})()')
            await browser.call('Input.insertText', {'text': '2000000000'})
            for event in ('keyDown', 'keyUp'):
                await browser.call('Input.dispatchKeyEvent', {'type': event, 'key': 'Enter', 'code': 'Enter',
                                                             'windowsVirtualKeyCode': 13})
            await browser.settled()
            await browser.click('rec_pref_save')
            await browser.until('document.body.innerText.includes("Đã lưu khu vực và nhu cầu gợi ý")')
            await browser.settled()
            updated = storage.load_users()
            assert updated[MEMBER]['recommendation_preferences']['budget_max'] == 2_000_000_000
            assert updated[MEMBER]['recommendation_preferences']['latitude'] == 10.734
            assert updated[OTHER] == other_profile
            await browser.click('nav_recommendations')
            await browser.until('new URL(location.href).searchParams.get("view")==="recommendations" && document.body.innerText.includes("Chưa có tin phù hợp")')
            await browser.settled()
            assert await ids('personal_recommendations') == []
            assert not await browser.js('Boolean(document.querySelector(".st-key-personal_recommendations_information"))')
            await private_url()
            await browser.screenshot(artifacts, 'recommendations-updated-budget-1440')
            print('PASS preferences opens correct tab, saves through API, updates suggestions and leaves other user unchanged', flush=True)
            print('PASS home/page/preferences layout at1440/768/390/320; no horizontal overflow or private query parameters', flush=True)
            print('PASS profile-based information, correct sample median, unknown-distance counts and empty-state refresh', flush=True)
        except BaseException:
            await browser.screenshot(artifacts, 'recommendations-failure')
            raise
        finally:
            (artifacts / 'recommendations-geometry.json').write_text(json.dumps(geometry, indent=2), encoding='utf-8')
            await browser.call('Browser.close')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--chrome')
    parser.add_argument('--artifacts', type=Path, default=ROOT / '.ui-review')
    args = parser.parse_args()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    artifacts = args.artifacts.resolve()
    artifacts.mkdir(parents=True, exist_ok=True)
    executable = chrome_binary(args.chrome)
    originals = {path: hashlib.sha256(path.read_bytes()).digest()
                 for path in (ROOT / name for name in ('.env', 'properties.json', 'users.json', 'messages.json', 'forum.json', 'accounts.sqlite3', 'feedback.sqlite3'))
                 if path.exists()}
    api_port, web_port, debug_port = free_ports(3)
    children = []
    with tempfile.TemporaryDirectory(prefix='homenest-recommendation-browser-') as directory, ExitStack() as stack:
        fixture = Path(directory)
        stack.enter_context(patch.dict(os.environ, {
            'HOMENEST_DATA_DIR': str(fixture), 'AUTH_JWT_SECRET': secrets.token_urlsafe(48),
            'VALUATION_API_URL': f'http://127.0.0.1:{api_port}', 'HOMENEST_GMAIL_ENABLED': 'false',
            'HOMENEST_GMAIL_APP_PASSWORD': '', 'PYTHONIOENCODING': 'utf-8',
            'HOMENEST_GEOCODER_URL': f'http://127.0.0.1:{api_port}/fixture-geocoder-disabled'}))
        from homenest.data import storage
        from homenest.auth.auth_store import AccountStore
        store = AccountStore(fixture / 'accounts.sqlite3')
        password = secrets.token_urlsafe(24)
        store.create_account(MEMBER, 'Thành viên gợi ý', password, 'User')
        store.create_account(OTHER, 'Thành viên khác', password, 'User')
        prefs = {'address': '12 Đường mẫu, Quận 7, TP.HCM', 'district': 'Quận 7', 'latitude': 10.734,
                 'longitude': 106.719, 'radius_km': 3, 'budget_min': None, 'budget_max': 4_000_000_000,
                 'property_types': ['Căn hộ'], 'transaction': 'auto'}
        other_profile = {'full_name': 'Thành viên khác', 'city': 'Hà Nội', 'purpose': 'rent', 'favorites': [],
                         'recommendation_preferences': {'district': 'Ba Đình', 'budget_max': 20_000_000}}
        storage.save_users({MEMBER: {'full_name': 'Thành viên gợi ý', 'city': 'Thành phố Hồ Chí Minh',
                                     'purpose': 'buy', 'favorites': [], 'recommendation_preferences': prefs},
                            OTHER: other_profile})
        base = {**deepcopy(storage.default_properties()[0]), 'type': 'Căn hộ', 'status': 'Bán',
                'location': 'Quận 7, TP.HCM', 'district': 'Quận 7', 'province': 'TP.HCM',
                'price': 3_000_000_000, 'area': 80, 'latitude': 10.735, 'longitude': 106.720,
                'images': [], 'contact': '0900000000', 'user_id': 'listing-owner@example.test',
                'created_at': '2026-11-01T00:00:00Z', 'description': 'Tin đăng thử nghiệm cho gợi ý theo hồ sơ.'}
        records = [dict(base, id=201, title='Căn hộ gần khu vực bạn chọn'),
                   dict(base, id=202, title='Căn hộ ngoài bán kính', latitude=11.0),
                   dict(base, id=203, title='Căn hộ ngoài ngân sách', price=5_000_000_000),
                   dict(base, id=204, title='Căn hộ cho thuê', status='Cho thuê', price=12_000_000, rental_period='month'),
                   dict(base, id=205, title='Nhà phố khác loại đã chọn', type='Nhà phố'),
                   dict(base, id=206, title='Tin của chính thành viên', user_id=MEMBER),
                   dict(base, id=207, title='Căn hộ cùng quận, chưa có tọa độ', price=3_500_000_000,
                        latitude=None, longitude=None)]
        storage.save_properties(records)
        storage.save_messages([])
        storage.save_forum_posts([])

        def launch(name, command):
            log = stack.enter_context((artifacts / ('recommendations-' + name + '.log')).open('w', encoding='utf-8'))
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
            chrome = launch('chrome', [executable, '--headless=new', '--disable-gpu', '--no-sandbox', '--no-first-run',
                                       '--no-default-browser-check', '--remote-debugging-address=127.0.0.1',
                                       '--remote-debugging-port=' + str(debug_port), '--user-data-dir=' + str(fixture / 'chrome'), 'about:blank'])
            ready(debug_url, chrome)
            asyncio.run(review(web_url, debug_url, password, storage, other_profile, artifacts))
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
                assert path.exists() and hashlib.sha256(path.read_bytes()).digest() == digest, 'Project data changed: ' + path.name
            print('PASS fixture processes stopped; project data/config hashes unchanged; no geocoder or SMTP used', flush=True)


if __name__ == '__main__':
    main()
