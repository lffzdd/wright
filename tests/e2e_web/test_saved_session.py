"""A saved session can be looked through without starting it; only changing something starts it."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from .conftest import ENABLED, tool_call

pytestmark = pytest.mark.skipif(not ENABLED, reason="set WRIGHT_E2E_WEB=1 to run browser end-to-end tests")

SHOTS = os.environ.get("WRIGHT_E2E_SHOTS")


def _shot(page, name: str) -> None:
    if SHOTS:
        page.wait_for_timeout(400)
        page.screenshot(path=str(Path(SHOTS) / f"{name}.png"))


def _row(console) -> dict:
    [row] = [item for item in console.sessions() if item["session_id"] == console.saved]
    return row


def test_looking_starts_nothing_and_asking_or_changing_does(stack, console):
    page = console.page
    page.set_default_timeout(12_000)
    console.new_task()
    stack.script([
        {"tool_calls": [tool_call("w1", "write", {"file": "made.txt", "content": "new\n"})]},
        {"content": "Written.", "finish_reason": "stop"},
    ])
    console.send("write a file", wait_ms=0)
    page.locator(".approval-card button.primary").click()
    page.get_by_text("Written.").first.wait_for()
    page.wait_for_timeout(1500)
    console.saved = max(console.sessions(), key=lambda item: item["talked_at"])["session_id"]

    def look() -> None:
        """Another Wright, in which the session is only saved."""
        stack.restart_web()
        page.goto("about:blank")
        page.goto(stack.url)
        page.locator(".session-row, [data-session-id]").filter(has_text="write a file").first.click()
        page.get_by_text("Written.").first.wait_for()

    def show(name: str) -> None:
        # Changes makes the panel wider, and a menu closes when its button moves away from it.
        page.wait_for_function("() => document.getAnimations().every((item) => item.playState !== 'running')")
        page.get_by_role("button", name="Open in a tab").click()
        page.get_by_role("menuitem", name=name).click()

    look()
    before = _row(console)
    assert not before["active"]
    [file] = (stack.root / "home").glob(f"projects/*/sessions/{console.saved}.json")
    content = file.read_bytes()

    page.locator(".context-ring").first.click()
    hero = page.locator("#inspector-panel-context .ctx-hero")
    hero.wait_for()
    page.locator(".context-ring").first.click()
    hero.wait_for(state="hidden")
    page.locator(".context-ring").first.click()
    hero.click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_text("The last request that was sent, with what came back").wait_for()
    _shot(page, "context")
    page.keyboard.press("Escape")

    show("Changes")
    page.locator("#inspector-panel-changes").get_by_text("made.txt").first.wait_for()
    _shot(page, "changes")
    show("Permissions")
    network = page.locator("#inspector-panel-permissions").get_by_role("switch", name="Network access")
    network.wait_for()
    _shot(page, "permissions")
    show("Side chat")
    page.locator(".aside-chat .aside-intro").wait_for()
    _shot(page, "side")
    page.wait_for_timeout(1000)
    assert _row(console) == before
    assert file.read_bytes() == content

    # Asking beside it starts the side chat, not the task it belongs to.
    stack.script([{"content": "It made a file.", "finish_reason": "stop"}])
    box = page.locator(".aside-chat").get_by_role("textbox")
    box.fill("What did it do?")
    box.press("Enter")
    page.locator(".aside-chat").get_by_text("It made a file.").wait_for()
    _shot(page, "side-asked")
    assert _row(console)["talked_at"] == before["talked_at"]

    show("Permissions")
    network.click()
    for _ in range(40):
        if _row(console)["active"]:
            break
        page.wait_for_timeout(250)
    assert _row(console)["active"]
    assert _row(console)["talked_at"] == before["talked_at"]
