"""A page that reloads, drops its stream or switches sessions shows what an undisturbed page shows."""

from __future__ import annotations

import base64
import difflib
import json
import re
import time

import pytest

from .conftest import ENABLED, WebServer, tool_call

pytestmark = pytest.mark.skipif(not ENABLED, reason="set WRIGHT_E2E_WEB=1 to run browser end-to-end tests")

# Lets a test drop the page's event stream, and keep it from connecting, the way a lost connection does.
TRACK_SOCKETS = """(() => {
  const Native = WebSocket;
  window.sockets = [];
  window.WebSocket = class extends Native {
    constructor(url) { super(window.unreachable ? "ws://127.0.0.1:1/" : url); window.sockets.push(this); }
  };
})()"""
PIXEL = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
DROP_STREAM = "window.sockets.forEach((socket) => socket.close())"


def _view(page) -> list[str]:
    """The conversation as text, without the parts that depend on when it is read."""
    # How long the turn has run ticks on; the count of uncommitted files is read once per page load.
    lines = [line.strip() for line in page.inner_text("main").splitlines()]
    return [
        re.sub(r"\b\d+(\.\d+)?(ms|s)\b", "TIME", line) for line in lines
        if line and not re.fullmatch(r"\d+ uncommitted", line)
    ]


def _wait(page, condition, what: str, timeout: float = 15) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, f"{what}\n{page.inner_text('main')}"
        page.wait_for_timeout(100)


def _wait_text(page, text: str) -> None:
    _wait(page, lambda: text in page.inner_text("main"), f"never showed {text!r}")


def _assert_same(kept, other, timeout: float = 8) -> None:
    """Both pages settle on the same conversation; how they differ is the failure message."""
    deadline = time.monotonic() + timeout
    while _view(kept) != _view(other) and time.monotonic() < deadline:
        kept.wait_for_timeout(200)
    mine, theirs = _view(kept), _view(other)
    assert mine == theirs, "\n".join(difflib.unified_diff(mine, theirs, "undisturbed page", "other page", lineterm=""))


def _print_events(page) -> None:
    """What the page is sent, and when: pytest shows it with a failure, so a missing update can be traced."""
    began = time.monotonic()

    def received(frame) -> None:
        body = json.loads(frame)
        print(f"{time.monotonic() - began:7.2f}s", body.get("seq"), body["type"], (body.get("snapshot") or {}).get("last_seq", ""))

    page.on("websocket", lambda socket: "/stream?" in socket.url and socket.on("framereceived", received))


@pytest.fixture
def other(stack, console):
    """A second tab; open the running session in it with ``_open``."""
    _print_events(console.page)
    tab = console.page.context.new_page()
    tab.add_init_script(TRACK_SOCKETS)
    yield tab
    tab.close()


def _open(stack, page, text: str) -> None:
    page.goto(stack.base)
    _wait_text(page, text)


def _type(page, text: str) -> None:
    page.locator(".composer textarea").first.fill(text)
    page.keyboard.press("Enter")


def _choose_session(page, title: str) -> None:
    page.locator("aside, nav").get_by_text(title).first.click()


def test_a_reload_keeps_messages_added_mid_turn_and_how_long_steps_took(stack, console, other):
    console.new_task()
    stack.script([
        {"reasoning": "Look around.", "content": "Working on it", "hold": "added-1", "tool_calls": [tool_call("q1", "read", {"file": "hello.txt"})]},
        {"content": "Taking both in", "hold": "added-2"},
    ])
    console.send("start the work", wait_ms=0)
    _wait_text(console.page, "Working on it")
    for text in ("second message", "third message"):
        _type(console.page, text)
        _wait_text(console.page, text)
    _open(stack, other, "third message")
    _assert_same(console.page, other)  # still queued

    stack.release("added-1")
    _wait_text(console.page, "Taking both in")
    _open(stack, other, "Taking both in")
    _assert_same(console.page, other)
    assert "TIME" in _view(other)[_view(other).index("Read"):][:4]

    stack.release("added-2")
    _wait_text(console.page, "Done")
    _assert_same(console.page, other)
    assert console.timeline().count("Working on it") == 1
    _open(stack, other, "Done")
    _assert_same(console.page, other)


def test_an_approval_or_answer_given_in_one_tab_settles_the_other(stack, console, other):
    console.new_task()
    stack.script([
        {"content": "Asking.", "tool_calls": [tool_call("k1", "ask_user", {"question": "Which colour?", "options": ["red", "blue"]})]},
        {"content": "Writing.", "tool_calls": [tool_call("k2", "write", {"file": "settled.txt", "content": "blue\n"})]},
        {"content": "Both settled", "hold": "answers"},
    ])
    console.send("ask me things", wait_ms=0)
    _wait_text(console.page, "Which colour?")
    _open(stack, other, "Which colour?")
    _assert_same(console.page, other)
    other.get_by_role("button", name="blue").click()

    _wait_text(console.page, "settled.txt")
    assert console.page.locator(".ask-card").count() == 0
    _open(stack, other, "settled.txt")
    _assert_same(console.page, other)
    other.get_by_role("button", name="Allow once").first.click()

    _wait_text(console.page, "Both settled")
    assert console.page.locator(".approval-card").count() == 0
    _open(stack, other, "Both settled")
    _assert_same(console.page, other)
    stack.release("answers")
    _wait_text(console.page, "Done")
    _assert_same(console.page, other)


def test_a_reload_knows_which_parallel_calls_of_a_subagent_are_done(stack, console, other):
    console.new_task()
    stack.script([
        {"when": "delegate this", "content": "Delegating.", "tool_calls": [
            tool_call("s1", "spawn_agent", {"task": "CHILD looks around", "title": "Child"})]},
        {"when": "CHILD", "content": "Two at once.", "tool_calls": [
            tool_call("c1", "read", {"file": "hello.txt"}), tool_call("c2", "shell", {"command": "python3 -c 'import time; time.sleep(1)'"})]},
        {"when": "CHILD", "content": "Child result"},
        {"when": "delegate this", "content": "All done"},
    ])
    console.send("delegate this", wait_ms=0)
    _wait_text(console.page, "Can read files except credentials")
    console.page.locator(".subagent-card .tool-card-head").first.click()
    _wait_text(console.page, "Two at once.")
    # The first call finishes although the step waits for the second one.
    first = ".subagent-steps .tool-card >> nth=0"
    _wait(console.page, lambda: "1 lines" in console.page.inner_text(first), "the first call never finished")
    _open(stack, other, "Can read files except credentials")
    other.locator(".subagent-card .tool-card-head").first.click()
    _wait_text(other, "Two at once.")
    _assert_same(console.page, other)
    assert "1 lines" in other.inner_text(first)

    other.locator(".approval-card button.primary").first.click()
    _wait_text(console.page, "All done")
    _assert_same(console.page, other)


def test_a_reload_keeps_the_image_of_a_finished_message(stack, console):
    console.new_task()
    stack.script([{"content": "A white dot."}])
    console.page.locator(".composer input[type=file], input.file-input").first.set_input_files(
        {"name": "dot.png", "mimeType": "image/png", "buffer": base64.b64decode(PIXEL)},
    )
    console.page.locator(".attachments .picture").wait_for()
    console.send("what is this")
    _wait_text(console.page, "A white dot.")
    console.page.reload()
    _wait_text(console.page, "A white dot.")
    _wait(console.page, lambda: console.page.locator("main img[src*='/attachments/']").count() == 1, "the image is gone")


def test_a_dropped_stream_catches_up_with_a_turn_that_ended_meanwhile(stack, console, other):
    console.new_task()
    stack.script([
        {"content": "Before the drop.", "tool_calls": [tool_call("d1", "glob", {})]},
        {"content": "After the drop.", "hold": "drop"},
    ])
    console.send("drop the stream", wait_ms=0)
    _wait_text(console.page, "After the drop.")
    _open(stack, other, "After the drop.")
    other.evaluate(DROP_STREAM)
    _wait_text(other, "Not connected to Wright")
    _wait(other, lambda: "Not connected to Wright" not in other.inner_text("main"), "never reconnected")
    _assert_same(console.page, other)

    other.evaluate("window.unreachable = true")
    other.evaluate(DROP_STREAM)
    stack.release("drop")
    _wait_text(console.page, "Done")
    other.evaluate("window.unreachable = false")
    _wait_text(other, "Done")
    assert other.get_by_role("button", name="Stop", exact=False).count() == 0


def test_switching_away_from_a_running_session_and_back_loses_nothing(stack, console, other):
    console.new_task()
    stack.script([
        {"when": "keep running", "content": "First part.", "tool_calls": [tool_call("w1", "glob", {})]},
        {"when": "keep running", "content": "Second part.", "hold": "switch"},
        {"when": "wait in line", "content": "Its turn came."},
    ])
    console.send("keep running", wait_ms=0)
    _wait_text(console.page, "Second part.")
    _open(stack, other, "Second part.")

    console.new_task()
    console.send("wait in line", wait_ms=0)
    # The directory is taken: the message stays in view until its turn starts, also after a reload.
    _wait_text(console.page, "Waiting to start")
    _wait_text(console.page, "wait in line")
    console.page.reload()
    _wait_text(console.page, "wait in line")

    _choose_session(console.page, "keep running")
    _wait_text(console.page, "Second part.")
    _assert_same(other, console.page)
    stack.release("switch")
    _wait_text(console.page, "Done")
    _assert_same(other, console.page)
    _choose_session(console.page, "wait in line")
    _wait_text(console.page, "Its turn came.")
    assert "Waiting to start" not in console.timeline()


def test_another_console_on_this_machine_does_not_sign_this_one_out(stack, console, other, tmp_path):
    console.new_task()
    stack.script([{"content": "Still here."}])
    console.send("first console", wait_ms=0)
    _wait_text(console.page, "Still here.")
    (tmp_path / "ws").mkdir()
    second = WebServer(tmp_path, tmp_path / "ws")
    try:
        other.goto(second.start())
        _wait_text(other, "What can I do for you?")
        console.page.reload()
        _wait_text(console.page, "Still here.")
    finally:
        second.stop()


def test_a_restarted_server_explains_itself_and_the_open_page_recovers(stack, console, other):
    console.new_task()
    stack.script([
        {"content": "Before the restart.", "tool_calls": [tool_call("r1", "glob", {})]},
        {"content": "Cut off here", "hold": "restart"},
    ])
    console.send("survive a restart", wait_ms=0)
    _wait_text(console.page, "Cut off here")
    stack.restart_web()
    _wait(console.page, lambda: "Wright was restarted" in console.page.inner_text("body"), "never said why")

    other.goto(stack.url)
    _wait_text(other, "This turn was interrupted when Wright stopped.")
    # Signing in again anywhere in this browser is enough for the page that stayed open.
    _wait_text(console.page, "This turn was interrupted when Wright stopped.")
    _assert_same(console.page, other)
    stack.script([{"content": "Carrying on."}])
    _type(console.page, "continue")
    _wait_text(console.page, "Carrying on.")
    assert console.timeline().count("Before the restart.") == 1
