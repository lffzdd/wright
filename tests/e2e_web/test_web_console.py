"""Regressions found by driving the web console against a scripted model."""

from __future__ import annotations

import time

import pytest

from .conftest import ENABLED, tool_call

pytestmark = pytest.mark.skipif(not ENABLED, reason="set WRIGHT_E2E_WEB=1 to run browser end-to-end tests")


def test_a_model_error_ends_the_turn_not_the_session(stack, console):
    console.new_task()
    stack.script([{"quirk": "http400"}])
    console.send("trigger an error")
    assert "The service did not accept the request" in console.timeline()
    assert "fake bad request" in console.timeline()

    stack.script([{"content": "recovered after error", "finish_reason": "stop"}])
    console.send("try again")
    text = console.timeline()
    assert "recovered after error" in text
    assert text.index("The service did not accept the request") < text.index("try again")


def test_a_refused_key_is_explained_with_the_next_step_and_never_shown(stack, console):
    console.new_task()
    stack.script([{"quirk": "http401"}])
    console.send("use a wrong key")
    assert "The provider refused the key or sign-in for" in console.timeline()
    assert "Settings > Models" in console.timeline()
    session = next(item for item in console.sessions() if item["user_goal"] == "use a wrong key")
    saved = console.page.request.get(f"{stack.base}api/v1/sessions/{session['session_id']}/preview")
    failure = next(item for item in saved.json()["timeline"] if item["kind"] == "status")
    assert failure["code"] == "error.key_refused"
    assert "sk-e2e" not in saved.text() + console.timeline()


@pytest.mark.parametrize(("case", "reply"), [
    ("empty_args", {"tool_calls": [tool_call("b1", "glob", "")]}),
    ("repeat_id_name", {"tool_calls": [tool_call("c1", "glob", {})], "quirk": "repeat_id_name"}),
    ("no_index", {"tool_calls": [tool_call("i1", "read", {"file": "hello.txt"}),
                                 tool_call("i2", "glob", {})], "quirk": "no_index"}),
])
def test_openai_compatible_stream_variants(stack, console, case, reply):
    console.new_task()
    stack.script([reply, {"content": f"done {case}", "finish_reason": "stop"}])
    console.send(case, wait_ms=4500)
    text = console.timeline()
    assert f"done {case}" in text
    assert "could not be parsed" not in text


def test_live_timeline_matches_history(stack, console):
    console.new_task()
    stack.script([
        {"content": "Step one narration.", "tool_calls": [tool_call("m1", "read", {"file": "hello.txt"})]},
        {"content": "Step two narration.", "tool_calls": [tool_call("m2", "read", {"file": "hello.txt"})]},
        {"content": "Final summary.", "finish_reason": "stop"},
    ])
    console.send("multi step", wait_ms=5000)

    def segment() -> str:
        text = console.timeline()
        return text[text.rfind("multi step"):]

    live = segment()
    assert live.index("Step one narration.") < live.index("Step two narration.") < live.index("Final summary.")
    assert "1 lines" in live and "failed" not in live
    console.page.reload()
    console.page.wait_for_timeout(2500)
    replay = segment()
    assert all(text in replay for text in ("Step one narration.", "Step two narration.", "Final summary."))


def test_stop_interrupts_streaming_and_leaves_no_stale_banner(stack, console):
    console.new_task()
    stack.script([{"content": "slow " * 40, "quirk": "slow", "finish_reason": "stop"}])
    console.send("stream slowly", wait_ms=2200)
    console.page.get_by_role("button", name="Stop", exact=False).first.click()
    console.page.wait_for_timeout(2500)
    assert console.timeline().count("slow") < 30

    stack.script([{"content": "fine answer", "finish_reason": "stop"}])
    console.send("normal one")
    text = console.timeline()
    after = text[text.rfind("normal one"):]
    assert "fine answer" in after
    assert "cancelled" not in after.lower()


def test_finished_sessions_never_block_a_new_task(stack, console):
    for index in range(5):
        console.new_task()
        stack.script([{"content": f"answer {index}", "finish_reason": "stop"}])
        console.send(f"filler {index}", wait_ms=0)
        console.page.locator("main").get_by_text(f"answer {index}").first.wait_for(timeout=20_000)
    sessions = console.sessions()
    assert sum(1 for item in sessions if item.get("active")) <= 4
    assert not any(item["session_id"] == "open_requests" for item in sessions)


def test_one_session_rule_covers_repeated_edits(stack, console):
    console.new_task()
    stack.script([
        {"content": "Reading.", "tool_calls": [tool_call("e0", "read", {"file": "src/calc.py"})]},
        {"content": "Editing.", "tool_calls": [tool_call("e1", "edit", {"file": "src/calc.py", "old_text": "a - b", "new_text": "a + b"})]},
        {"content": "Again.", "tool_calls": [tool_call("e2", "edit", {"file": "src/calc.py", "old_text": "a + b", "new_text": "b + a"})]},
        {"content": "Both edits done.", "finish_reason": "stop"},
    ])
    console.send("edit twice", wait_ms=4000)
    assert "Wright wants to change a file" in console.page.inner_text(".approval-card")
    console.page.get_by_role("button", name="Allow all edits in this project", exact=False).first.click()
    console.page.wait_for_timeout(4000)
    assert "Both edits done." in console.timeline()
    assert console.page.query_selector(".approval-card") is None
    assert (stack.workspace / "src" / "calc.py").read_text().strip().endswith("b + a")
    console.page.locator('#workspace-inspector [data-panel="permissions"]').click()
    console.page.wait_for_timeout(1500)
    # The one click left exactly one saved rule: the project, reads and edits, this session only.
    rules = console.page.locator(".rule-row.allow")
    assert rules.count() == 1
    row = rules.first
    assert row.locator(".rule-row-pattern").inner_text().endswith("/ws/**")
    assert "This session" in row.inner_text() and "Write" in row.inner_text()
    assert "Edit anything in" in row.get_attribute("title")
    console.page.get_by_role("tab", name="Overview").click()


def test_reading_outside_the_project_makes_no_failing_requests(stack, console):
    failures: list[str] = []

    def record(response) -> None:
        if response.status >= 400 and "/api/" in response.url:
            failures.append(f"{response.status} {response.url}")

    console.page.on("response", record)
    try:
        console.new_task()
        stack.script([
            {"tool_calls": [tool_call("o1", "read", {"file": "/etc/hostname"})]},
            {"content": "read it", "finish_reason": "stop"},
        ])
        console.send("read a system file", wait_ms=3500)
        assert console.page.locator(".approval-card").count() == 0
        # The cards read the session's files and changes.
        inspector = console.page.locator("#workspace-inspector")
        console.page.wait_for_timeout(2500)
        assert "Browse the project" in inspector.inner_text()
        assert "read it" in console.timeline()
    finally:
        console.page.remove_listener("response", record)
    assert not [item for item in failures if "/tree" in item or "/changes" in item], failures


def test_regenerating_restores_the_files_the_turn_changed(stack, console):
    kept = stack.workspace / "hello.txt"
    before = kept.read_text()
    console.new_task()
    stack.script([
        {"content": "Reading.", "tool_calls": [tool_call("r0", "read", {"file": "hello.txt"})]},
        {"content": "Editing.", "tool_calls": [
            tool_call("r1", "edit", {"file": "hello.txt", "old_text": "hello", "new_text": "changed"}),
            tool_call("r2", "write", {"file": "created.txt", "content": "new\n"}),
        ]},
        {"content": "First answer.", "finish_reason": "stop"},
    ])
    console.send("change files", wait_ms=0)
    for name in ("hello.txt", "created.txt"):
        card = console.page.locator(".approval-card", has_text=name)
        card.locator("button.primary").click()
        card.wait_for(state="detached")
    console.page.locator(".timeline").get_by_text("First answer.").wait_for()
    assert "changed" in kept.read_text() and (stack.workspace / "created.txt").exists()

    stack.script([{"content": "Second answer.", "finish_reason": "stop"}])
    console.page.get_by_role("button", name="Regenerate").last.click()
    dialog = console.page.get_by_role("alertdialog")
    dialog.wait_for()
    rows = {" ".join(row.split()) for row in dialog.get_by_role("listitem").all_inner_texts()}
    assert rows == {"Restore hello.txt", "Delete created.txt"}
    assert dialog.get_by_role("checkbox").is_checked()
    dialog.get_by_role("button", name="Regenerate").click()
    console.page.locator(".timeline").get_by_text("Second answer.").wait_for()
    assert "First answer." not in console.timeline()
    assert kept.read_text() == before
    assert not (stack.workspace / "created.txt").exists()


def test_formulas_and_diagrams_are_drawn_under_the_policy_of_the_page(stack, console):
    console.new_task()
    answer = "Energy \\(\\vec{E}=mc^2\\)\n\n```mermaid\nflowchart LR\n  A[开始] --> B\n```\n\nDrawn."
    stack.script([{"content": answer, "finish_reason": "stop"}])
    console.send("draw it")
    arrow = console.page.locator(".katex svg")
    arrow.wait_for(state="attached")
    assert 0 < arrow.evaluate("(node) => node.getBoundingClientRect().width") < 30
    picture = console.page.get_by_role("img", name="Diagram")
    picture.wait_for()
    assert picture.evaluate("(node) => node.decode().then(() => node.naturalWidth)") > 100


@pytest.mark.parametrize("width", [390, 320])
def test_the_composer_fits_a_narrow_page(stack, console, width):
    console.new_task()
    stack.script([{"content": "narrow answer", "finish_reason": "stop"}])
    console.send("narrow page")
    size = console.page.viewport_size
    try:
        console.page.set_viewport_size({"width": width, "height": 800})
        console.page.wait_for_timeout(500)
        inside, outside = console.page.evaluate("""() => {
            const box = document.querySelector('.composer').getBoundingClientRect();
            const shown = [...document.querySelectorAll('.composer .cbar > *')].filter((item) => item.checkVisibility());
            const edges = shown.map((item) => item.getBoundingClientRect());
            return [edges.every((edge) => edge.left >= box.left && edge.right <= box.right), box.right > innerWidth];
        }""")
        assert inside and not outside
        # Without room for its label the button still says what it is.
        assert console.page.get_by_role("button", name="Permission mode").is_visible()
    finally:
        console.page.set_viewport_size(size)


SELECT_WORDS = """([row, text, nth]) => {
  const walk = document.createTreeWalker(document.querySelectorAll('main .timeline .msg-row')[row], NodeFilter.SHOW_TEXT);
  for (let node = walk.nextNode(); node; node = walk.nextNode()) {
    for (let at = node.data.indexOf(text); at >= 0; at = node.data.indexOf(text, at + 1)) {
      if (--nth) continue;
      node.parentElement.scrollIntoView({ block: "center" });
      getSelection().setBaseAndExtent(node, at, node, at + text.length);
      document.body.dispatchEvent(new PointerEvent("pointerup", { bubbles: true }));
      return true;
    }
  }
  return false;
}"""
# What is painted: the words, those before them in the same text, and whether the conversation shows them.
PAINTED = """() => {
  const [range] = [...CSS.highlights.get("quoted") ?? []];
  if (!range) return null;
  const view = document.querySelector("main .conversation-scroll").getBoundingClientRect();
  const { top, bottom } = range.getBoundingClientRect();
  return [range.toString(), range.startContainer.data.slice(0, range.startOffset), top >= view.top && bottom <= view.bottom];
}"""


def painted(page, wanted=lambda now: now is not None and now[2]):
    """What is painted once it is as wanted. The page allows no eval, so it is asked again and again."""
    deadline = time.monotonic() + 10
    while not wanted(now := page.evaluate(PAINTED)):
        assert time.monotonic() < deadline, now
        page.wait_for_timeout(50)
    return now


def test_a_quote_leads_to_the_very_words_it_was_taken_from(stack, console):
    page = console.page
    console.new_task()
    filler = "\n\n".join(f"Paragraph {number}." for number in range(40))
    code = "\n".join(f"value_{number} = {number}" for number in range(60))
    stack.script([
        {"content": "First I look at the total.",
         "tool_calls": [tool_call(f"q{n}", "shell", {"command": f"echo printed {n}"}) for n in range(5)]},
        {"content": f"One total, another total here.\n\n```python\n{code}\n```\n\n{filler}", "finish_reason": "stop"},
        {"content": "Noted.", "finish_reason": "stop"},
        {"content": "Noted again.", "finish_reason": "stop"},
        {"content": "And again.", "finish_reason": "stop"},
    ])
    console.send("Where is the total?")
    page.locator("main .timeline").get_by_text("Paragraph 39.").wait_for()

    def quote(row, text, nth):
        assert page.evaluate(SELECT_WORDS, [row, text, nth])
        page.get_by_role("toolbar").get_by_role("button", name="Quote", exact=True).click()

    def leads_to(link, text, before):
        link.click()
        assert painted(page)[:2] == [text, before]
        page.mouse.wheel(0, 1)  # the reader goes on, and the mark goes
        painted(page, lambda now: now is None)

    # The second of two, from the box before it is sent.
    answer = 2
    quote(answer, "total", 2)
    page.locator("main .composer .quote-open").wait_for()
    leads_to(page.locator("main .composer .quote-open"), "total", "One total, another ")
    console.send("This one?")
    # A line in the middle of a code block that was folded since.
    quote(answer, "value_40", 1)
    page.locator("main .code-collapse").first.click()
    console.send("And this?")
    # A remark that is folded away with the work.
    page.locator("main .process-fold-head").first.click()
    quote(1, "the total", 1)
    page.locator("main .process-fold-head").first.click()
    console.send("What for?")
    links = page.locator("main .sent-quote")
    for _ in ("now", "after a reload"):
        leads_to(links.nth(0), "total", "One total, another ")
        leads_to(links.nth(1), "value_40", "")
        leads_to(links.nth(2), "the total", "First I look at ")
        page.reload()
        links.nth(2).wait_for()


def test_a_side_chat_works_beside_the_task_and_both_quote_each_other(stack, console):
    page = console.page
    console.new_task()
    side = page.locator(".aside-chat")
    box = side.get_by_role("textbox")
    stack.script([
        {"content": "Working on it, slowly.", "hold": "release-task", "finish_reason": "stop"},
        {"tool_calls": [tool_call("s1", "read", {"file": "hello.txt"})]},
        {"content": "The file greets **you**.", "finish_reason": "stop"},
        {"tool_calls": [tool_call("s2", "shell", {"command": "touch made-beside.txt"})]},
        {"content": "It is there now.", "finish_reason": "stop"},
    ])
    console.send("a long task")
    stop = page.locator("main").get_by_role("button", name="Stop", exact=False).first
    stop.wait_for()
    try:
        page.get_by_role("button", name="Open in a tab").click()
        page.get_by_role("menuitem", name="Side chat").click()
        side.locator(".aside-intro").wait_for()
        # The model is shown, and can be chosen for this chat alone.
        side.get_by_role("combobox", name="Model").or_(side.locator(".select-model")).first.wait_for()
        page.locator(".timeline").get_by_text("Working on it, slowly.").first.click(click_count=3)
        page.get_by_role("button", name="Ask in side chat").click()
        side.locator(".quote-chip").wait_for()
        box.fill("What does hello.txt say?")
        page.keyboard.press("Enter")
        side.get_by_text("The file greets you.").wait_for()
        # What it quotes leads back to the main conversation.
        side.locator(".sent-quote").click()
        assert painted(page)[0] == "Working on it, slowly."
        # A command that may change files asks while the task works in the same folder.
        box.fill("Make that file")
        page.keyboard.press("Enter")
        side.locator(".interaction-dock").get_by_role("button", name="Allow once").click()
        side.get_by_text("It is there now.").wait_for()
        assert (stack.workspace / "made-beside.txt").exists()
        assert stop.is_visible()
        # The key that stops a turn stops the one it is pressed in.
        stack.script([{"content": "A long answer.", "hold": "release-side", "finish_reason": "stop"}])
        box.fill("Tell me more")
        page.keyboard.press("Enter")
        side.get_by_text("A long answer.").wait_for()
        box.press("ControlOrMeta+.")
        side.locator(".send-button.stop").wait_for(state="hidden")
        assert stop.is_visible()
    finally:
        stack.release("release-side")
        stack.release("release-task")
        (stack.workspace / "made-beside.txt").unlink(missing_ok=True)
    stop.wait_for(state="hidden")
    assert "What does hello.txt say?" not in console.timeline()
    # It is saved with the session, and listed nowhere.
    count = len(console.sessions())
    page.reload()
    page.locator("main .timeline").get_by_text("Working on it, slowly.").wait_for()
    if not page.locator("#workspace-inspector").is_visible():
        page.get_by_role("button", name="Open inspector").click()
    side.get_by_text("The file greets you.").wait_for()
    assert len(console.sessions()) == count
    side.get_by_text("The file greets you.").click(click_count=3)
    page.get_by_role("toolbar").get_by_role("button", name="Quote in main chat").click()
    stack.script([{"content": "Thanks for the hint.", "finish_reason": "stop"}])
    console.send("Use this")
    page.locator("main .sent-quote").get_by_text("The file greets you.").wait_for()
    page.locator("main").get_by_text("Thanks for the hint.").wait_for()
    # Another one beside it knows nothing of the first, which stays in the overview when its tab is closed.
    page.get_by_role("button", name="Open in a tab").click()
    page.get_by_role("menuitem", name="Side chat").click()
    page.locator(".aside-chat:visible .aside-intro").wait_for()
    tabs = page.locator(".panel-tab-close")
    while tabs.count():
        tabs.first.click()
    listed = page.locator(".activity-card", has=page.get_by_role("heading", name="Side chat")).locator(".activity-item")
    assert listed.count() == 1
    listed.locator(".activity-row").click()
    side.get_by_text("The file greets you.").wait_for()
    page.get_by_role("tab", name="Overview").click()
    listed.hover()
    listed.locator(".activity-locate").click()
    page.get_by_role("alertdialog").get_by_role("button", name="Delete", exact=True).click()
    listed.wait_for(state="detached")
    assert side.count() == 0
    page.get_by_role("tab", name="Overview").click()


def test_deleting_a_conversation_names_the_schedules_that_end_with_it(stack, console):
    console.new_task()
    stack.script([{"content": "hello", "finish_reason": "stop"}])
    console.send("keep an eye on it")
    console.send("/loop 10m look at CI", wait_ms=2000)
    page = console.page
    row = page.locator(".session-row", has_text="keep an eye on it").first
    row.click(button="right")
    page.get_by_role("menuitem", name="Delete", exact=False).click()
    dialog = page.get_by_role("alertdialog")
    dialog.get_by_text("What goes on in it ends too: look at CI.").wait_for()
    dialog.get_by_role("button", name="Delete", exact=True).click()
    page.wait_for_timeout(1500)
    assert page.locator(".session-row", has_text="keep an eye on it").count() == 0
