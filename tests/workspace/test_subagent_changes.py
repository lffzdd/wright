"""What subagents change belongs to the session that started them."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from tests.runtime_helpers import tool_runtime_for_session
from tests.workspace.test_session_changes import edit
from wright.application.workspace.journal import SessionChangeJournal
from wright.domain.model.session import Session


@pytest.fixture
def workspace(tmp_path, monkeypatch, git_workspace_other):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    root = git_workspace_other

    def journal(session_id, owner=None):
        return SessionChangeJournal(SimpleNamespace(
            session_id=session_id, project_root=root, workspace_dir=root, changes_owner=owner))

    return root, journal("main"), journal("child-a", ("main", "spawn-a")), journal("child-b", ("main", "spawn-b"))


def states(journal):
    return {row["path"]: (row["state"], row["can_revert"]) for row in journal.projection()["changes"]}


def rewind(journal, dropped, kept=()):
    plan = journal.rewind_plan(set(dropped), set(kept))
    return journal.rewind(set(dropped), set(kept), expected_revision=plan["revision"])


def test_a_subagents_edits_are_listed_and_undone_with_the_call_that_started_it(workspace):
    root, main, child, _ = workspace
    edit(main, root, text="main\n", call="one")
    edit(child, root, text="child\n", call="inner-1")
    edit(child, root, "new.txt", "new\n", "inner-2")
    assert states(main) == {"a.txt": ("task", True), "new.txt": ("task", True)}
    assert sorted(rewind(main, {"spawn-a"}, {"one"})) == ["a.txt", "new.txt"]
    assert (root / "a.txt").read_text() == "main\n"
    assert not (root / "new.txt").exists()


def test_a_command_does_not_record_what_another_subagent_wrote_meanwhile(workspace):
    root, main, first, second = workspace
    before = second.capture()
    edit(first, root, text="first\n", call="x")
    edit(first, root, "new.txt", "new\n", "x")
    (root / "b.txt").write_text("second\n")
    second.commit_capture(before, call_id="y", tool_name="shell")
    assert states(main) == dict.fromkeys(("a.txt", "b.txt", "new.txt"), ("task", True))
    # Each file goes back with the subagent that wrote it.
    assert rewind(main, {"spawn-b"}, {"spawn-a"}) == ["b.txt"]
    assert sorted(rewind(main, {"spawn-a"})) == ["a.txt", "new.txt"]


def test_a_command_that_goes_on_from_another_subagents_edit_joins_it(workspace):
    root, main, first, second = workspace
    before = second.capture()
    edit(first, root, text="first\n", call="x")
    (root / "a.txt").write_text("second\n")
    second.commit_capture(before, call_id="y", tool_name="shell")
    assert states(main) == {"a.txt": ("task", True)}
    assert rewind(main, {"spawn-b"}, {"spawn-a"}) == ["a.txt"]
    assert (root / "a.txt").read_text() == "first\n"


def test_an_edit_from_outside_during_the_command_is_still_noticed(workspace):
    root, main, first, second = workspace
    edit(first, root, text="first\n", call="x")
    (root / "a.txt").write_text("by hand\n")
    before = second.capture()
    (root / "a.txt").write_text("second\n")
    second.commit_capture(before, call_id="y", tool_name="shell")
    assert states(main)["a.txt"][0] == "conflict"


def test_a_delegation_ties_the_whole_branch_to_the_call_in_the_root_session(tmp_path):
    root, child, grandchild = (Session.create(name, tmp_path) for name in ("root", "child", "grandchild"))
    for parent, started, call in ((root, child, "spawn"), (child, grandchild, "inner-spawn")):
        runtime = tool_runtime_for_session(parent, workspace_dir=tmp_path, cwd_provider=parent.get_cwd)
        runtime.capabilities.delegation.share_control_plane(started, call)
    assert root.changes_owner is None
    assert child.changes_owner == grandchild.changes_owner == (root.session_id, "spawn")
