"""Wright processes that are killed or cannot store anything, and what is left afterwards."""

import errno
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.fake_model_server import PROTOCOLS, FakeModelServer, answer, failure
from wright import main as entry
from wright.application.agent.runner import Agent
from wright.infrastructure.lifecycle.trace_recorder import TraceRecorder

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="kills a process with a signal")


def _start(tmp_path: Path, server, protocol: str, *arguments: str) -> subprocess.Popen:
    home, workspace = tmp_path / "home", tmp_path / "workspace"
    home.mkdir(exist_ok=True)
    workspace.mkdir(exist_ok=True)
    (home / "providers.json").write_text(json.dumps(
        {"providers": {"local": {"name": "Local", "base_url": server.url, "protocol": protocol}}}
    ))
    kept = {key: value for key, value in os.environ.items()
            if not key.startswith("WRIGHT") and not key.endswith("_API_KEY")}
    return subprocess.Popen(
        [sys.executable, "-m", "wright.main", "--workspace", str(workspace), "--model", "local/m",
         "--output", "json", "--permission-mode", "bypass", *arguments],
        env={**kept, "WRIGHT_HOME": str(home), "LOCAL_API_KEY": "test-key", "WRIGHT_AUTO_TITLE": "0",
             "WRIGHT_MEMORY_ENABLED": "0", "NO_PROXY": "127.0.0.1"},
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )


def _until(condition, seconds=30):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.02)


def _results(protocol: str, body: dict) -> tuple[list[str], list[str]]:
    """The ids of the calls and of the results a request holds, in order."""
    if protocol == "responses":
        items = body["input"]
        return ([item["call_id"] for item in items if item.get("type") == "function_call"],
                [item["call_id"] for item in items if item.get("type") == "function_call_output"])
    if protocol == "messages":
        blocks = [block for message in body["messages"] if isinstance(message["content"], list)
                  for block in message["content"]]
        return ([block["id"] for block in blocks if block["type"] == "tool_use"],
                [block["tool_use_id"] for block in blocks if block["type"] == "tool_result"])
    return ([call["id"] for message in body["messages"] for call in message.get("tool_calls") or []],
            [message["tool_call_id"] for message in body["messages"] if message["role"] == "tool"])


@posix_only
@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_a_kill_during_a_command_can_be_resumed(protocol, tmp_path):
    ran = tmp_path / "workspace" / "ran"
    command = answer("Working. ", call=("shell", json.dumps({"command": "echo once >> ran; sleep 61"})), call_id="call_a")
    with FakeModelServer(protocol, [command, answer("resumed")]) as server:
        killed = _start(tmp_path, server, protocol, "--prompt", "go")
        try:
            _until(ran.exists)
        finally:
            killed.send_signal(signal.SIGKILL)
            killed.communicate()
        resumed = _start(tmp_path, server, protocol, "--continue", "--prompt", "continue")
        output, errors = resumed.communicate(timeout=60)

    assert json.loads(output)["answer"] == "resumed", errors
    request = server.requests[-1]
    assert _results(protocol, request) == (["call_a"], ["call_a"])
    assert "outcome is unknown" in json.dumps(request)
    assert ran.read_text() == "once\n"  # not run a second time


def test_a_script_sees_why_a_run_waits(tmp_path):
    with FakeModelServer("chat", [failure(503, "overloaded"), answer("done")]) as server:
        output, errors = _start(tmp_path, server, "chat", "--prompt", "go").communicate(timeout=60)
    assert json.loads(output)["answer"] == "done"
    assert "overloaded" in errors and "2" in errors  # the second of the attempts


def _full(*_args, **_kwargs):
    raise OSError(errno.ENOSPC, "No space left on device", "/home/.wright/sessions/.tmp123")


def test_a_full_disk_is_told_once_and_again_after_it_worked(monkeypatch):
    told, agent = [], Agent.__new__(Agent)
    agent.last_checkpoint_error = None
    agent.session_state = object()
    agent.ui = type("Ui", (), {"on_checkpoint_error": lambda _self, text: told.append(text)})()
    agent.checkpoint_store = type("Store", (), {"save": _full})()
    agent.checkpoint()
    agent.checkpoint()
    # The folder, not a temporary file whose name changes every time.
    assert told == [f"No space left on device ({os.path.dirname('/home/.wright/sessions/.tmp123')})"]
    agent.checkpoint_store = type("Store", (), {"save": lambda *_: None})()
    agent.checkpoint()
    agent.checkpoint_store = type("Store", (), {"save": _full})()
    agent.checkpoint()
    assert len(told) == 2


def test_a_trace_that_cannot_be_written_does_not_end_the_run(tmp_path, monkeypatch, caplog):
    recorder = TraceRecorder(tmp_path / "trace.jsonl")
    event = type("Event", (), {"to_dict": lambda _self: {"sequence": 1}})()
    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", _full)
        recorder.append(event)
        recorder.append(event)
    assert len(caplog.records) == 1
    recorder.append(event)
    assert recorder.last_sequence() == 1


@posix_only
@pytest.mark.skipif(getattr(os, "geteuid", lambda: 1)() == 0, reason="root may write anywhere")
def test_an_unwritable_home_is_explained(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    home.chmod(0o500)
    monkeypatch.setenv("WRIGHT_HOME", str(home))
    monkeypatch.setattr(sys, "argv", ["wright", "--interface-language", "zh-CN", "--prompt", "hi"])
    try:
        with pytest.raises(SystemExit) as stopped:
            entry.main()
    finally:
        home.chmod(0o700)
        monkeypatch.undo()
        from wright.interfaces.i18n import set_locale
        set_locale("en")
    assert str(home) in str(stopped.value.code)
    assert "WRIGHT_HOME" in str(stopped.value.code)
