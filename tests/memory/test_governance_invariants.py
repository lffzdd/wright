"""Store-wide guarantees of forgetting, isolation and cleanup, checked across every place data lives."""

import sqlite3
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tests.memory.helpers import Clock, episode, make_service, write
from tests.memory.test_tools_and_manager import _session, _setup
from wright.application.memory.service import MemoryServiceError
from wright.domain.model.memory import Fact, repo_space_id
from wright.domain.policy.memory.lifecycle import fact_lifecycle

SECRET = "灰度机房在苏州七号楼"


def _raw_bytes(directory: Path) -> bytes:
    return b"".join(path.read_bytes() for path in sorted(directory.rglob("*")) if path.is_file())


def _rows(directory: Path) -> str:
    """Every value in every table, as text."""
    db = sqlite3.connect(next(directory.rglob("*.db")))
    try:
        tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        return "\n".join(str(row) for table in tables for row in db.execute(f"SELECT * FROM {table}"))
    finally:
        db.close()


def test_forgotten_text_is_gone_from_every_table_and_from_the_files(tmp_path):
    service = make_service(tmp_path)
    first = write(service, SECRET).fact
    second = write(service, SECRET + "，二楼", supersedes=first.id).fact
    service.update_fact(second.id, actor="user", tier="pinned")
    service.forget(second.id, actor="user")
    assert SECRET not in _rows(tmp_path / "memory")
    # Checked while open: closing the last connection would empty the log and hide what it held.
    assert SECRET.encode() not in _raw_bytes(tmp_path / "memory")


def test_reverting_any_change_cannot_bring_back_forgotten_memory(tmp_path):
    service = make_service(tmp_path)
    first = write(service, SECRET).fact
    second = write(service, SECRET + "，二楼", supersedes=first.id).fact
    service.update_fact(second.id, actor="user", tier="pinned")
    service.forget(second.id, actor="user")
    for change in service.changes(limit=1000):
        try:
            service.revert(change.id)
        except MemoryServiceError:
            pass
    assert not [fact for fact in service.list_facts(statuses=None) if SECRET in fact.content]
    assert SECRET not in _rows(tmp_path / "memory")


def test_a_rewound_episode_leaves_no_snapshot_to_revert(tmp_path):
    clock = Clock()
    service = make_service(tmp_path, clock=clock)
    service.save_episode(episode("ep-r1", goal=SECRET, outcome=SECRET, session_id="s-1",
                                 created_at=clock().isoformat()))
    clock.advance(days=31)
    service.consolidate()  # compaction logs the episode before and after
    assert service.discard_episodes(["ep-r1"], session_id="s-1") == ["ep-r1"]
    for change in service.changes(limit=1000):
        with pytest.raises(MemoryServiceError):
            service.revert(change.id)
    assert service.get_episode("ep-r1") is None
    assert SECRET not in _rows(tmp_path / "memory")


@pytest.fixture
def foreign(tmp_path):
    """A model session in one project; a project and a personal topic it has not opened."""
    manager, tools = _setup(tmp_path)
    service = manager.service
    other = service.ensure_repo_space("alpha", "/work/alpha")
    topic = service.ensure_personal_space("装修")
    targets = {
        "other_repo": write(service, "alpha 的灰度环境叫蓝鲸", space=other.id).fact,
        "closed_topic": write(service, "装修预算二十万", space=topic.id).fact,
    }
    manager.observe_session(_session("继续"))
    return manager, tools, targets


def _snapshot(service):
    return sorted((fact.id, fact.status, fact.revision, fact.tier) for fact in service.list_facts(statuses=None))


@pytest.mark.parametrize("target", ["other_repo", "closed_topic"])
@pytest.mark.parametrize("operation", ["update", "forget", "supersede"])
def test_model_tools_cannot_change_memory_outside_the_session(foreign, target, operation):
    manager, tools, targets = foreign
    fact = targets[target]
    before, changes = _snapshot(manager.service), len(manager.service.changes(limit=1000))
    calls = {
        "update": ("memory_update", {"id": fact.id, "pin": True}),
        "forget": ("memory_forget", {"id": fact.id}),
        "supersede": ("memory_write", {"content": "新的说法", "kind": "fact", "subject": "project",
                                       "supersedes": fact.id}),
    }
    name, arguments = calls[operation]
    result = tools[name].call(arguments)
    assert fact.content not in str(result.data) and fact.id not in str(result.data)
    assert not result.ok
    assert _snapshot(manager.service) == before
    assert len(manager.service.changes(limit=1000)) == changes
    assert fact.content not in manager.resident_block()


@pytest.mark.parametrize("target", ["other_repo", "closed_topic"])
def test_memory_outside_the_session_is_only_looked_into_for_the_user(foreign, target):
    manager, tools, targets = foreign
    fact = targets[target]

    def found(spaces):
        return fact.content in str(tools["memory_search"].call({"query": fact.content, "spaces": spaces}).data)

    # The user is there: another space is found by its name. A topic is private, so "all" leaves it out.
    assert found([fact.space_id]) and tools["memory_read"].call({"id": fact.id}).ok
    assert found("all") == (target == "other_repo")
    assert not found("current") and fact.content not in manager.resident_block()

    # A schedule or a tool result is no user.
    session = _session("继续")
    session.message_records[0].source = "schedule"
    manager.observe_session(session)
    assert not found([fact.space_id]) and not found("all")
    assert not tools["memory_read"].call({"id": fact.id}).ok


def test_cleanup_never_merges_or_moves_across_spaces(tmp_path):
    clock = Clock()
    service = make_service(tmp_path, clock=clock)
    other = service.ensure_repo_space("beta", "/work/beta").id
    here = write(service, "测试统一用 uv run pytest", actor="extractor").fact
    there = write(service, "测试统一用 uv run pytest", space=other, actor="extractor").fact
    clock.advance(days=200)
    service.consolidate()
    remaining = {fact.id: fact for fact in service.list_facts(statuses=None)}
    assert remaining.get(here.id, here).space_id == repo_space_id("proj-a")
    assert remaining.get(there.id, there).space_id == other
    assert not any(fact.superseded_by in {here.id, there.id} for fact in remaining.values())


def test_erasure_held_back_by_a_reader_finishes_after_a_later_write(tmp_path):
    service = make_service(tmp_path)
    fact = write(service, SECRET).fact
    reader = sqlite3.connect(next((tmp_path / "memory").rglob("*.db")))
    reader.execute("BEGIN")
    reader.execute("SELECT count(*) FROM facts").fetchone()  # pins the current snapshot
    service.forget(fact.id, actor="user")
    reader.rollback()
    reader.close()
    write(service, "另一条无关记录")
    assert SECRET.encode() not in _raw_bytes(tmp_path / "memory")


START = datetime(2026, 11, 1, tzinfo=timezone.utc)


def _fact(**changes):
    base = Fact(id="f-1", space_id="repo:p", kind="rule", subject="project", content="x", origin="user_stated",
                sensitivity="none", tier="indexed", status="active", created_at=START.isoformat(),
                updated_at=START.isoformat())
    return replace(base, **changes)


@pytest.mark.parametrize(("fact", "days", "action"), [
    (_fact(status="quarantined", origin="external", tier="archived"), 7, None),
    (_fact(status="quarantined", origin="external", tier="archived"), 7.1, "delete"),
    (_fact(), 1000, None),  # a rule the user set does not wear off
    (_fact(origin="agent_inferred"), 60, None),
    (_fact(origin="agent_inferred"), 60.1, "demote"),
    (_fact(tier="pinned"), 1000, None),
    (_fact(tier="archived"), 1000, None),  # what the user said is never deleted for idleness
    (_fact(origin="agent_inferred", tier="archived"), 180, None),
    (_fact(origin="agent_inferred", tier="archived"), 180.1, "delete"),
    (_fact(origin="agent_inferred", tier="archived", sources=("ep-a", "sess=x;ep=ep-a")), 1, None),
    (_fact(origin="agent_inferred", tier="archived", sources=("ep-a", "ep-b")), 1, "promote"),
    (_fact(origin="agent_inferred", tier="archived", use_count=3), 1, "promote"),
    (_fact(kind="reference", origin="agent_inferred", use_count=3), 90, None),  # nothing to promote it to
    (_fact(kind="reference", origin="agent_inferred"), 180.1, "delete"),
    (_fact(kind="reference"), 1000, None),
    (_fact(status="superseded", tier="archived", origin="agent_inferred"), 1000, None),
])
def test_cleanup_schedule_matches_the_documented_limits(fact, days, action):
    result = fact_lifecycle(fact, START + timedelta(days=days))
    assert (result.action if result else None) == action
