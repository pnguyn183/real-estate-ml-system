"""Opt-in real-browser regression for dialog-only deletion reruns.

Run: python tests/browser_delete_security.py [--chrome PATH]
Requires Chrome/Chromium and the optional websockets package. Fixture services,
accounts, browser profile and data are disposable; project data is never used.
"""

import argparse
import asyncio
import base64
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

from streamlit.proto.BackMsg_pb2 import BackMsg
from websockets.asyncio.client import connect


ROOT = Path(__file__).resolve().parents[1]
USER = "fixture-delete-owner@example.test"
DISABLED_USER = "fixture-disabled-owner@example.test"


def free_ports(count):
    with ExitStack() as stack:
        probes = [stack.enter_context(socket.socket()) for _ in range(count)]
        for probe in probes:
            probe.bind(("127.0.0.1", 0))
        return [probe.getsockname()[1] for probe in probes]


def ready(url, process):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("Fixture service exited: " + url)
        try:
            with urlopen(url, timeout=1):
                return
        except OSError:
            time.sleep(0.2)
    raise RuntimeError("Fixture service timed out: " + url)


def chrome_binary(explicit):
    candidates = [explicit, os.environ.get("CHROME_BINARY"),
                  shutil.which("google-chrome"), shutil.which("chromium"),
                  r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                  r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(candidate)
    raise RuntimeError("Pass --chrome PATH or set CHROME_BINARY to Chrome/Chromium")


async def review(web_url, debug_url, password, store, storage, artifacts):
    with urlopen(debug_url, timeout=2) as response:
        targets = json.load(response)
    target = next(item for item in targets if item["type"] == "page")
    async with connect(target["webSocketDebuggerUrl"], max_size=30_000_000) as connection:
        request_id = 0
        reruns = []

        async def call(method, params=None):
            nonlocal request_id
            request_id += 1
            await connection.send(json.dumps({"id": request_id, "method": method,
                                               "params": params or {}}))
            while True:
                message = json.loads(await asyncio.wait_for(connection.recv(), timeout=15))
                if message.get("method") == "Network.webSocketFrameSent":
                    frame = message["params"]["response"]
                    if frame.get("opcode") == 2:
                        outgoing = BackMsg()
                        outgoing.ParseFromString(base64.b64decode(frame["payloadData"]))
                        if outgoing.WhichOneof("type") == "rerun_script":
                            reruns.append(outgoing.rerun_script.fragment_id)
                if message.get("id") == request_id:
                    if "error" in message:
                        raise RuntimeError(message["error"])
                    return message.get("result", {})

        async def js(expression):
            result = await call("Runtime.evaluate", {"expression": expression,
                                                      "returnByValue": True})
            if result.get("exceptionDetails"):
                raise RuntimeError(result["exceptionDetails"])
            return result.get("result", {}).get("value")

        async def until(expression):
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                errors = await js('[...document.querySelectorAll("[data-testid=stException]")].map(e=>e.innerText)')
                if errors:
                    raise AssertionError("Streamlit exception: " + "\n".join(errors))
                if await js(expression):
                    return
                await asyncio.sleep(0.1)
            raise AssertionError("Timed out: " + expression + "\n" +
                                 str(await js("document.body.innerText"))[:6000])

        async def settled():
            await until('!document.querySelector("[data-testid=stStatusWidgetRunningIcon]") && '
                        '!document.querySelector("[data-stale=true]")')

        async def click(key):
            selector = json.dumps(".st-key-" + key + " button")
            await until("Boolean(document.querySelector(" + selector + "))")
            await js("document.querySelector(" + selector + ").click()")

        async def input_value(key, value):
            selector = json.dumps(".st-key-" + key + " input")
            await until("Boolean(document.querySelector(" + selector + "))")
            await js("(() => {const e=document.querySelector(" + selector + ");"
                     'const setter=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,"value").set;'
                     "setter.call(e," + json.dumps(value) + ");"
                     'e.dispatchEvent(new Event("input",{bubbles:true}));'
                     'e.dispatchEvent(new Event("change",{bubbles:true}));e.blur();})()')

        async def login(email):
            await call("Page.navigate", {"url": web_url + "/?view=login"})
            await input_value("login_email", email)
            await input_value("login_password", password)
            await click("account_login_submit")
            await until('Boolean(document.querySelector(".st-key-logout button"))')
            await settled()

        async def open_delete_dialog():
            await click("nav_mine")
            await until('new URL(location.href).searchParams.get("view")==="mine"')
            await settled()
            await click("manage_delete")
            await until('Boolean(document.querySelector(".st-key-confirm_delete button"))')
            await settled()

        try:
            await call("Page.enable")
            await call("Network.enable")
            await call("Emulation.setDeviceMetricsOverride", {
                "width": 1440, "height": 1000, "deviceScaleFactor": 1, "mobile": False,
            })
            await login(USER)
            await open_delete_dialog()
            before = len(reruns)
            await click("confirm_delete")
            await until('document.body.innerText.includes("Tin đăng đã được xóa.")')
            await settled()
            assert any(reruns[before:]), "Confirmation did not send a dialog fragment rerun"
            assert [item["id"] for item in storage.load_properties()] == [2], "Valid deletion failed"
            print("PASS valid owner deletes through a real dialog fragment rerun", flush=True)
            await click("logout")
            await until('Boolean(document.querySelector(".st-key-landing_login button"))')
            await settled()

            await login(DISABLED_USER)
            await open_delete_dialog()
            # Change only the isolated account database while the modal stays open.
            store.set_user_status(DISABLED_USER, False, "Browser security fixture", actor="fixture")
            before = len(reruns)
            await click("confirm_delete")
            await until('Boolean(document.querySelector(".st-key-login_email input")) && '
                        '!document.querySelector(".st-key-logout button")')
            await settled()
            assert any(reruns[before:]), "Revoked confirmation did not send a fragment rerun"
            assert [item["id"] for item in storage.load_properties()] == [2], "Disabled account deleted its listing"
            assert not await js('Boolean(document.querySelector(".st-key-confirm_delete button"))')
            print("PASS disabling an account with its modal open blocks deletion and clears login", flush=True)
        except BaseException:
            try:
                screenshot = await call("Page.captureScreenshot", {"format": "png"})
                (artifacts / "failure.png").write_bytes(base64.b64decode(screenshot["data"]))
            except Exception:
                pass
            raise
        finally:
            await call("Browser.close")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chrome", help="Chrome/Chromium executable")
    parser.add_argument("--artifacts", type=Path, default=ROOT / ".ui-review" / "delete-security")
    args = parser.parse_args()
    browser_binary = chrome_binary(args.chrome)
    artifacts = args.artifacts.resolve()
    artifacts.mkdir(parents=True, exist_ok=True)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    originals = {path: hashlib.sha256(path.read_bytes()).digest()
                 for path in (ROOT / name for name in (
                     "properties.json", "users.json", "messages.json", "forum.json", "accounts.sqlite3",
                 )) if path.exists()}
    api_port, web_port, debug_port = free_ports(3)
    web_url = f"http://127.0.0.1:{web_port}"
    debug_url = f"http://127.0.0.1:{debug_port}/json"
    children = []
    with tempfile.TemporaryDirectory(prefix="homenest-delete-browser-") as directory, ExitStack() as stack:
        fixture = Path(directory)
        os.environ["HOMENEST_DATA_DIR"] = str(fixture)
        os.environ["AUTH_JWT_SECRET"] = secrets.token_urlsafe(48)
        os.environ["VALUATION_API_URL"] = f"http://127.0.0.1:{api_port}"
        sys.path.insert(0, str(ROOT))
        from homenest.auth.auth_store import AccountStore
        from homenest.data import storage

        password = secrets.token_urlsafe(24)
        store = AccountStore(fixture / "accounts.sqlite3")
        for email in (USER, DISABLED_USER):
            store.create_account(email, "Browser fixture member", password, "User")
        records = storage.default_properties()[:2]
        for record, email in zip(records, (USER, DISABLED_USER)):
            record["user_id"] = email
        storage.save_properties(records)
        storage.save_users({})
        storage.save_messages([])
        storage.save_forum_posts([])
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        def launch(name, command):
            log = stack.enter_context((artifacts / (name + ".log")).open("w", encoding="utf-8"))
            process = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                       creationflags=flags)
            children.append(process)
            return process

        try:
            backend = launch("api", [sys.executable, "-m", "uvicorn", "api:app", "--host",
                                     "127.0.0.1", "--port", str(api_port)])
            ready(f"http://127.0.0.1:{api_port}/health", backend)
            frontend = launch("web", [sys.executable, "-m", "streamlit", "run", "web.py",
                                      "--server.address", "127.0.0.1", "--server.port", str(web_port),
                                      "--server.headless", "true", "--server.fileWatcherType", "none",
                                      "--server.runOnSave", "false"])
            ready(web_url + "/_stcore/health", frontend)
            browser = launch("chrome", [browser_binary, "--headless=new", "--disable-gpu",
                                        "--disable-software-rasterizer", "--no-sandbox",
                                        "--no-first-run", "--no-default-browser-check",
                                        "--remote-debugging-address=127.0.0.1",
                                        "--remote-debugging-port=" + str(debug_port),
                                        "--user-data-dir=" + str(fixture / "chrome"), "about:blank"])
            ready(debug_url, browser)
            asyncio.run(review(web_url, debug_url, password, store, storage, artifacts))
        finally:
            for child in reversed(children):
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait(timeout=5)
            for path, original in originals.items():
                assert path.exists() and hashlib.sha256(path.read_bytes()).digest() == original, (
                    "Project data changed: " + path.name)
            print("PASS fixture processes stopped; project JSON/SQLite hashes unchanged", flush=True)


if __name__ == "__main__":
    main()
