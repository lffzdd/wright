"""The blocks: put on and taken off by hand, for the default and for a preset of one's own."""

from __future__ import annotations

import json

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
    return page.get_by_role("group", name="All blocks", exact=True)


def _files(area):
    return area.get_by_role("region", name="Files")


def _show(source) -> None:
    """In the middle, clear of the sum above and the buttons below, which stay in sight."""
    source.evaluate("(element) => element.scrollIntoView({ block: 'center' })")


def _drag(page, source, x: float, y: float, *, drop: bool = True) -> None:
    _show(source)
    box = source.bounding_box()
    page.mouse.move(box["x"] + 60, box["y"] + 15)
    page.mouse.down()
    page.mouse.move(box["x"] + 68, box["y"] + 21, steps=3)
    page.mouse.move(x, y, steps=6)
    if drop:
        page.mouse.up()


def _drag_to(page, source, target, *, share: float = 0.5, drop: bool = True) -> None:
    """To a place in another one, as a share of its height."""
    _show(source)
    box = target.bounding_box()
    _drag(page, source, box["x"] + box["width"] / 2, box["y"] + box["height"] * share, drop=drop)


def _save(page, button: str = "Save") -> None:
    store = page.locator(".workbench").get_by_role("button", name=button, exact=True)
    store.click()
    expect(store).to_have_count(0)


def test_blocks_are_dragged_on_and_off(page):
    page.get_by_role("navigation", name="Capabilities").get_by_role("button", name="Presets").click()
    page.get_by_role("button", name="New preset").click()
    board, tray = page.get_by_role("group", name="What is on"), _tray(page)
    # The sum stays in sight however far down the block is, and counts as the board.
    fixed = page.locator(".blocks-weight")
    shell = tray.locator("[data-brick=shell]")

    # Escape puts it back. Its place looks empty meanwhile.
    _drag_to(page, shell, fixed, drop=False)
    expect(page.locator(".blocks-difference")).to_contain_text("+")
    expect(shell).to_contain_class("away")
    page.keyboard.press("Escape")
    page.mouse.up()
    expect(shell).not_to_contain_class("away")
    expect(board.locator("[data-brick=shell]")).to_have_count(0)

    # Up is on, and a drag is no click: the details stay closed. Below it stays where it was.
    before = shell.bounding_box()
    _drag_to(page, shell, fixed)
    expect(board.locator("[data-brick=shell]")).to_be_visible()
    expect(shell).to_contain_class("on")
    assert shell.bounding_box()["x"] == before["x"]
    expect(page.locator(".block-drawer")).to_have_count(0)
    # A group goes as one.
    _drag_to(page, _files(tray).locator("header"), fixed)
    expect(_files(board).locator(".block-card.on")).to_have_count(2)
    expect(_files(tray).locator(".block-card.on")).to_have_count(2)
    # One of it alone is gone above, and turns grey in its place below.
    edit = _files(board).locator("[data-brick=edit]")
    _drag_to(page, edit, tray)
    expect(edit).to_have_count(0)
    expect(_files(board).locator("[data-brick]")).to_have_count(1)
    expect(tray.locator("[data-brick=edit]")).not_to_contain_class("on")
    expect(_files(tray).locator("[data-brick]")).to_have_count(2)
    _save(page, "Create")
    page.reload()
    board, tray = _board(page, "Untitled preset"), _tray(page)
    expect(_files(board).locator(".block-card.on")).to_have_count(1)
    # Let go on the sum it goes back to its place, and so it does with its switch, which is only below.
    _drag_to(page, tray.locator("[data-brick=edit]"), page.locator(".blocks-weight"))
    expect(_files(board).locator(".block-card.on")).to_have_count(2)
    expect(board.get_by_role("switch")).to_have_count(0)
    switch = _files(tray).get_by_role("switch", name="Change files")
    switch.click()
    expect(_files(board).locator(".block-card.on")).to_have_count(1)
    switch.click()
    expect(_files(board).locator(".block-card.on")).to_have_count(2)
    # The group has a switch of its own.
    whole = _files(tray).get_by_role("switch", name="Files", exact=True)
    whole.click()
    expect(_files(board)).to_have_count(0)
    expect(_files(tray).locator(".block-card.on")).to_have_count(0)
    whole.click()
    # Let go anywhere off the board, a group is off.
    _drag_to(page, _files(board).locator("header"), page.locator(".blocks-legend"))
    expect(_files(board)).to_have_count(0)
    # None of this moved a block.
    expect(page.get_by_role("button", name="Default arrangement")).to_have_count(0)
    _save(page)


def test_blocks_are_put_together_and_taken_apart(page):
    board = _board(page)
    _everything(page)
    tray = _tray(page)
    files, shell = _files(tray), tray.locator("[data-brick=shell]")
    names = files.locator("[data-brick]")
    # A third one, so that it is still a group without one of them.
    _drag_to(page, tray.locator("[data-brick=plan]"), names.last, share=0.1)
    expect(names).to_have_count(3)
    # Out of the frame it is on its own, and still on.
    web = tray.locator("[data-brick=agents]")
    _drag_to(page, files.locator("[data-brick=edit]"), web, share=0.1)
    expect(names).to_have_count(2)
    alone = tray.locator(".block-column > [data-brick=edit]")
    expect(alone).to_contain_class("on")
    assert alone.bounding_box()["y"] < web.bounding_box()["y"]
    # Past another block nothing happens; after a moment on it they are a group.
    _drag_to(page, alone, shell, drop=False)
    expect(shell).to_contain_class("joining")
    page.mouse.up()
    made = tray.get_by_role("region", name="Run commands and more")
    expect(made.locator("[data-brick]")).to_have_count(2)
    made.get_by_role("button", name="Run commands and more").click()
    made.get_by_role("textbox", name="Name of the group").fill("Hands")
    # Not the answer to putting them together, which may still be on its way.
    with page.expect_response(
            lambda answer: "/blocks/layout" in answer.url and "Hands" in (answer.request.post_data or "")):
        page.keyboard.press("Enter")
    hands = tray.get_by_role("region", name="Hands")
    expect(hands).to_be_visible()
    # Above it is the same.
    expect(board.get_by_role("region", name="Hands").locator("[data-brick]")).to_have_count(2)
    # What is on did not change, so there is nothing to save, and it is the same after a reload.
    expect(page.locator(".work-save")).to_have_count(0)
    page.reload()
    _board(page)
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
    expect(names).to_have_count(2)


def test_every_place_below_takes_a_block(page):
    _board(page)
    _everything(page)
    tray = _tray(page)
    online = tray.get_by_role("region", name="Online")
    column = tray.locator(".block-column").filter(has=page.get_by_role("region", name="Online"))
    plan = tray.locator("[data-brick=plan]")

    def order() -> list[str]:
        return column.evaluate("(element) => [...element.children].map((item) => item.dataset.holds)")

    def drag(source, target, *, top: float | None = None, below: float = 0) -> None:
        # Measured once the source is in sight, as that scrolls the page.
        _show(source)
        box = target.bounding_box()
        y = box["y"] + (box["height"] + below if top is None else top)
        with page.expect_response(lambda answer: "/blocks/layout" in answer.url):
            _drag(page, source, column.bounding_box()["x"] + 90, y)

    # Above a group and below it, not only into it.
    drag(plan, online, top=4)
    assert order() == ["plan", "web browser", "images"]
    drag(plan, online, below=-4)
    assert order() == ["web browser", "plan", "images"]
    # The empty room below all columns belongs to them.
    drag(plan, tray, below=40)
    assert order() == ["web browser", "images", "plan"]
    # One that is not set up yet can be arranged all the same.
    images = tray.locator("[data-brick=images]")
    expect(images).not_to_contain_class("on")
    drag(images, online, top=4)
    assert order() == ["images", "web browser", "plan"]
    # In the details: the groups, and for one on its own another block to begin a group with.
    plan.get_by_role("button", name="Task plan").click()
    drawer = page.locator(".block-drawer")
    drawer.get_by_role("button", name="Group", exact=True).click()
    expect(page.get_by_role("menuitemradio")).to_have_text(["None", "Files", "Memory and documents", "Extensions", "Online"])
    page.keyboard.press("Escape")
    drawer.get_by_role("button", name="Group with another").click()
    page.get_by_role("menuitem", name="Run commands", exact=True).click()
    expect(tray.locator(".group-frame [data-brick=plan]")).to_be_visible()
    expect(drawer.get_by_role("button", name="Group with another")).to_have_count(0)
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Default arrangement").click()
    expect(page.get_by_role("button", name="Default arrangement")).to_have_count(0)


def test_the_upper_part_is_arranged_like_the_lower_one(page):
    board = _board(page)
    _everything(page)
    tray = _tray(page)
    web = board.locator("[data-brick=web]")
    ask = board.locator("[data-brick=ask]")

    def beside(area) -> list[str]:
        return area.locator(".block-column").last.evaluate(
            "(element) => [...element.children].map((item) => item.dataset.holds)")

    # Out of its group to a place of its own, on as before, and the same below.
    with page.expect_response(lambda answer: "/blocks/layout" in answer.url):
        _drag_to(page, web, ask, share=0.1)
    assert beside(board) == ["instructions", "plan", "web", "ask", "agents", "schedule"]
    assert beside(tray) == beside(board)
    expect(web).to_contain_class("on")
    expect(page.locator(".work-save")).to_have_count(0)
    # Into a group.
    with page.expect_response(lambda answer: "/blocks/layout" in answer.url):
        _drag_to(page, web, _files(board).locator("[data-brick=edit]"), share=0.1)
    assert _files(board).get_attribute("data-holds") == _files(tray).get_attribute("data-holds") == "read web edit"
    page.get_by_role("button", name="Default arrangement").click()
    expect(page.get_by_role("button", name="Default arrangement")).to_have_count(0)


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
        _tray(page).locator("[data-brick=instructions]").get_by_role("button", name="Instructions").click()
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
    # Off, it is only in the tray, where all of the card opens the details.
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
    page.keyboard.press("Escape")
    expect(drawer).to_have_count(0)


def test_a_sentence_makes_a_preset_that_starts_by_itself(page, stack):
    answer = {
        "name": "Letters", "description": "Answers letters", "icon": "mail", "instructions": "You answer letters.\n- Be short.",
        "blocks": [{"id": "read", "why": "The rules are in files"}],
        "starters": [{"title": "Answer", "prompt": "Answer the letters."}],
        "when": "every Monday", "cron": "0 9 * * 1", "questions": ["Which tone?"],
    }
    stack.script([{"content": json.dumps(answer), "finish_reason": "stop", "aux": True}])
    page.reload()  # the test before may leave a drawer open
    page.get_by_role("navigation", name="Capabilities").get_by_role("button", name="Presets").click()
    page.get_by_role("button", name="New preset").click()
    wish = page.get_by_role("textbox", name="What should it do?")
    wish.fill("Answer letters every Monday")
    page.get_by_role("button", name="Put it together").click()
    notes = page.get_by_role("region", name="Put together from what you said")
    expect(notes.get_by_role("textbox", name="Instructions")).to_have_value(answer["instructions"])
    expect(notes).to_contain_text("Mon at 09:00")
    expect(wish).to_have_count(0)
    # It stands above the board, where only what is on is shown.
    assert notes.bounding_box()["y"] < page.locator(".blocks-weight").bounding_box()["y"]
    expect(_files(page.get_by_role("group", name="What is on")).locator("[data-brick]")).to_have_count(1)
    page.get_by_role("button", name="Create", exact=True).click()
    expect(notes).to_have_count(0)
    expect(page.locator(".work-schedule")).to_contain_text("Mon at 09:00")
    page.get_by_role("button", name="Start using it").click()
    expect(page.locator(".welcome-title")).to_contain_text("Letters")


def test_a_preset_asked_for_in_a_conversation_opens_put_together(page, stack):
    made = {
        "name": "Weekly mail", "description": "Writes it", "icon": "mail", "instructions": "You write the weekly mail.",
        "blocks": [], "starters": [{"title": "Write", "prompt": "Write it."}], "when": "", "cron": "", "questions": [],
    }
    wish = "Write the weekly mail"
    stack.script([
        {"when": "make me a preset", "finish_reason": "tool_calls", "tool_calls": [
            {"id": "p1", "name": "suggest_preset", "arguments": json.dumps({"wish": wish})}]},
        {"when": "make me a preset", "content": "You can go on there.", "finish_reason": "stop"},
        {"when": wish, "content": json.dumps(made), "finish_reason": "stop", "aux": True},
    ])
    page.reload()
    page.get_by_role("button", name="New session").click()
    page.get_by_role("textbox", name="Message").fill("make me a preset")
    page.keyboard.press("Enter")
    card = page.get_by_role("region", name="New preset")
    expect(card).to_contain_text(wish)
    expect(page.get_by_text("You can go on there.")).to_be_visible()
    card.get_by_role("button", name="Put it together").click()
    notes = page.get_by_role("region", name="Put together from what you said")
    expect(notes.get_by_role("textbox", name="Instructions")).to_have_value(made["instructions"])
    page.get_by_role("button", name="Create", exact=True).click()
    expect(page.get_by_role("button", name="Start using it")).to_be_visible()


def test_blocks_change_in_the_context_panel_and_the_numbers_follow(page, stack):
    stack.script([{"when": "hello there", "content": "Hello.", "finish_reason": "stop"}])
    page.reload()
    page.get_by_role("button", name="New session").click()
    page.get_by_role("textbox", name="Message").fill("hello there")
    page.keyboard.press("Enter")
    expect(page.get_by_text("Hello.", exact=True)).to_be_visible()
    page.locator(".context-ring").first.click()
    panel = page.locator(".context-panel")
    fixed = panel.locator(".ctx-group.fixed .ctx-group-head .ctx-legend-tokens")
    before = fixed.inner_text()
    panel.locator(".session-work").click()
    board = panel.locator(".session-board")
    expect(page.locator(".board-floating")).to_have_count(0)
    block = board.get_by_role("button", name="Memory", exact=True)
    expect(block).to_have_attribute("aria-pressed", "true")
    block.click()
    # No message was sent: the next request is smaller already.
    expect(fixed).to_contain_text("→")
    old, new = (int(part.replace(",", "")) for part in fixed.inner_text().split("→"))
    assert new < old
    board.get_by_role("button", name="Switch preset").click()
    expect(page.get_by_role("menuitemradio", name="Default")).to_be_visible()
    page.keyboard.press("Escape")
    block.click()
    expect(fixed).to_have_text(before)


def test_the_turn_waits_until_an_offered_block_is_added_or_not(page, stack):
    def offer(text, answer):
        return [
            {"when": text, "finish_reason": "tool_calls", "tool_calls": [
                {"id": f"o{len(text)}", "name": "suggest_blocks", "arguments": json.dumps({"blocks": ["web"]})}]},
            {"when": text, "content": answer, "finish_reason": "stop"},
        ]

    def say(text):
        page.get_by_role("textbox", name="Message").fill(text)
        page.keyboard.press("Enter")

    def answered(text):
        found = page.get_by_text(text, exact=True)
        expect(found).to_be_visible()
        return found

    def web_in_panel():
        panel = page.locator(".context-panel")
        if not panel.locator(".session-board").count():
            page.locator(".context-ring").first.click()
            panel.locator(".session-work").click()
        block = panel.locator(".session-board").get_by_role("button", name="Web and search", exact=True)
        expect(block).to_be_enabled()
        return block

    def take_off():
        web_in_panel().click()
        expect(web_in_panel()).to_have_attribute("aria-pressed", "false")

    stack.script([
        {"when": "good morning", "content": "Good morning.", "finish_reason": "stop"},
        *offer("the first page", "I looked it up."), *offer("another page", "I cannot look it up."),
        offer("the last page", "")[0], {"when": "do it from memory", "content": "Then from memory.", "finish_reason": "stop"},
        {"when": "never mind", "content": "All right.", "finish_reason": "stop"},
    ])
    page.reload()
    page.get_by_role("button", name="New session").click()
    say("good morning")
    answered("Good morning.")
    take_off()
    say("the first page")
    line = page.locator(".timeline .blocks-divider")
    expect(line).to_have_text("You removed Web and search")
    waiting, card = page.locator(".interaction-dock .block-offer"), page.locator(".timeline .block-offered")
    said = page.locator(".timeline .sent-blocks")
    expect(waiting).to_contain_text("Suggested: Web and search")
    # The same turn goes on with it. What they decided stands as their answer.
    expect(page.get_by_text("I looked it up.")).to_have_count(0)
    waiting.get_by_role("button", name="Add", exact=True).click()
    reply = answered("I looked it up.")
    expect(waiting).to_have_count(0)
    expect(card).to_contain_text("Suggested block Web and search")
    expect(said).to_have_text("AddedWeb and search")
    assert card.bounding_box()["y"] < reply.bounding_box()["y"]
    expect(page.locator(".user-msg")).to_have_count(3)
    expect(web_in_panel()).to_have_attribute("aria-pressed", "true")

    take_off()
    say("another page")
    waiting.get_by_role("button", name="Don’t add").click()
    answered("I cannot look it up.")
    expect(web_in_panel()).to_have_attribute("aria-pressed", "false")

    # Typing something else is an answer as well.
    say("the last page")
    expect(waiting).to_be_visible()
    say("do it from memory")
    answered("Then from memory.")
    say("never mind")
    answered("All right.")
    for _ in range(2):
        expect(card).to_have_count(3)
        expect(said).to_have_text(["AddedWeb and search", "Not addedWeb and search", "Not addedWeb and search"])
        expect(line).to_have_text(["You removed Web and search"] * 2)
        page.reload()
