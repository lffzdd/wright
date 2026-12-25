"""``/rewind`` in the terminals: go back to before a message, with or without the files."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests import test_session_switching
from tests.responses import response
from tests.test_session_switching import _blocks, _count, _say, _until
from tests.test_session_switching import directory as directory_fixture
from tests.test_session_switching import model as model_fixture
from tests.test_session_switching import terminal as terminal_fixture
from tests.test_session_switching import tui as tui_fixture
from wright.application.session.controls import apply_control, interpret_control
from wright.application.session.directory import SessionDirectory
from wright.application.session_runtime.errors import SessionServiceError
from wright.application.workspace.references import render_captures, split_captures
from wright.interfaces.commands import control_text
from wright.interfaces.i18n import error_text
from wright.interfaces.interaction import InteractionHub
from wright.interfaces.session_operations import session_operations
from wright.interfaces.tui.modals import RewindFilesModal, RewindModal

model, directory, terminal, tui = model_fixture, directory_fixture, terminal_fixture, tui_fixture


class Writer(test_session_switching.Model):
    """Writes ``a.txt`` when told to, and answers with what it was told."""

    calls = 0

    def __call__(self, messages, **kwargs):
        last = messages[-1]
        text = str(last.get("content") or "")
        if kwargs.get("response_format") or "slow" in text:
            yield from super().__call__(messages, **kwargs)
        elif last["role"] == "user" and text.startswith("write "):
            self.calls += 1
            yield response(calls=[{"id": f"call_{self.calls}", "name": "write", "arguments": {
                "file": "a.txt", "content": text.removeprefix("write ") + "\n"}}])
        elif last["role"] == "user" and text.startswith("run "):
            self.calls += 1
            yield response(calls=[{"id": f"call_{self.calls}", "name": "shell", "arguments": {"command": text.removeprefix("run ")}}])
        else:
            yield response(content="done" if last["role"] == "tool" else f"heard {text}")


@pytest.fixture(autouse=True)
def writes(monkeypatch):
    monkeypatch.setattr(test_session_switching, "Model", Writer)


def _wait(service, text):
    command = service.submit(text)["payload"]["command_id"]
    test_session_switching.Terminal.wait(
        None, lambda: service.command_status(command)["status"] == "completed" and service.is_evictable(), text,
    )


@pytest.fixture
def session(directory):
    """Two turns that each wrote ``a.txt``, then one that wrote nothing."""
    opened = directory.open(environment="local", interaction_broker=InteractionHub())
    opened.service.set_execution_policy(permission_mode="acceptEdits")
    for text in ("write one", "write two", "just talk"):
        _wait(opened.service, text)
    return opened


def _file(opened):
    return opened.runtime.project_context.execution_root / "a.txt"


def _run(service, line):
    action = interpret_control(line)
    result = apply_control(service, action)
    return result, control_text(action, result, {})


def _prompts(service):
    return [point["prompt"] for point in service.rewind_points()]


def test_the_list_numbers_the_messages(session):
    _, text = _run(session.service, "/rewind")
    assert text.splitlines()[1:4] == ["  1  write one", "  2  write two", "  3  just talk"]
    _, text = _run(session.service, "/rewind 9")
    assert "no message number 9" in text
    with pytest.raises(ValueError, match="/rewind NUMBER files"):
        _run(session.service, "/rewind 1 everything")
    assert len(_prompts(session.service)) == 3


def test_nothing_is_dropped_until_the_files_are_decided(session):
    result, text = _run(session.service, "/rewind 2")
    assert "taken" not in result and "  a.txt" in text and "/rewind 2 files" in text and "/rewind 2 chat" in text
    assert len(_prompts(session.service)) == 3 and _file(session).read_text() == "two\n"


@pytest.mark.parametrize(("line", "left", "said"), [
    ("/rewind 2 files", "one\n", "Files restored: a.txt"), ("/rewind 2 chat", "two\n", "left as they are"),
])
def test_the_message_comes_back_and_is_not_sent_again(session, line, left, said):
    result, text = _run(session.service, line)
    assert result["taken"]["prompt"] == "write two" and said in text
    assert _file(session).read_text() == left
    assert _prompts(session.service) == ["write one"] and session.service.is_evictable()
    # The conversation goes on from there.
    _wait(session.service, "something else")
    assert _prompts(session.service) == ["write one", "something else"]


def test_the_size_of_the_context_is_known_after_going_back(session):
    before = session.service.view()["context_tokens"]
    _run(session.service, "/rewind 2 chat")
    assert 0 < session.service.view()["context_tokens"] < before


def test_a_turn_without_changes_needs_no_second_answer(session, directory):
    result, _ = _run(session.service, "/rewind 3")
    assert result["taken"]["prompt"] == "just talk"
    # Back to the very first message, and the empty conversation is what a later start finds.
    _run(session.service, "/rewind 1 files")
    assert not _file(session).exists() and _run(session.service, "/rewind")[1] == "There is no message to go back to yet."
    directory.close(session.session_id)
    again = directory.open(resume=session.session_id, interaction_broker=InteractionHub())
    assert _prompts(again.service) == []


def test_a_file_changed_by_hand_stays_and_is_named(session):
    _file(session).write_text("by hand\n")
    result, text = _run(session.service, "/rewind 2 files")
    assert result["taken"]["restored"] == [] and "a.txt (Changed outside" in text
    assert _file(session).read_text() == "by hand\n"


def test_a_file_that_changed_while_a_command_ran_is_marked(session):
    """The person may have saved it then; its contents do not tell."""
    assert "saved yourself" not in _run(session.service, "/rewind 2")[1]
    session.service.set_execution_policy(permission_mode="bypass")
    _wait(session.service, "run echo formatted > a.txt")
    _result, said = _run(session.service, "/rewind 4")
    assert "a.txt (changed while this ran: echo formatted > a.txt)" in said and "saved yourself" in said


def test_a_busy_session_refuses(session, model):
    session.service.submit("slow one")
    with pytest.raises(SessionServiceError) as caught:
        _run(session.service, "/rewind 1 chat")
    assert "/tasks stop all" in error_text(caught.value)
    model.release.set()


def test_an_image_waits_for_the_next_message(session, tmp_path):
    from PIL import Image

    path = tmp_path / "shot.png"
    Image.new("RGB", (4, 4)).save(path)
    drafts = session.runtime.draft_attachments
    [image] = drafts.attach_paths([str(path)])
    _wait(session.service, "look at this")
    assert drafts.ids == []
    result, text = _run(session.service, "/rewind 4")
    assert result["taken"]["images"] == ["shot.png"] and "shot.png" in text
    assert drafts.ids == [image.id]


def test_added_files_are_not_part_of_what_was_typed():
    captures = [
        {"path": "src/a b.py", "status": "text", "sha256": "ab12", "text": "x = 1\n\n[not a header]"},
        {"path": "gone.py", "status": "missing"},
    ]
    sent = render_captures("fix @[src/a b.py]\n\nplease", captures)
    assert split_captures(sent) == ("fix @[src/a b.py]\n\nplease", ["gone.py"])
    assert split_captures("read\n\n[attached file notes.md]\nbody") == ("read", ["notes.md"])
    assert split_captures("a [file x] in text") == ("a [file x] in text", [])


def test_a_session_that_runs_elsewhere_can_be_taken_back(model, tmp_path):
    root = tmp_path / "shared"
    root.mkdir()
    owner, guest = (SessionDirectory(root, operations=session_operations) for _ in range(2))
    try:
        opened = owner.open(environment="local", interaction_broker=InteractionHub())
        opened.service.set_execution_policy(permission_mode="acceptEdits")
        _wait(opened.service, "write one")
        joined = guest.open(resume=opened.session_id, interaction_broker=InteractionHub())
        assert joined.attached
        result, _ = _run(joined.service, "/rewind 1 files")
        assert result["taken"] == {"prompt": "write one", "files": [], "restored": ["a.txt"], "images": []}
        assert not (root / "a.txt").exists() and _prompts(opened.service) == []
    finally:
        guest.shutdown()
        owner.shutdown()


def test_the_console_puts_the_text_back_into_the_input_line(terminal):
    terminal.opened.service.set_execution_policy(permission_mode="acceptEdits")
    for text in ("write one", "just talk"):
        _wait(terminal.opened.service, text)
    terminal.wait(lambda: "heard just talk" in terminal.output.getvalue(), "the answer")
    terminal.output.truncate(0)
    assert terminal.controller._dispatch_control("/rewind 2")
    terminal.wait(lambda: "Went back to before message 2" in terminal.output.getvalue(), "the notice")
    shown = terminal.output.getvalue()
    assert terminal.controller._draft == "just talk"
    # What is left is drawn once, above the notice.
    assert shown.count("write one") == 1 and shown.index("write one") < shown.index("Went back")
    assert "heard just talk" not in shown
    # Later events still reach the terminal.
    _wait(terminal.opened.service, "and now")
    terminal.wait(lambda: "heard and now" in terminal.output.getvalue(), "the next answer")


@pytest.mark.anyio
async def test_the_tui_asks_for_the_message_and_the_files(tui):
    tui.service.set_execution_policy(permission_mode="acceptEdits")
    async with tui.run_test(size=(80, 24)) as pilot:
        for text in ("write one", "write two"):
            await _say(pilot, text)
            await _until(pilot, lambda text=text: _prompts(tui.service)[-1:] == [text] and tui.service.is_evictable(), text)
        path = tui.rt.project_context.execution_root / "a.txt"
        composer = tui.query_one("#composer")

        await _say(pilot, "/rewind")
        await _until(pilot, lambda: isinstance(tui.screen, RewindModal), "the messages")
        await pilot.press("enter")  # the newest is first
        await _until(pilot, lambda: isinstance(tui.screen, RewindFilesModal), "the files")
        await pilot.press("escape")
        await pilot.pause()
        assert len(_prompts(tui.service)) == 2 and composer.text == ""

        await _say(pilot, "/rewind 2")
        await _until(pilot, lambda: isinstance(tui.screen, RewindFilesModal), "the files")
        await pilot.press("enter")
        await _until(pilot, lambda: _count(tui, "Went back to before message 2"), "the notice")
        assert path.read_text() == "one\n" and composer.text == "write two"
        assert _count(tui, "write two") == 0 and _count(tui, "write one") == 1, _blocks(tui)

        await _say(pilot, "carry on")
        await _until(pilot, lambda: _count(tui, "heard carry on"), "the next answer")


def test_a_message_that_is_changed_and_sent_again_keeps_its_files(session):
    service = session.service
    record = service.add_document(session.session_id, "data.bin", b"\0\1")
    command = service.submit("look", document_ids=[record["id"]])["payload"]["command_id"]
    _until_done(service, command)
    [*_, point] = service.rewind_points()
    assert point["prompt"] == "look"
    command = service.rewind(point["message_id"], "again", "look closer")["payload"]["command_id"]
    _until_done(service, command)
    content = session.runtime.session_state.message_records
    sent = next(item.message["content"] for item in reversed(content) if item.message["role"] == "user")
    copy = Path(sent.rsplit(" at ", 1)[1].removesuffix("]"))
    assert sent.startswith("look closer\n\n[attached file data.bin size=2 at ") and copy.read_bytes() == b"\0\1"


def _until_done(service, command):
    test_session_switching.Terminal.wait(
        None, lambda: service.command_status(command)["status"] == "completed" and service.is_evictable(), command,
    )
