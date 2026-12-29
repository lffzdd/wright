"""The blocks: put on and taken off by hand in the settings, and changed for one conversation at the composer."""

from __future__ import annotations

import json

import pytest

from .conftest import ENABLED

pytestmark = pytest.mark.skipif(not ENABLED, reason="set WRIGHT_E2E_WEB=1 to run browser end-to-end tests")
expect = pytest.importorskip("playwright.sync_api").expect

# What the smallest ready-made set is put together from, with the brick that is always on.
MINIMAL = 5
DONE = [{"content": "Hello.", "finish_reason": "stop"}]


def _sent_tools(stack) -> set[str]:
    """The tools of the last request that had any: a title or a summary has none."""
    lines = [json.loads(line) for line in (stack.root / "requests.jsonl").read_text().splitlines()]
    tools = next(line["tools"] for line in reversed(lines) if line.get("tools"))
    return {tool["function"]["name"] for tool in tools}


def _board(page):
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("dialog", name="Settings", exact=True).get_by_role("tab", name="Blocks", exact=True).click()
    board = page.get_by_role("group", name="What the agent is put together from")
    expect(board).to_be_visible()
    return board


def _close(page) -> None:
    page.get_by_role("button", name="Close settings").click()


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


def _saved(page) -> None:
    expect(page.locator(".set-head .set-saved.show")).to_contain_text("Saved")


def test_bricks_are_dragged_on_and_off(page):
    board = _board(page)
    bricks = board.locator("[data-brick]")
    page.get_by_role("radio", name="Minimal", exact=True).click()
    expect(bricks).to_have_count(MINIMAL)
    card = page.locator(".block-card").filter(has_text="Task plan")
    memory = page.locator(".block-card").filter(has_text="Remembers your preferences")

    # Escape puts it back, and leaves the settings open.
    _drag_on(page, card, board, drop=False)
    expect(page.locator(".blocks-difference")).to_contain_text("+")
    page.keyboard.press("Escape")
    page.mouse.up()
    expect(bricks).to_have_count(MINIMAL)
    expect(board).to_be_visible()

    _drag_on(page, card, board)
    expect(board.locator("[data-brick=plan]")).to_be_visible()
    expect(card.get_by_role("switch")).to_be_checked()
    # A drag is no click: the details stay closed.
    expect(page.locator(".block-drawer")).to_have_count(0)
    _drag_on(page, memory, board)
    expect(bricks).to_have_count(MINIMAL + 2)
    # To the front, and the order is kept.
    first = board.locator("[data-brick=plan]").bounding_box()
    _drag(page, board.locator("[data-brick=memory]"), first["x"] + 5, first["y"] + 20)
    expect(bricks.nth(MINIMAL)).to_have_attribute("data-brick", "memory")
    _saved(page)
    page.wait_for_timeout(500)
    page.reload()
    board = _board(page)
    bricks = board.locator("[data-brick]")
    expect(bricks.nth(MINIMAL)).to_have_attribute("data-brick", "memory")
    expect(bricks.nth(MINIMAL + 1)).to_have_attribute("data-brick", "plan")

    area = board.bounding_box()
    _drag(page, bricks.nth(MINIMAL), area["x"] + 200, area["y"] + area["height"] + 200)
    expect(bricks).to_have_count(MINIMAL + 1)
    # By keyboard: Enter finds its card, Delete takes it off.
    bricks.nth(MINIMAL).focus()
    page.keyboard.press("Enter")
    expect(page.locator(".block-card.lit")).to_contain_text("Task plan")
    bricks.nth(MINIMAL).focus()
    page.keyboard.press("Delete")
    expect(bricks).to_have_count(MINIMAL)
    page.wait_for_timeout(500)
    _close(page)


def test_a_part_of_the_bar_finds_its_brick_and_card(page):
    board = _board(page)
    page.get_by_role("radio", name="Everything", exact=True).click()
    part = page.locator("[data-share=git]")
    card = page.locator("#block-card-git")
    part.click()
    page.mouse.move(5, 5)
    expect(part).to_have_attribute("aria-pressed", "true")
    expect(board.locator("[data-brick=git]")).to_contain_class("lit")
    expect(card).to_contain_class("lit")
    # It was further down, and comes to stand below what is pinned.
    expect(card).to_be_in_viewport(ratio=1)
    page.wait_for_timeout(600)
    assert card.bounding_box()["y"] >= board.bounding_box()["y"] + board.bounding_box()["height"]
    part.click()
    page.mouse.move(5, 5)
    expect(page.locator(".block-card.lit")).to_have_count(0)

    # The details have the switch too.
    card.get_by_role("button", name="Push and review").click()
    drawer = page.locator(".block-drawer")
    drawer.get_by_role("switch", name="Push and review", exact=True).click()
    expect(drawer).to_contain_text("Off")
    expect(board.locator("[data-brick=git]")).to_have_count(0)
    expect(part).to_have_count(0)
    page.keyboard.press("Escape")
    _saved(page)
    _close(page)


def test_the_tools_page_and_the_details_share_their_switches(page):
    board = _board(page)
    page.get_by_role("radio", name="Everything", exact=True).click()
    board.locator("[data-brick=background]").wait_for()
    page.locator("#block-card-background").get_by_role("button", name="Background commands").click()
    drawer = page.locator(".block-drawer")
    drawer.get_by_role("switch", name="Enable Stop a command").click()
    expect(drawer).to_contain_text("1 off")
    drawer.get_by_role("button", name="What the model is told about Stop a command").click()
    expect(drawer.locator(".tool-told")).to_contain_text("Terminate a shell command")
    page.keyboard.press("Escape")
    expect(page.locator("#block-card-background")).to_contain_text("1 off")

    page.get_by_role("tab", name="Tools", exact=True).click()
    group = page.locator(".tool-group[data-block=background]")
    expect(group).to_contain_text("1 of 2 off")
    group.get_by_role("button", name="Tools of Background commands").click()
    group.get_by_role("switch", name="Enable Stop a command").click()
    expect(group).to_contain_text("2 tools")

    # A block taken off is off here too, and can be put on from here.
    page.get_by_role("tab", name="Blocks", exact=True).click()
    page.locator("#block-card-background").get_by_role("switch").click()
    page.get_by_role("tab", name="Tools", exact=True).click()
    expect(group).to_contain_text("Not on")
    group.get_by_role("switch", name="Background commands", exact=True).click()
    expect(group).to_contain_text("2 tools")
    _saved(page)
    _close(page)


def test_a_conversation_has_a_set_of_its_own(stack, console):
    page = console.page
    board = _board(page)
    page.get_by_role("radio", name="Minimal", exact=True).click()
    expect(board.locator("[data-brick]")).to_have_count(MINIMAL)
    page.wait_for_timeout(500)
    _close(page)

    # Chosen before the conversation exists, for that one only.
    console.new_task()
    page.get_by_role("button", name="Blocks", exact=True).click()
    page.get_by_role("menuitemcheckbox", name="Task plan").click()
    page.keyboard.press("Escape")
    stack.script(DONE)
    console.send("hello")
    assert _sent_tools(stack) == {"read", "write", "edit", "shell", "suggest_blocks", "update_plan"}

    # And in the middle of it, from the next message on.
    page.get_by_role("button", name="Blocks", exact=True).click()
    page.get_by_role("menuitemradio", name="Coding").click()
    page.wait_for_timeout(500)
    stack.script(DONE)
    console.send("again")
    assert {"web_fetch", "shell_output"} <= _sent_tools(stack)

    console.new_task()
    stack.script(DONE)
    console.send("another one")
    assert _sent_tools(stack) == {"read", "write", "edit", "shell", "suggest_blocks"}
