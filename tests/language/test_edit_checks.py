"""An edit comes back with the errors it caused, and with nothing else."""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.runtime_helpers import tool_runtime_for_session
from wright.domain.gateway.runtime_types import CodeProblem
from wright.domain.model.plugin import PluginLanguageServer
from wright.domain.model.session import Session
from wright.infrastructure.language import pool as pool_module
from wright.infrastructure.language.catalog import (
    LANGUAGE_SERVERS,
    installed_command,
    project_of,
    server_of_plugin,
    servers_for,
)
from wright.infrastructure.language.pool import LanguageServers
from wright.infrastructure.tools.file.edit import edit_file
from wright.infrastructure.tools.file.read import read_file
from wright.infrastructure.tools.file.write import write_file
from wright.interfaces.rendering.diff import caused_errors_text

FAKE = Path(__file__).with_name("fake_server.py")
posix = pytest.mark.skipif(os.name == "nt", reason="language servers do not run on Windows yet")


class Checker:
    """Edits files of a project the way the tools do, with a fake server."""

    def __init__(self, root, manner):
        self.root, self.started, self.used = root, [], []

        def start(server, _command, project, _workspace):
            scratch = root.parent / f"scratch-{len(self.started)}"
            scratch.mkdir()
            process = subprocess.Popen(
                [sys.executable, str(FAKE), manner], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=(scratch / "stderr.log").open("w"), cwd=project, start_new_session=True,
            )
            self.started.append(process)
            self.used.append(server.name)
            return process, scratch

        self.servers = LanguageServers(start)

    def edit(self, name, text, **options):
        path = self.root / name
        before = path.read_text() if path.exists() else None
        path.write_text(text)
        found = self.servers.check_edit(path, before, text, workspace=self.root, **options)
        return [(place.name, problem.line, problem.message) for place, problem in found]


@pytest.fixture
def checker(tmp_path, monkeypatch):
    monkeypatch.setattr(pool_module, "installed_command", lambda *_args: ["fake"])
    root = tmp_path / "project"
    root.mkdir()
    made = []

    def make(manner):
        made.append(Checker(root, manner))
        return made[-1]

    yield make
    for item in made:
        item.servers.close()
        for process in item.started:
            process.wait(5)  # ended by the close above; a slow machine takes a moment to say so


@posix
@pytest.mark.parametrize("manner", ["push", "pull"])
def test_only_what_the_edit_broke_is_reported(checker, manner):
    check = checker(manner)
    (check.root / "a.py").write_text("BAD old\nfine\n")
    assert check.edit("a.py", "BAD old\nBAD new\nwarn\n") == [("a.py", 2, "BAD new")]
    assert check.edit("a.py", "\nBAD old\nBAD new\n") == []
    assert check.edit("a.py", "BAD old\nBAD old\n") == [("a.py", 2, "BAD old")]
    assert check.edit("a.py", "fine\n") == []
    assert check.edit("a.py", "BAD old\n") == [("a.py", 1, "BAD old")]
    assert len(check.started) == 1


@posix
@pytest.mark.parametrize("manner", ["push", "pull"])
def test_files_edited_before_are_watched_too(checker, manner):
    check = checker(manner)
    assert check.edit("a.py", "have name\n") == []
    assert check.edit("b.py", "need name\nneed other\n") == [("b.py", 2, "need other")]
    assert check.edit("a.py", "have new_name\n") == [("b.py", 1, "need name")]
    assert check.edit("a.py", "have name\n") == []
    assert check.edit("a.py", "BAD\n", hidden=[check.root / "b.py"]) == [("a.py", 1, "BAD")]


@posix
def test_changes_made_outside_wright_are_the_new_starting_point(checker):
    check = checker("pull")
    check.edit("a.py", "one\n")
    (check.root / "a.py").write_text("BAD by a person\n")
    assert check.edit("a.py", "BAD by a person\ntwo\n") == []


@posix
def test_a_server_without_an_answer_only_costs_the_limit(checker, monkeypatch):
    monkeypatch.setattr(pool_module, "_FIRST_LIMIT", 0.6)
    monkeypatch.setattr(pool_module, "_LIMIT", 0.3)
    check = checker("silent")
    started = time.monotonic()
    assert check.edit("a.py", "BAD\n") == []
    assert check.edit("a.py", "BAD\n", cancelled=lambda: True) == []
    assert time.monotonic() - started < 3


@posix
@pytest.mark.parametrize("manner", ["crash", "refuse"])
def test_a_server_that_ends_is_not_started_for_every_edit(checker, manner):
    check = checker(manner)
    assert [check.edit("a.py", f"BAD {number}\n") for number in range(3)] == [[], [], []]
    assert len(check.started) == 1


@posix
def test_closing_waits_for_a_server_that_is_still_being_stopped(checker):
    check = checker("linger")
    assert check.edit("a.py", "BAD\n") == []
    check.servers.close()
    assert check.started[0].poll() is not None


@posix
def test_idle_and_surplus_servers_end(checker, monkeypatch):
    monkeypatch.setattr(pool_module, "_MAX_RUNNING", 1)
    check = checker("pull")
    for name in ("one", "two"):
        (check.root / name).mkdir()
        (check.root / name / "pyproject.toml").write_text("")
        check.edit(f"{name}/a.py", "x\n")
    assert check.started[0].wait(5) is not None
    assert check.started[1].poll() is None
    monkeypatch.setattr(pool_module, "_IDLE_SECONDS", -1)
    check.servers._sweep()
    assert check.started[1].poll() is not None


def test_which_server_and_project_a_file_belongs_to(tmp_path):
    (tmp_path / "app" / "src").mkdir(parents=True)
    (tmp_path / "app" / "tsconfig.json").write_text("{}")
    script, rust = servers_for(Path("x.TSX"))[0], servers_for(Path("x.rs"))[0]
    assert project_of(script, tmp_path / "app/src/a.ts", tmp_path) == tmp_path / "app"
    assert project_of(script, tmp_path / "a.ts", tmp_path) == tmp_path
    assert project_of(rust, tmp_path / "a.rs", tmp_path) is None
    assert servers_for(Path("notes.md")) == []
    endings = [ending for server in LANGUAGE_SERVERS for ending in server.languages]
    assert len(endings) == len(set(endings))


@posix
def test_the_projects_own_server_comes_first(tmp_path, monkeypatch):
    def program(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n")
        path.chmod(0o755)
        return path

    [python] = servers_for(Path("a.py"))
    everywhere = program(tmp_path / "bin" / "pyright-langserver")
    monkeypatch.setenv("PATH", f"relative:{everywhere.parent}")
    root = tmp_path / "project"
    (root / "app").mkdir(parents=True)
    assert installed_command(python, root / "app", root) == [str(everywhere), "--stdio"]
    own = program(root / ".venv" / "bin" / "pyright-langserver")
    assert installed_command(python, root / "app", root) == [str(own), "--stdio"]


@posix
def test_a_part_rustup_only_stands_in_for_is_not_installed(tmp_path, monkeypatch):
    folder = tmp_path / "bin"
    folder.mkdir()
    (folder / "rustup").write_text("#!/bin/sh\n")
    (folder / "rustup").chmod(0o755)
    (folder / "rust-analyzer").symlink_to("rustup")
    monkeypatch.setenv("PATH", str(folder))
    monkeypatch.setenv("RUSTUP_HOME", str(tmp_path / "rustup"))
    [rust] = servers_for(Path("a.rs"))
    assert installed_command(rust, tmp_path, tmp_path) is None
    added = tmp_path / "rustup" / "toolchains" / "stable" / "bin"
    added.mkdir(parents=True)
    (added / "rust-analyzer").write_text("")
    assert installed_command(rust, tmp_path, tmp_path) == [str(folder / "rust-analyzer")]


@posix
@pytest.mark.parametrize(("version", "program"), [("7.1.2", "tsc"), ("5.9.3", "typescript-language-server")])
def test_typescript_is_its_own_server_from_version_7(tmp_path, monkeypatch, version, program):
    package = tmp_path / "node_modules" / "typescript"
    (package / "bin").mkdir(parents=True)
    (package / "package.json").write_text(f'{{"name": "typescript", "version": "{version}"}}')
    folder = tmp_path / "node_modules" / ".bin"
    folder.mkdir()
    for path in (package / "bin" / "tsc", folder / "typescript-language-server"):
        path.write_text("#!/bin/sh\n")
        path.chmod(0o755)
    (folder / "tsc").symlink_to(package / "bin" / "tsc")
    monkeypatch.setenv("PATH", "")
    assert Path(installed_command(servers_for(Path("a.ts"))[0], tmp_path, tmp_path)[0]).name == program


@posix
def test_a_plugin_adds_languages_and_goes_before_wrights_own(checker):
    check = checker("pull")
    swift = server_of_plugin("swift-lsp", PluginLanguageServer("sourcekit", "sourcekit-lsp", {".swift": "swift"}))
    assert check.edit("a.swift", "BAD\n") == []
    assert check.edit("a.swift", "BAD\nBAD x\n", of_plugins=[swift]) == [("a.swift", 2, "BAD x")]
    python = server_of_plugin("mine", PluginLanguageServer("py", "my-python", {".py": "python"}))
    check.edit("a.py", "x\n", of_plugins=[swift, python])
    assert check.used == ["swift-lsp:sourcekit", "mine:py"]
    # A changed plugin counts at the next edit.
    changed = server_of_plugin("mine", PluginLanguageServer("py", "my-python", {".py": "python"}, args=("-v",)))
    check.edit("a.py", "y\n", of_plugins=[changed])
    assert check.used[2:] == ["mine:py"] and check.started[1].wait(5) is not None


def test_a_plugin_for_a_known_program_keeps_what_wright_knows_about_it(tmp_path):
    server = server_of_plugin("pyright-lsp", PluginLanguageServer(
        "pyright", "pyright-langserver", {".py": "python", ".pyx": "cython"}, ("--stdio",),
        settings={"python": {"analysis": {"typeCheckingMode": "strict"}}},
    ))
    analysis = server.all_settings(tmp_path, tmp_path)["python"]["analysis"]
    assert analysis == {"diagnosticMode": "openFilesOnly", "typeCheckingMode": "strict"}
    assert (server.language_of(Path("a.pyi")), server.language_of(Path("a.pyx"))) == ("python", "cython")
    c = server_of_plugin("c", PluginLanguageServer("clangd", "clangd", {".C": "cpp"}))
    assert (c.language_of(Path("a.C")), c.language_of(Path("a.c"))) == ("cpp", "c")


def test_a_plugin_can_name_the_folder(tmp_path):
    (tmp_path / "app").mkdir()
    for folder, project in (("${CLAUDE_PROJECT_DIR}/app", tmp_path / "app"), ("app", tmp_path / "app"), ("/", None), ("gone", None)):
        server = server_of_plugin("x", PluginLanguageServer("x", "x", {".x": "x"}, folder=folder))
        assert project_of(server, tmp_path / "a.x", tmp_path) == project


@posix
def test_a_slow_start_holds_up_only_the_first_edit(checker, monkeypatch):
    monkeypatch.setattr(pool_module, "_FIRST_LIMIT", 0.3)
    monkeypatch.setattr(pool_module, "_STARTING_LIMIT", 0.1)
    check = checker("mute")
    started = time.monotonic()
    for number in range(3):
        assert check.edit("a.py", f"BAD {number}\n") == []
    assert time.monotonic() - started < 2 and len(check.started) == 1


def test_edit_and_write_tell_the_model(tmp_path):
    (tmp_path / "a.py").write_text("one\n")
    asked = []

    def checker(path, before, after, **options):
        asked.append((path.name, before, after, options["workspace"]))
        return [(tmp_path / "b.py", CodeProblem(number, 5, f"broken {number}", "rule")) for number in range(1, 13)]

    runtime = tool_runtime_for_session(Session.create("root", tmp_path), workspace_dir=tmp_path)
    runtime.execution._backend._edit_checker = checker
    read_file("a.py", runtime=runtime)
    data = edit_file("a.py", "one", "two", runtime=runtime).data
    assert data["new_errors"][0] == "b.py:1:5 broken 1 (rule)"
    assert (len(data["new_errors"]), data["more_new_errors"]) == (10, 2)
    assert "new_errors" in write_file("new.py", "x\n", runtime=runtime).data
    root = tmp_path.resolve()
    assert asked == [("a.py", "one\n", "two\n", root), ("new.py", None, "x\n", root)]
    shown = caused_errors_text(data)
    assert "broken 1 " in shown and "2 more" in shown
    assert caused_errors_text({"message": "File updated"}) == ""


def test_an_edit_does_not_depend_on_the_check(tmp_path):
    def checker(*_arguments, **_options):
        raise RuntimeError("boom")

    runtime = tool_runtime_for_session(Session.create("root", tmp_path), workspace_dir=tmp_path)
    runtime.execution._backend._edit_checker = checker
    result = write_file("a.py", "x\n", runtime=runtime)
    assert result.ok and "new_errors" not in result.data


@posix
@pytest.mark.native_sandbox
@pytest.mark.skipif(os.getenv("WRIGHT_SANDBOX_INTEGRATION") != "1", reason="starts a real sandbox")
def test_the_server_runs_confined(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    (root / "secret").write_text("")
    # It behaves like the fake one after trying what it must not do. The plugin is among Wright's own files.
    plugin = Path(os.environ["WRIGHT_HOME"]) / "plugins" / "content" / "own"
    plugin.mkdir(parents=True)
    server = plugin / "server.py"
    described = PluginLanguageServer("own", "own", {".py": "python"}, env={"MODE": "a 'b' $c"}, readable=(plugin,))
    server.write_text(
        "import os, pathlib, socket, sys\n"
        "sys.argv = ['server', 'pull']\n"
        f"here = pathlib.Path({str(root)!r})\n"
        "reached = [] if os.environ['MODE'] == \"a 'b' $c\" and os.environ['CLAUDE_PROJECT_DIR'] == str(here) else ['env']\n"
        "try:\n    (here / 'written').write_text('x'); reached.append('disk')\nexcept OSError:\n    pass\n"
        "try:\n    socket.create_connection(('1.1.1.1', 80), 2); reached.append('network')\nexcept OSError:\n    pass\n"
        f"try:\n    pathlib.Path({str(plugin)!r}, 'x').write_text('x'); reached.append('plugin')\nexcept OSError:\n    pass\n"
        f"source = pathlib.Path({str(FAKE)!r}).read_text()\n"
        "if reached:\n    source = source.replace('line.startswith(\"BAD\")', 'True')\n"
        "exec(source)\n"
    )
    monkeypatch.setattr(pool_module, "installed_command", lambda *_args: [sys.executable, str(server)])
    servers = LanguageServers()
    try:
        (root / "a.py").write_text("fine\nBAD\n")
        found = servers.check_edit(root / "a.py", None, "fine\nBAD\n", workspace=root, of_plugins=[server_of_plugin("own", described)])
        assert [problem.message for _, problem in found] == ["BAD"]
    finally:
        servers.close()
    assert not (root / "written").exists()
