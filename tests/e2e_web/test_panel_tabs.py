"""The side panel's tabs: files and shells of their own, side by side, and the same ones after a reload."""

from __future__ import annotations

import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from .conftest import ENABLED

pytestmark = pytest.mark.skipif(not ENABLED, reason="set WRIGHT_E2E_WEB=1 to run browser end-to-end tests")


def _names(page) -> list[str]:
    return page.locator(".panel-tab-label").all_inner_texts()


def _add(page, name: str) -> None:
    page.get_by_role("button", name="Open in a tab").click()
    page.get_by_role("menuitem", name=name).click()


@pytest.mark.skipif(sys.platform == "win32", reason="the console's shells need a Unix terminal")
def test_files_and_shells_get_tabs_that_survive_a_reload(stack, console):
    page = console.page
    console.new_task()
    stack.script([{"content": "Hello.", "finish_reason": "stop"}])
    console.send("say hello")
    _add(page, "Files")
    source = page.locator('[role="treeitem"]', has_text="src").first
    if source.get_attribute("aria-expanded") != "true":
        source.click()
    calc = page.locator('.files-tree [role="treeitem"]', has_text="calc.py").first
    calc.click()
    page.get_by_role("tab", name="calc.py").wait_for()
    calc.dblclick()
    page.get_by_role("tabpanel", name="calc.py").wait_for()
    assert _names(page) == ["Overview", "Files", "calc.py"]

    _add(page, "Terminal")
    shell = page.locator('[role="tab"][data-tab^="shell:"]')
    shell.wait_for()
    # The cursor is in the shell at once: what is typed runs there.
    page.locator(".xterm-helper-textarea:focus").wait_for(state="attached")
    page.keyboard.type("echo typed > from-shell.txt\n")
    made = stack.workspace / "from-shell.txt"
    for _ in range(60):
        if made.exists():
            break
        page.wait_for_timeout(250)
    assert made.read_text().strip() == "typed"

    # Dragged to the lower edge, the shell gets a group of its own under the rest.
    name = shell.locator(".panel-tab-label").inner_text()
    page.get_by_role("tab", name="calc.py").click()
    page.locator(".xterm").evaluate("(screen) => { screen.dataset.before = 'yes'; }")
    box = page.locator(".inspector-panes").bounding_box()
    shell.drag_to(page.locator(".inspector-panes"), target_position={"x": box["width"] / 2, "y": box["height"] - 20})
    upper = page.get_by_role("tabpanel", name="calc.py").bounding_box()
    lower = page.get_by_role("tabpanel", name=name).bounding_box()
    assert upper["height"] > 100 and lower["height"] > 100
    assert upper["y"] + upper["height"] <= lower["y"]
    # Dragged among the others, a tab changes places with them; the overview stays first.
    page.get_by_role("tab", name="calc.py").drag_to(page.get_by_role("tab", name="Files"), target_position={"x": 8, "y": 10})
    assert _names(page) == ["Overview", "calc.py", "Files", name]
    # The shell's screen was moved, not drawn anew.
    assert page.locator(".xterm").get_attribute("data-before") == "yes"

    before = _names(page)
    page.reload()
    page.get_by_role("tabpanel", name="calc.py").wait_for()
    shell.wait_for()
    assert _names(page) == before
    shell.click(button="middle")
    shell.wait_for(state="detached")
    assert _names(page) == ["Overview", "calc.py", "Files"]
    assert page.locator(".panel-split").count() == 0


class _Site(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(302 if self.path == "/away" else 200)
        self.send_header("Location", "https://example.com/")
        self.send_header("Content-Type", "text/html")
        if self.path == "/closed":
            self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(b"<button onclick=\"this.textContent='clicked'\">Press me</button>")

    def log_message(self, *args):
        pass


def test_a_local_page_opens_beside_the_conversation(stack, console):
    page = console.page
    site = HTTPServer(("127.0.0.1", 0), _Site)
    threading.Thread(target=site.serve_forever, daemon=True).start()
    address = f"localhost:{site.server_port}"
    try:
        console.new_task()
        stack.script([{"content": f"It runs at http://{address}/ now.", "finish_reason": "stop"}])
        console.send("start it")
        page.locator(".timeline").get_by_role("link", name=address).click()
        button = page.frame_locator(".page-frame").get_by_role("button")
        button.click()
        assert button.inner_text() == "clicked"
        # Another tab and back: the page is still the same one.
        page.get_by_role("tab", name="Overview").click()
        page.get_by_role("tab", name=address).click()
        assert button.inner_text() == "clicked"

        field = page.get_by_role("textbox", name="Address on this machine")
        field.fill(f"{address}/closed")
        field.press("Enter")
        # It lets no other page show it, but the person asked to see it here.
        button.wait_for()
        assert _names(page) == ["Overview", f"{address}/closed"]
        field.fill(f"{address}/away")
        field.press("Enter")
        page.get_by_text("leads to a page that is not on this machine").wait_for()
    finally:
        site.shutdown()
        site.server_close()
