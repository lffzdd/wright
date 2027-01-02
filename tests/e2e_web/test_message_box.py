"""The box a message is written in, with the keys of a real browser."""

from __future__ import annotations

import pytest

from .conftest import ENABLED

pytestmark = pytest.mark.skipif(not ENABLED, reason="set WRIGHT_E2E_WEB=1 to run browser end-to-end tests")


def _keys(page, *keys: str) -> None:
    for key in keys:
        page.keyboard.press(key)


def test_what_is_named_is_one_piece_to_the_keys(stack, console):
    page = console.page
    console.new_task()
    box, chips = page.locator(".composer [role=textbox]").first, page.locator(".composer .mention-chip")
    box.click()
    page.keyboard.type("Look at @hello")
    page.get_by_role("option", name="hello.txt").wait_for()
    _keys(page, "Enter")
    chips.get_by_text("hello.txt").wait_for()
    # The space that came with it, then the name as a whole.
    _keys(page, "Backspace", "Backspace")
    chips.wait_for(state="detached")
    assert box.inner_text().strip() == "Look at"
    _keys(page, "ControlOrMeta+z")
    chips.wait_for()
    page.keyboard.press("End")
    page.keyboard.type(" please")

    stack.script([{"content": "Seen.", "finish_reason": "stop"}])
    _keys(page, "Enter")
    page.get_by_text("Seen.").wait_for()
    sent = page.locator(".user-msg .msg-body")
    assert " ".join(sent.inner_text().split()) == "Look at hello.txt please"
    # The conversation that was made has the cursor in its box.
    page.keyboard.type("more")
    assert box.inner_text() == "more"


def test_an_input_method_finishes_a_word_beside_a_name(console):
    page = console.page
    console.new_task()
    box = page.locator(".composer [role=textbox]").first
    box.fill("@[hello.txt]")
    page.keyboard.press("End")
    method = page.context.new_cdp_session(page)
    for typed in ("k", "kan", "kan kan"):
        method.send("Input.imeSetComposition", {"text": typed, "selectionStart": len(typed), "selectionEnd": len(typed)})
    method.send("Input.insertText", {"text": "看看"})
    page.locator(".composer .mention-chip").wait_for()
    assert box.inner_text().replace("\n", "") == "hello.txt看看"
