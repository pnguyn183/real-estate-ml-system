"""Real-browser automatic satisfaction prompt using disposable local services.

Run: venv/Scripts/python.exe tests/browser_feedback.py [--chrome PATH]
Screenshots/geometry: .ui-review/feedback-*.png / feedback-geometry.json.
Only fixture schedules are accelerated; the real 15-second browser timer runs.
"""

import argparse
import asyncio
from contextlib import ExitStack, closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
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

MEMBER = 'feedback-member@example.test'
DUE_MEMBER = 'feedback-defer@example.test'
ADMIN = 'feedback-admin@example.test'


def prime_usage(actor, feedback_store):
    """Make the next real heartbeat cross 180s in this disposable SQLite only."""
    previous = datetime.now(timezone.utc) - timedelta(seconds=15)
    feedback_store.heartbeat_feedback(actor, now=previous)
    with closing(sqlite3.connect(feedback_store.database_path())) as connection:
        with connection:
            connection.execute('''UPDATE feedback_schedule SET active_usage_seconds=179,
                last_activity_at=? WHERE actor=?''', (previous.isoformat(timespec='microseconds'), actor))


async def capture(browser, artifacts, name):
    result = {}
    for width in (1440, 768, 390, 320):
        await browser.call('Emulation.setDeviceMetricsOverride', {
            'width': width, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': width <= 640})
        await asyncio.sleep(.2)
        dimensions = await browser.js('''(() => {
            const main=document.querySelector('[data-testid=stMain]');
            const dialog=document.querySelector('[role=dialog]');
            const viewport=document.documentElement.clientWidth;
            return {viewport,documentScroll:document.documentElement.scrollWidth,
              mainWidth:main?.clientWidth,mainScroll:main?.scrollWidth,
              dialogWidth:dialog?.clientWidth,dialogScroll:dialog?.scrollWidth,
              overflowing:[...document.querySelectorAll('[role=dialog] input,[role=dialog] textarea,[role=dialog] button')]
                .filter(e=>e.getClientRects().length&&e.getBoundingClientRect().right>viewport+1)
                .map(e=>({tag:e.tagName,text:e.innerText.slice(0,80),right:e.getBoundingClientRect().right})).slice(0,12)};})()''')
        result[str(width)] = dimensions
        await browser.screenshot(artifacts, f'feedback-{name}-{width}')
        assert dimensions['documentScroll'] <= dimensions['viewport'] + 1, dimensions
        assert dimensions['mainScroll'] <= dimensions['mainWidth'] + 1, dimensions
        if dimensions.get('dialogWidth') is not None:
            assert dimensions['dialogScroll'] <= dimensions['dialogWidth'] + 1, dimensions
        assert not dimensions['overflowing'], dimensions
    await browser.call('Emulation.setDeviceMetricsOverride', {
        'width': 1440, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': False})
    return result


async def review(web_url, debug_url, password, storage, feedback_store, artifacts):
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

        async def input_text(key, value, *, textarea=False):
            selector = json.dumps('.st-key-' + key + (' textarea' if textarea else ' input'))
            await browser.until('Boolean(document.querySelector(' + selector + '))')
            await browser.js('(() => {const e=document.querySelector(' + selector + ');'
                             'e.scrollIntoView({block:"center",behavior:"instant"});e.focus();e.select();})()')
            await browser.call('Input.insertText', {'text': value})
            for event in ('keyDown', 'keyUp'):
                await browser.call('Input.dispatchKeyEvent', {'type': event, 'key': 'Tab',
                                   'code': 'Tab', 'windowsVirtualKeyCode': 9})
            await browser.settled()

        try:
            for method in ('Page.enable', 'Network.enable', 'DOM.enable'):
                await browser.call(method)
            await browser.call('Network.setBlockedURLs', {'urls': ['https://*']})
            await browser.call('Emulation.setFocusEmulationEnabled', {'enabled': True})
            await browser.call('Emulation.setDeviceMetricsOverride', {
                'width': 1440, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': False})
            await login(MEMBER)
            assert not await browser.js('Boolean(document.querySelector(".st-key-nav_feedback"))')
            assert not await browser.js('Boolean(document.querySelector("[role=dialog]"))')
            await browser.click('nav_explore')
            await browser.until('Boolean(document.querySelector(".st-key-search_query input"))')
            await input_text('search_query', 'Nội dung tìm kiếm cần giữ nguyên')
            page_url = await browser.js('location.href')
            prime_usage(MEMBER, feedback_store)
            # No navigation or UI click after priming: this proves the scheduled
            # fragment opens the invitation independently of a whole-page rerun.
            await browser.until('Boolean(document.querySelector("[role=dialog] .st-key-feedback_rating"))')
            assert await browser.js('location.href') == page_url
            assert await browser.js('document.querySelector(".st-key-search_query input").value') == 'Nội dung tìm kiếm cần giữ nguyên'
            assert not await browser.js('Boolean(document.querySelector(".st-key-nav_feedback"))')
            geometry['prompt'] = await capture(browser, artifacts, 'prompt')
            await browser.js('[...document.querySelectorAll(".st-key-feedback_rating label")].at(-1).click()')
            await browser.js('[...document.querySelectorAll("[role=dialog] summary")].find(e=>e.innerText.includes("Thêm góp ý")).click()')
            await input_text('feedback_comment', 'Thông báo góp ý thuận tiện, nội dung đang nhập được giữ nguyên.', textarea=True)
            checked_before = await browser.js('[...document.querySelectorAll(".st-key-feedback_rating input")].findIndex(e=>e.checked)')
            assert checked_before == 4
            # A parent timer tick must not rebuild the open form and discard
            # an unsent rating or text buffered inside the native dialog form.
            await asyncio.sleep(18)
            await browser.settled()
            assert await browser.js('[...document.querySelectorAll(".st-key-feedback_rating input")].findIndex(e=>e.checked)') == checked_before
            assert await browser.js('document.querySelector(".st-key-feedback_comment textarea").value') == 'Thông báo góp ý thuận tiện, nội dung đang nhập được giữ nguyên.'
            await browser.js('[...document.querySelectorAll("[role=dialog] button")].find(e=>e.innerText.includes("Gửi đánh giá")).click()')
            await browser.until('!document.querySelector("[role=dialog]")')
            await browser.settled()
            stored = feedback_store.list_feedback()
            assert stored['total'] == 1
            item = stored['items'][0]
            assert item['actor'] == MEMBER and item['rating'] == 5
            assert item['notification_state'] == 'disabled'
            assert await browser.js('document.querySelector(".st-key-search_query input").value') == 'Nội dung tìm kiếm cần giữ nguyên'
            await asyncio.sleep(16)
            assert not await browser.js('Boolean(document.querySelector("[role=dialog]"))')
            print('PASS automatic timed prompt without navigation, no member feedback menu, draft preserved, rating persisted, no immediate repeat.', flush=True)

            await logout()
            await login(DUE_MEMBER)
            assert not await browser.js('Boolean(document.querySelector("[role=dialog]"))')
            prime_usage(DUE_MEMBER, feedback_store)
            await browser.until('Boolean(document.querySelector("[role=dialog] .st-key-feedback_rating"))')
            await browser.click('feedback_invitation_snooze')
            await browser.until('!document.querySelector("[role=dialog]")')
            await browser.settled()
            status = feedback_store.get_feedback_status(DUE_MEMBER)
            assert not status['due']
            until = datetime.fromisoformat(status['snoozed_until'])
            remaining = until - datetime.now(timezone.utc)
            assert timedelta(hours=23) < remaining <= timedelta(hours=24)
            await asyncio.sleep(16)
            assert not await browser.js('Boolean(document.querySelector("[role=dialog]"))')
            print('PASS Để sau closes the prompt in place and persists a 24-hour snooze.', flush=True)

            await logout()
            await login(ADMIN)
            assert await browser.js('Boolean(document.querySelector(".st-key-nav_feedback"))')
            assert not await browser.js('Boolean(document.querySelector("[role=dialog]"))')
            await browser.click('nav_feedback')
            await browser.until('Boolean(document.querySelector(".st-key-feedback_admin_query input"))')
            await browser.settled()
            geometry['admin'] = await capture(browser, artifacts, 'admin')
            await browser.click('feedback_mark_' + item['id'])
            await browser.until('document.body.innerText.includes("Đã cập nhật trạng thái phản hồi")')
            await browser.settled()
            reviewed = feedback_store.get_feedback(item['id'])
            assert reviewed['status'] == 'reviewed' and reviewed['reviewed_by'] == ADMIN
            print('PASS admin inbox receives and reviews the automatic feedback; prompt/admin layouts fit all four viewport widths.', flush=True)
        except BaseException:
            await browser.screenshot(artifacts, 'feedback-failure')
            (artifacts / 'feedback-failure.txt').write_text(str(await browser.js('document.body.innerText')), encoding='utf-8')
            raise
        finally:
            (artifacts / 'feedback-geometry.json').write_text(json.dumps(geometry, indent=2), encoding='utf-8')
            await browser.call('Browser.close')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--chrome')
    parser.add_argument('--artifacts', type=Path, default=ROOT / '.ui-review')
    args = parser.parse_args()
    for output in (sys.stdout, sys.stderr):
        if hasattr(output, 'reconfigure'):
            output.reconfigure(encoding='utf-8')
    artifacts = args.artifacts.resolve()
    artifacts.mkdir(parents=True, exist_ok=True)
    originals = {path: hashlib.sha256(path.read_bytes()).digest()
                 for path in ROOT.iterdir() if path.is_file()
                 and (path.name in {'.env', 'properties.json', 'users.json', 'messages.json', 'forum.json'}
                      or '.sqlite3' in path.name)}
    api_port, web_port, debug_port = free_ports(3)
    children = []
    with tempfile.TemporaryDirectory(prefix='homenest-feedback-browser-') as directory, ExitStack() as stack:
        fixture = Path(directory)
        stack.enter_context(patch.dict(os.environ, {
            'HOMENEST_DATA_DIR': str(fixture), 'AUTH_JWT_SECRET': secrets.token_urlsafe(48),
            'VALUATION_API_URL': f'http://127.0.0.1:{api_port}', 'HOMENEST_GMAIL_ENABLED': 'false',
            'HOMENEST_GMAIL_APP_PASSWORD': '', 'HOMENEST_GEOCODER_URL': f'http://127.0.0.1:{api_port}/no-geocoder',
            'PYTHONIOENCODING': 'utf-8'}))
        from homenest.data import storage
        from homenest.community import feedback_store
        from homenest.auth.auth_store import AccountStore
        password = secrets.token_urlsafe(24)
        accounts = AccountStore(fixture / 'accounts.sqlite3')
        for email, name, role in ((MEMBER, 'Người dùng góp ý', 'User'),
                                  (DUE_MEMBER, 'Người dùng để sau', 'User'),
                                  (ADMIN, 'Quản trị viên phản hồi', 'Admin')):
            accounts.create_account(email, name, password, role)
        storage.save_properties(storage.default_properties()[:3])
        storage.save_users({MEMBER: {'full_name': 'Người dùng góp ý'},
                            DUE_MEMBER: {'full_name': 'Người dùng để sau'},
                            ADMIN: {'full_name': 'Quản trị viên phản hồi'}})
        storage.save_messages([])
        storage.save_forum_posts([])

        def launch(name, command):
            log = stack.enter_context((artifacts / ('feedback-' + name + '.log')).open('w', encoding='utf-8'))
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
            debug_url = f'http://127.0.0.1:{debug_port}/json'
            chrome = launch('chrome', [chrome_binary(args.chrome), '--headless=new', '--disable-gpu', '--no-sandbox', '--no-first-run',
                                       '--no-default-browser-check', '--remote-debugging-address=127.0.0.1',
                                       '--remote-debugging-port=' + str(debug_port), '--user-data-dir=' + str(fixture / 'chrome'), 'about:blank'])
            ready(debug_url, chrome)
            asyncio.run(review(web_url, debug_url, password, storage, feedback_store, artifacts))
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
            print('PASS owned fixture processes stopped; project data/config hashes unchanged; no SMTP or geocoder used.', flush=True)


if __name__ == '__main__':
    main()
