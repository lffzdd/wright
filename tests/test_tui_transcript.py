"""Walking the conversation with the keyboard, and folding calls that only look."""

import io
from types import SimpleNamespace

import pytest
from rich.console import Console

from tests.test_tui import ScrollTestApp
from wright.interfaces.tui.blocks import (
    AssistantBlock,
    ReasoningBlock,
    ToolBlock,
    UserBlock,
)
from wright.interfaces.tui.format import _tool_body
from wright.interfaces.tui.messages import ToolUpsert
from wright.interfaces.tui.palette import PaletteModal
from wright.interfaces.tui.plan import PlanPane, plan_rows
from wright.interfaces.tui.renderer import ToolView, TUIRenderer
from wright.interfaces.tui.transcript import GroupRow
from wright.interfaces.tui.viewer import EntryViewer


def make_app():
    return ScrollTestApp(SimpleNamespace(
        renderer=TUIRenderer(), event_queue=SimpleNamespace(put_nowait=lambda _event: None),
    ))


def looked(key, name="read", status="done", **more):
    arguments = {"file_path": f"{key}.py"} if name == "read" else {"pattern": key}
    return ToolBlock(ToolView(key, name, arguments, status, **more))


async def show(app, pilot, *blocks):
    transcript = app.query_one("#transcript")
    for block in blocks:
        await transcript.mount(block)
        transcript.regroup(newest=True)
    await pilot.pause()
    return transcript


@pytest.mark.anyio
async def test_calls_that_only_look_fold_into_one_row():
    app = make_app()
    async with app.run_test(size=(80, 40)) as pilot:
        calls = [looked("a"), looked("b"), looked("x", "grep", "error", error="bad pattern")]
        shell = ToolBlock(ToolView("s", "shell", {"command": "make"}, "done"))
        transcript = await show(app, pilot, *calls, shell, looked("c"))
        group = transcript.query_one(GroupRow)
        assert "Read 2 files, Searched 1 time · 1 failed" in str(group.render())
        assert not any(call.display for call in calls)
        assert shell.display and transcript.children[-1].display  # one call alone stays as it is
        await pilot.click(group)
        assert all(call.display for call in calls)


@pytest.mark.anyio
async def test_a_group_follows_a_call_that_ends_later():
    app = make_app()
    async with app.run_test(size=(80, 40)) as pilot:
        late = looked("b", status="running")
        group = (await show(app, pilot, looked("a"), late)).query_one(GroupRow)
        assert "failed" not in str(group.render())
        late.apply(ToolView("b", "read", {"file_path": "b.py"}, "error", error="gone"))
        assert "1 failed" in str(group.render())


@pytest.mark.anyio
async def test_a_thought_between_two_looks_folds_with_them():
    app = make_app()
    async with app.run_test(size=(80, 40)) as pilot:
        between, last = ReasoningBlock("which one?"), ReasoningBlock("done now")
        await show(app, pilot, looked("a"), between, looked("b"), last)
        assert not between.display and last.display


@pytest.mark.anyio
async def test_the_arrows_choose_open_and_close_an_entry():
    app = make_app()
    async with app.run_test(size=(80, 40)) as pilot:
        ask, card, answer = UserBlock("fix it"), looked("a"), AssistantBlock("**Fixed**")
        transcript = await show(app, pilot, ask, card, answer)
        app.query_one("#composer").focus()
        await pilot.press("tab")
        assert app.focused is transcript and answer.has_class("chosen")
        await pilot.press("up", "right")
        assert card.has_class("chosen") and not card.collapsed and not answer.has_class("chosen")
        await pilot.press("left")
        assert card.collapsed
        await pilot.press("down", "shift+left")
        assert ask.has_class("chosen")
        await pilot.press("tab")
        assert app.focused is app.query_one("#composer") and not ask.has_class("chosen")


@pytest.mark.anyio
async def test_left_leaves_a_call_for_the_group_it_is_in():
    app = make_app()
    async with app.run_test(size=(80, 40)) as pilot:
        first, second = looked("a"), looked("b")
        transcript = await show(app, pilot, first, second)
        group = transcript.query_one(GroupRow)
        transcript.focus()
        await pilot.press("right", "down")
        assert first.has_class("chosen")
        await pilot.press("left")
        assert group.has_class("chosen") and not first.display


@pytest.mark.anyio
async def test_a_letter_goes_on_in_the_message_box():
    app = make_app()
    async with app.run_test(size=(80, 40)) as pilot:
        transcript = await show(app, pilot, UserBlock("hello"))
        transcript.focus()
        await pilot.press("h", "i")
        composer = app.query_one("#composer")
        assert app.focused is composer and composer.text == "hi"


@pytest.mark.anyio
async def test_the_chosen_entry_can_be_copied(monkeypatch):
    copied = []
    monkeypatch.setattr("wright.interfaces.tui.app.copy_text", lambda text: copied.append(text) or True)
    app = make_app()
    async with app.run_test(size=(80, 40)) as pilot:
        run = ToolBlock(ToolView("s", "shell", {"command": "make"}, "done", output="built\n"))
        transcript = await show(app, pilot, AssistantBlock("**Fixed** `a`"), run)
        transcript.focus()
        await pilot.press("ctrl+y", "up", "ctrl+y")
        await pilot.pause()
        assert copied == ["$ make\nbuilt", "**Fixed** `a`"]


@pytest.mark.anyio
async def test_the_message_scrolled_past_stays_in_sight():
    app = make_app()
    async with app.run_test(size=(80, 24)) as pilot:
        long = "\n\n".join(f"line {n}" for n in range(40))
        first, second = UserBlock("first question\nwith details"), UserBlock("second question")
        transcript = await show(app, pilot, first, AssistantBlock(long), second, AssistantBlock(long))
        pinned = app.query_one("#asked")
        transcript.scroll_end(animate=False)
        await pilot.pause()
        assert pinned.display and "second question" in str(pinned.render())
        transcript.scroll_to(y=second.virtual_region.y - 5, animate=False)
        await pilot.pause()
        assert "first question with details" in str(pinned.render())
        await pilot.click(pinned)
        await pilot.pause()
        assert not pinned.display
        assert first.region.y > pinned.region.y


@pytest.mark.anyio
async def test_the_message_is_pinned_when_the_output_grows():
    app = make_app()
    async with app.run_test(size=(80, 24)) as pilot:
        answer = AssistantBlock("one line")
        transcript = await show(app, pilot, UserBlock("question"), answer)
        transcript.anchor()
        await pilot.pause()
        assert not app.query_one("#asked").display
        answer.set_draft("\n\n".join(f"line {n}" for n in range(60)))
        await pilot.pause(0.1)
        assert transcript.scroll_y > 0 and app.query_one("#asked").display
        assert app.query_one("#asked").region.bottom <= transcript.content_region.y


def plan_call(status="done", **more):
    return ToolView("p", "update_plan", {"steps": [{"id": "1", "title": "Look"}]}, status, **more)


@pytest.mark.anyio
async def test_the_plan_shows_above_the_message_box_and_not_as_rows():
    app = make_app()
    async with app.run_test(size=(80, 24)) as pilot:
        transcript = app.query_one("#transcript")
        app.on_tool_upsert(ToolUpsert(plan_call("running")))
        app.on_tool_upsert(ToolUpsert(plan_call()))
        await pilot.pause()
        assert not transcript.query(ToolBlock)
        app.on_tool_upsert(ToolUpsert(plan_call("error", error="no steps")))
        await pilot.pause()
        assert len(transcript.query(ToolBlock)) == 1


def test_the_plan_pane_shows_itself_while_there_is_work():
    pane = PlanPane()
    steps = [{"title": f"step {n}", "status": "completed" if n < 6 else "in_progress" if n == 6 else "pending"} for n in range(12)]
    assert not pane.toggle()
    pane.follow(steps, idle=False)
    assert pane.display
    pane.follow(steps, idle=True)
    assert not pane.display
    assert pane.toggle() and pane.display
    pane.follow(steps, idle=True)
    assert pane.display  # as asked
    pane.follow([{"title": "new", "status": "pending"}], idle=False)
    assert pane.display and pane.toggle() and not pane.display
    rows = plan_rows(steps).plain.splitlines()
    assert "▶ step 6" in rows and rows[-1].strip() == "5 more steps" and len(rows) == 8


def test_changes_that_a_command_printed_are_colored():
    diff = "diff --git a/x b/x\n@@ -1 +1 @@\n-old\n+new\n"
    body = _tool_body(ToolView("s", "shell", {"command": "git diff"}, "done", output=diff))
    printed = body.renderables[-1]
    assert {str(span.style) for span in printed.spans} >= {"red", "green"}


@pytest.mark.anyio
async def test_enter_shows_all_of_an_entry_and_escape_goes_back():
    app = make_app()
    async with app.run_test(size=(80, 24)) as pilot:
        output = "\n".join(f"line {number}" for number in range(300))
        shell = ToolBlock(ToolView("s", "shell", {"command": "make"}, "done", {"output": output, "returncode": 0}))
        transcript = await show(app, pilot, UserBlock("build it"), shell)
        assert "line 5\n" not in str(_plain(_tool_body(shell.tool)))
        transcript.focus()
        await pilot.press("enter")
        assert isinstance(app.screen, EntryViewer)
        shown = _plain(shell.view_body())
        assert "line 5\n" in shown and "line 299" in shown
        body = app.screen.query_one("#viewer-body")
        await pilot.press("G")
        assert body.scroll_y == body.max_scroll_y > 200
        await pilot.press("g")
        assert body.scroll_y == 0
        await pilot.press("escape")
        assert not isinstance(app.screen, EntryViewer)
        assert app.focused is transcript and shell.has_class("chosen")


@pytest.mark.anyio
async def test_the_viewer_follows_a_command_that_still_prints():
    app = make_app()
    async with app.run_test(size=(80, 24)) as pilot:
        def tool(lines):
            return ToolView("s", "shell", {"command": "make"}, "running", output="\n".join(f"line {n}" for n in range(lines)))

        shell = ToolBlock(tool(100))
        (await show(app, pilot, shell)).focus()
        await pilot.press("enter", "G")
        body = app.screen.query_one("#viewer-body")
        shell.apply(tool(200))
        app.screen._look()
        await pilot.pause()
        assert body.scroll_y == body.max_scroll_y > 150
        await pilot.press("g")
        shell.apply(tool(300))
        app.screen._look()
        await pilot.pause()
        assert body.scroll_y == 0


@pytest.mark.anyio
async def test_the_viewer_keeps_following_when_the_new_lines_are_laid_out_late(monkeypatch):
    """On a busy computer the screen refreshed before the new text had its height."""
    app = make_app()
    async with app.run_test(size=(80, 24)) as pilot:
        def tool(lines):
            return ToolView("s", "shell", {"command": "make"}, "running", output="\n".join(f"line {n}" for n in range(lines)))

        shell = ToolBlock(tool(100))
        (await show(app, pilot, shell)).focus()
        await pilot.press("enter", "G")
        body = app.screen.query_one("#viewer-body")
        monkeypatch.setattr(body, "call_after_refresh", lambda run, *values: run(*values))
        for lines in (200, 300):
            shell.apply(tool(lines))
            app.screen._look()
            await pilot.pause()
            assert body.scroll_y == body.max_scroll_y > lines - 50


@pytest.mark.anyio
async def test_the_viewer_searches_a_long_output():
    app = make_app()
    async with app.run_test(size=(80, 24)) as pilot:
        lines = [f"第 {number} 行 {'Error: broken' if number in {40, 120, 280} else 'fine'}" for number in range(300)]
        shell = ToolBlock(ToolView("s", "shell", {"command": "make"}, "done", {"output": "\n".join(lines), "returncode": 0}))
        (await show(app, pilot, shell)).focus()
        await pilot.press("enter")
        viewer = app.screen
        body, text = viewer.query_one("#viewer-body"), viewer.query_one("#viewer-text")

        def seen():
            return [text.render_line(row).text for row in range(int(body.scroll_y), int(body.scroll_y) + body.size.height)]

        await pilot.press("slash", *"error")  # small letters find capitals
        assert any("第 40 行" in row for row in seen()) and "1/3" in str(viewer.query_one("#viewer-hint").render())
        await pilot.press("enter", "n")
        assert any("第 120 行" in row for row in seen())
        await pilot.press("N", "N")
        assert any("第 280 行" in row for row in seen())  # round to the last
        row = next(at for at in range(text.size.height) if "第 280 行" in text.render_line(at).text)
        marked = [part.text for part in text.render_line(row) if part.style and part.style.bgcolor
                  and part.style.bgcolor.name == "#ffd75f"]
        assert marked == ["Error"]
        await pilot.press("slash", *"!")
        assert body.scroll_y > 200  # nothing found leaves the view alone
        await pilot.press("escape")
        assert app.screen is viewer and not viewer.query_one("#viewer-search").display
        await pilot.press("escape")
        assert app.screen is not viewer


@pytest.mark.anyio
async def test_a_search_goes_on_when_more_is_printed():
    app = make_app()
    async with app.run_test(size=(80, 24)) as pilot:
        def tool(count):
            return ToolView("s", "shell", {"command": "make"}, "running", output="warning\n" * count)

        shell = ToolBlock(tool(2))
        (await show(app, pilot, shell)).focus()
        await pilot.press("enter", "slash", *"warning", "enter")
        assert "1/2" in str(app.screen.query_one("#viewer-hint").render())
        # On a slow computer the text gets its new height only after the search ran again.
        app.screen.call_after_refresh = lambda look: look()
        shell.apply(tool(5))
        app.screen._look()
        for _ in range(100):
            await pilot.pause(0.05)
            if "1/5" in str(app.screen.query_one("#viewer-hint").render()):
                break
        assert "1/5" in str(app.screen.query_one("#viewer-hint").render())


@pytest.mark.anyio
async def test_enter_opens_the_row_of_several_calls():
    app = make_app()
    async with app.run_test(size=(80, 24)) as pilot:
        transcript = await show(app, pilot, looked("a"), looked("b"))
        transcript.focus()
        await pilot.press("enter")
        assert transcript.query_one(GroupRow).open and not isinstance(app.screen, EntryViewer)


@pytest.mark.anyio
async def test_a_message_set_aside_returns_after_the_next_one():
    app = make_app()
    async with app.run_test(size=(80, 24)) as pilot:
        composer = app.query_one("#composer")
        composer.focus()
        composer.set_text("long plan")
        await pilot.press("ctrl+s")
        assert composer.text == "" and composer.has_stash
        await pilot.press("ctrl+s")
        assert composer.text == "long plan" and not composer.has_stash
        await pilot.press("ctrl+s", "ctrl+z")  # as with other changes, undo takes it back
        assert composer.text == "long plan" and not composer.has_stash
        await pilot.press("ctrl+s")
        composer.set_text("/help")
        composer.submit_text()
        assert composer.text == "long plan" and not composer.has_stash


@pytest.mark.anyio
async def test_a_message_that_was_not_sent_does_not_replace_the_one_set_aside():
    app = make_app()
    async with app.run_test(size=(80, 24)):
        composer = app.query_one("#composer")
        composer.set_text("long plan")
        composer.stash(comes_back=True)
        composer.set_text("/nonsense")
        composer.submit_text()
        composer.give_back("/nonsense")
        assert composer.text == "/nonsense" and composer.has_stash
        composer.set_text("typed since")
        composer.give_back("/nonsense")
        assert composer.text == "typed since"


@pytest.mark.anyio
async def test_a_message_cleared_with_escape_comes_back_only_when_asked():
    app = make_app()
    app.rt.agent_idle = SimpleNamespace(is_set=lambda: True)
    async with app.run_test(size=(80, 24)) as pilot:
        composer = app.query_one("#composer")
        composer.focus()
        composer.set_text("long plan")
        await pilot.press("escape", "escape")
        assert composer.text == "" and composer.has_stash
        composer.set_text("/help")
        composer.submit_text()
        assert composer.text == ""
        await pilot.press("ctrl+s")
        assert composer.text == "long plan"


def _plain(renderable):
    console = Console(file=io.StringIO(), width=200)
    console.print(renderable)
    return console.file.getvalue()


@pytest.mark.anyio
async def test_a_click_chooses_the_entry_and_leaves_the_view():
    app = make_app()
    async with app.run_test(size=(80, 24)) as pilot:
        answers = [AssistantBlock(f"answer {number}") for number in range(40)]
        transcript = await show(app, pilot, *answers)
        transcript.release_anchor()
        transcript.scroll_to(y=10, animate=False)
        await pilot.pause()
        clicked = next(answer for answer in answers if answer.region.y >= transcript.region.y + 5)
        await pilot.click(clicked, offset=(3, 0))
        assert [block for block in answers if block.has_class("chosen")] == [clicked]
        assert transcript.has_focus and transcript.scroll_y == 10
        await pilot.press("down")
        assert answers[answers.index(clicked) + 1].has_class("chosen")
        await pilot.press("enter")
        assert isinstance(app.screen, EntryViewer)


@pytest.mark.anyio
async def test_a_click_on_a_card_opens_and_chooses_it():
    app = make_app()
    async with app.run_test(size=(80, 24)) as pilot:
        first, second = (ToolBlock(ToolView(key, "shell", {"command": "make"}, "done")) for key in "ab")
        await show(app, pilot, first, second)
        await pilot.click(first.query_one("CollapsibleTitle"))
        await pilot.pause()
        assert not first.collapsed and first.has_class("chosen") and not second.has_class("chosen")

        # One that opens by itself leaves the person at the message box.
        app.query_one("#composer").focus()
        second.collapsed = False
        await pilot.pause()
        await pilot.press(*"a b")
        assert app.query_one("#composer").text == "a b"


@pytest.mark.anyio
async def test_the_palette_finds_a_command_by_what_it_does():
    sent = []

    class App(ScrollTestApp):
        def on_multiline_composer_submitted(self, event):
            event.prevent_default()
            sent.append(event.value)

    app = App(make_app().rt)
    async with app.run_test(size=(90, 30)) as pilot:
        composer = app.query_one("#composer")
        composer.set_text("half a message")
        await pilot.press("ctrl+p", *"tokens cost")
        assert isinstance(app.screen, PaletteModal)
        await pilot.press("enter")
        await pilot.pause()
        assert sent == ["/context"] and composer.text == "half a message"

        await pilot.press("ctrl+p", *"rename", "enter")
        await pilot.pause()
        assert composer.text == "/rename " and composer.has_stash and len(sent) == 1

        composer.set_text("")
        composer.unstash()
        await pilot.press("ctrl+p", *"aside", "enter")  # what only a key does
        await pilot.pause()
        assert composer.text == "" and composer.has_stash
        await pilot.press("ctrl+p", *"zzz", "enter")
        assert isinstance(app.screen, PaletteModal)
        await pilot.press("ctrl+p")
        assert not isinstance(app.screen, PaletteModal)
