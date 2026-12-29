"""Commitments of older versions become schedules, or memories when they have no time to come."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime

import pytest

from wright.application.composition.old_reminders import move_old_reminders
from wright.application.composition.stores import open_autonomy_store
from wright.application.memory.service import MemoryService
from wright.core.paths import project_id
from wright.infrastructure.persistence.memory import DATABASE_NAME, SqliteMemoryStore
from wright.infrastructure.persistence.memory.old_commitments import BACKUP_NAME

_TABLES = """
CREATE TABLE commitments (id TEXT PRIMARY KEY, space_id TEXT NOT NULL, status TEXT NOT NULL,
    due TEXT NOT NULL DEFAULT '', body TEXT NOT NULL);
CREATE TABLE commitment_reminders (commitment_id TEXT NOT NULL, due TEXT NOT NULL, token TEXT UNIQUE,
    lease_until REAL, PRIMARY KEY(commitment_id, due));
"""


@pytest.fixture
def old(tmp_path):
    """The memory database of an older version, and what is in it."""
    directory, project = tmp_path / "memory", tmp_path / "project"
    project.mkdir()
    store = SqliteMemoryStore(directory)
    MemoryService(store).ensure_repo_space(project_id(project))
    store.close()
    database = sqlite3.connect(directory / DATABASE_NAME, isolation_level=None)
    database.executescript(_TABLES)

    def add(number, content, due="", space="global", status="open", told=False):
        item_id = f"c-{number:016x}"
        body = {"id": item_id, "space_id": space, "content": content, "status": status, "due": due}
        database.execute("INSERT INTO commitments VALUES (?, ?, ?, ?, ?)", (item_id, space, status, due, json.dumps(body)))
        if told:
            database.execute("INSERT INTO commitment_reminders VALUES (?, ?, NULL, NULL)", (item_id, due))

    yield directory, project, add, database
    database.close()


def _schedules(project):
    store = open_autonomy_store(project, "project")
    try:
        return {job.prompt: job for job in store.list_jobs().records}
    finally:
        store.close()


def _memories(directory):
    store = SqliteMemoryStore(directory)
    try:
        return [fact.content for fact in MemoryService(store).list_facts()]
    finally:
        store.close()


def test_none_is_lost(old):
    directory, project, add, database = old
    mine = f"repo:{project_id(project)}"
    add(1, "push the code", "2099-05-04T15:00")
    add(2, "pay the rent", "2099-05-04", space="personal:home")
    add(3, "tell nobody yet", "2020-01-01T09:00", space=mine)
    add(4, "tidy the docs", space=mine)
    add(5, "told already", "2020-01-01T09:00", told=True)
    add(6, "done long ago", "2099-01-01T09:00", status="done")
    add(7, "of another project", "2099-01-01T09:00", space="repo:other")

    assert move_old_reminders(project, project_id(project), directory=directory) == 5

    found = _schedules(project)
    assert {job.action for job in found.values()} == {"notify"}
    assert {text: job.next_run_at for text, job in found.items()} == {
        "push the code": datetime(2099, 5, 4, 15).timestamp(),
        "pay the rent": datetime(2099, 5, 4, 23, 59, 59).timestamp(),
        "tell nobody yet": datetime(2020, 1, 1, 9).timestamp(),
    }
    assert sorted(_memories(directory)) == ["tidy the docs", "told already"]
    still_open = database.execute("SELECT body FROM commitments WHERE status = 'open'").fetchall()
    assert [json.loads(body)["content"] for (body,) in still_open] == ["of another project"]
    kept = json.loads((directory / BACKUP_NAME).read_text(encoding="utf-8"))
    assert {item["content"] for item in kept} == {
        "push the code", "pay the rent", "tell nobody yet", "tidy the docs", "told already"}


def test_again_adds_nothing(old):
    directory, project, add, database = old
    add(1, "push the code", "2099-05-04T15:00")
    assert move_old_reminders(project, project_id(project), directory=directory) == 1
    assert move_old_reminders(project, project_id(project), directory=directory) == 0
    # It was added, but Wright stopped before it closed the old one.
    database.execute("UPDATE commitments SET status = 'open'")
    assert move_old_reminders(project, project_id(project), directory=directory) == 1
    assert len(_schedules(project)) == 1


def test_one_that_cannot_be_moved_stays(old, monkeypatch):
    directory, project, add, database = old
    add(1, "push the code", "2099-05-04T15:00")

    def broken(*_args):
        raise OSError("disk full")

    monkeypatch.setattr("wright.application.composition.old_reminders.open_autonomy_store", broken)
    assert move_old_reminders(project, project_id(project), directory=directory) == 0
    assert database.execute("SELECT status FROM commitments").fetchall() == [("open",)]


def test_a_new_installation_has_nothing_to_move(tmp_path):
    assert move_old_reminders(tmp_path, "", directory=tmp_path / "memory") == 0
    assert not (tmp_path / "memory").exists()
