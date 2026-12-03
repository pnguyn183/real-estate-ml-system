"""Opt-in account/browser regression with disposable services, data and Chrome profile.

Run: python tests/browser_account_settings.py [--chrome PATH] [--artifacts PATH]
Requires Chrome/Chromium and websockets; it never opens the project's user data.
"""

import argparse
import asyncio
import base64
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
import time
from types import SimpleNamespace
from urllib.request import urlopen
from unittest.mock import patch

from PIL import Image
from websockets.asyncio.client import connect


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.browser_delete_security import chrome_binary, free_ports, ready


USER = "fixture-account@example.test"
OTHER_ACCOUNTS = (("fixture-manager@example.test", "Fixture Manager", "Manager"),
                  ("fixture-admin@example.test", "Fixture Admin", "Admin"))


class BrowserCheck:
    def __init__(self, connection):
        self.connection = connection
        self.sequence = 0

    async def call(self, method, params=None):
        self.sequence += 1
        current = self.sequence
        await self.connection.send(json.dumps({"id": current, "method": method, "params": params or {}}))
        while True:
            response = json.loads(await asyncio.wait_for(self.connection.recv(), timeout=20))
            if response.get("id") == current:
                if "error" in response:
                    raise RuntimeError(response["error"])
                return response.get("result", {})

    async def js(self, expression):
        result = await self.call("Runtime.evaluate", {"expression": expression, "returnByValue": True})
        if result.get("exceptionDetails"):
            raise RuntimeError(result["exceptionDetails"])
        return result.get("result", {}).get("value")

    async def until(self, expression):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            errors = await self.js('[...document.querySelectorAll("[data-testid=stException]")].map(e=>e.innerText)')
            if errors:
                raise AssertionError("Streamlit exception: " + "\n".join(errors))
            if await self.js(expression):
                return
            await asyncio.sleep(.1)
        raise AssertionError("Timed out: " + expression + "\n" +
                             str(await self.js("document.body.innerText"))[:5000])

    async def settled(self):
        # Cookie-bridge callbacks can enqueue another rerun after a single idle
        # browser frame. Wait for a continuous idle window before the next action.
        idle_since = None
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            errors = await self.js('[...document.querySelectorAll("[data-testid=stException]")].map(e=>e.innerText)')
            if errors:
                raise AssertionError("Streamlit exception: " + "\n".join(errors))
            idle = await self.js('!document.querySelector("[data-testid=stStatusWidgetRunningIcon]") && '
                                 '!document.querySelector("[data-stale=true]")')
            if idle:
                idle_since = idle_since or time.monotonic()
                if time.monotonic() - idle_since >= .5:
                    return
            else:
                idle_since = None
            await asyncio.sleep(.1)
        raise AssertionError("Browser did not reach a stable idle state: " +
                             str(await self.js("document.body.innerText"))[:5000])

    async def click_selector(self, selector):
        quoted = json.dumps(selector)
        await self.until("(() => {const e=document.querySelector(" + quoted + ");return Boolean(e?.getClientRects().length) && !e.disabled && e.getAttribute('aria-disabled')!=='true';})()")
        await self.js("(() => { const e=document.querySelector(" + quoted + ");"
                      'e.scrollIntoView({block:"center"}); e.click(); })()')

    async def click(self, key):
        await self.click_selector(".st-key-" + key + " button")

    async def input(self, key, value, *, textarea=False):
        selector = json.dumps(".st-key-" + key + (" textarea" if textarea else " input"))
        await self.until("Boolean(document.querySelector(" + selector + "))")
        prototype = "HTMLTextAreaElement" if textarea else "HTMLInputElement"
        await self.js("(() => { const e=document.querySelector(" + selector + ");"
                      f'Object.getOwnPropertyDescriptor({prototype}.prototype,"value").set.call(e,'
                      + json.dumps(value) + ');e.dispatchEvent(new Event("input",{bubbles:true}));'
                      'e.dispatchEvent(new Event("change",{bubbles:true}));e.blur();})()')

    async def tab(self, label):
        expression = ('(() => {const e=[...document.querySelectorAll("[role=tab]")]'
                      '.find(e=>e.innerText.trim()===' + json.dumps(label) + ');'
                      'if(!e)return false;e.click();return true;})()')
        await self.until(expression)

    async def select(self, key, label):
        await self.click_selector(".st-key-" + key + ' button[aria-label="Open"], .st-key-' + key + ' [data-baseweb="select"]')
        await self.until('document.querySelectorAll("[role=option]").length>0')
        assert await self.js('(() => {const e=[...document.querySelectorAll("[role=option]")]'
                             '.find(e=>e.innerText.trim()===' + json.dumps(str(label)) + ');'
                             'if(!e)return false;e.click();return true;})()'), (key, label)

    async def upload(self, key, filename):
        selector = ".st-key-" + key + ' input[type="file"]'
        await self.until("Boolean(document.querySelector(" + json.dumps(selector) + "))")
        document = await self.call("DOM.getDocument")
        node = await self.call("DOM.querySelector", {"nodeId": document["root"]["nodeId"], "selector": selector})
        await self.call("DOM.setFileInputFiles", {"nodeId": node["nodeId"], "files": []})
        await self.call("DOM.setFileInputFiles", {"nodeId": node["nodeId"], "files": [str(filename)]})
        await self.until("document.querySelector(" + json.dumps(".st-key-" + key) + ").innerText.includes(" +
                         json.dumps(filename.name) + ")")

    async def cookie(self, web_url, expected=True):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            cookies = (await self.call("Network.getCookies", {"urls": [web_url]}))["cookies"]
            cookie = next((item for item in cookies if item["name"] == "homenest_session"), None)
            if bool(cookie) == expected:
                if cookie:
                    assert cookie["httpOnly"], "Browser login cookie must be HttpOnly"
                return cookie
            await asyncio.sleep(.1)
        raise AssertionError("Browser session cookie state did not settle")

    async def screenshot(self, artifacts, name):
        screenshot = await self.call("Page.captureScreenshot", {"format": "png"})
        (artifacts / (name + ".png")).write_bytes(base64.b64decode(screenshot["data"]))


async def capture_layout(browser, artifacts, prefix):
    geometry = {}
    for width in (1440, 768, 390, 320):
        await browser.call("Emulation.setDeviceMetricsOverride", {
            "width": width, "height": 1000, "deviceScaleFactor": 1, "mobile": width <= 640})
        await asyncio.sleep(.25)
        await browser.js('window.scrollTo(0,0);document.querySelector("[data-testid=stMain]")?.scrollTo(0,0)')
        dimensions = await browser.js('''(() => {
            const rect=selector=>{const e=document.querySelector(selector);if(!e)return null;
              const r=e.getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,bottom:r.bottom,width:r.width,height:r.height};};
            const main=document.querySelector('[data-testid=stMain]');
            return {header:rect('.st-key-hn-header'),brand:rect('.st-key-hn-brandbar'),nav:rect('.st-key-hn-primary-nav'),
              documentWidth:document.documentElement.clientWidth,documentScrollWidth:document.documentElement.scrollWidth,
              mainWidth:main?.clientWidth,mainScrollWidth:main?.scrollWidth,
              brandWidth:document.querySelector('.st-key-hn-brandbar')?.clientWidth,
              brandScrollWidth:document.querySelector('.st-key-hn-brandbar')?.scrollWidth,
              logo:rect('.st-key-hn-brandbar .hn-brand-lockup'),
              avatar:rect('.st-key-hn-brandbar-user img')||rect('.st-key-hn-brandbar-user .hn-header-avatar'),
              avatarVisible:!!document.querySelector('.st-key-hn-brandbar-user img,.hn-header-avatar'),
              roleBadges:[...document.querySelectorAll('.st-key-hn-header-role [data-testid],.st-key-hn-header-role span')].map(e=>({
                tag:e.tagName,testid:e.getAttribute('data-testid'),className:e.className,
                color:getComputedStyle(e).color,background:getComputedStyle(e).backgroundColor,text:e.innerText})),
              accountTrigger:rect('.st-key-header_account_menu')};})()''')
        geometry[str(width)] = dimensions
        await browser.screenshot(artifacts, f"{prefix}-{width}")
        (artifacts / (prefix + "-geometry.json")).write_text(json.dumps(geometry, indent=2), encoding="utf-8")
        brand, nav = dimensions["brand"], dimensions["nav"]
        assert brand and nav and dimensions["header"], dimensions
        assert abs(brand["left"] - nav["left"]) <= 1 and abs(brand["right"] - nav["right"]) <= 1, dimensions
        assert abs(nav["top"] - brand["bottom"]) <= 1, dimensions
        assert dimensions["documentScrollWidth"] <= dimensions["documentWidth"] + 1, dimensions
        assert dimensions["mainScrollWidth"] <= dimensions["mainWidth"] + 1, dimensions
        assert dimensions["brandScrollWidth"] <= dimensions["brandWidth"] + 1, dimensions
        assert dimensions["avatarVisible"], dimensions
        for key in ("logo", "avatar", "accountTrigger"):
            child = dimensions[key]
            assert child and child["width"] > 0 and child["height"] > 0, dimensions
            assert child["left"] >= brand["left"] - 1 and child["right"] <= brand["right"] + 1, dimensions
    await browser.call("Emulation.setDeviceMetricsOverride", {
        "width": 1440, "height": 1000, "deviceScaleFactor": 1, "mobile": False})
    return geometry


async def capture_other_roles(browser, web_url, password, artifacts):
    geometry = {}
    for email, name, role in OTHER_ACCOUNTS:
        await browser.click_selector('.st-key-header_account_menu [data-testid="stPopoverButton"]')
        await browser.click("header_logout")
        await browser.cookie(web_url, False)
        await browser.settled()
        await browser.call("Page.navigate", {"url": web_url + "/?view=login"})
        await browser.input("login_email", email)
        await browser.input("login_password", password)
        await browser.click("account_login_submit")
        await browser.until('Boolean(document.querySelector(".st-key-header_account_menu"))')
        await browser.cookie(web_url)
        await browser.settled()
        await browser.click_selector('.st-key-header_account_menu [data-testid="stPopoverButton"]')
        await browser.click("header_account_settings")
        await browser.until('new URL(location.href).searchParams.get("view")==="account" && '
                             'Boolean(document.querySelector(".st-key-account_full_name input"))')
        await browser.settled()
        assert await browser.js('document.querySelector(".st-key-account_full_name input").value') == name
        geometry[role] = await capture_layout(browser, artifacts, "account-" + role.lower())
        print(f"PASS {role} real account menu and geometry at all four widths", flush=True)
    return geometry


async def review(web_url, debug_url, password, fixture, store, storage, artifacts, *, layout_only=False):
    with urlopen(debug_url, timeout=2) as response:
        target = next(item for item in json.load(response) if item["type"] == "page")
    async with connect(target["webSocketDebuggerUrl"], max_size=30_000_000) as connection:
        browser = BrowserCheck(connection)
        geometry = {}
        try:
            await browser.call("Page.enable")
            await browser.call("Network.enable")
            await browser.call("DOM.enable")
            await browser.call("Emulation.setDeviceMetricsOverride", {
                "width": 1440, "height": 1000, "deviceScaleFactor": 1, "mobile": False})
            await browser.call("Page.navigate", {"url": web_url + "/?view=login"})
            await browser.input("login_email", USER)
            await browser.input("login_password", password)
            await browser.click("account_login_submit")
            await browser.until('Boolean(document.querySelector(".st-key-header_account_menu"))')
            original_cookie = await browser.cookie(web_url)
            await browser.settled()
            await browser.click_selector('.st-key-header_account_menu [data-testid="stPopoverButton"]')
            await browser.click("header_account_settings")
            await browser.until('new URL(location.href).searchParams.get("view")==="account" && '
                                 'Boolean(document.querySelector(".st-key-account_full_name input"))')
            await browser.settled()
            assert await browser.js('document.querySelector(".st-key-header_account_menu [data-testid=stPopoverButton]")?.getAttribute("aria-expanded")') == "false", "Account menu did not close after navigation"
            if layout_only:
                geometry["cover"] = await capture_layout(browser, artifacts, "account-cover")
                geometry.update(await capture_other_roles(browser, web_url, password, artifacts))
                (artifacts / "geometry.json").write_text(json.dumps(geometry, indent=2), encoding="utf-8")
                return
            await browser.input("account_full_name", "Account Fixture Updated")
            await browser.input("account_phone", "0912345678")
            await browser.input("account_contact_email", "contact@example.test")
            await browser.input("account_bio", "Browser-tested public biography", textarea=True)
            await browser.click("account_save_profile")
            await browser.until('document.body.innerText.includes("Hồ sơ đã được cập nhật.")')
            await browser.settled()
            profile = storage.load_users()[USER]
            assert (profile["full_name"], profile["phone"], profile["email"], profile["bio"]) == (
                "Account Fixture Updated", "0912345678", "contact@example.test", "Browser-tested public biography")
            assert profile["favorites"] == [1]
            assert store.get_user(USER)["full_name"] == "Account Fixture Updated"
            print("PASS account corner route and persisted profile/immutable login identity", flush=True)
            geometry["default"] = await capture_layout(browser, artifacts, "account-default")
            print("PASS default header/account screenshots and geometry captured", flush=True)

            await browser.tab("Ảnh cá nhân")
            await browser.upload("account_avatar_upload", fixture / "avatar.png")
            await browser.upload("account_cover_upload", fixture / "cover.png")
            await browser.click("account_save_images")
            await browser.until('document.body.innerText.includes("Hình ảnh cá nhân đã được cập nhật.")')
            await browser.settled()
            profile = storage.load_users()[USER]
            for key in ("avatar_image", "cover_image"):
                with Image.open(storage.IMAGES_DIR / profile[key]) as image:
                    assert image.format == "JPEG" and not image.getexif(), "Image normalization/metadata removal failed"
            print("PASS valid avatar/cover uploads and metadata-free JPEG persistence", flush=True)

            await browser.tab("Tùy chọn")
            await browser.select("account_default_listing_status", "Cho thuê")
            await browser.select("account_page_size", "18")
            await browser.click("account_save_preferences")
            await browser.until('document.body.innerText.includes("Tùy chọn đã được lưu.")')
            await browser.call("Page.reload", {"ignoreCache": True})
            await browser.until('new URL(location.href).searchParams.get("view")==="account" && '
                                 'Boolean(document.querySelector(".st-key-account_full_name input"))')
            await browser.settled()
            await browser.cookie(web_url)
            assert storage.load_users()[USER]["page_size"] == 18
            assert storage.load_users()[USER]["default_listing_status"] == "Cho thuê"
            assert await browser.js('document.querySelector(".st-key-account_full_name input").value') == "Account Fixture Updated"
            print("PASS F5 restores account route, profile, uploaded images and preferences", flush=True)

            geometry["cover"] = await capture_layout(browser, artifacts, "account-cover")
            (artifacts / "geometry.json").write_text(json.dumps(geometry, indent=2), encoding="utf-8")
            print("PASS aligned header rows and no page overflow at 320/390/768/1440 px", flush=True)

            await browser.call("Emulation.setDeviceMetricsOverride", {
                "width": 1440, "height": 1000, "deviceScaleFactor": 1, "mobile": False})
            await browser.tab("Bảo mật")
            changed_password = secrets.token_urlsafe(24)
            await browser.input("account_current_password", password)
            await browser.input("account_new_password", changed_password)
            await browser.input("account_confirm_password", changed_password)
            await browser.click("account_change_password")
            await browser.until('Boolean(document.querySelector(".st-key-login_email input")) && '
                                 '!document.querySelector(".st-key-header_account_menu")')
            await browser.cookie(web_url, False)
            assert store.authenticate(USER, password) is None
            try:
                store.restore_browser_session(original_cookie["value"])
            except ValueError:
                pass
            else:
                raise AssertionError("Old browser handle remained valid after password change")
            await browser.input("login_email", USER)
            await browser.input("login_password", changed_password)
            await browser.click("account_login_submit")
            await browser.until('Boolean(document.querySelector(".st-key-header_account_menu"))')
            await browser.cookie(web_url)
            print("PASS password change clears real browser login/cookie; new password signs in", flush=True)
            geometry.update(await capture_other_roles(browser, web_url, password, artifacts))
            (artifacts / "geometry.json").write_text(json.dumps(geometry, indent=2), encoding="utf-8")
        except BaseException:
            (artifacts / "geometry.json").write_text(json.dumps(geometry, indent=2), encoding="utf-8")
            try:
                await browser.screenshot(artifacts, "failure")
            except Exception:
                pass
            raise
        finally:
            await browser.call("Browser.close")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chrome", help="Chrome/Chromium executable")
    parser.add_argument("--artifacts", type=Path, default=ROOT / ".ui-review/account-settings")
    parser.add_argument("--layout-only", action="store_true", help="Capture all-role header/account geometry with fixture photos")
    args = parser.parse_args()
    executable = chrome_binary(args.chrome)
    artifacts = args.artifacts.resolve()
    artifacts.mkdir(parents=True, exist_ok=True)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    originals = {path: hashlib.sha256(path.read_bytes()).digest()
                 for path in (ROOT / name for name in (
                     ".env", "properties.json", "users.json", "messages.json", "forum.json", "accounts.sqlite3"))
                 if path.exists()}
    api_port, web_port, debug_port = free_ports(3)
    children = []
    with tempfile.TemporaryDirectory(prefix="homenest-account-browser-") as directory, ExitStack() as stack:
        fixture = Path(directory)
        stack.enter_context(patch.dict(os.environ, {
            "HOMENEST_DATA_DIR": str(fixture), "AUTH_JWT_SECRET": secrets.token_urlsafe(48),
            "VALUATION_API_URL": f"http://127.0.0.1:{api_port}"}))
        from homenest.auth.auth_store import AccountStore
        from homenest.data import storage

        password = secrets.token_urlsafe(24)
        store = AccountStore(fixture / "accounts.sqlite3")
        store.create_account(USER, "Account Fixture", password, "User")
        for email, name, role in OTHER_ACCOUNTS:
            store.create_account(email, name, password, role)
        records = []
        for index in range(25):
            record = deepcopy(storage.default_properties()[0])
            record.update(id=index + 1, title=f"Account browser fixture home {index + 1}", user_id=USER)
            records.append(record)
        storage.save_properties(records)
        storage.save_users({USER: {"full_name": "Account Fixture", "favorites": [1]},
                            **{email: {"full_name": name, "favorites": []} for email, name, _ in OTHER_ACCOUNTS}})
        storage.save_messages([])
        storage.save_forum_posts([])
        exif = Image.Exif()
        exif[270] = "Private fixture camera metadata"
        Image.new("RGB", (640, 640), "teal").save(fixture / "avatar.png", exif=exif.tobytes())
        Image.new("RGB", (1600, 600), "orange").save(fixture / "cover.png")
        if args.layout_only:
            from homenest.media.account_media import save_account_images
            save_account_images(USER,
                                avatar=SimpleNamespace(getvalue=lambda: (fixture / "avatar.png").read_bytes()),
                                cover=SimpleNamespace(getvalue=lambda: (fixture / "cover.png").read_bytes()))
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        def launch(name, command):
            log = stack.enter_context((artifacts / (name + ".log")).open("w", encoding="utf-8"))
            process = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, creationflags=flags)
            children.append(process)
            return process

        try:
            backend = launch("api", [sys.executable, "-m", "uvicorn", "api:app", "--host", "127.0.0.1", "--port", str(api_port)])
            ready(f"http://127.0.0.1:{api_port}/health", backend)
            web_url = f"http://127.0.0.1:{web_port}"
            frontend = launch("web", [sys.executable, "-m", "streamlit", "run", "web.py", "--server.address", "127.0.0.1",
                                      "--server.port", str(web_port), "--server.headless", "true", "--server.fileWatcherType", "none",
                                      "--server.runOnSave", "false"])
            ready(web_url + "/_stcore/health", frontend)
            debug_url = f"http://127.0.0.1:{debug_port}/json"
            browser = launch("chrome", [executable, "--headless=new", "--disable-gpu", "--disable-software-rasterizer", "--no-sandbox",
                                        "--no-first-run", "--no-default-browser-check", "--remote-debugging-address=127.0.0.1",
                                        "--remote-debugging-port=" + str(debug_port), "--user-data-dir=" + str(fixture / "chrome"), "about:blank"])
            ready(debug_url, browser)
            asyncio.run(review(web_url, debug_url, password, fixture, store, storage, artifacts, layout_only=args.layout_only))
        finally:
            for child in reversed(children):
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait(timeout=5)
            for path, checksum in originals.items():
                assert path.exists() and hashlib.sha256(path.read_bytes()).digest() == checksum, "Project data changed: " + path.name
            print("PASS fixture processes stopped; project config/data hashes unchanged", flush=True)


if __name__ == "__main__":
    main()
