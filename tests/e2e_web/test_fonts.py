"""The fonts and sizes chosen in the settings reach the conversation and code at once."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from .conftest import ENABLED

pytestmark = pytest.mark.skipif(not ENABLED, reason="set WRIGHT_E2E_WEB=1 to run browser end-to-end tests")


def _style(page, name: str) -> str:
    return page.evaluate("(name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim()", name)


def test_the_code_font_and_size_are_chosen_and_reset(page):
    page.get_by_role("button", name="Settings").first.click()
    page.get_by_role("tab", name="Appearance").click()
    row = page.locator('[data-setting="ui.mono_font"]')
    shipped = _style(page, "--font-mono")
    # A menu closes when its button is scrolled, and a click scrolls to what is out of view.
    row.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    row.get_by_role("button", name="Code and terminal", exact=True).click()
    page.get_by_role("searchbox", name="Search fonts").fill("system")
    page.get_by_role("menuitemradio", name="System monospace").click()
    expect(row.get_by_text("System monospace")).to_be_visible()
    size = row.get_by_role("slider", name="Code text size")
    size.focus()
    page.keyboard.press("ArrowRight")
    reset = row.get_by_role("button", name="Reset Code and terminal to the default")
    expect(reset).to_be_visible()
    page.wait_for_function("() => document.documentElement.style.getPropertyValue('--code-size') === '14px'")
    assert _style(page, "--font-mono").startswith("ui-monospace")
    reset.click()
    expect(reset).to_have_count(0)
    page.wait_for_function("() => document.documentElement.style.getPropertyValue('--code-size') === '13px'")
    assert _style(page, "--font-mono") == shipped
