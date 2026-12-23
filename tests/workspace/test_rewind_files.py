"""Files go back with the conversation, and never over somebody else's edits."""

from __future__ import annotations

import os
from itertools import pairwise
from types import SimpleNamespace

import pytest

from tests.workspace.test_session_changes import edit, git
from wright.application.workspace.journal import (
    ChangeJournalError,
    SessionChangeJournal,
)
from wright.infrastructure.tools.command.command import execute_command


@pytest.fixture
def workspace(tmp_path, monkeypatch, git_workspace_other):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    root = git_workspace_other
    return root, SessionChangeJournal(SimpleNamespace(session_id="rewind", project_root=root, workspace_dir=root))


def rewind(journal, dropped, kept=()):
    plan = journal.rewind_plan(set(dropped), set(kept))
    return journal.rewind(set(dropped), set(kept), expected_revision=plan["revision"])


def actions(journal, dropped, kept=()):
    return {row["path"]: row["action"] for row in journal.rewind_plan(set(dropped), set(kept))["files"]}


def test_files_return_to_how_the_kept_turns_left_them(workspace):
    root, journal = workspace
    edit(journal, root, text="turn 1\n", call="one")
    edit(journal, root, text="turn 2\n", call="two")
    edit(journal, root, text="turn 2 again\n", call="three")
    edit(journal, root, "new/b.txt", "b\n", "two")
    dropped = {"two", "three"}
    assert actions(journal, dropped, {"one"}) == {"a.txt": "restore", "new/b.txt": "delete"}
    index = git(root, "ls-files", "--stage")

    assert rewind(journal, dropped, {"one"}) == ["a.txt", "new/b.txt"]

    assert (root / "a.txt").read_text() == "turn 1\n"
    assert not (root / "new/b.txt").exists()
    assert git(root, "ls-files", "--stage") == index
    # What stays is still this session's change, and can still be undone.
    [change] = journal.projection()["changes"]
    assert (change["path"], change["can_revert"]) == ("a.txt", True)
    assert journal.revert(["a.txt"], confirm=True)["applied"]
    assert (root / "a.txt").read_text() == "base\n"


def test_a_deleted_file_and_its_mode_come_back(workspace):
    root, journal = workspace
    (root / "a.txt").chmod(0o755)
    before = journal.capture()
    (root / "a.txt").unlink()
    journal.commit_capture(before, call_id="rm", tool_name="shell")
    assert rewind(journal, {"rm"}) == ["a.txt"]
    assert (root / "a.txt").read_text() == "base\n"
    assert os.name == "nt" or (root / "a.txt").stat().st_mode & 0o777 == 0o755
    assert journal.projection()["changes"] == []


def test_edits_made_before_the_dropped_turn_are_kept_and_later_ones_block(workspace):
    root, journal = workspace
    edit(journal, root, text="turn 1\n", call="one")
    (root / "a.txt").write_text("by hand\n")
    edit(journal, root, text="turn 2\n", call="two")
    assert rewind(journal, {"two"}, {"one"}) == ["a.txt"]
    assert (root / "a.txt").read_text() == "by hand\n"
    assert journal.projection()["changes"][0]["state"] == "conflict"

    edit(journal, root, text="turn 3\n", call="three")
    edit(journal, root, "c.txt", "c\n", "three")
    (root / "a.txt").write_text("by hand again\n")
    plan = journal.rewind_plan({"three"}, {"one"})
    assert {row["path"]: row["action"] for row in plan["files"]} == {"a.txt": "blocked", "c.txt": "delete"}
    assert rewind(journal, {"three"}, {"one"}) == ["c.txt"]
    assert (root / "a.txt").read_text() == "by hand again\n"


def test_an_outside_edit_between_two_dropped_calls_blocks(workspace):
    root, journal = workspace
    edit(journal, root, text="first\n", call="one")
    (root / "a.txt").write_text("by hand\n")
    edit(journal, root, text="second\n", call="two")
    assert actions(journal, {"one", "two"}) == {"a.txt": "blocked"}


def test_committed_reused_id_and_binary_files_are_left_alone(workspace):
    root, journal = workspace
    edit(journal, root, text="task\n", call="one")
    assert actions(journal, {"one"}, {"one"}) == {"a.txt": "blocked"}
    git(root, "commit", "-am", "task")
    assert actions(journal, {"one"}) == {"a.txt": "blocked"}
    before = journal.capture()
    (root / "image.bin").write_bytes(b"a\0b")
    journal.commit_capture(before, call_id="two", tool_name="shell")
    assert actions(journal, {"two"}) == {"image.bin": "blocked"}


def test_a_file_whose_earlier_contents_were_unreadable_is_not_deleted(workspace):
    root, journal = workspace
    (root / "a.txt").write_text("task\n")
    journal.note_text(root / "a.txt", before=None, after="task\n", existed=True, call_id="one", tool_name="write")
    assert actions(journal, {"one"}) == {"a.txt": "blocked"}


def test_a_rename_is_taken_back_whole_or_not_at_all(workspace):
    root, journal = workspace
    before = journal.capture()
    (root / "a.txt").rename(root / "moved.txt")
    journal.commit_capture(before, call_id="mv", tool_name="shell")
    assert actions(journal, {"mv"}) == {"a.txt": "restore", "moved.txt": "delete"}
    (root / "moved.txt").write_text("by hand\n")
    assert actions(journal, {"mv"}) == {"a.txt": "blocked", "moved.txt": "blocked"}


def test_calls_recorded_before_this_feature_are_reported(workspace):
    root, journal = workspace
    edit(journal, root, call="one")
    state = journal._load()
    call = state["heads"]["a.txt"]["calls"][0]
    state["heads"]["a.txt"]["calls"] = [{key: call[key] for key in ("call_id", "tool_name", "after_sha256")}]
    journal._save(state)
    [row] = journal.rewind_plan({"one"}, set())["files"]
    assert row["action"] == "blocked" and "older version" in row["reason"]


def test_a_change_after_the_preview_or_a_failed_write_restores_nothing(workspace, monkeypatch):
    root, journal = workspace
    edit(journal, root, text="task\n", call="one")
    edit(journal, root, "z.txt", "b\n", "one")
    plan = journal.rewind_plan({"one"}, set())
    (root / "z.txt").write_text("by hand\n")
    with pytest.raises(ChangeJournalError, match="changed since"):
        journal.rewind({"one"}, set(), expected_revision=plan["revision"])
    (root / "z.txt").write_text("b\n")

    write = journal._write_bytes

    def fail_on_z(target, data, *args, **kwargs):
        if target.name == "z.txt" and data is None:
            raise OSError("disk full")
        write(target, data, *args, **kwargs)

    monkeypatch.setattr(journal, "_write_bytes", fail_on_z)
    with pytest.raises(ChangeJournalError, match="disk full"):
        rewind(journal, {"one"})
    assert (root / "a.txt").read_text() == "task\n" and (root / "z.txt").read_text() == "b\n"
    assert len(journal.projection()["changes"]) == 2


def test_one_blocked_path_blocks_a_whole_chain_of_renames(workspace):
    root, journal = workspace
    (root / "z.txt").write_text("precious\n")
    names = ["z.txt", "m.txt", "k.txt", "c.txt"]
    for index, (source, target) in enumerate(pairwise(names)):
        before = journal.capture()
        (root / source).rename(root / target)
        journal.commit_capture(before, call_id=f"mv{index}", tool_name="shell")
    (root / "z.txt").write_text("by hand\n")
    dropped = {"mv0", "mv1", "mv2"}

    plan = journal.rewind_plan(dropped, set())["files"]
    assert {row["path"]: row["action"] for row in plan}["c.txt"] == "blocked"
    assert rewind(journal, dropped) == []
    assert (root / "c.txt").read_text() == "precious\n"
    assert (root / "z.txt").read_text() == "by hand\n"


def test_edits_by_hand_while_a_background_command_runs_are_not_taken_back(workspace):
    """Nobody can tell whose edit it was, so it is shown and kept."""
    root, journal = workspace
    before = journal.capture()
    (root / "early.txt").write_text("the command, before it went to the background\n")
    journal.hold("cmd", before, call_id="dev-server")
    (root / "a.txt").write_text("typed by hand while the server runs\n")
    journal.finish_held("cmd")

    plan = {row["path"]: row for row in journal.rewind_plan({"dev-server"}, set())["files"]}
    assert plan["early.txt"]["action"] == "delete"
    assert plan["a.txt"]["action"] == "blocked"
    assert "background" in plan["a.txt"]["reason"]
    [change] = [row for row in journal.projection()["changes"] if row["path"] == "a.txt"]
    assert not change["can_revert"] and "background" in change["reason"]
    assert not journal.revert(["a.txt"], confirm=True)["ok"]
    rewind(journal, {"dev-server"})
    assert (root / "a.txt").read_text() == "typed by hand while the server runs\n"
    assert not (root / "early.txt").exists()


def test_a_file_edited_after_a_background_command_changed_it_stays_blocked(workspace):
    root, journal = workspace
    journal.hold("cmd", journal.capture(), call_id="watcher")
    (root / "a.txt").write_text("by hand or by the watcher\n")
    journal.finish_held("cmd")
    edit(journal, root, text="wright\n", call="two")
    [change] = journal.projection()["changes"]
    assert not change["can_revert"]
    # The edit itself is Wright's, and taking back only that one loses nothing.
    assert rewind(journal, {"two"}, {"watcher"}) == ["a.txt"]
    assert (root / "a.txt").read_text() == "by hand or by the watcher\n"
    assert not journal.projection()["changes"][0]["can_revert"]


def test_a_killed_rewind_can_be_finished(workspace, monkeypatch):
    """The second attempt finds some files back already and restores the others."""
    root, journal = workspace
    edit(journal, root, text="new a\n", call="one")
    edit(journal, root, "b.txt", "new b\n", "one")
    write = SessionChangeJournal._write_bytes

    def killed(self, target, *args, **kwargs):
        if target.name == "b.txt":
            raise KeyboardInterrupt  # like a kill: nothing after this line runs
        return write(self, target, *args, **kwargs)

    monkeypatch.setattr(SessionChangeJournal, "_write_bytes", killed)
    with pytest.raises(KeyboardInterrupt):
        rewind(journal, {"one"})
    monkeypatch.setattr(SessionChangeJournal, "_write_bytes", write)
    assert (root / "a.txt").read_text() == "base\n"
    assert actions(journal, {"one"}) == {"a.txt": "unchanged", "b.txt": "restore"}
    assert rewind(journal, {"one"}) == ["b.txt"]
    assert (root / "b.txt").read_text() == "other\n"
    assert journal.projection()["changes"] == []


def test_a_damaged_journal_does_not_stop_commands(workspace):
    root, journal = workspace
    edit(journal, root, call="one")
    (journal.directory / "journal.json").write_text("{cut")
    ran = []

    def execute(**_kwargs):
        ran.append(1)
        return SimpleNamespace(ok=True, cancelled=False, data={"returncode": 0}, error="")

    runtime = SimpleNamespace(
        capabilities=SimpleNamespace(
            commands=SimpleNamespace(execute=execute), set_cwd=None,
            scope=SimpleNamespace(root_turn_id="", run_id=""),
        ),
        execution=object(), file_journal=journal, tool_call_id="two", allow_background_tasks=True,
        emit_output=None, is_cancelled=lambda: False, user_message_waiting=lambda: False, access_scope=None,
    )
    assert execute_command("make", runtime=runtime).ok
    assert ran == [1]
    assert (journal.directory / "journal.json").read_text() == "{cut"
    with pytest.raises(ChangeJournalError, match="damaged"):
        journal.rewind_plan({"one"}, set())
