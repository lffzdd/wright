"""The header's uncommitted count follows the files, and agrees with the Changes card and panel."""

from __future__ import annotations

import re
import subprocess

import pytest

from .conftest import ENABLED, tool_call

pytestmark = pytest.mark.skipif(not ENABLED, reason="set WRIGHT_E2E_WEB=1 to run browser end-to-end tests")


def _shown(page) -> tuple[str, str]:
    header, tab = page.locator(".branch-pill .dirty"), page.locator('[data-count="changes"]')
    # Read at once: the count goes away between two questions about it.
    return "".join(header.all_inner_texts()), re.sub(r"\D", "", "".join(tab.all_inner_texts()))


def _wait_for(page, header: str, tab: str) -> None:
    for _ in range(40):
        if _shown(page) == (header, tab):
            return
        page.wait_for_timeout(250)
    assert _shown(page) == (header, tab)


def test_the_uncommitted_count_follows_tools_commits_and_focus(stack, console):
    page = console.page
    for key, value in (("user.name", "e2e"), ("user.email", "e2e@test")):
        subprocess.run(["git", "config", key, value], cwd=stack.workspace, check=True)
    asked: list[str] = []
    page.on("request", lambda request: asked.append(request.url) if "/git" in request.url else None)
    console.new_task()
    stack.script([
        {"content": "Writing.", "tool_calls": [
            tool_call(f"w{index}", "write", {"file": f"made{index}.txt", "content": "new\n"}) for index in range(3)
        ]},
        {"content": "All written.", "finish_reason": "stop", "hold": "after-writes"},
    ])
    console.send("write three files", wait_ms=0)
    for index in range(3):
        card = page.locator(".approval-card", has_text=f"made{index}.txt")
        card.locator("button.primary").click()
        card.wait_for(state="detached")
    # The turn is still running; the number already counts what its tools wrote.
    assert page.get_by_role("button", name="Stop", exact=False).first.is_visible()
    _wait_for(page, "3 uncommitted", "3")
    stack.release("after-writes")
    page.wait_for_timeout(2500)
    assert _shown(page) == ("3 uncommitted", "3")
    # One read on opening, and at most one per second of work: never one per event.
    assert len([url for url in asked if "/sessions/" in url]) <= 8, asked

    page.locator('[data-panel="changes"]').click()
    page.get_by_role("button", name="Stage all").click()
    page.get_by_role("textbox", name="Commit message").fill("Add files")
    page.get_by_role("button", name="Commit", exact=False).last.click()
    page.get_by_role("alertdialog").get_by_role("button").last.click()
    _wait_for(page, "", "")

    (stack.workspace / "elsewhere.txt").write_text("edited in another program\n")
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    _wait_for(page, "1 uncommitted", "1")
    page.get_by_text("elsewhere.txt").first.wait_for()  # the open list follows the number
