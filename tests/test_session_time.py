"""A session is as recent as the last thing said in it, not as the last time it was opened or closed."""

import json
import os
import time

import pytest

from tests.model_helpers import use_local_provider
from wright.application.session.directory import SessionDirectory
from wright.domain.model.session import Session
from wright.domain.model.session.moved import SESSION_MOVED_SOURCE
from wright.infrastructure.persistence.session.repository import FileSessionRepository

DAY = 86_400


@pytest.fixture
def store(tmp_path):
    return FileSessionRepository(tmp_path / "sessions")


def _talk(store, workspace, session_id, days_ago):
    session = Session.create("(interactive session)", workspace, session_id=session_id)
    session.append_user_message(f"question of {session_id}")
    store.save_dated(session, time.time() - days_ago * DAY)
    return session_id


def test_saving_it_unchanged_leaves_the_file_as_it_is(store, tmp_path):
    path = store.path_for(_talk(store, tmp_path, "old", 3))
    before = path.read_bytes(), path.stat().st_mtime_ns

    again = FileSessionRepository(store.directory)  # another process
    session = again.load("old")
    again.save(session)
    again.save(session)

    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


def test_what_is_said_in_it_makes_it_the_latest_and_nothing_else_does(store, tmp_path):
    _talk(store, tmp_path, "older", 3)
    _talk(store, tmp_path, "newer", 1)
    session = store.load("older")
    session.disabled_mcp_servers = ["docs"]
    session.append_message({"role": "user", "content": "It works in another directory now."}, source=SESSION_MOVED_SOURCE)
    store.save(session)
    store.relabel("older", "A name")

    assert [row["session_id"] for row in store.list_recent_sessions()] == ["newer", "older"]
    assert store.latest_session_id() == "newer"
    assert store.load_latest().session_id == "newer"

    session = store.load("older")
    session.append_user_message("One more thing")
    store.save(session)
    assert [row["session_id"] for row in store.list_recent_sessions()] == ["older", "newer"]
    assert store.latest_session_id() == "older"


def test_a_session_saved_before_the_time_was_kept_goes_by_its_runs(store, tmp_path):
    _talk(store, tmp_path, "other", 2)
    session = Session.create("(interactive session)", tmp_path, session_id="before")
    session.begin_user_turn("hello")
    session.append_user_message("hello")
    session.mark_completed()
    for run in session.runs.values():
        run.started_at = run.ended_at = time.time() - 5 * DAY
    path = store.save(session)
    data = json.loads(path.read_text())
    del data["session"]["talked_at"]
    path.write_text(json.dumps(data))  # closed just now

    again = FileSessionRepository(store.directory)
    assert [row["session_id"] for row in again.list_recent_sessions()] == ["other", "before"]
    assert again.load("before").talked_at == pytest.approx(time.time() - 5 * DAY, abs=60)


def test_only_as_many_files_are_read_as_the_list_needs(store, tmp_path, monkeypatch):
    for days in range(8):
        _talk(store, tmp_path, f"s{days}", days + 1)
        os.utime(store.path_for(f"s{days}"), (time.time() - (days + 1) * DAY,) * 2)
    again = FileSessionRepository(store.directory)
    read = []
    real = again._talked_at
    monkeypatch.setattr(again, "_talked_at", lambda path: read.append(path.stem) or real(path))

    assert [path.stem for path in again._by_last_talk(again._checkpoint_paths(), 2)] == ["s0", "s1"]
    assert len(read) <= 3


def test_looking_at_a_session_opening_and_closing_it_keep_its_time(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_MODEL", "offline")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    use_local_provider(monkeypatch, models=("offline",))
    directory = SessionDirectory(tmp_path)
    _talk(directory.checkpoints, tmp_path, "old", 3)

    def listed():
        return [row["talked_at"] for row in directory.list_sessions()]

    before = listed()
    directory.preview("old")
    assert listed() == before
    directory.open(resume="old")
    assert listed() == before
    directory.close("old")
    assert listed() == before
