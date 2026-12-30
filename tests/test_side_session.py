"""The side conversation: a session of its own that sees the main one and leaves it alone."""

from __future__ import annotations

import argparse
import threading

import pytest

from tests import test_session_switching
from tests.responses import response
from tests.shared_sessions.test_joined import until
from tests.test_session_switching import directory as directory_fixture
from tests.test_session_switching import model as model_fixture
from wright.application.agent.compaction import append_summary
from wright.application.session.directory import SessionDirectory, SessionDirectoryError
from wright.application.workspace.journal import SessionChangeJournal
from wright.domain.model.session.side import (
    is_side_session,
    main_session_id,
    new_side_session_id,
)
from wright.interfaces.interaction import InteractionHub

model, directory = model_fixture, directory_fixture

_TOOLS = {
    "write": lambda rest: {"file": rest.split()[0], "content": " ".join(rest.split()[1:]) + "\n"},
    "edit": lambda rest: dict(zip(("file", "old_text", "new_text"), rest.split(), strict=True)),
    "read": lambda rest: {"file": rest},
    "shell": lambda rest: {"command": rest},
    "spawn_agent": lambda rest: {"task": rest, "description": rest},
}


class Model(test_session_switching.Model):
    """Calls the tool a message names; a message with ``slow`` waits after the first words."""

    def __init__(self) -> None:
        super().__init__()
        self.requests: list = []
        self.waiting = threading.Event()

    def __call__(self, request, **kwargs):
        if kwargs.get("response_format"):
            yield from super().__call__(request, **kwargs)
            return
        self.requests.append(request)
        last = request[-1]
        name, _, rest = str(last.get("content") or "").partition(" ")
        if last["role"] == "user" and name in _TOOLS:
            yield response(calls=[{"id": f"call_{len(self.requests)}", "name": name, "arguments": _TOOLS[name](rest)}])
        elif last["role"] == "user" and "slow" in rest:
            self.waiting.set()
            yield from super().__call__(request, **kwargs)
        else:
            yield response(content="done" if last["role"] == "tool" else f"heard {name} {rest}")


@pytest.fixture(autouse=True)
def scripted(monkeypatch):
    monkeypatch.setattr(test_session_switching, "Model", Model)


@pytest.fixture
def main(directory):
    opened = directory.open(environment="local", interaction_broker=InteractionHub())
    opened.service.set_execution_policy(permission_mode="acceptEdits")
    say(opened, "tell me about carts")
    return opened


def side_of(directory, opened, side_id: str = ""):
    side_id = side_id or f"{opened.session_id}-side-00000001"
    return directory.open(resume=directory.side_session(opened.session_id, side_id), interaction_broker=InteractionHub())


def start(opened, text: str) -> str:
    return opened.service.submit(text)["payload"]["command_id"]


def settle(opened, command: str) -> None:
    until(lambda: opened.service.command_status(command)["status"] in {"completed", "failed"}, "the turn")
    until(opened.service.is_evictable, "the end of the turn")


def say(opened, text: str) -> str:
    settle(opened, start(opened, text))
    return opened.runtime.session_state.messages[-1]["content"]


def shown(opened) -> list[str]:
    from wright.application.workspace.timeline import project_timeline

    return [item["text"] for item in project_timeline(opened.runtime.session_state) if item["kind"] == "text"]


def sent(model) -> str:
    return "\n".join(str(message.get("content")) for message in model.requests[-1].messages)


def result_of(opened) -> str:
    return next(m["content"] for m in reversed(opened.runtime.session_state.messages) if m["role"] == "tool")


def question(opened):
    until(lambda: opened.service.snapshot()["pending_interactions"], "a question")
    return opened.service.snapshot()["pending_interactions"][0]


def test_the_id_names_the_main_session():
    assert main_session_id(new_side_session_id("abc")) == "abc" == main_session_id("abc-side")
    assert new_side_session_id("abc") != new_side_session_id("abc")
    assert is_side_session("abc-side") and not is_side_session("abc") and not is_side_session("-side")
    assert main_session_id("abc") == ""


def test_it_sees_the_main_conversation_and_shows_only_its_own(directory, main, model):
    side = side_of(directory, main)
    before = main.runtime.session_state.messages
    assert say(side, "why carts?") == "heard why carts?"

    assert "tell me about carts" in sent(model) and "heard tell me about carts" in sent(model)
    assert shown(side) == ["why carts?", "heard why carts?"]
    assert main.runtime.session_state.messages == before
    # The same beginning and key, so the provider's cached prefix is used.
    of_main, of_side = model.requests[-2:]
    shared = [m for m in of_main.messages if m["role"] == "system" or "tell me" in str(m["content"])]
    assert list(of_side.messages[: len(shared)]) == shared
    assert of_side.tools == of_main.tools
    assert of_side.metadata["cache_key"] == of_main.metadata["cache_key"] == main.session_id


def test_a_summary_comes_along_without_ids_of_the_main_session(directory, main, model):
    session = main.runtime.session_state
    session.append_message({"role": "assistant", "content": "", "tool_calls": [
        {"id": "c", "type": "function", "function": {"name": "shell", "arguments": '{"command": "./bench.sh"}'}}]})
    session.append_message({"role": "tool", "tool_call_id": "c", "content": "p95 272 ms\n" * 200})
    append_summary(session, "CARTS-SUMMARY", 100_000, reads_results=True)
    session.append_message({"role": "assistant", "content": "ok"})
    main.service.persist()
    assert "./bench.sh -> " in str(session.messages)

    side = side_of(directory, main)
    say(side, "why carts?")
    assert "CARTS-SUMMARY" in sent(model) and "tell me about carts" in sent(model)
    assert "earlier-results" not in sent(model) and "./bench.sh" not in sent(model)


def test_it_answers_while_the_main_task_works(directory, main, model):
    side = side_of(directory, main)
    working = start(main, "go slow")
    assert model.waiting.wait(5)

    assert say(side, "what now?") == "heard what now?"
    assert "go slow" in sent(model) and "still going on" in sent(model)
    model.release.set()
    settle(main, working)
    assert main.runtime.session_state.messages[-1]["content"] == "half of the answer"


def test_it_hears_what_happened_since(directory, main, model):
    side = side_of(directory, main)
    say(side, "first?")
    say(main, "write cart.txt blue")
    say(side, "second?")
    news = side.runtime.session_state.messages
    told = [m["content"] for m in news if "<main-conversation-progress" in str(m["content"])]
    assert len(told) == 1 and "write cart.txt blue" in told[0] and '"cart.txt"' in told[0]
    say(side, "third?")
    assert sent(model).count("<main-conversation-progress") == 1
    assert shown(side) == ["first?", "heard first?", "second?", "heard second?", "third?", "heard third?"]


def test_it_is_kept_with_the_main_session_and_appears_in_no_list(directory, main):
    side = side_of(directory, main)
    say(side, "why?")
    directory.close(main.session_id)
    assert directory.active(side.session_id) is None  # closes with the main one
    assert [item["session_id"] for item in directory.list_sessions()] == [main.session_id]
    assert directory.checkpoints.load_latest().session_id == main.session_id

    again = side_of(directory, directory.open(resume=main.session_id, interaction_broker=InteractionHub()))
    assert shown(again) == ["why?", "heard why?"]
    assert [item["session_id"] for item in directory.list_sessions()] == [main.session_id]


def test_it_takes_no_place_and_has_no_side_of_its_own(model, tmp_path):
    root = tmp_path / "small"
    root.mkdir()
    directory = SessionDirectory(root, base_args=argparse.Namespace(), capacity=1)
    try:
        opened = directory.open(environment="local", interaction_broker=InteractionHub())
        side = side_of(directory, opened)
        assert directory.active(opened.session_id) is not None
        with pytest.raises(SessionDirectoryError):
            directory.side_session(side.session_id, new_side_session_id(side.session_id))
    finally:
        directory.shutdown()


def test_forgetting_it_starts_over_and_deleting_the_main_one_takes_it_along(directory, main):
    side = side_of(directory, main)
    say(side, "why?")
    directory.delete_side(main.session_id, side.session_id)
    side = side_of(directory, main)
    assert shown(side) == []
    say(side, "again?")
    directory.delete(main.session_id)
    assert not directory.checkpoints.exists(side.session_id)


def test_a_session_can_have_several_and_lists_those_with_a_question(directory, main):
    ids = [f"{main.session_id}-side", *(new_side_session_id(main.session_id) for _ in range(3))]
    first, second, third, _empty = (side_of(directory, main, side_id) for side_id in ids)
    for side, text in ((first, "why carts?"), (second, "why blue?"), (third, "why now?")):
        say(side, text)
    assert shown(second) == ["why blue?", "heard why blue?"]
    listed = directory.side_sessions(main.session_id)
    assert [(item["session_id"], item["title"], item["execution"]) for item in listed] == [
        (ids[2], "why now?", "idle"), (ids[1], "why blue?", "idle"), (ids[0], "why carts?", "idle")]

    directory.delete_side(main.session_id, second.session_id)
    assert [item["title"] for item in directory.side_sessions(main.session_id)] == ["why now?", "why carts?"]
    assert shown(first) == ["why carts?", "heard why carts?"]
    for other in ("other-side-00000001", main.session_id):
        with pytest.raises(SessionDirectoryError):
            directory.delete_side(main.session_id, other)
        with pytest.raises(SessionDirectoryError):
            directory.side_session(main.session_id, other)

    directory.close(main.session_id)
    assert all(directory.active(side_id) is None for side_id in ids)
    directory.delete(main.session_id)
    assert not any(directory.checkpoints.exists(side_id) for side_id in ids)


def test_leaving_one_keeps_it_unless_nothing_was_asked(directory, main, model):
    asked, empty, busy = (side_of(directory, main, new_side_session_id(main.session_id)) for _ in range(3))
    say(asked, "why?")
    working = start(busy, "go slow")
    assert model.waiting.wait(5)
    for side in (asked, empty, busy):
        directory.leave_side(main.session_id, side.session_id)
    assert directory.active(asked.session_id) is None and directory.checkpoints.exists(asked.session_id)
    assert not directory.checkpoints.exists(empty.session_id)
    listed = {item["session_id"]: item["execution"] for item in directory.side_sessions(main.session_id)}
    assert listed == {asked.session_id: "idle", busy.session_id: "running"}
    model.release.set()
    settle(busy, working)


@pytest.mark.parametrize("ended", ["leave_side", "delete_side"])
def test_ending_one_that_is_still_being_opened(directory, main, monkeypatch, ended):
    side = side_of(directory, main)
    say(side, "why?")
    directory.close(side.session_id)
    held, go, assemble = threading.Event(), threading.Event(), directory._assemble

    def slow(*args, **kwargs):
        held.set()
        assert go.wait(5)
        return assemble(*args, **kwargs)

    monkeypatch.setattr(directory, "_assemble", slow)
    opening = threading.Thread(target=side_of, args=(directory, main, side.session_id))
    opening.start()
    assert held.wait(5)
    threading.Timer(0.2, go.set).start()
    getattr(directory, ended)(main.session_id, side.session_id)
    opening.join(5)
    assert directory.active(side.session_id) is None
    assert directory.checkpoints.exists(side.session_id) is (ended == "leave_side")


def test_it_never_gives_back_the_worktree_it_shares(directory):
    opened = directory.open(environment="worktree", interaction_broker=InteractionHub())
    root = opened.runtime.project_context.execution_root
    say(opened, "hello there")
    side = side_of(directory, opened)
    assert side.runtime.project_context.execution_root == root
    for action in (directory.delete, directory.archive):
        with pytest.raises(SessionDirectoryError):
            action(side.session_id)
    directory.delete_side(opened.session_id, side.session_id)
    assert root.is_dir()


def test_the_mode_and_the_permissions_are_those_of_the_main_session(directory, main):
    side = side_of(directory, main)
    say(side, "write a.txt one")
    root = main.runtime.project_context.execution_root
    assert (root / "a.txt").read_text() == "one\n"  # accepted edits there, so here too
    main.service.set_execution_policy(interaction_mode="ask")
    say(side, "write a.txt two")
    assert (root / "a.txt").read_text() == "one\n"


def test_a_file_the_main_task_changed_is_read_again_first(directory, main):
    side = side_of(directory, main)
    root = main.runtime.project_context.execution_root
    say(side, "write a.txt one")
    say(main, "read a.txt")
    say(main, "edit a.txt one two")
    say(side, "write a.txt three")
    assert (root / "a.txt").read_text() == "two\n"
    assert "changed" in result_of(side)


def test_its_changes_are_reviewed_with_those_of_the_main_session(directory, main):
    side = side_of(directory, main)
    say(main, "write a.txt one")
    say(side, "write b.txt two")
    for session in (main.runtime.session_state, side.runtime.session_state):
        assert [row["path"] for row in SessionChangeJournal(session).projection()["changes"]] == ["a.txt", "b.txt"]


def test_it_starts_no_subagents(directory, main):
    side = side_of(directory, main)
    say(side, "spawn_agent look around")
    assert "Subagents are not available" in result_of(side)


def test_a_command_that_may_change_something_asks_while_the_main_task_works(directory, main, model):
    main.service.set_execution_policy(permission_mode="acceptEdits", execution_mode="sandbox")
    side = side_of(directory, main)
    working = start(main, "go slow")
    assert model.waiting.wait(5)
    asking = start(side, "shell touch made.txt")
    asked = question(side)
    assert asked["reason_code"] == "permission.beside_task"
    side.service.stop_current("stop")
    settle_any(side, asking)
    model.release.set()
    settle(main, working)


def settle_any(opened, command: str) -> None:
    until(lambda: opened.service.command_status(command)["status"] in {"completed", "failed", "cancelled"}, "the end")


def test_an_unreadable_main_session_fails_the_turn_and_not_the_side(directory, main, monkeypatch):
    side = side_of(directory, main)
    load = directory.checkpoints.load

    def broken(_session_id):
        raise OSError("disk")

    monkeypatch.setattr(directory.checkpoints, "load", broken)
    events: list = []
    side.publisher.add_listener(events.append)
    settle(side, start(side, "why?"))
    assert "turn.failed" in [event.type for event in events]
    monkeypatch.setattr(directory.checkpoints, "load", load)
    until(side.service.is_evictable, "rest")
    assert say(side, "and now?") == "heard and now?"
