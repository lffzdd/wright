"""Subagents with a directory of their own: two change one file at once, and what comes back is merged or named."""

import json
import sys
import threading

import pytest

from tests.multiagent.test_go_on import Desk, RecordingLLM, words
from tests.multiagent.test_integration import _final, _tool
from tests.runtime_helpers import tool_runtime_for_session
from tests.test_worktrees import _git
from wright.application.agent import build_agent_tools
from wright.application.composition.stores import agent_worktrees, worktree_setup
from wright.application.execution.services import RuntimeServices
from wright.application.session.directory import SessionDirectory
from wright.application.workspace.journal import SessionChangeJournal
from wright.infrastructure.tools.file import (
    edit_file_tool,
    read_file_tool,
    write_file_tool,
)

LINES = "one\ntwo\nthree\nfour\nfive\nsix\nseven\n"


class Isolated(Desk):
    def __init__(self, root, llm, session=None):
        super().__init__(root, llm, session)
        self.session.authorization.set_modes(permission_mode="acceptEdits", interaction_mode="agent")
        self.session.project_root = root
        self.tools = {tool.name: tool for tool in build_agent_tools(
            llm, [read_file_tool, edit_file_tool, write_file_tool], render_subagents=False)}
        self.journal = SessionChangeJournal(self.session)

    def call(self, name, call_id="call_1", **arguments):
        runtime = tool_runtime_for_session(
            self.session, tool_name=name, tool_call_id=call_id, workspace_dir=self.tmp_path, cwd_provider=self.session.get_cwd,
            services=RuntimeServices(agent_background=self.background, agent_worktrees=agent_worktrees(self.tmp_path)),
        )
        runtime.file_journal = self.journal
        return self.tools[name].call(arguments, runtime)


class ByTask:
    """Answers each child from the script of its own task, so that children can run at the same time."""

    context_limit = 128_000

    def __init__(self, **scripts):
        self.scripts = {name: RecordingLLM(turns) for name, turns in scripts.items()}

    def __call__(self, messages, **kwargs):
        text = json.dumps([message.get("content") if isinstance(message, dict) else message.text for message in messages])
        yield from next(script for name, script in self.scripts.items() if f"task {name}" in text)(messages, **kwargs)


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    root = tmp_path / "project"
    root.mkdir()
    for arguments in (("init", "-q"), ("config", "user.email", "t@example.test"), ("config", "user.name", "T"),
                      ("config", "core.autocrlf", "false")):
        _git(root, *arguments)
    (root / "app.py").write_text(LINES, newline="")
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "start")
    return root


def change(old, new):
    return [_tool("read", file="app.py"), _tool("edit", file="app.py", old_text=old, new_text=new), _final(f"changed {old}")]


def spawn(desk, name, call_id):
    return desk.call("spawn_agent", call_id, task=f"task {name}", isolation="worktree")


def test_two_change_one_file_at_the_same_time(root):
    desk = Isolated(root, ByTask(first=change("one", "ONE"), second=change("seven", "SEVEN")))
    desk.session.begin_user_turn("go")
    results = {}
    threads = [threading.Thread(target=lambda name=name: results.update({name: spawn(desk, name, name)})) for name in ("first", "second")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)

    # Nothing has reached the project yet, and each has its own change only.
    assert (root / "app.py").read_text() == LINES
    first, second = (results[name].data for name in ("first", "second"))
    assert first["worktree"]["changed_files"] == ["app.py"] and first["worktree"]["path"] != second["worktree"]["path"]
    assert "merge_agent" in first["message"]

    for data in (first, second):
        merged = desk.call("merge_agent", f"merge-{data['agent_task_id']}", agent_task_id=data["agent_task_id"])
        assert merged.ok and merged.data["merged_files"] == ["app.py"] and merged.data["conflicts"] == []

    assert (root / "app.py").read_text() == LINES.replace("one", "ONE").replace("seven", "SEVEN")
    # They are changes of this session, and the worktrees are gone.
    assert [row["path"] for row in desk.journal.projection()["changes"]] == ["app.py"]
    assert _git(root, "worktree", "list").count("\n") == 0 and _git(root, "branch", "--list", "wright/*") == ""
    assert desk.call("merge_agent", agent_task_id=first["agent_task_id"]).data["merged_files"] == []
    desk.close()


def test_a_conflict_is_named_and_marked(root):
    desk = Isolated(root, ByTask(first=change("four", "FOUR"), second=change("four", "for")))
    desk.session.begin_user_turn("go")
    first, second = (spawn(desk, name, name).data["agent_task_id"] for name in ("first", "second"))
    desk.call("merge_agent", agent_task_id=first)

    result = desk.call("merge_agent", agent_task_id=second)

    assert result.ok and result.data["conflicts"] == [
        {"file": "app.py", "what": "changed here and by the agent", "conflict_markers": True}]
    assert "resolve each" in result.data["message"]
    text = (root / "app.py").read_text()
    assert "<<<<<<< main conversation\nFOUR\n=======\nfor\n>>>>>>> subagent" in text
    # Its own version can still be read.
    assert "for" in _git(root, "show", f"wright/{desk.session.session_id}-{second}:app.py")
    desk.close()


def test_one_that_changed_nothing_leaves_nothing_behind(root):
    desk = Isolated(root, ByTask(look=[_tool("read", file="app.py"), _final("seen")]))
    desk.session.begin_user_turn("go")
    data = spawn(desk, "look", "c").data
    assert "worktree" not in data and _git(root, "worktree", "list").count("\n") == 0
    assert "nothing to merge" in desk.call("merge_agent", agent_task_id=data["agent_task_id"]).data["message"]
    desk.close()


def test_it_goes_on_in_its_directory_and_after_a_merge_in_a_new_one(root):
    llm = ByTask(first=[*change("one", "ONE"), *change("two", "TWO"), *change("three", "THREE")])
    desk = Isolated(root, llm)
    desk.session.begin_user_turn("go")
    task_id = spawn(desk, "first", "c").data["agent_task_id"]
    before = desk.session.control_plane.get(task_id).worktree

    desk.call("spawn_agent", agent_task_id=task_id, task="also two", run_in_background=True)
    record = desk.ended()
    assert record.worktree == before
    desk.call("merge_agent", agent_task_id=task_id)
    assert (root / "app.py").read_text().startswith("ONE\nTWO\nthree\n")

    desk.call("spawn_agent", agent_task_id=task_id, task="also three", run_in_background=True)
    record = desk.ended()
    assert record.status == "completed" and record.changed_files == ["app.py"]
    assert any("new copy of the project" in text for text in words(llm.scripts["first"].requests[-1]))
    desk.call("merge_agent", agent_task_id=task_id)
    assert (root / "app.py").read_text().startswith("ONE\nTWO\nTHREE\n")
    desk.close()


@pytest.mark.skipif(sys.platform == "win32", reason="a POSIX command")
def test_the_projects_setup_runs_first_once_the_user_allowed_it(root):
    (root / ".wright").mkdir()
    (root / ".wright/worktrees.json").write_text(json.dumps({"setup-worktree": ["echo ready > app.py", "echo broken >&2; exit 3"]}))
    worktree_setup(root).decide(True)
    llm = ByTask(first=[_tool("read", file="app.py"), _final("seen")])
    desk = Isolated(root, llm)
    desk.session.begin_user_turn("go")
    spawn(desk, "first", "c")

    requests = llm.scripts["first"].requests
    assert any("failed" in text and "broken" in text for text in words(requests[0]))
    assert any("ready" in text for text in words(requests[1]))
    desk.close()


def test_without_git_it_says_what_to_do_instead(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    plain = tmp_path / "plain"
    plain.mkdir()
    desk = Isolated(plain, RecordingLLM([]))
    desk.session.begin_user_turn("go")
    result = desk.call("spawn_agent", task="t", isolation="worktree")
    assert not result.ok and "Git project" in result.err and desk.session.control_plane.tree() == []
    desk.close()


def test_deleting_the_conversation_gives_the_directories_back_and_keeps_the_work(root):
    desk = Isolated(root, ByTask(first=change("one", "ONE")))
    desk.session.begin_user_turn("go")
    task_id = spawn(desk, "first", "c").data["agent_task_id"]
    directory = SessionDirectory(root)
    directory.checkpoints.save(desk.session)
    desk.close()

    directory.delete(desk.session.session_id)

    assert _git(root, "worktree", "list").count("\n") == 0
    assert _git(root, "show", f"wright/{desk.session.session_id}-{task_id}:app.py").startswith("ONE")
