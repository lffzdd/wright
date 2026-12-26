"""Sandbox denial hints explain failures without changing any authority."""

from __future__ import annotations

import os
from dataclasses import replace

import pytest

from wright.application.command import sandbox_denial
from wright.application.command.sandbox_denial import (
    describe_sandbox_denial,
    needs_outside_message,
    other_process_message,
    sandbox_denial_message,
)
from wright.domain.gateway.runtime_types import ExecutionPath
from wright.domain.policy.permission.types import InvocationGrant, InvocationIdentity


def grant(tmp_path, mode="sandbox"):
    root = ExecutionPath("local", str(tmp_path.resolve()))
    return InvocationGrant(InvocationIdentity("denial"), "local", root, frozenset({"shell"}),
                           shell_readable=(root,), shell_writable=(root,), execution_mode=mode)


@pytest.fixture
def closed(monkeypatch):
    """Commands see only the granted folders, as on Windows."""
    monkeypatch.setattr(sandbox_denial, "SHELL_READS_OPENLY", False)


@pytest.fixture
def home(tmp_path, monkeypatch):
    """Commands read the whole computer but the credentials, as on macOS and Linux."""
    monkeypatch.setattr(sandbox_denial, "SHELL_READS_OPENLY", True)
    monkeypatch.setenv("USERPROFILE" if os.name == "nt" else "HOME", str(tmp_path))
    for name in (".aws/credentials", ".npmrc", "other/.env", "other/readme", "work/readme"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text("x")
    return tmp_path.resolve()


@pytest.mark.skipif(os.name == "nt", reason="POSIX messages")
@pytest.mark.parametrize("message", ["Operation not permitted", "Permission denied", "No such file or directory"])
@pytest.mark.parametrize("name", [".aws/credentials", ".npmrc", "other/.env"])
def test_a_credential_is_named_and_only_it_is_offered(home, name, message):
    denial = describe_sandbox_denial(f"cat: {home / name}: {message}", grant(home / "work"))
    assert denial["credential"] and denial["grant_file"] == str(home / name)
    assert denial["grant_directory"] == denial["grant_write_directory"] == ""
    assert "allow reading this file" in sandbox_denial_message(denial)


@pytest.mark.skipif(os.name == "nt", reason="POSIX messages")
def test_ordinary_failures_beside_credentials_are_not_blamed_on_the_sandbox(home):
    for name in (".aws/missing", "other/readme", "other/missing"):
        assert describe_sandbox_denial(f"cat: {home / name}: No such file or directory", grant(home / "work")) is None
    opened = replace(grant(home / "work"), shell_files=(ExecutionPath("local", str(home / ".npmrc")),))
    assert describe_sandbox_denial(f"cat: {home / '.npmrc'}: Permission denied", opened) is None


@pytest.mark.skipif(os.name == "nt", reason="POSIX messages")
def test_a_refused_write_beside_the_project_offers_only_read_write(home):
    denial = describe_sandbox_denial(f"touch: {home / 'other/new'}: Operation not permitted", grant(home / "work"))
    assert not denial["credential"] and denial["grant_directory"] == denial["grant_file"] == ""
    assert denial["grant_write_directory"] == str(home / "other")
    assert "except credentials" in sandbox_denial_message(denial)


@pytest.mark.usefixtures("closed")
@pytest.mark.parametrize("line", [
    "ls: {path}: Operation not permitted",
    "PermissionError: [Errno 1] Operation not permitted: '{path}'",
])
def test_outside_path_suggests_its_directory(tmp_path, line):
    outside = tmp_path.parent / "outside-dir"
    outside.mkdir(exist_ok=True)
    denial = describe_sandbox_denial(line.format(path=outside), grant(tmp_path))
    assert denial["path"] == str(outside.resolve())
    assert denial["grant_directory"] == str(outside.resolve())
    assert denial["readable"] == [str(tmp_path.resolve())]
    assert "not by command approval" in sandbox_denial_message(denial)


@pytest.mark.usefixtures("closed")
def test_outside_file_suggests_parent_and_root_is_never_suggested(tmp_path):
    outside = tmp_path.parent / "outside-file"
    outside.write_text("x")
    denial = describe_sandbox_denial(f"cat: {outside}: Operation not permitted", grant(tmp_path))
    assert denial["grant_directory"] == str(tmp_path.parent.resolve())
    assert describe_sandbox_denial("ls: /: Operation not permitted", grant(tmp_path))["grant_directory"] == ""


def test_other_failures_are_not_blamed_on_the_sandbox(tmp_path):
    inside = tmp_path / "file"
    assert describe_sandbox_denial("Tests: 1 failed", grant(tmp_path)) is None
    assert describe_sandbox_denial(f"rm: {inside}: Operation not permitted", grant(tmp_path)) is None
    assert describe_sandbox_denial("ls: /x: Operation not permitted", grant(tmp_path, "host")) is None
    assert describe_sandbox_denial("ls: /x: Operation not permitted", None) is None


def test_unparsed_denial_still_explains_without_a_suggestion(tmp_path):
    denial = describe_sandbox_denial("Operation not permitted", grant(tmp_path))
    assert denial["path"] == denial["grant_directory"] == ""


@pytest.mark.usefixtures("closed")
def test_outside_path_also_offers_a_read_write_grant(tmp_path):
    outside = tmp_path.parent / "outside-write"
    outside.mkdir(exist_ok=True)
    denial = describe_sandbox_denial(f"touch: {outside / 'new'}: Operation not permitted", grant(tmp_path))
    assert denial["grant_directory"] == denial["grant_write_directory"] == str(outside.resolve())


def test_write_into_a_read_only_directory_offers_only_read_write(tmp_path):
    workspace = tmp_path / "work"
    workspace.mkdir()
    library = tmp_path / "library"
    library.mkdir()
    root = ExecutionPath("local", str(workspace.resolve()))
    extra = ExecutionPath("local", str(library.resolve()))
    read_only = InvocationGrant(InvocationIdentity("denial"), "local", root, frozenset({"shell"}),
                                shell_readable=(root, extra), shell_writable=(root,), execution_mode="sandbox")
    denial = describe_sandbox_denial(f"touch: {library / 'x'}: Read-only file system", read_only)
    assert denial["grant_directory"] == ""
    assert denial["grant_write_directory"] == str(library.resolve())


@pytest.mark.usefixtures("closed")
def test_write_grant_is_never_suggested_for_home_or_top_level(tmp_path, monkeypatch):
    monkeypatch.setenv("USERPROFILE" if os.name == "nt" else "HOME", str(tmp_path.parent))
    denial = describe_sandbox_denial(f"touch: {tmp_path.parent / 'x'}: Operation not permitted", grant(tmp_path))
    assert denial["grant_directory"] == str(tmp_path.parent.resolve())
    assert denial["grant_write_directory"] == ""
    assert describe_sandbox_denial("touch: /zz-missing: Operation not permitted", grant(tmp_path))["grant_write_directory"] == ""


@pytest.mark.skipif(os.name != "nt", reason="Windows paths and messages")
@pytest.mark.parametrize("line", [
    "Get-ChildItem: Access to the path '{path}' is denied.",
    "PermissionError: [Errno 13] Permission denied: {path!r}",
    "{path}: Access is denied",
])
def test_windows_messages_name_the_blocked_directory(tmp_path, line):
    outside = tmp_path.parent / "outside-windows"
    outside.mkdir(exist_ok=True)
    denial = describe_sandbox_denial(line.format(path=str(outside)), grant(tmp_path))
    assert denial["path"] == denial["grant_directory"] == str(outside.resolve())


@pytest.mark.parametrize("output", [
    "To get started with GitHub CLI, please run:  gh auth login",
    "npm error code ENEEDAUTH",
    "Unable to locate credentials. You can configure credentials by running \"aws configure\".",
    "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?",
    "git@github.com: Permission denied (publickey).",
])
def test_a_sign_in_that_seems_missing_is_looked_for_outside(tmp_path, output):
    assert "outside_sandbox=true" in needs_outside_message(output, grant(tmp_path))
    assert needs_outside_message(output, grant(tmp_path, "host")) == ""


def test_an_ordinary_failure_does_not_point_outside(tmp_path):
    assert needs_outside_message("Tests: 1 failed\nAssertionError: expected 200, got 401", grant(tmp_path)) == ""


def test_a_program_with_its_own_sandbox_is_not_a_blocked_path(tmp_path):
    output = "error: Invalid manifest\nsandbox-exec: sandbox_apply: Operation not permitted"
    assert describe_sandbox_denial(output, grant(tmp_path)) is None
    assert "--disable-sandbox" in needs_outside_message(output, grant(tmp_path))


@pytest.mark.parametrize("output", [
    "lsof: can't get PID byte count: Operation not permitted\nkill: usage: kill [-s sigspec] pid",
    "/bin/bash: line 1: kill: (4242) - Operation not permitted",
    "kill: kill 4242 failed: operation not permitted",
    "pkill: signalling pid 4242: Operation not permitted",
])
def test_reaching_for_another_commands_process_points_at_shell_kill(tmp_path, output):
    said = other_process_message(output, grant(tmp_path), [("cmd_1", "node\n server.js")])
    assert "shell_kill" in said and "cmd_1 (node server.js)" in said
    assert "shell_kill" not in other_process_message(output, grant(tmp_path), [])
    assert not other_process_message(output, grant(tmp_path, "host"), [])


@pytest.mark.parametrize(("command", "told"), [
    ("ps -Ao pid,command | grep '[n]ode'", True), ("pkill -f 'node server.js'", True), ("sleep 1 && lsof -ti tcp:3000", True),
    ("grep -r ps src", False), ("test -f lsof.txt", False), ("false", False),
])
def test_a_search_for_processes_that_finds_nothing_says_why(tmp_path, command, told):
    running = [("cmd_1", "node server.js")]
    assert ("shell_kill" in other_process_message("", grant(tmp_path), running, command)) is told
    assert not other_process_message("something else failed", grant(tmp_path), running, command)
    assert not other_process_message("", grant(tmp_path, "host"), running, command)


def test_a_blocked_file_is_not_taken_for_a_process(tmp_path):
    assert not other_process_message("cat: /x/kill: Operation not permitted", grant(tmp_path), [])
