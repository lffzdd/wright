"""The reply that was still arriving when Wright was killed: kept, marked, never counted twice."""

import json
import os
import random
import signal
import stat
import time

import pytest

from tests.fake_model_server import PROTOCOLS, FakeModelServer, answer
from tests.test_crash_recovery import _start, _until, posix_only
from wright.application.agent import reply_draft
from wright.application.agent.reply_draft import ReplyDraft
from wright.application.session.history_projection import project_history, seed_ids
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolCall, ToolResult
from wright.domain.protocol import build_tool_results_messages
from wright.infrastructure.persistence.session.repository import FileSessionRepository
from wright.interfaces.rendering.history import collect_history_entries

TEXT = "Half an answer 你好"


@pytest.fixture
def store(tmp_path):
    return FileSessionRepository(tmp_path / "sessions")


@pytest.fixture
def session(tmp_path, store):
    created = Session.create("goal", tmp_path)
    created.begin_user_turn("ask")
    created.append_user_message("ask")
    store.save(created)
    return created


def _reply(store, session):
    return store.directory / f"{session.session_id}.reply"


def _said(session):
    return [r.message["content"] for r in session.message_records if r.message["role"] == "assistant"]


def test_a_killed_reply_is_there_and_marked_as_unfinished(store, session):
    store.save_partial_reply(session, "Half")
    store.save_partial_reply(session, TEXT)
    for _ in range(2):  # reading changes nothing on disk
        loaded = store.load(session.session_id)
        assert _said(loaded) == [TEXT]
    note = loaded.message_records[-1]
    assert note.message["role"] == "user" and note.source == "system_feedback" and "unfinished" in note.message["content"]
    # Also before anyone reopened it, when its run is still recorded as running.
    [item] = project_history(loaded, *seed_ids(loaded))
    assert (item["status"], item["assistant"]) == ("interrupted", TEXT)
    [(_user, shown, _labels)] = collect_history_entries(loaded)
    assert shown.startswith(TEXT) and shown != TEXT

    store.save(loaded)
    assert not _reply(store, session).exists()
    assert _said(store.load(session.session_id)) == [TEXT]


def test_a_run_that_said_nothing_shows_only_why_it_ended(session):
    session.mark_interrupted("stopped")
    assert [shown for _user, shown, _labels in collect_history_entries(session)] == ["stopped"]


def test_the_step_that_was_stored_replaces_its_partial_text(store, session, monkeypatch):
    store.save_partial_reply(session, TEXT)
    store.save(session)  # a permission answer saves in the middle of a reply
    assert _reply(store, session).exists()

    session.record_assistant_turn(TEXT + " done", {"final_answer": TEXT + " done"}, "final")
    # Killed between the save and the removal.
    monkeypatch.setattr(store._partial_replies, "drop_outdated", lambda _session: None)
    store.save(session)
    assert _reply(store, session).exists()
    assert _said(store.load(session.session_id)) == [TEXT + " done"]


def test_a_partial_text_of_a_closed_run_does_not_count(store, session):
    """An older Wright opened the session, closed the run and left the file."""
    store.save_partial_reply(session, TEXT)
    kept = _reply(store, session).read_bytes()
    session.mark_interrupted()
    store.save(session)
    _reply(store, session).write_bytes(kept)
    assert _said(store.load(session.session_id)) == []


@pytest.mark.parametrize("content", [
    b"", b"\x00" * 40, b'{"version": 1, "run_id": "r', b"[]", b"7", b'{"version": 2}', b"\xff\xfe",
    b'{"version": 1, "run_id": 1, "step": 0, "text": "x"}',
])
def test_a_damaged_file_costs_only_that_text(store, session, content):
    _reply(store, session).write_bytes(content)
    assert len(store.load(session.session_id).message_records) == len(session.message_records)
    store.save(session)
    assert not _reply(store, session).exists()


def test_it_follows_finished_tool_calls(store, session):
    call = ToolCall("read", {"file": "a"}, "call_a")
    session.record_assistant_turn("", {}, "tool_calls", [call])
    result = ToolResult.success({"content": "x"})
    session.record_tool_execution("call_a", result)
    session.append_message(build_tool_results_messages([(call, result)])[0])
    store.save(session)
    store.save_partial_reply(session, TEXT)
    roles = [r.message["role"] for r in store.load(session.session_id).message_records]
    assert roles[-4:] == ["assistant", "tool", "assistant", "user"]


def test_what_a_follower_saw_adds_to_what_was_on_disk(store, session):
    store.save_partial_reply(session, "Half")
    loaded = store.load(session.session_id)
    before = loaded.context_tokens
    loaded.record_cut_off_reply("Half an answer that went on for a while")
    loaded.record_cut_off_reply("Half an")
    assert _said(loaded) == ["Half an answer that went on for a while"]
    assert loaded.turns[-1].parsed["content"] == _said(loaded)[0]
    assert loaded.context_tokens > before
    store.save(loaded)
    assert _said(store.load(session.session_id)) == _said(loaded)


def test_a_fork_has_it_and_deleting_removes_it(store, session):
    store.save_partial_reply(session, TEXT)
    loaded = store.load(session.session_id)
    fork = loaded.detach_as_fork("fork1", end=len(loaded.message_records))
    store.save(fork)
    assert _said(store.load("fork1")) == [TEXT]
    assert _reply(store, session).exists()  # the original is untouched

    (store.directory / f".{session.session_id}.reply.tmp").write_text("left by a kill")
    store.delete(session.session_id)
    assert sorted(path.name for path in store.directory.iterdir()) == ["fork1.json"]


def test_it_is_not_listed_and_is_private(store, session):
    store.save_partial_reply(session, TEXT)
    assert [row["session_id"] for row in store.list_recent_sessions()] == [session.session_id]
    if os.name == "posix":
        assert stat.S_IMODE(_reply(store, session).stat().st_mode) == 0o600


def test_a_save_does_not_fail_when_the_file_cannot_be_removed(store, session, monkeypatch):
    store.save_partial_reply(session, TEXT)
    session.record_assistant_turn("done", {"final_answer": "done"}, "final")

    def refuse(_session_id):
        raise PermissionError("in use")
    monkeypatch.setattr(store._partial_replies, "delete", refuse)
    store.save(session)
    assert _said(store.load(session.session_id)) == ["done"]


def test_a_long_reply_is_saved_at_a_bounded_rate(monkeypatch):
    now, saved = [100.0], []
    monkeypatch.setattr(reply_draft.time, "monotonic", lambda: now[0])
    draft, pieces = ReplyDraft(saved.append), []
    for _ in range(500):  # ten seconds of text
        pieces.append("x")
        draft.keep(pieces)
        now[0] += 0.02
    assert 9 <= len(saved) <= 11 and saved[0] == "x"
    now[0] += 5
    draft.keep(pieces)  # quiet: the rest is saved once
    draft.keep(pieces)
    assert saved[-1] == "x" * 500 and len(saved) <= 12

    def slow(_text):
        now[0] += 2
        slow.calls += 1
    slow.calls = 0
    draft, pieces = ReplyDraft(slow), []
    for _ in range(100):
        pieces.append("x")
        draft.keep(pieces)
        now[0] += 0.3
    assert slow.calls == 1


def test_a_full_disk_does_not_end_the_reply():
    def full(_text):
        raise OSError("No space left on device")
    ReplyDraft(full).keep(["x"])
    ReplyDraft(None).keep(["x"])


@posix_only
@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_a_kill_while_text_arrives(protocol, tmp_path):
    with FakeModelServer(protocol, [answer("Half an answer", cut="hang"), answer("resumed")]) as server:
        killed = _start(tmp_path, server, protocol, "--prompt", "go")
        try:
            _until(lambda: list((tmp_path / "home").glob("projects/*/sessions/*.reply")))
            time.sleep(1.3)  # what came right after the first piece
        finally:
            killed.send_signal(signal.SIGKILL)
            killed.communicate()
        resumed = _start(tmp_path, server, protocol, "--continue", "--prompt", "continue")
        output, errors = resumed.communicate(timeout=60)
    assert json.loads(output)["answer"] == "resumed", errors
    sent = json.dumps(server.requests[-1])
    assert sent.count("Half an answer") == 1 and "It is unfinished" in sent
    assert not list((tmp_path / "home").glob("projects/*/sessions/*.reply"))


@posix_only
def test_no_session_persistence_leaves_nothing(tmp_path):
    with FakeModelServer("chat", [answer("Half an answer", cut="hang")]) as server:
        killed = _start(tmp_path, server, "chat", "--no-session-persistence", "--prompt", "go")
        try:
            _until(lambda: server.requests)
            time.sleep(1.5)
        finally:
            killed.send_signal(signal.SIGKILL)
            killed.communicate()
    assert not [path for path in (tmp_path / "home").glob("projects/*/sessions/*") if path.is_file()]


_WRITER = """
import sys
from pathlib import Path
from wright.domain.model.session import Session
from wright.infrastructure.persistence.session.repository import FileSessionRepository
root = Path(sys.argv[1])
store = FileSessionRepository(root / "sessions")
session = Session.create("goal", root, session_id="s")
session.begin_user_turn("ask")
session.append_user_message("ask")
store.save(session)
step = 0
while True:
    text = ""
    for piece in range(5):
        text += f"<{step}.{piece}>" + "x" * 3000
        store.save_partial_reply(session, text)
        print(step, piece, flush=True)
    session.record_assistant_turn(text, {"final_answer": text}, "final")
    store.save(session)
    print(step, "saved", flush=True)
    step += 1
"""


@posix_only
def test_a_kill_at_any_moment_loses_nothing_that_was_written(tmp_path):
    import subprocess
    import sys

    kept_partial = 0
    for number in range(int(os.environ.get("WRIGHT_KILL_ROUNDS", "8"))):
        root = tmp_path / str(number)
        root.mkdir()
        writer = subprocess.Popen(
            [sys.executable, "-c", _WRITER, str(root)], stdout=subprocess.PIPE, text=True,
            env={**os.environ, "WRIGHT_HOME": str(root / "home")},
        )
        first = writer.stdout.readline()
        time.sleep(random.random() * 0.15)
        writer.kill()
        reported = (first + writer.communicate()[0]).splitlines()
        lines = [line.split() for line in reported if len(line.split()) == 2]
        step, stage = int(lines[-1][0]), lines[-1][1]

        store = FileSessionRepository(root / "sessions")
        loaded = store.load("s")
        said = _said(loaded)
        assert len(said) == len(set(said))
        for index, text in enumerate(said):
            assert text.startswith(f"<{index}.0>")
            if index < len(said) - 1:
                assert f"<{index}.4>" in text
        assert len(said) >= step + 1
        if stage != "saved":
            assert f"<{step}.{stage}>" in said[step]
        kept_partial += loaded.turns[-1].parsed.get("finish_reason") == "interrupted"
        store.save(loaded)
        assert _said(store.load("s")) == said
    assert kept_partial or number < 7
