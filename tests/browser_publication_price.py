"""Real-browser simple posting -> background agent -> explicit admin moderation.

Uses temporary accounts/data, ephemeral ports, blocked external browser sources.
Run: venv/Scripts/python.exe tests/browser_publication_price.py
"""

import asyncio
from contextlib import ExitStack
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


async def pointer(browser, expression, *, scroll=True):
    await browser.until('Boolean(' + expression + ')')
    if scroll:
        await browser.js('(' + expression + ').scrollIntoView({block:"center",behavior:"instant"})')
        await asyncio.sleep(.1)
    point = await browser.js('(() => {const e=(' + expression + ');const r=e.getBoundingClientRect();'
                             'return {x:r.left+r.width/2,y:r.top+r.height/2};})()')
    for event in ('mousePressed', 'mouseReleased'):
        await browser.call('Input.dispatchMouseEvent', {'type': event, 'button': 'left', 'clickCount': 1, **point})


async def choose(browser, key, label):
    await browser.settled()
    input_selector = json.dumps('.st-key-' + key + ' input')
    if await browser.js('document.querySelector(' + input_selector + ')?.value===' + json.dumps(label)):
        return
    await pointer(browser, 'document.querySelector(' + json.dumps('.st-key-' + key + ' button[aria-label=Open]') + ')')
    # Filter through the real editable combobox. This avoids relying on the
    # currently selected row being present in the popup's virtualized options.
    await browser.js('(() => {const e=document.querySelector(' + input_selector + ');e.focus();e.select();})()')
    await browser.call('Input.insertText', {'text': label})
    option = '[...document.querySelectorAll("[role=option]")].find(e=>e.innerText.trim()===' + json.dumps(label) + ')'
    await browser.until('Boolean(' + option + ')')
    # Scrolling the page while an Aria popup is open closes it. The trigger
    # already sits in the centre of the viewport, so options need no page scroll.
    await pointer(browser, option, scroll=False)
    await browser.until('(() => {const e=document.querySelector(' + json.dumps('.st-key-' + key) + ');return '
                        'e.innerText.includes(' + json.dumps(label) + ') || [...e.querySelectorAll("input")].some(i=>i.value===' + json.dumps(label) + ');})()')


async def number(browser, key, value):
    selector = json.dumps('.st-key-' + key + ' input')
    await browser.js('(() => {const e=document.querySelector(' + selector + ');e.scrollIntoView({block:"center"});e.focus();e.select();})()')
    await browser.call('Input.insertText', {'text': str(value)})
    for event in ('keyDown', 'keyUp'):
        await browser.call('Input.dispatchKeyEvent', {'type': event, 'key': 'Tab', 'code': 'Tab', 'windowsVirtualKeyCode': 9})


async def capture(browser, artifacts, stage, selector=None):
    result = {}
    for width in (1440, 768, 390, 320):
        await browser.call('Emulation.setDeviceMetricsOverride', {'width': width, 'height': 1100,
                           'deviceScaleFactor': 1, 'mobile': width <= 640})
        await asyncio.sleep(.2)
        if selector:
            await browser.js('document.querySelector(' + json.dumps(selector) + ')?.scrollIntoView({block:"start"})')
        else:
            await browser.js('document.querySelector("[data-testid=stMain]")?.scrollTo(0,0)')
        size = await browser.js('''(() => {const m=document.querySelector('[data-testid=stMain]');return {
          viewport:document.documentElement.clientWidth,document:document.documentElement.scrollWidth,
          main:m?.clientWidth,mainScroll:m?.scrollWidth};})()''')
        result[str(width)] = size
        assert size['document'] <= size['viewport'] + 1 and size['mainScroll'] <= size['main'] + 1, size
        await browser.screenshot(artifacts, f'publication-price-{stage}-{width}')
    await browser.call('Emulation.setDeviceMetricsOverride', {'width': 1440, 'height': 1100,
                       'deviceScaleFactor': 1, 'mobile': False})
    return result


async def text(browser, key, value, *, textarea=False):
    """Use real focus/blur so ordinary widgets commit outside a form."""
    await browser.settled()
    selector = json.dumps('.st-key-' + key + (' textarea' if textarea else ' input'))
    await browser.until('Boolean(document.querySelector(' + selector + '))')
    await browser.js('(() => {const e=document.querySelector(' + selector + ');'
                     'e.scrollIntoView({block:"center",behavior:"instant"});e.focus();e.select();})()')
    await browser.call('Input.insertText', {'text': str(value)})
    for event in ('keyDown', 'keyUp'):
        await browser.call('Input.dispatchKeyEvent', {'type': event, 'key': 'Tab', 'code': 'Tab', 'windowsVirtualKeyCode': 9})
    await browser.settled()


async def review(web_url, debug_url, password, storage, artifacts):
    with urlopen(debug_url, timeout=2) as response:
        target = next(item for item in json.load(response) if item['type'] == 'page')
    geometry = {}
    async with connect(target['webSocketDebuggerUrl'], max_size=30_000_000) as connection:
        browser = BrowserCheck(connection)

        async def login(email):
            await browser.call('Page.navigate', {'url': web_url + '/?view=login'})
            await browser.input('login_email', email)
            await browser.input('login_password', password)
            await browser.click('account_login_submit')
            await browser.until('Boolean(document.querySelector(".st-key-header_account_menu"))')
            await browser.cookie(web_url)
            await browser.settled()

        async def logout():
            await browser.click_selector('.st-key-header_account_menu [data-testid=stPopoverButton]')
            await browser.click('header_logout')
            await browser.cookie(web_url, False)
            await browser.settled()

        async def editor(title, amount, *, apartment=False):
            await browser.click('nav_editor')
            await browser.until('Boolean(document.querySelector(".st-key-submit_editor"))')
            await browser.settled()
            key = await browser.js('document.querySelector("[class*=editor_][class*=_title]").className.match(/st-key-(editor_\\d+)_title/)[1]')
            await choose(browser, key + '_type', 'Căn hộ' if apartment else 'Đất nền')
            if apartment:
                await choose(browser, key + '_status', 'Cho thuê')
            for field, value in {'title': title, 'contact': '0912345678'}.items():
                await text(browser, key + '_' + field, value)
            await text(browser, key + '_description',
                       'Bài đăng mô phỏng; kiểm tra nguồn giá và đặc điểm vị trí trước khi phê duyệt.', textarea=True)
            await number(browser, key + '_price', amount)
            await browser.settled()
            await number(browser, key + '_area', 100)
            await browser.settled()
            await choose(browser, key + '_province', 'Thành phố Hà Nội')
            await choose(browser, key + '_ward', 'Phường Ba Đình')
            await text(browser, key + '_house_number', '12')
            await text(browser, key + '_street', 'Phan Đình Phùng')
            if apartment:
                await text(browser, key + '_apartment_number', 'A1203')
            await browser.settled()
            assert not await browser.js('document.body.innerText.includes("Đơn giá và điều kiện vị trí để rà soát")')
            assert not await browser.js('document.body.innerText.includes("Vị trí chi tiết để đối chiếu tin và giá")')
            assert not await browser.js('Boolean(document.querySelector("[class*=_pub_land_use]"))')
            assert await browser.js('[...document.querySelectorAll("iframe")].some(e=>(e.getAttribute("srcdoc")||"").includes("homenest-map-config"))')
            return key

        async def wait_review(identifier):
            deadline = asyncio.get_running_loop().time() + 45
            while asyncio.get_running_loop().time() < deadline:
                record = next(item for item in storage.load_properties() if item['id'] == identifier)
                job = record.get('publication_review_job') or {}
                if job.get('status') in {'completed', 'failed'}:
                    assert job['status'] == 'completed', job
                    assert record['publication_status'] == 'pending_price_review'
                    return record
                await asyncio.sleep(.2)
            raise AssertionError('Background worker did not complete listing: ' + str(identifier))

        async def admin_select(record):
            await browser.click('publication_queue_refresh')
            await browser.settled()
            await choose(browser, 'publication_pending_id', f'#{record["id"]} · {record["title"]}')
            await browser.settled()

        async def decision(approve, *, duplicate=False):
            await text(browser, 'publication_decision_reason',
                       'Đã kiểm tra hồ sơ, đúng căn và nguồn giá. Lý do quyết định được lưu để kiểm tra.', textarea=True)
            if approve:
                await pointer(browser, 'document.querySelector(".st-key-publication_decision_confirmed label")')
                await browser.settled()
                if duplicate:
                    assert await browser.js('document.querySelector(".st-key-publication_approve button").disabled')
                    await pointer(browser, 'document.querySelector(".st-key-publication_duplicate_confirmed label")')
                    await browser.settled()
            await browser.click('publication_approve' if approve else 'publication_reject')
            await browser.until('document.body.innerText.includes("Đã ghi nhận quyết định duyệt tin")')
            await browser.settled()

        async def open_detail(identifier):
            await browser.call('Page.navigate', {'url': web_url + '/?view=detail&id=' + str(identifier)})
            await browser.until('Boolean(document.querySelector(".st-key-header_account_menu"))')
            await browser.settled()

        try:
            for method in ('Page.enable', 'Network.enable', 'DOM.enable'):
                await browser.call(method)
            # The map engine is local. External tiles/fonts/source links are
            # blocked so browser validation never requires public services.
            await browser.call('Network.setBlockedURLs', {'urls': ['https://*']})
            await browser.call('Emulation.setDeviceMetricsOverride', {'width': 1440, 'height': 1100,
                               'deviceScaleFactor': 1, 'mobile': False})
            await login('seller@example.test')
            key = await editor('Tin đất giá lệch cần admin xem xét', 2_000_000_000)

            # Selecting another province immediately removes an incompatible
            # ward while preserving the rest of the draft.
            await choose(browser, key + '_province', 'Tỉnh Cao Bằng')
            await browser.settled()
            assert await browser.js('document.querySelector(' + json.dumps('.st-key-' + key + '_title input') + ').value') == 'Tin đất giá lệch cần admin xem xét'
            assert not await browser.js('document.querySelector(' + json.dumps('.st-key-' + key + '_ward') + ').innerText.includes("Phường Ba Đình")')
            await choose(browser, key + '_province', 'Thành phố Hà Nội')
            await choose(browser, key + '_ward', 'Phường Ba Đình')
            await browser.settled()
            geometry['editor'] = await capture(browser, artifacts, 'editor')
            geometry['address'] = await capture(browser, artifacts, 'address', '.st-key-' + key + '_listing_address')
            await browser.click('submit_editor')
            await browser.until('new URL(location.href).searchParams.get("view")==="detail"')
            await browser.settled()
            pending = storage.load_properties()[-1]
            assert pending['publication_status'] == 'pending_price_review'
            assert pending['house_number'] == '12' and pending['ward_code'] == '00004'
            assert not await browser.js('Boolean(document.querySelector(".st-key-hn-publication-price-report"))')
            assert await browser.js('document.body.innerText.includes("Tin chưa công khai")')
            geometry['pending'] = await capture(browser, artifacts, 'pending')
            reviewed = await wait_review(pending['id'])
            assert reviewed['pricing_review']['recommendation'] == 'needs_attention'
            assert reviewed['pricing_review']['government_candidate_count'] == 1
            assert reviewed['pricing_review']['unit_price_vnd_m2'] == 20_000_000
            print('PASS simple editor, immediate province/ward cascade, local map, outlier saved privately and analyzed by background worker.', flush=True)

            key = await editor('Căn hộ thuê chờ admin từ chối', 20_000_000, apartment=True)
            assert await browser.js('Boolean(document.querySelector(' + json.dumps('.st-key-' + key + '_apartment_number input') + '))')
            await browser.click('submit_editor')
            await browser.until('new URL(location.href).searchParams.get("view")==="detail"')
            await browser.settled()
            rental = storage.load_properties()[-1]
            assert rental['publication_status'] == 'pending_price_review'
            assert rental['unit_number'] == 'A1203' and rental['rental_period'] == 'month'
            await wait_review(rental['id'])
            await editor('Căn hộ được đăng lại để admin đối chiếu', 20_000_000, apartment=True)
            await browser.click('submit_editor')
            await browser.until('new URL(location.href).searchParams.get("view")==="detail"')
            await browser.settled()
            repost = storage.load_properties()[-1]
            duplicate = await wait_review(repost['id'])
            assert duplicate['duplicate_review']['status'] == 'needs_admin_review'
            assert duplicate['duplicate_review']['matches'][0]['property_uid'] == rental['property_uid']
            await logout()
            await login('viewer@example.test')
            await open_detail(pending['id'])
            assert await browser.js('document.body.innerText.includes("Tin đăng không còn trong danh mục")')
            assert not await browser.js('document.body.innerText.includes("Tin đất giá lệch cần admin xem xét")')
            await logout()
            await login('admin@example.test')
            await browser.click('nav_price_review')
            await browser.until('Boolean(document.querySelector(".st-key-publication_approve"))')
            await admin_select(pending)
            assert await browser.js('document.body.innerText.includes("Nhận xét của Agent")')
            await pointer(browser, '[...document.querySelectorAll("summary")].find(e=>e.innerText.includes("Nguồn bảng giá Nhà nước"))')
            assert await browser.js('document.body.innerText.includes("FIXTURE-NOT-REAL")')
            assert await browser.js('document.querySelector(".st-key-publication_approve button").disabled')
            geometry['admin'] = await capture(browser, artifacts, 'admin')
            geometry['dossier'] = await capture(browser, artifacts, 'dossier', '.st-key-hn-publication-price-report')
            await decision(True)
            approved = next(item for item in storage.load_properties() if item['id'] == pending['id'])
            assert approved['publication_status'] == 'published'
            assert approved['pricing_review']['recommendation'] == 'needs_attention'
            assert approved['admin_price_decision']['actor'] == 'admin@example.test'
            await admin_select(repost)
            assert await browser.js('document.body.innerText.includes("Đối chiếu lịch sử của người đăng")')
            geometry['duplicates'] = await capture(browser, artifacts, 'duplicates', '.st-key-hn-publication-duplicates')
            await decision(True, duplicate=True)
            approved_repost = next(item for item in storage.load_properties() if item['id'] == repost['id'])
            assert approved_repost['publication_status'] == 'published'
            assert approved_repost['admin_price_decision']['duplicate_confirmed'] is True
            await admin_select(rental)
            await decision(False)
            rejected = next(item for item in storage.load_properties() if item['id'] == rental['id'])
            assert rejected['publication_status'] == 'price_rejected'
            firm = next(item for item in storage.load_properties() if item['id'] == 90)
            await wait_review(firm['id'])
            await admin_select(firm)
            await text(browser, 'publication_decision_reason', 'Giá vượt căn cứ đối chiếu đã xác minh, yêu cầu người đăng điều chỉnh giá.', textarea=True)
            await pointer(browser, 'document.querySelector(".st-key-publication_decision_confirmed label")')
            await browser.settled()
            assert await browser.js('document.querySelector(".st-key-publication_approve button").disabled')
            geometry['blocked'] = await capture(browser, artifacts, 'blocked', '.st-key-hn-publication-price-report')
            await browser.click('publication_request_changes')
            await browser.until('document.body.innerText.includes("Đã ghi nhận quyết định duyệt tin")')
            assert next(item for item in storage.load_properties() if item['id'] == 90)['publication_status'] == 'changes_requested'
            await logout()
            await login('viewer@example.test')
            await open_detail(pending['id'])
            assert await browser.js('document.body.innerText.includes("Tin đất giá lệch cần admin xem xét")')
            await open_detail(rental['id'])
            assert await browser.js('document.body.innerText.includes("Tin đăng không còn trong danh mục")')
            print('PASS every listing needs admin; outlier approved with audit, rental rejected, public visibility follows explicit decisions.', flush=True)
            print('PASS same-unit repost requires separate admin confirmation; exact price block prevents approval and permits request changes.', flush=True)
            print('PASS editor/address/pending/admin/dossier/duplicates/blocked layouts at 1440/768/390/320 px without horizontal overflow.', flush=True)
        except BaseException:
            await browser.screenshot(artifacts, 'publication-price-failure')
            diagnostics = await browser.js('''[...document.querySelectorAll('[data-testid=stSelectbox]')].map(e=>({
              label:e.querySelector('label')?.innerText,inputs:[...e.querySelectorAll('input')].map(i=>({value:i.value,role:i.getAttribute('role'),readOnly:i.readOnly})),
              html:e.outerHTML.slice(0,10000)}))''')
            (artifacts / 'publication-price-select-diagnostics.json').write_text(json.dumps(diagnostics, ensure_ascii=False, indent=2), encoding='utf-8')
            (artifacts / 'publication-price-failure-body.txt').write_text(str(await browser.js('document.body.innerText')), encoding='utf-8')
            raise
        finally:
            (artifacts / 'publication-price-geometry.json').write_text(json.dumps(geometry, indent=2), encoding='utf-8')
            await browser.call('Browser.close')

def main():
    for output in (sys.stdout, sys.stderr):
        if hasattr(output, 'reconfigure'):
            output.reconfigure(encoding='utf-8')
    artifacts = ROOT / '.ui-review'
    artifacts.mkdir(exist_ok=True)
    originals = {path: hashlib.sha256(path.read_bytes()).digest() for path in ROOT.iterdir()
                 if path.is_file() and (path.name in {'.env', 'users.json', 'properties.json', 'messages.json', 'forum.json'}
                                       or '.sqlite3' in path.name)}
    api_port, web_port, chrome_port = free_ports(3)
    children = []
    with tempfile.TemporaryDirectory(prefix='publication-price-browser-') as directory, ExitStack() as stack:
        fixture = Path(directory)
        stack.enter_context(patch.dict(os.environ, {'HOMENEST_DATA_DIR': str(fixture),
            'AUTH_JWT_SECRET': secrets.token_urlsafe(48), 'VALUATION_API_URL': f'http://127.0.0.1:{api_port}',
            'HOMENEST_GMAIL_ENABLED': 'false', 'HOMENEST_GMAIL_APP_PASSWORD': '',
            'HOMENEST_GEOCODER_URL': f'http://127.0.0.1:{api_port}/no-geocoder', 'PYTHONIOENCODING': 'utf-8'}))
        from homenest.data import storage
        from homenest.auth.auth_store import AccountStore
        from homenest.listings.publication_reference_store import PublicationReferenceStore
        store = AccountStore(fixture / 'accounts.sqlite3')
        password = secrets.token_urlsafe(24)
        store.create_account('seller@example.test', 'Người đăng thử nghiệm', password, 'User')
        store.create_account('admin@example.test', 'Admin thử nghiệm', password, 'Admin')
        store.create_account('viewer@example.test', 'Người xem thử nghiệm', password, 'User')
        storage.save_properties([])
        storage.save_users({'seller@example.test': {'full_name': 'Người đăng thử nghiệm'},
                            'admin@example.test': {'full_name': 'Admin thử nghiệm'},
                            'viewer@example.test': {'full_name': 'Người xem thử nghiệm'}})
        storage.save_messages([])
        storage.save_forum_posts([])
        PublicationReferenceStore().import_rows([{
            'source_kind': 'government_land', 'province': 'Hà Nội', 'ward': 'Phường Ba Đình',
            'street': 'Phan Đình Phùng', 'segment_from': 'Trọn đường', 'segment_to': 'Trọn đường',
            'land_use': 'residential', 'property_type': 'Đất nền', 'access_type': 'frontage',
            'price_vnd_per_m2': 10_000_000, 'area_basis': 'land', 'transaction': 'sale', 'price_period': 'total',
            'document_number': 'FIXTURE-NOT-REAL', 'source_clause': 'Giá minh họa trong dữ liệu tạm.',
            'source_url': 'https://hanoi.gov.vn/fixture-only', 'effective_from': '2020-01-01',
        }], actor='admin@example.test', verify_sources=True)
        from homenest.listings.publication_service import queue_publication
        from tests.test_publication_price_review import subject
        # A separate synthetic fixture represents already-verified location
        # facts. These technical details are never requested from the seller.
        firm = subject(id=90, user_id='seller@example.test', property_uid='fixture-verified-land',
                       title='Tin có vị trí đã xác minh và giá bị chặn', price=3_000_000_000,
                       province='Thành phố Hà Nội', ward='Phường Ba Đình', street='Phan Đình Phùng',
                       house_number='14', location='14 Phan Đình Phùng, Phường Ba Đình, Hà Nội',
                       created_at='2026-11-01 10:00:00', contact='0912345678')
        storage.save_properties([queue_publication(firm)])
        def launch(name, command):
            log = stack.enter_context((artifacts / f'publication-price-{name}.log').open('w', encoding='utf-8'))
            process = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            children.append(process)
            return process
        try:
            api = launch('api', [sys.executable, '-m', 'uvicorn', 'api:app', '--host', '127.0.0.1', '--port', str(api_port)])
            ready(f'http://127.0.0.1:{api_port}/health', api)
            web_url = f'http://127.0.0.1:{web_port}'
            web = launch('web', [sys.executable, '-m', 'streamlit', 'run', 'web.py', '--server.address', '127.0.0.1',
                '--server.port', str(web_port), '--server.headless', 'true', '--server.fileWatcherType', 'none'])
            ready(web_url + '/_stcore/health', web)
            debug_url = f'http://127.0.0.1:{chrome_port}/json'
            chrome = launch('chrome', [chrome_binary(None), '--headless=new', '--disable-gpu', '--no-sandbox',
                '--no-first-run', '--remote-debugging-address=127.0.0.1', '--remote-debugging-port=' + str(chrome_port),
                '--user-data-dir=' + str(fixture / 'chrome'), 'about:blank'])
            ready(debug_url, chrome)
            asyncio.run(review(web_url, debug_url, password, storage, artifacts))
        finally:
            for child in reversed(children):
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()
            for path, digest in originals.items():
                assert path.exists() and hashlib.sha256(path.read_bytes()).digest() == digest, 'Real data/config changed: ' + path.name
            print('PASS owned processes stopped; real data/config unchanged; no SMTP or geocoder used.', flush=True)


if __name__ == '__main__':
    main()
