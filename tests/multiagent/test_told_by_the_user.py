"""The user tells a subagent more, and merges what it changed, from an interface."""

import json
import subprocess
import time

import pytest

from tests import test_session_switching
from tests.responses import response
from tests.test_session_switching import directory as directory_fixture
from tests.test_session_switching import model as model_fixture
from wright.common.errors import error_display
from wright.interfaces.interaction import InteractionHub
from wright.interfaces.session_handle import session_handle
from wright.interfaces.session_operations import run_on_session

model, directory = model_fixture, directory_fixture


class Delegating(test_session_switching.Model):
    """The main agent delegates; its subagent writes the word it was asked for last into notes.txt."""

    seen = ()

    def __call__(self, messages, **kwargs):
        if kwargs.get("response_format"):
            yield from super().__call__(messages, **kwargs)
            return
        self.seen = (*self.seen, json.dumps(messages, default=str))
        last = messages[-1]
        asked = str(last.get("content"))
        if "Write " in asked and last["role"] == "user" and "agent_completion" not in asked:
            if "delegate" in asked:
                yield response(calls=[{"id": "call_1", "name": "spawn_agent", "arguments": {
                    "agent_task_id": "new", "task": asked.split("delegate: ")[1].split("\n")[0], "isolation": "worktree"}}])
                return
            word = asked.split("Write ")[-1].split()[0]
            yield response(calls=[{"id": f"write_{word}", "name": "write", "arguments": {
                "file": "notes.txt", "content": f"{word}\n"}}])
        else:
            yield response(content="done")


def until(check, what):
    deadline = time.monotonic() + 15
    while not check():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(0.02)


@pytest.fixture
def opened(monkeypatch, directory, model):
    monkeypatch.setattr(test_session_switching.Model, "__call__", Delegating.__call__)
    monkeypatch.setattr(test_session_switching.Model, "seen", (), raising=False)
    found = directory.open(environment="local", interaction_broker=InteractionHub())
    found.service.set_execution_policy(permission_mode="acceptEdits")
    command = found.service.submit("delegate: Write first")["payload"]["command_id"]
    until(lambda: found.service.command_status(command)["status"] == "completed", "the turn")
    yield found


def child(opened):
    [record] = opened.runtime.session_state.control_plane.tree()
    return record


def test_it_goes_on_and_the_main_agent_hears_of_it(opened, model):
    handle = session_handle(opened)
    before = child(opened)
    assert before["status"] == "completed" and before["changed_files"] == ["notes.txt"]

    told = run_on_session(handle, "message_subagent", before["id"], "Write second")

    assert told["task_id"] == before["id"]
    until(lambda: child(opened)["rounds"] == 2 and child(opened)["status"] == "completed", "the second round")
    until(opened.service.is_evictable, "the end of all work")
    assert child(opened)["user_messages"] == ["Write second"] and child(opened)["worktree"] == before["worktree"]
    # The main agent is told, also what the user asked for.
    until(lambda: any("told_by_user" in request for request in model.seen), "the notice")
    # It is saved, and what it was told is shown without what Wright added about its directory.
    said = [item["text"] for item in handle.subagent_timeline(before["id"])["items"] if item.get("role") == "user"]
    assert said == ["Write first", "Write second"]


def test_its_changes_come_in_and_a_conflict_changes_nothing(opened, directory):
    handle, root = session_handle(opened), directory.project_root
    task_id = child(opened)["id"]
    (root / "notes.txt").write_text("mine\n")

    refused = handle.merge_subagent(task_id)
    assert not refused["applied"] and refused["conflicts"] == [{"file": "notes.txt", "kind": "both_changed", "marked": True}]
    assert (root / "notes.txt").read_text() == "mine\n" and child(opened)["worktree"]

    (root / "notes.txt").unlink()
    heard = []
    opened.publisher.add_listener(heard.append)
    merged = handle.merge_subagent(task_id)
    # Every open page hears of it.
    [event] = [event for event in heard if event.type == "task.updated"]
    assert event.payload["task_id"] == task_id and event.payload["worktree"] == "" and event.payload["changed_files"] == []
    assert merged["applied"] and merged["merged_files"] == ["notes.txt"]
    assert (root / "notes.txt").read_text() == "first\n" and not child(opened)["worktree"]
    listed = subprocess.run(["git", "worktree", "list"], cwd=root, capture_output=True, text=True, check=True).stdout
    assert len(listed.splitlines()) == 1
    with pytest.raises(Exception, match="nothing to merge") as failed:
        handle.merge_subagent(task_id)
    assert error_display(failed.value)[0] == "error.agent_nothing_to_merge" and failed.value.status_code == 409


def test_what_cannot_be_sent_says_why(opened):
    handle, task_id = session_handle(opened), child(opened)["id"]
    for text, code in (("x" * 5_000, "error.agent_message_long"), ("  ", "")):
        with pytest.raises(Exception) as failed:
            handle.message_subagent(task_id, text)
        assert error_display(failed.value)[0] == code
    with pytest.raises(Exception, match="no such subagent"):
        handle.message_subagent("missing", "hi")
