"""The blocks: put on and taken off by hand, for the default and for a preset of one's own."""

from __future__ import annotations

import pytest

from .conftest import ENABLED

pytestmark = pytest.mark.skipif(not ENABLED, reason="set WRIGHT_E2E_WEB=1 to run browser end-to-end tests")
expect = pytest.importorskip("playwright.sync_api").expect

# The brick that is always on.
LOCKED = 1


def _board(page, preset: str = "Default"):
    page.get_by_role("navigation", name="Capabilities").get_by_role("button", name="Presets").click()
    page.get_by_role("button", name=f"Edit “{preset}”").click()
    board = page.get_by_role("group", name="What the agent is put together from")
    expect(board).to_be_visible()
    return board


def _everything(page) -> None:
    """As it was to begin with, whatever the test before left."""
    page.get_by_role("button", name="More for Default").click()
    again = page.get_by_role("menuitem", name="Put everything on")
    if again.count():
        again.click()
    else:
        page.keyboard.press("Escape")


def _settings(page):
    page.get_by_role("button", name="Settings", exact=True).click()
    return page.get_by_role("dialog", name="Settings", exact=True)


def _tools(page):
    page.get_by_role("navigation", name="Capabilities").get_by_role("button", name="Tools").click()
    return page.get_by_role("region", name="Tools", exact=True)


def _drag(page, source, x: float, y: float, *, drop: bool = True) -> None:
    box = source.bounding_box()
    page.mouse.move(box["x"] + 60, box["y"] + 20)
    page.mouse.down()
    page.mouse.move(box["x"] + 70, box["y"] + 30, steps=3)
    page.mouse.move(x, y, steps=6)
    if drop:
        page.mouse.up()


def _drag_on(page, card, board, *, drop: bool = True) -> None:
    """From the list to the empty end of the board, which stays in view when the list is scrolled."""
    card.evaluate("card => card.scrollIntoView({ block: 'center' })")
    area = board.bounding_box()
    _drag(page, card, area["x"] + area["width"] / 2, area["y"] + area["height"] - 20, drop=drop)


def _save(page, button: str = "Save") -> None:
    page.locator(".workbench").get_by_role("button", name=button, exact=True).click()
    expect(page.locator(".work-save")).to_have_count(0)


def test_bricks_are_dragged_on_and_off(page):
    page.get_by_role("navigation", name="Capabilities").get_by_role("button", name="Presets").click()
    page.get_by_role("button", name="New preset").click()
    board = page.get_by_role("group", name="What the agent is put together from")
    bricks = board.locator("[data-brick]")
    expect(bricks).to_have_count(LOCKED)
    card, memory = page.locator("#block-card-plan"), page.locator("#block-card-memory")
    place = card.bounding_box()

    # Escape puts it back.
    _drag_on(page, card, board, drop=False)
    expect(page.locator(".blocks-difference")).to_contain_text("+")
    # Its place stands empty meanwhile.
    expect(card).to_contain_class("away")
    page.keyboard.press("Escape")
    page.mouse.up()
    expect(bricks).to_have_count(LOCKED)
    expect(card).not_to_contain_class("away")

    _drag_on(page, card, board)
    expect(board.locator("[data-brick=plan]")).to_be_visible()
    # The card stays, and shows that it is on.
    expect(card.get_by_role("switch")).to_be_checked()
    assert card.bounding_box()["x"] == place["x"]
    # A drag is no click: the details stay closed.
    expect(page.locator(".block-drawer")).to_have_count(0)
    _drag_on(page, memory, board)
    expect(bricks).to_have_count(LOCKED + 2)
    # To the front, and the order is kept.
    board.evaluate("board => board.scrollIntoView({ block: 'center' })")
    first = board.locator("[data-brick=plan]").bounding_box()
    _drag(page, board.locator("[data-brick=memory]"), first["x"] + 5, first["y"] + 20)
    expect(bricks.nth(LOCKED)).to_have_attribute("data-brick", "memory")
    _save(page, "Create")
    page.reload()
    board = _board(page, "Untitled preset")
    bricks = board.locator("[data-brick]")
    expect(bricks.nth(LOCKED)).to_have_attribute("data-brick", "memory")
    expect(bricks.nth(LOCKED + 1)).to_have_attribute("data-brick", "plan")

    area = board.bounding_box()
    _drag(page, bricks.nth(LOCKED), area["x"] + 200, area["y"] + area["height"] + 100)
    # It flies back to its card.
    expect(page.locator(".brick-ghost")).to_have_count(0)
    expect(bricks).to_have_count(LOCKED + 1)
    expect(memory).not_to_contain_class("away")
    expect(memory.get_by_role("switch")).not_to_be_checked()
    # By keyboard: Enter opens its details, Delete takes it off.
    bricks.nth(LOCKED).focus()
    page.keyboard.press("Enter")
    expect(page.locator(".block-drawer")).to_contain_text("Task plan")
    page.keyboard.press("Escape")
    expect(page.locator(".block-drawer")).to_have_count(0)
    bricks.nth(LOCKED).focus()
    page.keyboard.press("Delete")
    expect(bricks).to_have_count(LOCKED)
    _save(page)


def test_nothing_is_kept_of_a_preset_unless_it_is_saved(page, stack):
    presets = page.get_by_role("navigation", name="Capabilities").get_by_role("button", name="Presets")
    rows = page.locator(".work-list > li")
    presets.click()
    expect(rows.first).to_be_visible()
    before = rows.count()
    # Left as it came: no question, and nothing in the list.
    page.get_by_role("button", name="New preset").click()
    expect(page.locator("#block-card-plan")).to_be_visible()
    presets.click()
    expect(rows).to_have_count(before)
    expect(page.get_by_role("alertdialog")).to_have_count(0)
    # Changed: to stay goes back to it with the change, and to drop it leaves nothing.
    page.get_by_role("button", name="New preset").click()
    page.locator("#block-card-plan").get_by_role("switch").click()
    presets.click()
    page.get_by_role("button", name="Keep editing").click()
    expect(page.locator("#block-card-plan").get_by_role("switch")).to_be_checked()
    # What is tried goes by the changes, though none of them is saved.
    stack.script([{"content": "Bonjour", "finish_reason": "stop"}, {"content": "Hola", "finish_reason": "stop"}])
    trial, instructions = page.locator(".work-try"), page.get_by_role("textbox", name="Instructions")
    for language, said in (("French", "Bonjour"), ("Spanish", "Hola")):
        page.locator("[data-brick=instructions]").click()
        instructions.fill(f"Answer in {language}.")
        page.keyboard.press("Escape")
        trial.get_by_role("textbox").fill("Hello")
        trial.get_by_role("textbox").press("Enter")
        expect(trial).to_contain_text(said)
        assert f"Answer in {language}." in (stack.root / "requests.jsonl").read_text()
    presets.click()
    page.get_by_role("button", name="Don’t save").click()
    expect(rows).to_have_count(before)
    # A new conversation is where one is chosen.
    page.get_by_role("button", name="New session").first.click()
    page.get_by_role("button", name="Choose a preset").click()
    page.locator(".session-board").get_by_role("button", name="Review", exact=True).click()
    expect(page.locator(".welcome-title")).to_contain_text("Review")


def test_the_bar_the_brick_and_the_card_open_the_details(page):
    board = _board(page)
    _everything(page)
    part = page.locator("[data-share=git]")
    card = page.locator("#block-card-git")
    drawer = page.locator(".block-drawer")
    for opener in (part, board.locator("[data-brick=git]")):
        opener.click()
        expect(drawer).to_contain_text("Push and review")
        expect(card).to_contain_class("lit")
        page.keyboard.press("Escape")
        expect(drawer).to_have_count(0)

    # All of the card opens the details, not only its name. They have the switch too.
    card.click(position={"x": 12, "y": 8})
    drawer.get_by_role("switch", name="Push and review", exact=True).click()
    expect(drawer).to_contain_text("Off")
    expect(board.locator("[data-brick=git]")).to_have_count(0)
    expect(part).to_have_count(0)
    page.keyboard.press("Escape")
    # Off, it is still there.
    expect(card.get_by_role("switch")).not_to_be_checked()
    _save(page)


def test_the_settings_lead_to_the_presets(page):
    dialog = _settings(page)
    expect(dialog.get_by_role("tab", name="Blocks", exact=True)).to_have_count(0)
    dialog.get_by_role("searchbox").fill("browser")
    # The tools of it are found too, on a page of their own.
    presets = dialog.locator("section").filter(has=page.get_by_role("heading", name="Presets", exact=True)).last
    presets.locator(".work-found").first.click()
    expect(dialog).to_have_count(0)
    expect(page.get_by_role("group", name="What the agent is put together from")).to_be_visible()


def test_single_tools_are_switched_on_the_tools_page_for_every_preset(page):
    board = _board(page)
    _everything(page)
    board.locator("[data-brick=background]").wait_for()
    card = page.locator("#block-card-background")
    group = _tools(page).locator(".tool-group[data-block=background]")
    group.get_by_role("button", name="Tools of Background commands").click()
    # Which blocks an agent has is for its preset to say.
    expect(group.get_by_role("switch", name="Background commands", exact=True)).to_have_count(0)
    group.get_by_role("switch", name="Enable Stop a command").click()
    expect(group).to_contain_text("1 of 2 off")
    page.wait_for_timeout(500)
    _board(page)
    expect(card).to_contain_text("1 off")

    card.get_by_role("button", name="Background commands").click()
    drawer = page.locator(".block-drawer")
    expect(drawer.get_by_role("switch", name="Enable Stop a command")).to_have_count(0)
    drawer.get_by_role("button", name="What the model is told about Stop a command").click()
    expect(drawer.locator(".tool-told")).to_contain_text("Terminate a shell command")
    page.keyboard.press("Escape")

    group = _tools(page).locator(".tool-group[data-block=background]")
    if not group.get_by_role("switch", name="Enable Stop a command").is_visible():
        group.get_by_role("button", name="Tools of Background commands").click()
    group.get_by_role("switch", name="Enable Stop a command").click()
    page.wait_for_timeout(500)
    _board(page)
    expect(card).not_to_contain_text("1 off")
