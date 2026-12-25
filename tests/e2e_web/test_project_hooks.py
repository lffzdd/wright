"""Hooks a repository brings along are asked about on the page and then guard the very next turn."""

from __future__ import annotations

import json
import os
import sys

import pytest

from .conftest import ENABLED, tool_call

pytestmark = pytest.mark.skipif(not ENABLED, reason="set WRIGHT_E2E_WEB=1 to run browser end-to-end tests")


@pytest.mark.skipif(sys.platform == "win32", reason="runs POSIX shell hooks")
def test_the_page_asks_once_and_the_approved_hooks_run(stack, console):
    page = console.page
    settings = stack.workspace / ".claude" / "settings.json"
    settings.parent.mkdir(exist_ok=True)

    def bring(command: str) -> None:
        settings.write_text(json.dumps({"hooks": {"PreToolUse": [
            {"matcher": "Write", "hooks": [{"type": "command", "command": command}]},
        ]}}))

    bring("echo ask the owner first >&2; exit 2")
    bar = page.get_by_role("group", name="This project brings hooks along", exact=False)
    page.reload()
    console.new_task()
    bar.wait_for()
    assert "PreToolUse (Write): echo ask the owner first" in bar.inner_text()
    if shot := os.environ.get("WRIGHT_E2E_SHOTS"):
        page.screenshot(path=f"{shot}/hooks-bar.png")
    bar.get_by_role("button", name="Run them").click()
    bar.wait_for(state="detached")
    stack.script([
        {"content": "", "tool_calls": [tool_call("w1", "write", {"file": "made.txt", "content": "new\n"})]},
        {"content": "The owner has to agree.", "finish_reason": "stop"},
    ])
    console.send("write a file")
    page.get_by_text("The owner has to agree.").first.wait_for()
    assert not (stack.workspace / "made.txt").exists()
    assert "ask the owner first" in (stack.root / "requests.jsonl").read_text()

    # The repository changed them: a new session asks again, and refusing keeps them off.
    bring("echo changed >&2; exit 2")
    page.reload()
    console.new_task()
    bar.wait_for()
    bar.get_by_role("button", name="Don't run").click()
    bar.wait_for(state="detached")
