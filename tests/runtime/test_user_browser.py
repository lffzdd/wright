"""Wright's extension in a real browser. Needs Playwright's own Chromium: WRIGHT_BROWSER_INTEGRATION=1.

Chrome itself takes no extension from the command line, so this uses Chromium.
"""

import http.server
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

from wright.application.browser.user_browser import UserBrowser
from wright.domain.gateway.browser import BrowserError
from wright.infrastructure.browser import ExtensionSetup, UserBrowserEngine
from wright.infrastructure.browser.extension_setup import connections

pytestmark = pytest.mark.skipif(
    os.getenv("WRIGHT_BROWSER_INTEGRATION") != "1", reason="a real browser needs WRIGHT_BROWSER_INTEGRATION=1",
)

PAGES = {
    "/": "<title>Shop</title><h1>Hello {name}</h1><a href='/orders'>Orders</a><a href='http://bank.test:{port}/'>Bank</a>"
         "<a href='/orders' target=_blank>New tab</a><label>Note <input id=n></label>"
         "<button onclick=\"document.title='Saved '+n.value\">Save</button>",
    "/orders": "<h1>Orders of {name}</h1><script>console.error('orders are late')</script>",
    "/framed": "<h1>Framed</h1><iframe src='http://bank.test:{port}/'></iframe>",
}


@pytest.fixture(scope="module")
def port():
    signed_in = set()

    class Page(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            name = re.search(r"who=(\w+)", self.headers.get("Cookie", ""))
            shop = self.headers["Host"].startswith("shop")
            self.send_response(302 if self.path == "/login" and shop else 200)
            if self.path == "/login":
                signed_in.add(self.headers["Host"])
                self.send_header("Set-Cookie", "who=Ada; HttpOnly; Path=/")
                self.send_header("Location", f"http://bank.test:{port}/login")
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            text = PAGES.get(self.path, "")
            self.wfile.write(text.replace("{name}", name[1] if name else "nobody").replace("{port}", str(port)).encode())

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
    port = server.server_port
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield port
    server.shutdown()
    assert len(signed_in) == 2


@pytest.fixture(scope="module")
def chromium(port, tmp_path_factory):
    """A browser of the user's, signed in at shop.test and bank.test, with the extension loaded."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        program = playwright.chromium.executable_path
    home = tmp_path_factory.mktemp("home")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("WRIGHT_HOME", str(home / ".wright"))
        profile = home / ("Library/Application Support/Chromium" if os.uname().sysname == "Darwin" else ".config/chromium")
        profile.mkdir(parents=True)
        setup = ExtensionSetup(home)
        assert setup.install().browsers == ("Chromium",)
        process = subprocess.Popen(
            [program, f"--user-data-dir={profile}", f"--load-extension={setup.folder}", "--no-first-run", "--headless=new",
             "--host-resolver-rules=MAP *.test 127.0.0.1", "--no-sandbox", "--use-mock-keychain", "--no-proxy-server",
             f"http://shop.test:{port}/login"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + 30
        while not connections() and time.monotonic() < deadline:
            time.sleep(0.1)
        assert connections(), "the extension did not connect"
        yield home
        process.terminate()
        process.wait(20)
        deadline = time.monotonic() + 10
        while list((Path(os.environ["WRIGHT_HOME"]) / "browser" / "connected").glob("*.json")) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert connections() == [], "the program between browser and Wright is still there"
    shutil.rmtree(home, ignore_errors=True)


@pytest.fixture
def rules():
    return {}


@pytest.fixture
def browser(chromium, rules, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(chromium / ".wright"))
    browser = UserBrowser(UserBrowserEngine, lambda site: rules.get(site, ""))
    yield browser
    browser.close()


def go(browser, url):
    return browser.open(url, size=None, cancelled=lambda: False)


def ask(browser, operation, **arguments):
    return browser.request(operation, arguments, cancelled=lambda: False)


def ref(page, name):
    return re.search(rf'"{name}".*?\[ref=(\w+)\]', page["page"])[1]


def test_the_agent_uses_a_website_as_the_user_is_signed_in(browser, port):
    page = go(browser, f"http://shop.test:{port}/")
    assert "Hello Ada" in page["page"]
    ask(browser, "act", action="fill", ref=ref(page, "Note"), text="two")
    assert ask(browser, "act", action="click", ref=ref(page, "Save"))["title"] == "Saved two"
    assert len(ask(browser, "screenshot")["image"]) > 1_000
    assert ask(browser, "evaluate", script="document.cookie")["value"] == ""
    page = ask(browser, "act", action="click", ref=ref(page, "New tab"))
    assert "Orders of Ada" in page["page"]
    go(browser, f"http://shop.test:{port}/orders")
    assert any("orders are late" in line for line in ask(browser, "console")["lines"])


def test_another_website_is_not_read_before_it_is_allowed(browser, port, rules):
    page = go(browser, f"http://shop.test:{port}/")
    led = ask(browser, "act", action="click", ref=ref(page, "Bank"))
    assert set(led) == {"url", "note"} and led["url"] == f"http://bank.test:{port}/"
    for operation, arguments in (("view", {}), ("screenshot", {}), ("evaluate", {"script": "document.body.innerHTML"}),
                                 ("network", {}), ("act", {"action": "press", "text": "Tab"})):
        with pytest.raises(BrowserError, match="not allowed"):
            ask(browser, operation, **arguments)
        # Without that check, the way to the browser itself is closed as well.
        try:
            answer = browser._engine.request(operation, arguments, timeout=20, cancelled=lambda: False)
        except BrowserError as error:
            answer = str(error)
        assert "Ada" not in str(answer) and "image" not in answer
    page = go(browser, f"http://bank.test:{port}/")
    assert "Hello Ada" in page.get("page", ""), page


def test_a_permission_taken_back_holds_at_once(browser, port, rules):
    rules["shop.test"] = "allow"
    go(browser, f"http://shop.test:{port}/")
    assert "Hello" in ask(browser, "view")["page"]
    del rules["shop.test"]
    with pytest.raises(BrowserError, match="not allowed"):
        ask(browser, "view")


def test_a_frame_of_another_website_is_left_out(browser, port):
    page = go(browser, f"http://shop.test:{port}/framed")
    assert "Framed" in page["page"] and "Ada" not in page["page"]
    assert page["hidden"] == ["bank.test"]
