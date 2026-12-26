"""The real browser against pages that misbehave. Needs Playwright and a browser: WRIGHT_BROWSER_INTEGRATION=1."""

import functools
import http.server
import os
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest

from wright.application.browser import session as browser_session
from wright.application.browser.session import BrowserSession
from wright.domain.gateway.browser import BrowserError
from wright.infrastructure.browser import FolderPages, PlaywrightEngine
from wright.infrastructure.runtime.egress_proxy import open_tcp_lease

pytestmark = pytest.mark.skipif(
    os.getenv("WRIGHT_BROWSER_INTEGRATION") != "1", reason="a real browser needs WRIGHT_BROWSER_INTEGRATION=1",
)


class Site:
    def __init__(self, html="<h1>other</h1>"):
        site = self
        self.html, self.hits = html, []

        class Page(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                site.hits.append(self.path)
                self.send_response(200 if self.path not in {"/missing", "/favicon.ico"} else 404)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                if self.path != "/missing":
                    self.wfile.write(site.html.encode())

            do_POST = do_GET

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def site():
    return Site()


@pytest.fixture
def open_page(site):
    browser = BrowserSession(PlaywrightEngine, lambda: frozenset({site.port}))

    def open_page(html=None, path="/"):
        site.html = html or site.html
        return browser.open(f"http://localhost:{site.port}{path}", width=1280, height=800, cancelled=lambda: False)

    def request(operation, **arguments):
        return browser.request(operation, arguments, cancelled=lambda: False)

    open_page.request, open_page.browser = request, browser
    yield open_page
    browser.close()


def ref(page, name):
    line = next(line for line in page["page"].splitlines() if name in line)
    return line.split("[ref=")[1].split("]")[0]


_seen: set[int] = set()


def processes():
    """Browser processes this test process started; other tests may run browsers of their own."""
    # Without ww, Linux cuts each line at 80 columns when nothing shows it.
    listing = subprocess.run(["ps", "axww", "-o", "pid=,ppid=,command="], capture_output=True, text=True, check=False).stdout
    rows = [(int(pid), int(parent), command) for pid, parent, command in (line.split(None, 2) for line in listing.splitlines() if len(line.split(None, 2)) == 3)]
    ours = {os.getpid()}
    while more := {pid for pid, parent, _ in rows if parent in ours} - ours:
        ours |= more
    found = {
        pid: command for pid, _, command in rows
        if ("browser/worker.py" in command or "playwright_chromiumdev_profile" in command) and "sh -c" not in command
    }
    # One that outlived its parent is no longer below this process.
    _seen.update(found.keys() & ours)
    return [command for pid, command in found.items() if pid in _seen]


def test_a_form_is_filled_and_errors_are_reported(open_page):
    page = open_page("""<label>Name <input></label><button onclick="alert('hi');console.error('boom');
        document.body.append('Hello ' + document.querySelector('input').value)">Greet</button>
        <script>fetch('/missing')</script>""")
    assert page["status"] == 200 and any("/missing -> 404" in line for line in page["news"])
    assert not any("favicon" in line for line in page["news"])
    page = open_page.request("act", action="fill", ref=ref(page, "textbox"), text="Ann")
    assert page["target"] == 'textbox "Name"'
    page = open_page.request("act", action="click", ref=ref(page, "button"))
    assert "Hello Ann" in page["page"] and page["target"] == 'button "Greet"'
    assert any("boom" in line for line in page["news"]) and any("alert dialog" in line for line in page["news"])
    with pytest.raises(BrowserError, match="no element e999"):
        open_page.request("act", action="click", ref="e999")
    assert open_page.request("act", action="resize", width=390, height=844)["size"] == {"width": 390, "height": 844}
    assert open_page.request("evaluate", script="innerWidth")["value"] == 390
    assert len(open_page.request("screenshot")["image"]) > 100


def test_an_empty_error_answer_is_not_taken_for_a_server_that_is_down(open_page):
    with pytest.raises(BrowserError, match="status 404 and no content"):
        open_page(path="/missing")
    # The browser is still showing its own page about that when the next one is opened.
    for _ in range(5):
        assert open_page("<h1>back</h1>")["status"] == 200
        with pytest.raises(BrowserError):
            open_page(path="/missing")


def test_nothing_leaves_but_to_the_served_port(open_page):
    other = Site()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.bind(("127.0.0.1", 0))
        udp.settimeout(1.5)
        page = open_page(f"""<a href="https://out.example/tab" target=_blank>away</a><script>
            fetch('http://127.0.0.1:{other.port}/read'); navigator.sendBeacon('http://localhost:{other.port}/send', 'x');
            fetch('https://out.example/leak'); new WebSocket('ws://out.example/socket');
            const peer = new RTCPeerConnection({{iceServers: [{{urls: 'stun:127.0.0.1:{udp.getsockname()[1]}'}}]}});
            peer.createDataChannel('x'); peer.createOffer().then(offer => peer.setLocalDescription(offer));
            new Worker(URL.createObjectURL(new Blob(["fetch('http://127.0.0.1:{other.port}/worker')"])));
        </script>""")
        with pytest.raises(TimeoutError):
            udp.recv(100)
    assert other.hits == []
    assert {f"127.0.0.1:{other.port}", f"localhost:{other.port}", "out.example:443"} <= set(page["blocked"])
    after = open_page.request("act", action="click", ref=ref(page, "away"))
    assert after["url"].startswith("http://localhost") and "out.example:443" in after["blocked"]
    assert any("new tab" in line for line in after["news"])


def test_a_page_that_never_ends_costs_only_the_browser(open_page, monkeypatch):
    open_page()
    assert processes()
    monkeypatch.setattr(browser_session, "_SECONDS", 2)
    with pytest.raises(BrowserError, match="did not answer"):
        open_page.request("evaluate", script="while (true) {}")
    deadline = time.monotonic() + 5
    while processes() and time.monotonic() < deadline:
        time.sleep(0.1)
    assert processes() == []
    with pytest.raises(BrowserError, match="No page is open"):
        open_page.request("view")
    assert open_page()["status"] == 200


def test_a_website_is_apart_from_this_computer(site):
    """Two websites, played by one local server that the proxy finds behind public addresses."""
    local = Site("<h1>local</h1>")
    names = {"one.example": "93.184.215.14", "cdn.example": "93.184.215.15", "two.example": "93.184.215.16", "inside.example": "10.0.0.7"}

    def connect(address, port, timeout):
        if address not in {*names.values(), "127.0.0.1", "::1"}:
            raise OSError("The browser itself wanted this one; the test has no network")
        return socket.create_connection(("127.0.0.1", site.port if address in names.values() else port), timeout)

    def lease(decider, *, resolver, **options):
        def resolve(host, port):
            return [names[host]] if host in names else resolver(host, port)
        return open_tcp_lease(decider, resolver=resolve, connector=connect, **options)

    browser = BrowserSession(functools.partial(PlaywrightEngine, open_lease=lease), lambda: frozenset({local.port}))

    def open_url(url):
        return browser.open(url, width=1280, height=800, cancelled=lambda: False)

    def request(operation, **arguments):
        return browser.request(operation, arguments, cancelled=lambda: False)

    try:
        open_url(f"http://localhost:{local.port}/")
        request("evaluate", script="document.cookie = 'who=local'")
        local.hits.clear()
        site.html = f"""<form action="http://two.example/sent"><input name=q><button>Send</button></form><script>
            fetch('http://cdn.example/data', {{mode: 'no-cors'}}); fetch('http://localhost:{local.port}/peek', {{mode: 'no-cors'}});
            fetch('http://127.0.0.1:{local.port}/peek', {{mode: 'no-cors'}}); fetch('http://inside.example/peek', {{mode: 'no-cors'}});
        </script>"""
        page = open_url("http://one.example/start")
        assert page["status"] == 200 and "/data" in site.hits and local.hits == [] and site.hits.count("/peek") == 0
        assert {f"localhost:{local.port}", f"127.0.0.1:{local.port}", "inside.example:80"} == set(page["blocked"])

        request("act", action="fill", ref=ref(page, "textbox"), text="hello")
        moved = request("act", action="click", ref=ref(page, "button"))
        assert moved["url"] == "http://two.example/sent?q=hello" and "page" not in moved
        with pytest.raises(BrowserError, match="another website"):
            request("view")
        sent = site.hits.count("/sent?q=hello")
        shown = open_url(moved["url"])
        assert "button" in shown["page"] and site.hits.count("/sent?q=hello") == sent

        open_url(f"http://localhost:{local.port}/")
        assert request("evaluate", script="document.cookie")["value"] == ""
    finally:
        browser.close()


def test_files_open_without_a_server_and_an_svg_can_be_looked_at(tmp_path):
    (tmp_path / "chart.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="200"><rect width="300" height="200" fill="red"/><text x="9" y="50">Sales</text></svg>')
    (tmp_path / "app.js").write_text("document.body.append('ran ' + location.pathname)")
    (tmp_path / "page.html").write_text("<h1>Report</h1><img src='chart.svg' alt='chart'><script type='module' src='app.js'></script>")
    files = FolderPages(Path.read_bytes, lambda: tmp_path, lambda: str(tmp_path))
    browser = BrowserSession(PlaywrightEngine, frozenset, files=files)
    try:
        page = browser.open("page.html", width=1280, height=800, cancelled=lambda: False)
        assert "ran /page.html" in page["page"] and 'img "chart"' in page["page"] and page["news"] == []
        page = browser.open("chart.svg", width=1280, height=800, cancelled=lambda: False)
        assert page["status"] == 200 and 'img "chart.svg"' in page["page"] and page["title"] == "chart.svg"
        assert len(browser.request("screenshot", {}, cancelled=lambda: False)["image"]) > 500
    finally:
        browser.close()
