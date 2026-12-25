"""A project's servers run in that project, wherever Wright was started; the user's own stay where they were."""

import asyncio
import json
import os
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.mcp_servers.helpers import SERVER, call, rows, running, until
from wright.application.composition import doctor
from wright.application.composition import settings as composition_settings
from wright.core.paths import project_mcp_config_path, user_mcp_config_path
from wright.infrastructure.tools import mcp_stdio
from wright.infrastructure.tools.mcp_client import load_mcp_configs


def _write(path, **servers):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
    return path


def _project(tmp_path, name="project", command=sys.executable):
    root = tmp_path / name
    (root / "tools").mkdir(parents=True)
    shutil.copy(SERVER, root / "tools" / "server.py")
    _write(project_mcp_config_path(root), s={"command": command, "args": ["./tools/server.py", "--tools", "cwd,crash"]})
    return root.resolve()


def _cwd(manager, server="s"):
    return Path(call(manager, f"{server}__cwd").data["content"]).resolve()


def test_each_project_entry_starts_in_its_own_project_also_after_a_reconnect(tmp_path):
    for root in (_project(tmp_path, "one"), _project(tmp_path, "two")):
        with running(*load_mcp_configs([user_mcp_config_path(), project_mcp_config_path(root)])) as manager:
            assert rows(manager)["s"]["error"] is None
            assert _cwd(manager) == root
            call(manager, "s__crash")
            assert until(lambda manager=manager: rows(manager)["s"]["status"] == "disconnected")
            assert _cwd(manager) == root


def test_a_user_entry_starts_where_wright_was_started(tmp_path):
    path = _write(user_mcp_config_path(), s={"command": sys.executable, "args": [str(SERVER), "--tools", "cwd"]})
    with running(*load_mcp_configs([path])) as manager:
        assert _cwd(manager) == Path.cwd().resolve()


def test_the_users_own_file_stays_a_user_file_when_the_home_folder_is_the_project(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / ".wright"))
    path = _write(user_mcp_config_path(), s={"command": "x"})
    assert path == project_mcp_config_path(tmp_path)
    assert load_mcp_configs([path, project_mcp_config_path(tmp_path)])[0].cwd is None


@pytest.mark.skipif(sys.platform == "win32", reason="Windows does not run scripts by their first line")
def test_a_relative_command_is_found_in_the_project(tmp_path):
    root = _project(tmp_path, command="./tools/run")
    script = root / "tools" / "run"
    script.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    script.chmod(0o755)
    with running(*load_mcp_configs([project_mcp_config_path(root)])) as manager:
        assert _cwd(manager) == root


def test_the_settings_check_and_the_doctor_look_in_the_same_place(tmp_path, monkeypatch):
    root = _project(tmp_path)
    monkeypatch.setenv("WRIGHT_TRUST_PROJECT_MCP", "1")
    assert composition_settings.check_mcp_connection(root, "project", "s", authenticate=False)["status"] == "connected"

    program = root / "tools" / ("run.exe" if os.name == "nt" else "run")
    program.write_text("")
    program.chmod(0o755)
    _write(project_mcp_config_path(root), here={"command": f"./tools/{program.name}"}, gone={"command": "./tools/none"})
    _write(user_mcp_config_path(), elsewhere={"command": f"./tools/{program.name}"})
    found = [detail.partition("mcpServers.")[2] for status, detail in doctor._mcp(root) if status == doctor.WARNING]
    assert found == [f"elsewhere: command not found: ./tools/{program.name}", "gone: command not found: ./tools/none"]


def test_a_project_folder_that_is_gone_is_named(tmp_path):
    root = _project(tmp_path)
    configs = load_mcp_configs([project_mcp_config_path(root)])
    shutil.rmtree(root)
    with running(*configs) as manager:
        assert str(root) in rows(manager)["s"]["error"] and "folder" in rows(manager)["s"]["error"]


def test_the_windows_start_uses_the_project_too(tmp_path, monkeypatch):
    """Windows looks a program up before it changes directory, so a relative one must be made absolute."""
    started = []

    async def create(command, cwd, **options):
        started.append((command[0], cwd))
        return SimpleNamespace(pid=1)

    monkeypatch.setattr(mcp_stdio, "anyio", SimpleNamespace(open_process=create))
    monkeypatch.setattr(mcp_stdio, "mcp_windows", SimpleNamespace(get_windows_executable_command=lambda command: command))
    monkeypatch.setattr(mcp_stdio, "windows_job", SimpleNamespace(CREATE_FLAGS=0, ProcessJob=lambda pid: None))
    for command in ("./tools/run.cmd", "npx"):
        asyncio.run(mcp_stdio._start_windows(command, [], {}, 2, tmp_path))
    asyncio.run(mcp_stdio._start_windows("./run.cmd", [], {}, 2, None))
    assert started == [(str(tmp_path / "tools" / "run.cmd"), tmp_path), ("npx", tmp_path), ("./run.cmd", None)]
