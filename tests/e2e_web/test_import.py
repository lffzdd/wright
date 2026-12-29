"""Settings and a conversation of Claude Code, taken over in the browser and gone on with."""

from __future__ import annotations

import pytest

from tests.migration.homes import claude_home

from .conftest import ENABLED

pytestmark = pytest.mark.skipif(not ENABLED, reason="set WRIGHT_E2E_WEB=1 to run browser end-to-end tests")
expect = pytest.importorskip("playwright.sync_api").expect


def test_a_conversation_from_claude_code_goes_on_here(stack, console):
    person = stack.root / "person"
    claude_home(person, stack.workspace.resolve())
    stack.web.env["HOME"] = stack.web.env["USERPROFILE"] = str(person)
    stack.restart_web()
    page = console.page
    page.goto("about:blank")  # another hash alone would keep the old page
    page.goto(stack.url)
    # Before the project is known, what Claude Code keeps for it is not listed.
    expect(page.get_by_text(stack.workspace.name, exact=True).first).to_be_visible()
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("button", name="Choose what to import").click()
    preview = page.get_by_role("dialog", name="From Claude Code")
    preview.get_by_text("6 not imported").click()
    expect(preview.get_by_text("its folder no longer exists")).to_be_visible()
    preview.get_by_role("checkbox", name="Hooks").uncheck()
    preview.get_by_role("button", name="Import 11").click()
    expect(page.get_by_text("Imported 11 from Claude Code.")).to_be_visible()
    page.get_by_role("button", name="Close settings").click()

    page.get_by_text("Fix the cart total").first.click()
    timeline = page.locator("main")
    expect(timeline.get_by_text("Fixed: it adds up cents now.")).to_be_visible()
    expect(timeline.get_by_text("Imported from Claude Code")).to_be_visible()
    stack.script([{"content": "The tax is next.", "finish_reason": "stop"}])
    console.send("And the tax?", 500)
    expect(timeline.get_by_text("The tax is next.")).to_be_visible(timeout=20_000)
    sent = (stack.root / "requests.jsonl").read_text()
    assert "Why is the total of the cart wrong?" in sent and "Everything above happened in Claude Code" in sent
    assert "Leave it." not in sent, "the branch that was left"
