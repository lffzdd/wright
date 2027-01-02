"""A conversation that begins without choosing a folder."""

from __future__ import annotations

import pytest

from .conftest import ENABLED

pytestmark = pytest.mark.skipif(not ENABLED, reason="set WRIGHT_E2E_WEB=1 to run browser end-to-end tests")
expect = pytest.importorskip("playwright.sync_api").expect


def test_talking_without_a_folder_and_going_back_to_one(console, page, stack):
    stack.script([{"content": "Lisbon is lovely in May.", "finish_reason": "stop"}])
    box = page.locator(".composer [role=textbox]")
    box.fill("Where should I go in May?")
    folder = page.get_by_role("button", name="Folder to work in")
    folder.click()
    page.get_by_role("menuitemradio", name="No folder").click()

    expect(folder).to_have_text("No folder")
    expect(box).to_have_text("Where should I go in May?")
    box.press("Enter")

    expect(page.locator("main").first).to_contain_text("Lisbon is lovely in May.")
    asked = next(item for item in page.request.get(stack.base + "api/v1/sessions?all_projects=true").json() if "May" in str(item.get("user_goal")))
    assert asked["project_root"].endswith("/chat")
    # Choosing none is remembered like any other folder, and the project is one click away.
    page.get_by_role("button", name="New session").first.click()
    expect(folder).to_have_text("No folder")
    folder.click()
    page.get_by_role("menuitemradio", name="ws").click()
    expect(folder).to_have_text("ws")
