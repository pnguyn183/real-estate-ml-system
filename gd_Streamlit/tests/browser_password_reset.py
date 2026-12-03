"""Opt-in signup/recovery browser check with disposable services and fake mailboxes.

Run: venv/Scripts/python.exe tests/browser_password_reset.py [--chrome PATH]
No real email is sent. Screenshots contain empty or masked secret inputs.
The fake mailbox, credentials, accounts and browser profile live in a tempdir.
"""

import argparse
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

USER = 'password-reset-fixture@example.test'
NEW_USER = 'email-signup-fixture@example.test'


async def capture(browser, artifacts, stage):
    geometry = {}
    for width in (1440, 768, 390, 320):
        await browser.call('Emulation.setDeviceMetricsOverride', {
            'width': width, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': width <= 640})
        await asyncio.sleep(.2)
        await browser.js('window.scrollTo(0,0);document.querySelector("[data-testid=stMain]")?.scrollTo(0,0)')
        dimensions = await browser.js('''(() => {
            const main=document.querySelector('[data-testid=stMain]');
            const viewport=document.documentElement.clientWidth;
            const form=document.querySelector('.st-key-hn-auth-card')?.getBoundingClientRect();
            const promo=document.querySelector('.st-key-hn-auth-showcase')?.getBoundingClientRect();
            return {viewport,documentScroll:document.documentElement.scrollWidth,
              mainWidth:main?.clientWidth,mainScroll:main?.scrollWidth,
              formTop:form?.top,promoTop:promo?.top,
              overflowing:[...document.querySelectorAll('.st-key-hn-auth-card input,.st-key-hn-auth-card button')]
                .filter(e=>e.getClientRects().length&&e.getBoundingClientRect().right>viewport+1)
                .map(e=>({tag:e.tagName,right:e.getBoundingClientRect().right})).slice(0,10)};})()''')
        geometry[str(width)] = dimensions
        await browser.screenshot(artifacts, f'password-reset-{stage}-{width}')
        assert dimensions['documentScroll'] <= dimensions['viewport'] + 1, dimensions
        assert dimensions['mainScroll'] <= dimensions['mainWidth'] + 1, dimensions
        assert not dimensions['overflowing'], dimensions
        if width <= 768:
            assert dimensions['formTop'] < dimensions['promoTop'], dimensions
    await browser.call('Emulation.setDeviceMetricsOverride', {
        'width': 1440, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': False})
    return geometry


async def select_signup_purpose(browser):
    """The custom control needs pointer events rather than DOM.click()."""
    async def click_element(expression):
        await browser.until('Boolean(' + expression + ')')
        await browser.js('(' + expression + ').scrollIntoView({block:"center"})')
        await asyncio.sleep(.1)
        point = await browser.js('(() => {const r=(' + expression + ').getBoundingClientRect();'
                                 'return {x:r.left+r.width/2,y:r.top+r.height/2};})()')
        await browser.call('Input.dispatchMouseEvent', {'type': 'mousePressed', 'button': 'left', 'clickCount': 1, **point})
        await browser.call('Input.dispatchMouseEvent', {'type': 'mouseReleased', 'button': 'left', 'clickCount': 1, **point})

    await click_element('document.querySelector(".st-key-register_purpose button[aria-label=Open]")')
    option = ('[...document.querySelectorAll("[role=option]")]'
              '.find(e=>e.innerText.trim()==="Tìm hiểu thị trường")')
    await click_element(option)


async def review(web_url, debug_url, fixture, artifacts, store, old_password, new_password, old_token):
    from fastapi import HTTPException
    from homenest.auth.internal_auth import verify_internal_token

    with urlopen(debug_url, timeout=2) as response:
        target = next(item for item in json.load(response) if item['type'] == 'page')
    geometry = {}
    async with connect(target['webSocketDebuggerUrl'], max_size=30_000_000) as connection:
        browser = BrowserCheck(connection)
        try:
            for method in ('Page.enable', 'Network.enable', 'DOM.enable'):
                await browser.call(method)
            await browser.call('Emulation.setDeviceMetricsOverride', {
                'width': 1440, 'height': 1100, 'deviceScaleFactor': 1, 'mobile': False})
            await browser.call('Page.navigate', {'url': web_url + '/?view=register'})
            await browser.until('Boolean(document.querySelector(".st-key-register_bio textarea"))')
            await browser.settled()
            geometry['signup-profile'] = await capture(browser, artifacts, 'signup-profile')
            for key, value in {
                'register_full_name': 'Thành viên xác minh email',
                'register_email': NEW_USER, 'register_phone': '0912345678',
                'register_city': 'Hà Nội', 'register_password': new_password,
                'register_password_confirm': new_password,
            }.items():
                await browser.input(key, value)
            await browser.input('register_bio', 'Tôi đang tìm hiểu thị trường căn hộ tại Hà Nội.', textarea=True)
            await select_signup_purpose(browser)
            await browser.click('register_submit')
            await browser.until('Boolean(document.querySelector(".st-key-register_code input"))')
            await browser.settled()
            assert store.get_user(NEW_USER) is None
            geometry['signup-code'] = await capture(browser, artifacts, 'signup-code')
            outbox = fixture / 'signup-mail.json'
            for _ in range(40):
                if outbox.exists():
                    break
                await asyncio.sleep(.05)
            signup_mail = json.loads(outbox.read_text(encoding='utf-8'))
            assert signup_mail['email'] == NEW_USER
            assert not await browser.js('Boolean(document.querySelector(".st-key-register_password input"))')
            assert await browser.js('document.querySelector(".st-key-register_code input").type') == 'password'
            assert signup_mail['code'] not in await browser.js('location.href')
            await browser.input('register_code', signup_mail['code'])
            await browser.click('register_verify')
            await browser.until('Boolean(document.querySelector(".st-key-header_account_menu"))')
            await browser.cookie(web_url)
            await browser.settled()
            assert store.authenticate(NEW_USER, new_password) is not None
            with store._connection() as connection:
                verified = connection.execute('SELECT email_verified_at FROM accounts WHERE email = ?',
                                              (NEW_USER,)).fetchone()[0]
            assert verified
            print('PASS real browser profile -> email OTP -> verified signup; no usable account before email proof', flush=True)
            await browser.click_selector('.st-key-header_account_menu [data-testid=stPopoverButton]')
            await browser.click('header_logout')
            await browser.cookie(web_url, False)
            await browser.call('Page.navigate', {'url': web_url + '/?view=login'})
            await browser.click('forgot_account')
            await browser.until('Boolean(document.querySelector(".st-key-recovery_email input"))')
            await browser.settled()
            geometry['email'] = await capture(browser, artifacts, 'email')
            await browser.input('recovery_email', USER)
            await browser.click('recovery_request')
            await browser.until('Boolean(document.querySelector(".st-key-recovery_code input"))')
            await browser.settled()
            geometry['code'] = await capture(browser, artifacts, 'code')
            mailbox = json.loads((fixture / 'reset-mail.json').read_text(encoding='utf-8'))
            assert mailbox['email'] == USER
            assert await browser.js('document.querySelector(".st-key-recovery_code input").type') == 'password'
            assert mailbox['code'] not in await browser.js('location.href')
            await browser.input('recovery_code', mailbox['code'])
            await browser.click('recovery_verify')
            await browser.until('Boolean(document.querySelector(".st-key-recovery_new_password input"))')
            await browser.settled()
            geometry['password'] = await capture(browser, artifacts, 'password')
            assert await browser.js('document.querySelector(".st-key-recovery_new_password input").type') == 'password'
            assert not await browser.js('Boolean(document.querySelector(".st-key-recovery_code input"))')
            await browser.input('recovery_new_password', new_password)
            await browser.input('recovery_password_confirm', new_password)
            await browser.click('recovery_confirm')
            await browser.until('document.body.innerText.includes("Mật khẩu đã được cập nhật")')
            await browser.settled()
            geometry['success'] = await capture(browser, artifacts, 'success')
            assert not await browser.js('Boolean(document.querySelector(".st-key-header_account_menu"))')
            assert store.authenticate(USER, old_password) is None
            assert store.authenticate(USER, new_password) is not None
            try:
                verify_internal_token(old_token, store)
            except HTTPException as error:
                assert error.status_code == 401
            else:
                raise AssertionError('The previous login token was not revoked')
            print('PASS real browser request, temporary fake mailbox, code verification, password update and old-session revocation', flush=True)
            await browser.click('recovery_back_login')
            await browser.until('Boolean(document.querySelector(".st-key-login_email input"))')
            await browser.input('login_email', USER)
            await browser.input('login_password', new_password)
            await browser.click('account_login_submit')
            await browser.until('Boolean(document.querySelector(".st-key-header_account_menu"))')
            await browser.cookie(web_url)
            await browser.settled()
            print('PASS explicit login with new password; all four recovery stages fit 1440/768/390/320 px without horizontal overflow', flush=True)
        except BaseException:
            # Inputs are masked. Never capture browser input values or mailbox
            # content in text/debug artifacts, exception messages or logs.
            await browser.screenshot(artifacts, 'password-reset-failure')
            raise
        finally:
            (artifacts / 'password-reset-geometry.json').write_text(json.dumps(geometry, indent=2), encoding='utf-8')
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
                 for path in (ROOT / name for name in ('.env', 'properties.json', 'users.json', 'messages.json', 'forum.json', 'accounts.sqlite3'))
                 if path.exists()}
    api_port, web_port, debug_port = free_ports(3)
    children = []
    with tempfile.TemporaryDirectory(prefix='homenest-recovery-browser-') as directory, ExitStack() as stack:
        fixture = Path(directory)
        stack.enter_context(patch.dict(os.environ, {
            'HOMENEST_DATA_DIR': str(fixture), 'AUTH_JWT_SECRET': secrets.token_urlsafe(48),
            'VALUATION_API_URL': f'http://127.0.0.1:{api_port}', 'HOMENEST_GMAIL_ENABLED': 'false',
            'HOMENEST_GMAIL_APP_PASSWORD': '', 'HOMENEST_TEST_RESET_OUTBOX': str(fixture / 'reset-mail.json'),
            'PYTHONIOENCODING': 'utf-8'}))
        from homenest.data import storage
        from homenest.auth.auth_store import AccountStore
        from homenest.auth.internal_auth import issue_token
        store = AccountStore(fixture / 'accounts.sqlite3')
        old_password, new_password = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        user = store.create_account(USER, 'Thành viên thử khôi phục', old_password, 'User')
        old_token = issue_token(user)['access_token']
        storage.save_properties(storage.default_properties()[:3])
        storage.save_users({USER: {'full_name': 'Thành viên thử khôi phục'}})
        storage.save_messages([])
        storage.save_forum_posts([])
        (fixture / 'recovery_fixture_api.py').write_text(
            'import json, os\nfrom pathlib import Path\nimport password_reset_mail, registration_mail\n'
            'password_reset_mail.sender_configured = lambda: True\n'
            'def fake_mail(email, code, **kwargs):\n'
            '    Path(os.environ["HOMENEST_TEST_RESET_OUTBOX"]).write_text(json.dumps({"email": email, "code": code}), encoding="utf-8")\n'
            '    return True\n'
            'password_reset_mail.send_password_reset_code = fake_mail\n'
            'registration_mail.registration_mail_configured = lambda: True\n'
            'def signup_mail(email, code, **kwargs):\n'
            '    (Path(os.environ["HOMENEST_DATA_DIR"]) / "signup-mail.json").write_text(json.dumps({"email": email, "code": code}), encoding="utf-8")\n'
            '    return True\n'
            'registration_mail.send_registration_code = signup_mail\n'
            'from api import app\n', encoding='utf-8')

        def launch(name, command):
            log = stack.enter_context((artifacts / ('password-reset-' + name + '.log')).open('w', encoding='utf-8'))
            process = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            children.append(process)
            return process

        try:
            backend = launch('api', [sys.executable, '-m', 'uvicorn', 'recovery_fixture_api:app', '--app-dir', str(fixture),
                                      '--host', '127.0.0.1', '--port', str(api_port)])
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
            asyncio.run(review(web_url, debug_url, fixture, artifacts, store, old_password, new_password, old_token))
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
            print('PASS owned fixture processes stopped; real project data/config hashes unchanged; no real email sent', flush=True)


if __name__ == '__main__':
    main()
