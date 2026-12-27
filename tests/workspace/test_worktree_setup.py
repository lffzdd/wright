"""A new worktree: where it starts, the ignored files it gets and the commands that run first."""

import argparse
import json
import subprocess
import sys
import time

import pytest

from tests.test_session_switching import model as model_fixture
from tests.test_worktrees import _git, _repo
from wright.application.composition.stores import project_worktrees, worktree_setup
from wright.application.session.directory import SessionDirectory, SessionDirectoryError
from wright.application.workspace.timeline import project_timeline
from wright.common.errors import error_display
from wright.domain.model.session.moved import SESSION_MOVED_SOURCE
from wright.domain.model.session.user_command import USER_COMMAND_SOURCE
from wright.domain.model.workspace.worktree import WorktreeError
from wright.infrastructure.workspace.worktree_files import included_files
from wright.interfaces.cli.worktrees import run_worktrees_command
from wright.interfaces.commands import waiting_text
from wright.interfaces.interaction import InteractionHub

model = model_fixture


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    root = _repo(tmp_path)
    (root / ".gitignore").write_text(".env*\n*.key\nnode_modules/\nsecrets/\n")
    _git(root, "add", ".")
    _git(root, "commit", "-m", "ignore")
    return root


def put(root, name, text="x"):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


# where it starts


def test_it_starts_from_the_branch_that_was_chosen(root):
    main = _git(root, "branch", "--show-current")
    first = _git(root, "rev-parse", "HEAD")
    _git(root, "checkout", "-q", "-b", "release")
    put(root, "tracked.txt", "release\n")
    _git(root, "commit", "-qam", "release")
    _git(root, "checkout", "-q", main)
    worktrees = project_worktrees(root)

    chosen = worktrees.create("one", "release")
    plain = worktrees.create("two")

    assert (chosen.execution_root / "tracked.txt").read_text() == "release\n"
    assert (chosen.base_branch, plain.base_branch, plain.base_commit) == ("release", main, first)
    assert worktrees.inspect(chosen)["new_commits"] == 0
    names = [item["name"] for item in worktrees.branches()]
    assert names[0] == main and "release" in names


def test_a_remote_branch_can_be_chosen_and_an_unknown_one_creates_nothing(root, tmp_path):
    subprocess.run(["git", "clone", "-q", str(root), str(tmp_path / "copy")], check=True)
    copy = tmp_path / "copy"
    main = _git(copy, "branch", "--show-current")
    worktrees = project_worktrees(copy)
    listed = {(item["name"], item["remote"]) for item in worktrees.branches()}
    assert listed == {(main, False), (f"origin/{main}", True)}
    assert worktrees.create("one", f"origin/{main}").base_branch == f"origin/{main}"
    for name in ("nothing", "--help", "HEAD~1"):
        with pytest.raises(WorktreeError):
            worktrees.create("two", name)
    assert _git(copy, "branch", "--list", "wright/two") == ""


# the files it gets


def test_only_ignored_files_that_are_named_are_copied(root):
    put(root, ".env", "KEY=1")
    put(root, ".env.local", "KEY=2")
    put(root, "server.key")
    put(root, "draft.txt")
    put(root, "node_modules/a/.env")
    put(root, "secrets/deep/token")
    put(root, ".worktreeinclude", "# for the server\n.env*\n!.env.local\ndraft.txt\ntracked.txt\nsecrets/deep/\n")

    context = project_worktrees(root).create("one")

    made = context.execution_root
    assert (made / ".env").read_text() == "KEY=1"
    assert (made / "secrets/deep/token").is_file()
    assert included_files(root) == [".env", "secrets/deep/token"]
    assert not [name for name in (".env.local", "server.key", "draft.txt", "node_modules") if (made / name).exists()]


def test_nothing_is_copied_without_the_file(root):
    put(root, ".env")
    assert not (project_worktrees(root).create("one").execution_root / ".env").exists()


def test_a_link_is_neither_copied_nor_followed(root, tmp_path):
    outside = put(tmp_path, "outside/file")
    (root / ".env").symlink_to(outside)
    put(root, "secrets/token", "mine")
    put(root, ".worktreeinclude", ".env\nsecrets/\n")
    # The branch has a link where the project has a folder.
    main = _git(root, "branch", "--show-current")
    _git(root, "checkout", "-q", "-b", "other")
    (root / ".gitignore").unlink()
    moved = (root / "secrets").rename(tmp_path / "aside")
    (root / "secrets").symlink_to(outside.parent)
    _git(root, "add", "secrets", ".gitignore")
    _git(root, "commit", "-qm", "link")
    _git(root, "checkout", "-q", main)
    moved.rename(root / "secrets")

    made = project_worktrees(root).create("one", "other").execution_root

    assert not (made / ".env").exists() and not (outside.parent / "token").exists()


# the commands


def commands(root, value, name=".wright/worktrees.json"):
    put(root, name, json.dumps(value))
    return worktree_setup(root)


def test_commands_wait_for_an_answer_that_holds_until_they_change(root):
    assert worktree_setup(root).status == "none"
    assert commands(root, {"setup-worktree": ["make one", "make two"]}).status == "unasked"
    worktree_setup(root).decide(True)
    assert worktree_setup(root).status == "approved"
    assert commands(root, {"setup-worktree": ["make three"]}).status == "unasked"
    worktree_setup(root).decide(False)
    assert worktree_setup(root).status == "rejected"


def test_the_script_of_a_cursor_project_is_asked_about_again_when_it_changes(root):
    put(root, ".cursor/setup.sh", "echo one")
    setup = commands(root, {"setup-worktree": "setup.sh"}, ".cursor/worktrees.json")
    assert setup.file == ".cursor/worktrees.json" and setup.commands[0].rstrip("'").endswith("setup.sh")
    setup.decide(True)
    put(root, ".cursor/setup.sh", "echo two")
    assert worktree_setup(root).status == "unasked"


def test_what_the_user_types_needs_no_second_answer(root):
    put(root, ".env")
    put(root, ".worktreeinclude", "# keep\n*.old\n")
    saved = worktree_setup(root).save([" npm ci ", ""], [".env"])
    assert (saved.status, saved.commands) == ("approved", ["npm ci"])
    assert (root / ".worktreeinclude").read_text() == "# keep\n.env\n"
    assert saved.view()["files"] == [".env"]
    assert saved.save([], []).status == "none"


def test_a_file_that_cannot_be_read_says_so(root):
    setup = commands(root, {"setup-worktree": 3})
    assert setup.status == "none" and "setup-worktree" in setup.view()["problem"]


# in a session


@pytest.fixture
def directory(root, model):
    made = SessionDirectory(root, base_args=argparse.Namespace(), capacity=4)
    yield made
    made.shutdown()


def ran(opened):
    records = opened.runtime.session_state.message_records
    return [str(item.message["content"]) for item in records if item.source == USER_COMMAND_SOURCE]


def until(true):
    deadline = time.monotonic() + 15
    while not true():
        assert time.monotonic() < deadline
        time.sleep(0.02)


def until_idle(opened):
    until(opened.service.is_evictable)


def notes(opened, count=1):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if len(found := ran(opened)) >= count:
            return found
        time.sleep(0.02)
    raise AssertionError("the commands did not run")


def test_a_session_runs_them_before_anything_else(directory, root):
    put(root, ".env", "KEY=1")
    variable = "$env:ROOT_WORKTREE_PATH" if sys.platform == "win32" else "$ROOT_WORKTREE_PATH"
    worktree_setup(root).save([f'cp "{variable}/.env" copied', "cat copied"], [])
    opened = directory.open(environment="worktree", interaction_broker=InteractionHub())
    [note] = notes(opened)
    assert "KEY=1" in note and (opened.execution_root / "copied").is_file()
    here = directory.open(environment="local", interaction_broker=InteractionHub())
    assert ran(here) == []


def test_a_failure_stops_the_rest_and_is_told(directory, root):
    worktree_setup(root).save(["echo broken >&2; exit 3", "touch later"], [])
    opened = directory.open(environment="worktree", interaction_broker=InteractionHub())
    [note] = notes(opened)
    assert "broken" in note and "3" in note
    assert not (opened.execution_root / "later").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="the shell there is PowerShell")
def test_a_comment_or_a_job_does_not_take_the_next_command_along(root):
    setup = worktree_setup(root).save(["echo one # first", "sleep 0 &", "echo two"], [])
    done = subprocess.run(["bash", "-c", setup.command], capture_output=True, text=True, check=True)
    assert done.stdout.split() == ["one", "two"]


def test_the_terminal_shows_them_and_takes_the_answer(root, monkeypatch, capsys):
    commands(root, {"setup-worktree": ["make ready"], "setup-worktree-windows": ["make ready"]})
    monkeypatch.chdir(root)
    assert run_worktrees_command([]) == 0 and "wright worktrees trust" in capsys.readouterr().out
    assert run_worktrees_command(["trust"]) == 0 and "make ready" in capsys.readouterr().out
    assert worktree_setup(root).status == "approved"


def test_unanswered_commands_do_not_run(directory, root):
    commands(root, {"setup-worktree": ["touch ran"]})
    opened = directory.open(environment="worktree", interaction_broker=InteractionHub())
    time.sleep(0.3)
    assert ran(opened) == [] and not (opened.execution_root / "ran").exists()
    assert "touch ran" in waiting_text(opened.service)


def test_a_session_moves_and_goes_on(directory, root):
    opened = directory.open(environment="local", interaction_broker=InteractionHub())
    session_id = opened.session_id
    opened.service.run_user_command("echo hello > new.txt")
    notes(opened)
    worktree_setup(root).save(["touch prepared"], [])
    until_idle(opened)

    directory.move(session_id, "worktree")
    moved = directory.open(resume=session_id, interaction_broker=InteractionHub())
    notes(moved, 2)
    until_idle(moved)

    assert moved.execution_root == directory.worktrees.path_of(session_id)
    assert (moved.execution_root / "new.txt").is_file() and (moved.execution_root / "prepared").is_file()
    assert not (root / "new.txt").exists()
    [note] = [item for item in moved.runtime.session_state.message_records if item.source == SESSION_MOVED_SOURCE]
    assert str(moved.execution_root) in note.message["content"]
    [shown] = [item for item in project_timeline(moved.runtime.session_state) if item["kind"] == "moved"]
    assert (shown["environment"], shown["branch"]) == ("worktree", f"wright/{session_id}")

    directory.move(session_id, "local")
    back = directory.open(resume=session_id, interaction_broker=InteractionHub())
    assert back.execution_root == root and (root / "new.txt").is_file()
    assert _git(root, "branch", "--show-current") == f"wright/{session_id}"
    assert len(ran(back)) == 2  # made ready once

    # A copy does not take the branch along, and archiving removes what was left behind.
    assert directory.checkpoints.load(directory.fork(session_id)).branch_name is None
    left = directory.worktrees.path_of(session_id)
    assert left.is_dir()
    (root / "new.txt").unlink()
    directory.archive(session_id)
    assert not left.exists() and _git(root, "branch", "--list", f"wright/{session_id}")


def test_a_refused_move_leaves_the_session_open(directory, root):
    opened = directory.open(environment="worktree", interaction_broker=InteractionHub())
    put(root, "tracked.txt", "mine")
    with pytest.raises(SessionDirectoryError) as caught:
        directory.move(opened.session_id, "local")
    assert error_display(caught.value)[0] == "error.move_dirty"
    assert directory.active(opened.session_id) is opened


def test_nobody_is_moved_from_under_running_work(directory, root):
    opened = directory.open(environment="local", interaction_broker=InteractionHub())
    other = directory.open(environment="local", interaction_broker=InteractionHub())
    lease = directory.coordinator.acquire(root, kind="turn", holder_id="x", session_id=other.session_id, label="session x")
    with pytest.raises(SessionDirectoryError) as caught:
        directory.move(opened.session_id, "worktree")
    lease.release()
    assert caught.value.display_code == "error.move_in_use"
    opened.service.run_user_command("sleep 5")
    until(lambda: not opened.service.is_evictable())
    with pytest.raises(SessionDirectoryError) as caught:
        directory.move(opened.session_id, "worktree")
    assert caught.value.display_code == "error.move_busy"
    opened.service.stop_current()


def test_the_branch_it_came_from_is_saved(directory, root):
    _git(root, "branch", "release")
    opened = directory.open(environment="worktree", branch="release", interaction_broker=InteractionHub())
    assert opened.runtime.session_state.base_branch == "release"
    session_id = opened.session_id
    directory.close(session_id)
    assert directory.checkpoints.load(session_id).base_branch == "release"
