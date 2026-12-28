"""The process that holds the browser. Started by ``engine.py``; imports nothing from Wright.

    WRIGHT_BROWSER_WAY=<port of the proxy, or ws:// address of the user's browser> python -I worker.py

Reads one JSON request per line on standard input and answers each with one
JSON line. It ends, and the browser with it, when standard input closes. A page
can block the browser for good (an endless script), so the owner may also kill
this process at any time.

The user's own browser is reached through ``user_browser.py``, which holds back
what they have not allowed. Its settings and its other tabs are left alone.

The browser of our own gets no other way out than the proxy: loopback addresses are not
exempt, and WebRTC, which would send UDP past any proxy, may only use it too.
"""

import base64
import json
import os
import re
import sys
from collections import deque
from urllib.parse import urlsplit

from playwright.sync_api import Error, TimeoutError, sync_playwright

LAUNCH_ARGUMENTS = [
    "--webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--disable-quic",
    "--disable-background-networking",
    "--disable-component-update",
    "--no-default-browser-check",
]
# The browser already on this computer first, then the one ``playwright install chromium`` adds.
CHANNELS = ("chrome", "msedge", None)
KEPT = 300
PAGE_CHARACTERS = 24_000
FULL_PAGE_PIXELS = 6_000
LOAD_MS, SETTLE_MS, ACTION_MS, NEW_TAB_MS = 20_000, 2_000, 5_000, 500


class Failure(Exception):
    """An answer for the model, not a fault of this process."""


class Browser:
    def __init__(self, playwright, way):
        self._chromium = playwright.chromium
        self._users = way if way.startswith("ws://") else ""
        self._proxy = {"server": f"http://127.0.0.1:{way}", "bypass": "<-loopback>"}
        self._browser = None
        self._link = None
        self._context = None
        self._page = None
        self._text = ""
        self.console = deque(maxlen=KEPT)
        self.network = deque(maxlen=KEPT)
        self.news = []
        self.hosts = set()

    # Starting --------------------------------------------------------------

    def _launch(self):
        problems = []
        for channel in CHANNELS:
            try:
                return self._chromium.launch(
                    channel=channel, headless=True, proxy=self._proxy, args=LAUNCH_ARGUMENTS, timeout=60_000,
                )
            except Error as error:
                problems.append(error.message)
        missing = all("is not found" in problem or "Executable doesn't exist" in problem for problem in problems)
        raise Failure("NO_BROWSER" if missing else "The browser did not start: " + problems[0][:1_000])

    def _start(self, width, height, any_certificate):
        if self._users:
            # Without Playwright's own ideas of color scheme and downloads: it is the user's browser.
            self._browser = self._chromium.connect_over_cdp(self._users, no_defaults=True)
            self._link = self._browser.new_browser_cdp_session()
            self._context = self._browser.contexts[0]
        else:
            if self._browser is None:
                self._browser = self._launch()
            self._context = self._browser.new_context(
                viewport={"width": width, "height": height}, accept_downloads=False, ignore_https_errors=any_certificate,
            )
        self._context.set_default_timeout(ACTION_MS)
        self._context.on("page", self._watch)
        # On the context: a new tab asks for its page before anyone can listen to it.
        self._context.on("request", self._requested)
        self._context.on("response", self._answered)
        self._context.on("requestfailed", self._failed)
        self._page = self._context.new_page()

    def reset(self):
        """Forget every page and what they stored. The next one starts in an empty browser."""
        context, self._context, self._page = self._context, None, None
        if context is not None:
            context.close()
        return {}

    def front(self):
        return self._page.url if self._page is not None else ""

    def _watch(self, page):
        if self._page is not None:
            self.news.append("The page opened a new tab; you are looking at it now.")
        self._page = page
        page.on("console", lambda message: self._console(message.type, message.text, message.location))
        page.on("pageerror", lambda error: self._console("error", f"Uncaught {error}", {}))
        page.on("dialog", self._dialog)
        page.on("crash", lambda _page: self.news.append("The page crashed."))
        page.on("close", self._closed)

    def _closed(self, page):
        if page is self._page and self._context is not None:
            rest = [other for other in self._context.pages if other is not page]
            self._page = rest[-1] if rest else None

    # What the page did -----------------------------------------------------

    def _host(self, request=None):
        """The website that a line belongs to. In the user's browser, one website does not learn about another."""
        if not self._users:
            return ""
        try:
            address = request.url if request and request.is_navigation_request() else (request.frame if request else self._page).url
        except (AttributeError, Error):
            return None
        return (urlsplit(address).hostname or "").removeprefix("www.")

    def held_back(self):
        """Whether the page is of a website that the user has not allowed.

        Asked before anything is tried on the page: Playwright remembers a refusal, and would go on
        with it after the user has allowed the website.
        """
        return self._link is not None and self._page is not None and not self._link.send(
            "Wright.allowed", {"url": self._page.url})["allowed"]

    def _lines(self, kept):
        host = self._host()
        return [line for owner, line in kept if owner == host]

    def _console(self, kind, text, location):
        where = location.get("url", "")
        line = f"[{kind}] {text[:2_000]}" + (f" ({where}:{location.get('lineNumber', 0) + 1})" if where else "")
        self.console.append(line)
        if kind in {"error", "warning"} and not _asked_by_browser(where):
            self.news.append(line)

    def _requested(self, request):
        self.hosts.add(request.url.split("#")[0][:500])

    def _record(self, request, outcome, bad):
        line = f"{request.method} {request.url[:500]} -> {outcome}"
        self.network.append((self._host(request), line))
        if bad and not _asked_by_browser(request.url):
            self.news.append(line)

    def _answered(self, response):
        self._record(response.request, response.status, response.status >= 400)

    def _failed(self, request):
        reason = request.failure or "failed"
        # A page that moves on cancels what it was loading.
        self._record(request, reason, "ERR_ABORTED" not in reason)

    def _dialog(self, dialog):
        self.news.append(f"The page showed a {dialog.type} dialog, which was dismissed: {dialog.message[:500]}")
        dialog.dismiss()

    # Operations ------------------------------------------------------------

    def page(self):
        if self._page is None:
            raise Failure("No page is open. Open one with browser_open first.")
        return self._page

    def _element(self, ref):
        if not isinstance(ref, str) or not ref.replace("f", "").replace("e", "").isdigit():
            raise Failure("ref must be one that the page's text shows, such as e12")
        element = self.page().locator(f"aria-ref={ref}")
        if element.count() == 0:
            raise Failure(f"The page has no element {ref} now. Refs change with the page; take them from its latest text.")
        return element

    def _settle(self, pause=100):
        if self._page is None:
            return
        # What was just done may have opened another tab, which a busy machine reports late.
        before = self._page
        for _ in range(pause // 100):
            before.wait_for_timeout(100)
            if self._page is not before:
                break
        page = self._page
        if page is None:
            return
        try:
            page.wait_for_load_state("networkidle", timeout=SETTLE_MS)
        except TimeoutError:
            pass  # A page may keep loading for as long as it is open.
        if page.url.startswith("chrome-error:") and len(self._context.pages) > 1:
            page.close()
            self.news.append("The new tab could not be opened, so it was closed; you are looking at the page before it.")

    def open(self, url, width=None, height=None, any_certificate=False):
        if self._context is None:
            self._start(width, height, any_certificate)
        elif self._page is None:
            self._page = self._context.new_page()
        self.console.clear()
        self.network.clear()
        self.news.clear()
        if width and height:
            self.page().set_viewport_size({"width": width, "height": height})
        status = None
        try:
            response = self.page().goto(url, wait_until="load", timeout=LOAD_MS)
            status = response.status if response is not None else None
        except TimeoutError:
            self.news.append(f"The page had not finished loading after {LOAD_MS // 1000} seconds.")
        except Error as error:
            self._replace_tab()
            if "ERR_HTTP_RESPONSE_CODE_FAILURE" in error.message:
                # The failed load is recorded after the answer that caused it.
                outcomes = [line.rpartition(" -> ")[2] for _, line in self.network]
                answer = next((outcome for outcome in reversed(outcomes) if outcome.isdigit()), "400 or above")
                raise Failure(
                    f"The server answered {url} with status {answer} and no content, so there is no page to look at. "
                    "It does run: open a path that has a page, or send it requests from the shell.") from None
            raise Failure(f"Could not open {url}: {error.message.splitlines()[0]}") from None
        self._settle()
        return {"status": status, **self.view()}

    def _replace_tab(self):
        """A tab that failed to load still moves on to the browser's own page about it, which would stop the next load."""
        failed, self._page = self._page, None
        self._page = self._context.new_page()
        if failed is not None:
            failed.close()

    def act(self, action, ref=None, text=None, width=None, height=None):
        page = self.page()
        if action in {"click", "double_click", "fill", "select", "hover"} and not ref:
            raise Failure(f"{action} needs the ref of an element")
        if action in {"fill", "select", "press"} and text is None:
            raise Failure(f"{action} needs text")
        element = self._element(ref) if ref else None
        target = _described(self._text, ref) if element else ""
        if action == "click":
            element.click()
        elif action == "double_click":
            element.dblclick()
        elif action == "fill":
            element.fill(text)
        elif action == "select":
            element.select_option(text)
        elif action == "hover":
            element.hover()
        elif action == "press":
            element.press(text) if element else page.keyboard.press(text)
        elif action == "scroll":
            if element:
                element.scroll_into_view_if_needed()
            else:
                page.mouse.wheel(0, -600 if text == "up" else 600)
        elif action == "wait":
            if not text:
                raise Failure("wait needs the text to wait for")
            page.get_by_text(text).first.wait_for(timeout=LOAD_MS)
        elif action == "back":
            page.go_back(timeout=LOAD_MS)
        elif action == "reload":
            page.reload(timeout=LOAD_MS)
        elif action == "resize":
            if not width or not height:
                raise Failure("resize needs width and height")
            page.set_viewport_size({"width": width, "height": height})
        elif action in {"dark", "light"}:
            page.emulate_media(color_scheme=action)
        else:
            raise Failure(f"Unknown action {action}")
        self._settle(NEW_TAB_MS if action in {"click", "double_click", "press"} else 100)
        return {**self.view(), "target": target}

    def view(self, ref=None):
        page = self.page()
        if self.held_back():
            return {"url": page.url}
        text = self._element(ref).aria_snapshot(mode="ai") if ref else page.aria_snapshot(mode="ai")
        self._text = text
        return {"url": page.url, "title": page.title(), "page": text[:PAGE_CHARACTERS],
                "truncated": len(text) > PAGE_CHARACTERS, "size": page.viewport_size}

    def console_log(self):
        self.page()
        return {"lines": list(self.console)}

    def network_log(self):
        self.page()
        return {"lines": self._lines(self.network)}

    def evaluate(self, script):
        value = self.page().evaluate(script)
        self._settle()
        return {"value": value, "url": self.page().url}

    def screenshot(self, ref=None, full_page=False):
        page = self.page()
        cut = False
        if ref:
            data = self._element(ref).screenshot()
        elif full_page:
            size = page.evaluate("[document.documentElement.scrollWidth, document.documentElement.scrollHeight]")
            cut = size[1] > FULL_PAGE_PIXELS
            clip = {"x": 0, "y": 0, "width": max(1, min(size[0], 4_000)), "height": max(1, min(size[1], FULL_PAGE_PIXELS))}
            data = page.screenshot(full_page=True, clip=clip)
        else:
            data = page.screenshot()
        return {"image": base64.b64encode(data).decode(), "url": page.url, "cut": cut}


def _described(text, ref):
    """The element as the page's text names it, such as ``button "Add"``, for a reader who does not know its ref."""
    found = re.search(rf'- \'?(\w+)((?: "(?:[^"\\]|\\.)*")?)[^"\n]*\[ref={re.escape(ref)}\][^:\n]*(?::[ ]+(.+))?', text)
    if not found:
        return ""
    role, name, content = found.groups()
    if not name and content:
        name = f' "{content.strip()}"'
    return f"{role}{name}"[:80]


def main():
    answers = sys.stdout
    # Nothing else may write into the answers.
    sys.stdout = sys.stderr
    with sync_playwright() as playwright:
        browser = Browser(playwright, os.environ["WRIGHT_BROWSER_WAY"])
        operations = {
            "open": browser.open, "reset": browser.reset, "act": browser.act, "view": browser.view, "console": browser.console_log,
            "network": browser.network_log, "evaluate": browser.evaluate, "screenshot": browser.screenshot,
        }
        for line in sys.stdin:
            request = json.loads(line)
            try:
                if request["operation"] not in {"open", "view"} and browser.held_back():
                    raise Failure("The user has not allowed the website of the page in front")
                answer = {"ok": operations[request["operation"]](**request["arguments"])}
            except Failure as error:
                answer = {"error": str(error)}
            except TimeoutError as error:
                answer = {"error": "Timed out: " + _short(error.message)}
            except Error as error:
                answer = {"error": _short(error.message)}
            answer["front"] = browser.front()
            answer["news"] = browser.news[-40:]
            answer["requested"] = sorted(browser.hosts)[:KEPT]
            browser.news.clear()
            browser.hosts.clear()
            answers.write(json.dumps(answer) + "\n")
            answers.flush()


def _asked_by_browser(url):
    """Every browser asks for this icon by itself; a page without one has no problem."""
    return url.split("?")[0].endswith("/favicon.ico")


def _short(message):
    """Playwright's own words without the retries it logs."""
    head, _, log = message.partition("Call log:")
    reasons = [line.strip(" -") for line in log.splitlines() if "intercepts pointer" in line or "not visible" in line
               or "not enabled" in line or "outside of the viewport" in line]
    return " ".join([head.strip()[:1_500], *dict.fromkeys(reasons[:3])])


if __name__ == "__main__":
    main()
