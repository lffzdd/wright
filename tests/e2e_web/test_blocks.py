"""The blocks: put on and taken off by hand, for the default and for a preset of one's own."""

from __future__ import annotations

import pytest

from .conftest import ENABLED

pytestmark = pytest.mark.skipif(not ENABLED, reason="set WRIGHT_E2E_WEB=1 to run browser end-to-end tests")
expect = pytest.importorskip("playwright.sync_api").expect


def _board(page, preset: str = "Default"):
    page.get_by_role("navigation", name="Capabilities").get_by_role("button", name="Presets").click()
    page.get_by_role("button", name=f"Edit “{preset}”").click()
    board = page.get_by_role("group", name="What is on")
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


def _tray(page):
    return page.get_by_role("group", name="Off", exact=True)


def _files(area):
    return area.get_by_role("region", name="Files")


def _drag(page, source, x: float, y: float, *, drop: bool = True) -> None:
    source.scroll_into_view_if_needed()
    box = source.bounding_box()
    page.mouse.move(box["x"] + 60, box["y"] + 15)
    page.mouse.down()
    page.mouse.move(box["x"] + 68, box["y"] + 21, steps=3)
    page.mouse.move(x, y, steps=6)
    if drop:
        page.mouse.up()


def _drag_to(page, source, target, *, share: float = 0.5, drop: bool = True) -> None:
    """To a place in another one, as a share of its height."""
    source.scroll_into_view_if_needed()
    box = target.bounding_box()
    _drag(page, source, box["x"] + box["width"] / 2, box["y"] + box["height"] * share, drop=drop)


def _save(page, button: str = "Save") -> None:
    page.locator(".workbench").get_by_role("button", name=button, exact=True).click()
    expect(page.locator(".work-save")).to_have_count(0)


def test_blocks_are_dragged_on_and_off(page):
    page.get_by_role("navigation", name="Capabilities").get_by_role("button", name="Presets").click()
    page.get_by_role("button", name="New preset").click()
    board, tray = page.get_by_role("group", name="What is on"), _tray(page)
    fixed = board.locator(".block-fixed")
    shell = tray.locator("[data-brick=shell]")

    # Escape puts it back. Its place stands empty meanwhile.
    _drag_to(page, shell, fixed, drop=False)
    expect(page.locator(".blocks-difference")).to_contain_text("+")
    expect(shell).to_contain_class("away")
    page.keyboard.press("Escape")
    page.mouse.up()
    expect(shell).not_to_contain_class("away")
    expect(board.locator("[data-brick=shell]")).to_have_count(0)

    # Up is on, and a drag is no click: the details stay closed.
    _drag_to(page, shell, fixed)
    expect(board.locator("[data-brick=shell]")).to_be_visible()
    expect(shell).to_have_count(0)
    expect(page.locator(".block-drawer")).to_have_count(0)
    # A group goes as one.
    _drag_to(page, _files(tray).locator("header"), fixed)
    expect(_files(board).locator(".block-card.on")).to_have_count(3)
    expect(_files(tray)).to_have_count(0)
    # One of it alone leaves an empty place, and is below as well.
    edit = _files(board).locator("[data-brick=edit]")
    # On its way it is over another group, which does not take it unless it rests there.
    _drag_to(page, edit, tray)
    expect(edit).not_to_contain_class("on")
    expect(tray.locator("[data-brick=edit]")).to_be_visible()
    _save(page, "Create")
    page.reload()
    board, tray = _board(page, "Untitled preset"), _tray(page)
    expect(_files(board).locator(".block-card.on")).to_have_count(2)
    # Back up it goes to its place, wherever it is let go, and so it does with a click on that.
    _drag_to(page, tray.locator("[data-brick=edit]"), board.locator(".block-fixed"))
    expect(_files(board).locator(".block-card.on")).to_have_count(3)
    _files(board).get_by_role("switch", name="Change files").click()
    _files(board).get_by_role("button", name="Turn on Change files").click()
    expect(_files(board).locator(".block-card.on")).to_have_count(3)
    # The group has a switch of its own.
    _files(board).get_by_role("switch", name="Files", exact=True).click()
    expect(_files(tray)).to_be_visible()
    page.get_by_role("button", name="Default arrangement").click()
    _save(page)


def test_blocks_are_put_together_and_taken_apart(page):
    board = _board(page)
    _everything(page)
    files, shell = _files(board), board.locator("[data-brick=shell]")
    names = files.locator("[data-brick]")
    expect(names).to_have_count(3)
    # Out of the frame it is on its own, and still on.
    web = board.locator("[data-brick=plan]")
    _drag_to(page, files.locator("[data-brick=edit]"), web, share=0.1)
    expect(names).to_have_count(2)
    alone = board.locator(".block-column > [data-brick=edit]")
    expect(alone).to_contain_class("on")
    assert alone.bounding_box()["y"] < web.bounding_box()["y"]
    # Past another block nothing happens; after a moment on it they are a group.
    _drag_to(page, alone, shell, drop=False)
    expect(shell).to_contain_class("joining")
    page.mouse.up()
    made = board.get_by_role("region", name="Run commands and more")
    expect(made.locator("[data-brick]")).to_have_count(2)
    made.get_by_role("button", name="Run commands and more").click()
    made.get_by_role("textbox", name="Name of the group").fill("Hands")
    with page.expect_response(lambda answer: answer.url.endswith("/blocks/layout")):
        page.keyboard.press("Enter")
    hands = board.get_by_role("region", name="Hands")
    expect(hands).to_be_visible()
    # What is on did not change, so there is nothing to save, and it is the same after a reload.
    expect(page.locator(".work-save")).to_have_count(0)
    page.reload()
    board = _board(page)
    # Dragged into a frame it is in that group, where it was let go.
    _drag_to(page, hands.locator("[data-brick=edit]"), names.first, share=0.1)
    expect(names.first).to_have_attribute("data-brick", "edit")
    expect(hands).to_have_count(0)
    # Without dragging, a block says which group it is in.
    names.first.get_by_role("button", name="Change files").click()
    page.locator(".block-drawer").get_by_role("button", name="Group").click()
    page.get_by_role("menuitemradio", name="None", exact=True).click()
    page.keyboard.press("Escape")
    expect(names).to_have_count(2)
    page.get_by_role("button", name="Default arrangement").click()
    expect(page.get_by_role("button", name="Default arrangement")).to_have_count(0)
    expect(names).to_have_count(3)


def test_nothing_is_kept_of_a_preset_unless_it_is_saved(page, stack):
    presets = page.get_by_role("navigation", name="Capabilities").get_by_role("button", name="Presets")
    rows = page.locator(".work-list > li")
    presets.click()
    expect(rows.first).to_be_visible()
    before = rows.count()
    # Left as it came: no question, and nothing in the list.
    page.get_by_role("button", name="New preset").click()
    expect(_tray(page).locator("[data-brick=shell]")).to_be_visible()
    presets.click()
    expect(rows).to_have_count(before)
    expect(page.get_by_role("alertdialog")).to_have_count(0)
    # Changed: to stay goes back to it with the change, and to drop it leaves nothing.
    page.get_by_role("button", name="New preset").click()
    _tray(page).locator("[data-brick=shell]").get_by_role("switch").click()
    presets.click()
    page.get_by_role("button", name="Keep editing").click()
    expect(page.get_by_role("group", name="What is on").locator("[data-brick=shell]")).to_be_visible()
    # What is tried goes by the changes, though none of them is saved.
    stack.script([{"content": "Bonjour", "finish_reason": "stop"}, {"content": "Hola", "finish_reason": "stop"}])
    trial, instructions = page.locator(".work-try"), page.get_by_role("textbox", name="Instructions")
    for language, said in (("French", "Bonjour"), ("Spanish", "Hola")):
        page.locator("[data-brick=instructions]").get_by_role("button", name="Instructions").click()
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


def test_the_bar_and_the_block_open_the_details(page):
    board = _board(page)
    _everything(page)
    part, brick, card = page.locator("[data-share=shell]"), board.locator("[data-brick=shell]"), _tray(page).locator("[data-brick=shell]")
    drawer = page.locator(".block-drawer")
    for opener in (part, brick.get_by_role("button", name="Run commands")):
        opener.click()
        expect(drawer).to_contain_text("Run commands")
        expect(brick).to_contain_class("lit")
        page.keyboard.press("Escape")
        expect(drawer).to_have_count(0)

    brick.get_by_role("button", name="Run commands").click()
    drawer.get_by_role("switch", name="Run commands", exact=True).click()
    expect(drawer).to_contain_text("Off")
    expect(brick).to_have_count(0)
    expect(part).to_have_count(0)
    page.keyboard.press("Escape")
    # Off, it is in the tray, where all of the card opens the details.
    card.click(position={"x": 12, "y": 8})
    expect(drawer).to_contain_text("Run commands")
    page.keyboard.press("Escape")
    _save(page)


def test_the_settings_lead_to_the_presets(page):
    dialog = _settings(page)
    expect(dialog.get_by_role("tab", name="Blocks", exact=True)).to_have_count(0)
    dialog.get_by_role("searchbox").fill("browser")
    # The tools of it are found too, on a page of their own.
    presets = dialog.locator("section").filter(has=page.get_by_role("heading", name="Presets", exact=True)).last
    presets.locator(".work-found").first.click()
    expect(dialog).to_have_count(0)
    expect(page.get_by_role("group", name="What is on")).to_be_visible()


def test_single_tools_are_switched_on_the_tools_page_for_every_preset(page):
    board = _board(page)
    _everything(page)
    brick = board.locator("[data-brick=shell]")
    brick.wait_for()
    group = _tools(page).locator(".tool-group[data-block=shell]")
    group.get_by_role("button", name="Tools of Run commands").click()
    # Which blocks an agent has is for its preset to say.
    expect(group.get_by_role("switch", name="Run commands", exact=True)).to_have_count(0)
    group.get_by_role("switch", name="Enable Stop a command").click()
    expect(group).to_contain_text("1 of 3 off")
    page.wait_for_timeout(500)
    _board(page)
    brick.get_by_role("button", name="Run commands").click()
    drawer = page.locator(".block-drawer")
    expect(drawer).to_contain_text("1 off")
    expect(drawer.get_by_role("switch", name="Enable Stop a command")).to_have_count(0)
    drawer.get_by_role("button", name="What the model is told about Stop a command").click()
    expect(drawer.locator(".tool-told")).to_contain_text("Terminate a shell command")
    page.keyboard.press("Escape")

    group = _tools(page).locator(".tool-group[data-block=shell]")
    if not group.get_by_role("switch", name="Enable Stop a command").is_visible():
        group.get_by_role("button", name="Tools of Run commands").click()
    group.get_by_role("switch", name="Enable Stop a command").click()
    page.wait_for_timeout(500)
    _board(page)
    brick.get_by_role("button", name="Run commands").click()
    expect(drawer).not_to_contain_text("1 off")
