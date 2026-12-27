"""The user points at a part of a page of theirs, and the agent gets what it is, a picture and the note."""

from __future__ import annotations

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler

import pytest

from wright.core.loopback import ThreadingLoopbackHTTPServer

from .conftest import ENABLED

pytestmark = pytest.mark.skipif(not ENABLED, reason="set WRIGHT_E2E_WEB=1 to run browser end-to-end tests")

# The policy forbids what a page added from outside could need: other scripts, inline styles, data pictures.
_POLICY = "default-src 'self'; script-src 'nonce-own'; frame-ancestors 'none'"
_PAGE = """<!doctype html><title>Shop</title><link rel=stylesheet href=/style.css>
<header>Shop</header><button id=save class=main>Save</button>
<ul><li>one</li><li>two</li><li>three</li></ul><p id=got></p><div class=tall></div><a href="%s/next">next</a>
<script nonce=own>
fetch("%s/items").then((r) => r.text()).then((t) => { document.getElementById("got").textContent = t; });
document.getElementById("save").onclick = (e) => { e.target.textContent = "Saved"; };
</script>"""
_STYLE = """body { margin: 0; background: rgb(250, 240, 200); } header { position: sticky; top: 0; height: 40px; }
#save { width: 120px; height: 40px; margin: 60px; border: 0; background: rgb(10, 120, 60); color: white; }
li { height: 24px; } .tall { height: 2000px; }"""


class _Site(ThreadingLoopbackHTTPServer):
    other = page_origin = ""


class _Handler(BaseHTTPRequestHandler):
    server: _Site

    def do_GET(self):
        self.send_response(200)
        if self.path == "/items":
            self.send_header("Access-Control-Allow-Origin", self.server.page_origin)
        else:
            self.send_header("Content-Security-Policy", f"{_POLICY}; connect-src 'self' {self.server.other}")
        self.send_header("Content-Type", "text/css" if self.path == "/style.css" else "text/html")
        self.end_headers()
        page = _PAGE % (self.server.other, self.server.other)
        self.wfile.write({"/items": "3 items", "/style.css": _STYLE, "/next": "<p>the next one"}.get(self.path, page).encode())

    def log_message(self, *args):
        pass


@pytest.fixture
def address():
    """A page of one server that asks another one, which lets only that page read its answer."""
    site, api = (_Site(("127.0.0.1", 0), _Handler) for _ in range(2))
    site.other = f"http://localhost:{api.server_port}"
    api.page_origin = f"http://localhost:{site.server_port}"
    for server in (site, api):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"localhost:{site.server_port}"
    for server in (site, api):
        server.shutdown()
        server.server_close()


def _asked(stack) -> dict:
    """The message with the user's marks as the model got it."""
    lines = (stack.root / "requests.jsonl").read_text().splitlines()
    messages = [message for line in lines for message in json.loads(line).get("messages", ()) if message["role"] == "user"]
    return next(message for message in reversed(messages) if isinstance(message["content"], list))


def _colours(page, picture: str) -> list[list[int]]:
    """The middle and a corner of a picture."""
    blank = page.context.new_page()  # the console's own policy forbids to fetch one
    found = blank.evaluate("""async (url) => {
        const image = await createImageBitmap(await (await fetch(url)).blob());
        const canvas = new OffscreenCanvas(image.width, image.height).getContext("2d");
        canvas.drawImage(image, 0, 0);
        const at = (x, y) => [...canvas.getImageData(x, y, 1, 1).data].slice(0, 3);
        return [at(image.width / 2 - image.width / 8, image.height / 2 - image.height / 14), at(3, image.height - 3)];
    }""", picture)
    blank.close()
    return found


def test_parts_of_a_page_go_to_the_agent_with_a_note(stack, console, address):
    page = console.page
    console.new_task()
    stack.script([{"content": f"It runs at http://{address}/ now.", "finish_reason": "stop"}])
    console.send("start it")
    page.locator(".timeline").get_by_role("link", name=address).click()
    frame = page.frame_locator(".page-frame")
    # The other server lets only the page's own address read its answer, and still does.
    frame.get_by_text("3 items").wait_for()
    pick = page.get_by_role("button", name="Point at something on the page")
    page.set_default_timeout(8_000)
    note = page.get_by_role("textbox", name="Note about this part of the page")

    pick.click()
    frame.locator("wright-picker").wait_for(state="attached")
    save = frame.locator("#save")
    save.click(force=True)
    assert note.evaluate("(node) => node === document.activeElement")
    assert save.inner_text() == "Save"  # the page did not get the click
    page.keyboard.type("make it blue")
    page.keyboard.press("Enter")
    chips = page.locator(".composer .mark-chip")
    chips.get_by_text("make it blue").wait_for()

    # An area, after the page was scrolled with the wheel.
    box = frame.locator("li").nth(1).bounding_box()
    page.mouse.move(box["x"] + 100, box["y"])
    page.mouse.wheel(0, 100)
    page.wait_for_timeout(300)
    moved = frame.locator("li").nth(1).bounding_box()
    assert moved["y"] == box["y"] - 100
    page.mouse.move(moved["x"] - 10, moved["y"] - 2)
    page.mouse.down()
    page.mouse.move(moved["x"] + 50, moved["y"] + 20)
    page.mouse.move(moved["x"] + 200, moved["y"] + 49)
    page.mouse.up()
    note.wait_for()
    page.keyboard.type("more room")
    page.keyboard.press("Enter")
    chips.nth(1).wait_for()
    assert chips.locator("img").count() == 2

    stack.script([{"content": "Done.", "finish_reason": "stop"}])
    console.send("please")
    content = _asked(stack)["content"]
    text = next(part["text"] for part in content if part["type"] == "text")
    assert f"points at this part of the page http://{address}/, shown in attached picture 1:" in text
    assert '<button id="save" class="main">' in text and "The user says about it: make it blue" in text
    area = text.split("shown in attached picture 2:")[1]
    assert 'text: "two"' in area and 'text: "three"' in area and 'text: "one"' not in area
    pictures = [part["image_url"]["url"] for part in content if part["type"] == "image_url"]
    assert len(pictures) == 2 and base64.b64decode(pictures[0].split(",")[1]).startswith(b"\x89PNG")
    assert _colours(page, pictures[0]) == [[10, 120, 60], [250, 240, 200]]

    # Sent, so the page is the page again.
    assert pick.get_attribute("aria-pressed") == "false"
    page.locator(".sent-mark").first.wait_for()
    save.click()
    assert save.inner_text() == "Saved"
    # A link to another server opens in the same tab, and can be pointed at too.
    frame.get_by_role("link", name="next").click()
    frame.get_by_text("the next one").wait_for()
    pick.click()
    frame.locator("wright-picker").wait_for(state="attached")
    frame.get_by_text("the next one").click(force=True)
    note.wait_for()
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    assert note.count() == 0
