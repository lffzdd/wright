"""The switch above the changes keeps its words apart from the buttons beside it."""

from __future__ import annotations

import pytest

from .conftest import ENABLED

pytestmark = pytest.mark.skipif(not ENABLED, reason="set WRIGHT_E2E_WEB=1 to run browser end-to-end tests")


def test_the_changes_switch_fits_the_panel_of_a_small_window(stack, console):
    page = console.page
    size = page.viewport_size
    page.set_viewport_size({"width": 1280, "height": 800})
    page.reload()  # the panel takes its width from the window it opens in
    page.wait_for_timeout(1000)
    (stack.workspace / "hello.txt").write_text("changed\n")
    try:
        console.new_task()
        stack.script([{"content": "Done here"}])
        console.send("say done")
        page.get_by_role("tab", name="Changes").click()
        page.locator(".changes-toolbar-actions button").nth(1).wait_for()
        room = page.evaluate("""() => {
          const track = document.querySelector(".changes-view-switch");
          return track.getBoundingClientRect().right - track.lastElementChild.getBoundingClientRect().right;
        }""")
        assert room >= 0
    finally:
        (stack.workspace / "hello.txt").write_text("hello from the workspace\n")
        page.set_viewport_size(size)
