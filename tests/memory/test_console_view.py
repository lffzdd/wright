"""The memory console: one workspace sees and changes only its own records."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace

import pytest

from tests.memory.helpers import episode, make_service, write
from wright.application.memory.service import MemoryServiceError
from wright.application.workspace.memory_view import (
    MemoryViewError,
    create_fact,
    forget,
    item_changes,
    project_memory,
    revert_change,
    update_matter,
)
from wright.domain.model.memory import GLOBAL_SPACE_ID, Lesson, repo_space_id
from wright.infrastructure.persistence.memory import SqliteMemoryStore


def test_change_log_shows_only_visible_spaces(tmp_path):
    service = make_service(tmp_path)
    service.ensure_repo_space("proj-b", "/work/proj-b")
    mine = create_fact(service, bound_project_id="proj-a", content="Use uv in proj-a.", kind="fact")
    theirs = create_fact(service, bound_project_id="proj-b", content="proj-b deploys to db.corp.internal.", kind="fact")
    shared = create_fact(service, bound_project_id="proj-b", content="Prefer short answers.", kind="preference", space="global")

    targets = {item["target_id"] for item in project_memory(service, bound_project_id="proj-a")["changes"]}

    assert mine["id"] in targets
    assert shared["id"] in targets
    assert theirs["id"] not in targets


def test_change_log_is_filtered_before_the_limit(tmp_path):
    service = make_service(tmp_path)
    service.ensure_repo_space("proj-b", "/work/proj-b")
    mine = create_fact(service, bound_project_id="proj-a", content="Only proj-a fact.", kind="fact")
    for index in range(60):
        create_fact(service, bound_project_id="proj-b", content=f"proj-b fact number {index} about topic {index * 7}", kind="fact")

    targets = [item["target_id"] for item in project_memory(service, bound_project_id="proj-a")["changes"]]

    assert targets == [mine["id"]]


def test_console_cannot_revert_another_projects_change(tmp_path):
    service = make_service(tmp_path)
    service.ensure_repo_space("proj-b", "/work/proj-b")
    theirs = create_fact(service, bound_project_id="proj-b", content="proj-b only.", kind="fact")
    change_id = service.changes(target_id=theirs["id"])[0].id

    with pytest.raises(MemoryViewError, match="another project"):
        revert_change(service, change_id, bound_project_id="proj-a")
    assert service.get_fact(theirs["id"]) is not None


def test_forget_scrubs_earlier_snapshots_and_keeps_scope(tmp_path):
    service = make_service(tmp_path)
    fact = write(service, "Home router password hint is the cat's name.").fact
    service.update_fact(fact.id, content="Home router hint lives in the drawer.", actor="user")

    service.forget(fact.id, actor="user")

    history = service.changes(target_id=fact.id)
    assert history
    assert all(change.before is None and change.after is None for change in history)
    assert all(change.scope == repo_space_id("proj-a") for change in history)
    with pytest.raises(MemoryServiceError, match="not kept"):
        service.revert(history[-1].id)


def test_forgotten_records_stay_in_their_projects_log(tmp_path):
    service = make_service(tmp_path)
    service.ensure_repo_space("proj-b", "/work/proj-b")
    fact = create_fact(service, bound_project_id="proj-a", content="Temporary note.", kind="fact")
    forget(service, fact["id"], bound_project_id="proj-a", confirm=True)

    mine = [item for item in project_memory(service, bound_project_id="proj-a")["changes"] if item["action"] == "forget"]
    theirs = [item for item in project_memory(service, bound_project_id="proj-b")["changes"] if item["action"] == "forget"]

    assert [item["target_id"] for item in mine] == [fact["id"]]
    assert theirs == []


def test_legacy_change_rows_get_a_scope(tmp_path):
    directory = tmp_path / "memory"
    service = make_service(tmp_path)
    fact = write(service, "Use uv.").fact
    global_fact = write(service, "Prefer tea.", kind="preference", space=GLOBAL_SPACE_ID).fact
    database = directory / "memory.db"
    service.store.close()
    with sqlite3.connect(database) as conn:
        rows = conn.execute("SELECT id, target_id, before, after FROM changes").fetchall()
        conn.execute("DROP TABLE changes")
        conn.execute(
            "CREATE TABLE changes (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, actor TEXT NOT NULL,"
            " action TEXT NOT NULL, target_id TEXT NOT NULL, before TEXT, after TEXT,"
            " note TEXT NOT NULL DEFAULT '', reverted INTEGER NOT NULL DEFAULT 0)"
        )
        for change_id, target_id, before, after in rows:
            conn.execute(
                "INSERT INTO changes(id, at, actor, action, target_id, before, after) VALUES (?, '', 'user', 'create', ?, ?, ?)",
                (change_id, target_id, before, after),
            )
        conn.execute(
            "INSERT INTO changes(at, actor, action, target_id, after) VALUES ('', 'consolidation', 'compact', 'ep-x', ?)",
            (json.dumps({"id": "ep-x", "project_id": "proj-a"}),),
        )

    reopened = SqliteMemoryStore(directory)
    scopes = {change.target_id: change.scope for change in reopened.list_changes()}

    assert scopes[fact.id] == repo_space_id("proj-a")
    assert scopes[global_fact.id] == GLOBAL_SPACE_ID
    assert scopes["ep-x"] == repo_space_id("proj-a")


def test_an_episode_shows_what_it_taught(tmp_path):
    service = make_service(tmp_path)
    lesson = Lesson(task="run tests", lesson="Add --group e2e", applies_when="tests/e2e_web", outcome="success", sources=("ep-1#a",))
    service.save_episode(replace(episode("ep-1"), lessons=(lesson,)))

    [shown] = project_memory(service, bound_project_id="proj-a")["episodes"]

    assert shown["lessons"] == [{"lesson": "Add --group e2e", "applies_when": "tests/e2e_web"}]


def test_every_episode_is_listed_with_its_whole_answer(tmp_path):
    service = make_service(tmp_path)
    for index in range(60):
        service.store.save_episode(episode(f"ep-{index}", outcome="x" * 1_000, session_id=f"s-{index}"))

    episodes = project_memory(service, bound_project_id="proj-a")["episodes"]

    assert len(episodes) == 60
    assert {len(item["outcome"]) for item in episodes} == {1_000}
    assert {item["session_id"] for item in episodes} == {f"s-{index}" for index in range(60)}


def test_a_fact_names_the_session_it_was_learned_in(tmp_path):
    service = make_service(tmp_path)
    service.store.save_episode(episode("ep-1", session_id="s-7"))
    learned = write(service, "The release tag starts with v.", sources=("ep-1#answer",)).fact
    quoted = write(service, "Tests run with uv.", sources=("sess=s-9;kind=user;msg=m1",)).fact
    typed = write(service, "The console listens on port 8765.").fact

    facts = {item["id"]: item["session_id"] for item in project_memory(service, bound_project_id="proj-a")["facts"]}

    assert facts == {learned.id: "s-7", quoted.id: "s-9", typed.id: ""}


def test_one_memory_shows_only_its_own_changes(tmp_path):
    service = make_service(tmp_path)
    service.ensure_repo_space("proj-b", "/work/proj-b")
    mine = create_fact(service, bound_project_id="proj-a", content="Use uv in proj-a.", kind="fact")
    create_fact(service, bound_project_id="proj-a", content="Answer in Chinese.", kind="preference")
    service.update_fact(mine["id"], content="Use uv only.", actor="user")

    changes = item_changes(service, mine["id"], bound_project_id="proj-a")

    assert [item["action"] for item in changes] == ["update", "create"]
    assert changes[0]["fields"] == [{"name": "content", "before": "Use uv in proj-a.", "after": "Use uv only."}]
    with pytest.raises(MemoryViewError, match="another project"):
        item_changes(service, mine["id"], bound_project_id="proj-b")


def test_the_page_shows_moves_and_closes_what_is_under_way(tmp_path):
    service = make_service(tmp_path)
    service.ensure_repo_space("proj-b")
    mine = service.open_matter(space_id="repo:proj-a", title="换掉缓存", actor="user")
    other = service.open_matter(space_id="repo:proj-b", title="升级数据库", actor="user")
    fields = {"progress": "换好一半", "expected_revision": 1}
    update_matter(service, mine.id, bound_project_id="proj-a", fields=fields)
    with pytest.raises(MemoryViewError):
        update_matter(service, mine.id, bound_project_id="proj-a", fields={**fields, "progress": "换完了"})
    with pytest.raises(MemoryViewError):
        update_matter(service, other.id, bound_project_id="proj-a", fields={"status": "done"})
    update_matter(service, mine.id, bound_project_id="proj-a", fields={"status": "done"})
    shown = project_memory(service, bound_project_id="proj-a")
    assert [(item["title"], item["status"]) for item in shown["matters"]] == [("换掉缓存", "done")]
    assert shown["changes"][0]["target_type"] == "matter" and shown["changes"][0]["summary"] == "换掉缓存"
