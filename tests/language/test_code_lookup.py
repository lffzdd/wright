"""Questions about symbols: by name, about the project as it is on disk now, within what a call may read."""

import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from tests.language.test_edit_checks import FAKE, posix
from tests.runtime_helpers import tool_runtime_for_session
from wright.domain.gateway.runtime_types import (
    CodeAnswer,
    CodeLookupFailed,
    CodePlace,
    CodeQuery,
    ExecutionPath,
)
from wright.domain.model.session import Session
from wright.infrastructure.language import pool as pool_module
from wright.infrastructure.language.lookup import look_up
from wright.infrastructure.language.pool import LanguageServers, can_look_up
from wright.infrastructure.tools.file.code_lookup import look_up_code


class Project:
    def __init__(self, root, manner):
        self.root, self.started = root, []

        def start(_server, _command, project, _workspace):
            scratch = Path(tempfile.mkdtemp(dir=root.parent))
            self.started.append(subprocess.Popen(
                [sys.executable, str(FAKE), manner], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                cwd=project, start_new_session=True,
            ))
            return self.started[-1], scratch

        self.servers = LanguageServers(start)

    def write(self, name, text):
        (self.root / name).write_text(text)

    def ask(self, action, name, symbol="", line=None, **options):
        answer = self.servers.look_up(
            CodeQuery(action, ExecutionPath("local", str(self.root / name)), symbol, line), workspace=self.root,
            files=lambda folder, endings: (path for path in folder.iterdir() if path.suffix in endings), **options)
        return answer.text or sorted(f"{place.path.value.rpartition('/')[2]}:{place.line} {place.text}" for place in answer.places)


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(pool_module, "installed_command", lambda *_args: ["fake"])
    monkeypatch.setattr("wright.infrastructure.language.server._CHANGES_SETTLE", 0.05)
    root = tmp_path.resolve() / "project"
    root.mkdir()
    made = []

    def make(manner="pull"):
        made.append(Project(root, manner))
        made[-1].write("a.py", "def one\ndef two\nuse one\n")
        made[-1].write("b.py", "use one\n")
        return made[-1]

    yield make
    for item in made:
        item.servers.close()


@posix
def test_a_name_is_enough_to_ask(project):
    code = project()
    assert code.ask("references", "a.py", "one") == ["a.py:3 use one", "b.py:1 use one"]
    assert code.ask("references", "a.py", "two") == []
    assert code.ask("definition", "b.py", "one") == ["a.py:1 def one"]
    assert code.ask("definition", "a.py", "one", 3) == ["a.py:1 def one"]
    assert code.ask("describe", "b.py", "one") == "about one"
    assert code.ask("outline", "a.py") == ["a.py:1 def one", "a.py:2 def two"]
    assert code.ask("references", "a.py", "one", hidden=[code.root / "b.py"]) == ["a.py:3 use one"]
    assert len(code.started) == 1


@posix
def test_files_that_a_command_changed_count_at_once(project):
    code = project()
    assert len(code.ask("references", "a.py", "one")) == 2
    code.write("c.py", "use one\n")
    assert "c.py:1 use one" in code.ask("references", "a.py", "one")
    code.write("c.py", "\nuse one\n")
    assert "c.py:2 use one" in code.ask("references", "a.py", "one")
    (code.root / "c.py").unlink()
    code.write("a.py", "\ndef one\n")
    assert code.ask("references", "a.py", "one") == ["b.py:1 use one"]


@posix
def test_a_change_between_the_start_of_the_server_and_the_first_question_counts(project):
    code = project()
    code.servers.check_edit(code.root / "a.py", None, (code.root / "a.py").read_text(), workspace=code.root)
    code.write("late.py", "use two\n")
    assert code.ask("references", "a.py", "two") == ["late.py:1 use two"]


@posix
def test_the_answer_waits_until_the_project_is_read(project):
    assert project("reading").ask("references", "a.py", "one") == ["a.py:3 use one", "b.py:1 use one"]


@posix
def test_no_answer_comes_with_a_reason(project, monkeypatch):
    code = project()
    for arguments, reason in (
        (("definition", "a.py", "three"), "does not appear"),
        (("definition", "a.py", "one", 2), "It is on line 1, 3"),
        (("implementations", "a.py", "one"), "cannot answer implementations"),
        (("outline", "notes.txt"), "No language server for .txt"),
    ):
        with pytest.raises(CodeLookupFailed, match=reason):
            code.ask(*arguments)
    with pytest.raises(CodeLookupFailed, match="refused"):
        project("refusing").ask("outline", "a.py")
    with pytest.raises(CodeLookupFailed, match="does not run here"):
        project("refuse").ask("outline", "a.py")
    monkeypatch.setattr(pool_module, "_LOOKUP_LIMIT", 0.3)
    with pytest.raises(CodeLookupFailed, match="still reading"):
        project("mute").ask("outline", "a.py")


@posix
def test_a_server_that_refuses_one_question_goes_on(project):
    code = project("refusing")
    for _ in range(2):
        with pytest.raises(CodeLookupFailed):
            code.ask("outline", "a.py")
    assert len(code.started) == 1 and code.started[0].poll() is None


def _asked_at(outline, query, text="x = 1\n"):
    """Where the server is asked, given its outline."""
    asked = []

    def ask(method, params):
        if method.endswith("documentSymbol"):
            return outline
        asked.append((params["position"]["line"], params["position"]["character"]))
        return []

    answer = look_up(query, FAKE, text, ask=ask, abilities={"documentSymbolProvider": True, "referencesProvider": True})
    return asked, answer.note


def _symbol(name, line, kind=6, children=()):
    return {"name": name, "kind": kind, "selectionRange": {"start": {"line": line, "character": 4}}, "children": list(children)}


def test_a_method_is_found_by_its_class():
    def query(symbol):
        return CodeQuery("references", ExecutionPath("local", str(FAKE)), symbol)

    classes = [_symbol("A", 0, 5, [_symbol("run", 1)]), _symbol("B", 4, 5, [_symbol("run", 5)])]
    assert _asked_at(classes, query("B.run")) == ([(5, 4)], "")
    asked, note = _asked_at(classes, query("run"))
    assert asked == [(1, 4)] and "line 6" in note
    assert _asked_at([_symbol("(*T).Run", 3), _symbol("(*U).Run", 7)], query("U.Run"))[0] == [(7, 4)]
    assert _asked_at([_symbol("impl T", 2, 19, [_symbol("run", 3)])], query("T.run"))[0] == [(3, 4)]
    flat = [{"name": "run", "kind": 6, "containerName": "A", "location": {"range": {"start": {"line": 8, "character": 2}}}}]
    assert _asked_at(flat, query("A.run"))[0] == [(8, 2)]
    # Columns count UTF-16 units, and a name is not found inside another one.
    assert _asked_at([], query("x"), "xx = '😀'; x = 1\n")[0] == [(0, 11)]


@posix
def test_the_tool_is_offered_only_where_a_server_helps(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("")

    def files(folder, endings):
        return (path for path in folder.iterdir() if path.suffix in endings)

    monkeypatch.setattr(pool_module, "installed_command", lambda server, *_args: ["x"] if server.name == "python" else None)
    assert can_look_up(tmp_path, files)
    (tmp_path / "a.py").rename(tmp_path / "a.go")
    (tmp_path / "go.mod").write_text("")
    assert not can_look_up(tmp_path, files)


def test_the_tool_gives_no_code_of_files_the_call_may_not_read(tmp_path):
    inside, outside = tmp_path / "project", tmp_path / "library"
    for folder in (inside, outside):
        folder.mkdir()
        (folder / "a.py").write_text("secret = 1\n")

    def lookup(query, **options):
        assert options["workspace"] == inside.resolve()
        return CodeAnswer(tuple(
            CodePlace(ExecutionPath("local", str(folder.resolve() / "a.py")), 1, 1, text="secret = 1") for folder in (outside, inside)))

    runtime = tool_runtime_for_session(Session.create("root", inside), workspace_dir=inside)
    runtime.execution._backend._code_lookup = lookup
    matches = look_up_code("references", "a.py", "secret", runtime=runtime).data["matches"]
    assert {(match["path"], match["text"]) for match in matches} == {
        ("a.py", "secret = 1"), (str(outside.resolve() / "a.py"), "")}
    assert "symbol is needed" in look_up_code("references", "a.py", runtime=runtime).err
    assert "does not exist" in look_up_code("outline", "missing.py", runtime=runtime).err


def test_the_tool_finds_the_file_that_defines_a_name(tmp_path):
    asked = []

    def lookup(query, **_options):
        asked.append((query.path.value.rpartition("/")[2], query.symbol, query.line))
        return CodeAnswer(text="it")

    (tmp_path / "a.py").write_text("class Store:\n    def load(self): ...\n\ndef twice(): ...\n")
    (tmp_path / "b.py").write_text("from a import Store\nStore().load()\ndef twice(): ...\nclass Storage: ...\n")
    (tmp_path / "c.go").write_text("func (s *Server) Serve(x int) {}\n")
    runtime = tool_runtime_for_session(Session.create("root", tmp_path), workspace_dir=tmp_path)
    runtime.execution._backend._code_lookup = lookup

    def ask(symbol, **options):
        return look_up_code("describe", symbol=symbol, runtime=runtime, **options)

    assert ask("Store.load", file=".", line=7).data == {"description": "it"}
    assert ask("Serve").ok
    assert asked == [("a.py", "Store.load", None), ("c.go", "Serve", None)]
    assert "a.py:4, b.py:3. Pass the one" in ask("twice").err
    assert "No definition of nothing" in ask("nothing").err
    assert "needs a file" in look_up_code("outline", runtime=runtime).err
