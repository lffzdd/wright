"""Hooks of plugins that were written for Claude Code."""

import json
import shlex
import sys
import threading
import time
from pathlib import Path

import pytest

from tests.lifecycle.test_integration import ScriptLLM, _final
from tests.plugins.test_in_sessions import installed  # noqa: F401
from wright.application.composition.agent_factory import create_agent
from wright.application.composition.lifecycle_loader import load_lifecycle_manager
from wright.domain.model.claude_hooks import (
    ClaudeHook,
    command_subjects,
    read_claude_hooks,
)
from wright.domain.model.lifecycle import HookExecutionError
from wright.domain.model.session import Session
from wright.infrastructure.lifecycle.claude_protocol import (
    claude_call,
    read_answer,
    wright_arguments,
)
from wright.infrastructure.storage.plugins import PluginLibrary

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the scripts are written for sh")


def _script(code: str) -> str:
    return f"{shlex.quote(sys.executable)} -c {shlex.quote(code)}"


def _hook(event="PreToolUse", **fields):
    return ClaudeHook(event=event, command="x", **fields)


@pytest.fixture
def manager(installed, tmp_path, request):  # noqa: F811
    opened = []

    def load(events, session=None):
        installed(**{"hooks/hooks.json": {"hooks": events}})
        made = load_lifecycle_manager(
            tmp_path, "s", trace_dir=tmp_path / "traces", plugins=PluginLibrary(),
            session=session or Session.create("goal", tmp_path),
        )
        opened.append(made)
        return made

    yield load
    for made in opened:
        made.close()


def _entry(code, **fields):
    matcher = fields.pop("matcher", "")
    return [{"matcher": matcher, "hooks": [{"type": "command", "command": _script(code), **fields}]}]


def test_what_cannot_run_is_named_and_the_rest_is_read():
    hooks, left_out = read_claude_hooks({
        "PreToolUse": [{"matcher": "Bash", "hooks": [
            {"type": "command", "command": "a", "timeout": 5}, {"type": "prompt", "prompt": "is it fine?"},
        ]}],
        "Notification": [{"hooks": [{"type": "command", "command": "b"}]}],
        "Stop": [{"hooks": [{"type": "command", "command": "c", "if": "Bash(git *)"}]}],
        "UserPromptSubmit": [{"hooks": [{"type": "command", "command": "d"}]}],
    })
    assert [(hook.event, hook.timeout) for hook in hooks] == [("PreToolUse", 5.0), ("UserPromptSubmit", 30.0)]
    assert len(left_out) == 3 and any("prompt" in text for text in left_out) and any("Notification" in text for text in left_out)


@pytest.mark.parametrize(("matcher", "name", "covered"), [
    ("", "Bash", True), ("*", "Bash", True), ("Edit|Write", "Write", True), ("Edit, Write", "Write", True),
    ("Edit", "MultiEdit", False), ("mcp__.*", "mcp__a__b", True), ("Edit.*", "MultiEdit", True), ("bash", "Bash", False),
])
def test_matchers(matcher, name, covered):
    assert (_hook(matcher=matcher).matching_name([name]) is not None) is covered


@pytest.mark.parametrize(("rule", "command", "covered"), [
    ("Bash(git push *)", "cd x && git push origin", True), ("Bash(git push:*)", "git push", True),
    ("Bash(git push *)", "A=1 git push origin", True), ("Bash(git push *)", "git status", False),
    ("Bash", "ls", True), ("Edit(*)", "ls", False), ("???", "ls", True),
])
def test_the_if_rule_looks_into_a_command_line(rule, command, covered):
    assert _hook(condition=rule).condition_holds(["Bash"], command_subjects(command)) is covered


def test_a_push_is_seen_as_the_command_it_stands_for(tmp_path):
    call = claude_call("git_push", {"remote": "origin"}, tmp_path)
    assert call.names == ("Bash",) and call.arguments["command"] == "git push origin"
    assert _hook(condition="Bash(git push *)").condition_holds(call.names, call.subjects)
    with pytest.raises(HookExecutionError):
        wright_arguments("git_push", {}, call.arguments, {"command": "git push --force"})


def test_arguments_go_there_and_back(tmp_path):
    ours = {"file": "a.py", "old_text": "1", "new_text": "2"}
    call = claude_call("edit", ours, tmp_path)
    assert call.arguments == {"file_path": str(tmp_path / "a.py"), "old_string": "1", "new_string": "2"}
    assert wright_arguments("edit", ours, call.arguments, dict(call.arguments)) is None
    changed = wright_arguments("edit", ours, call.arguments, {**call.arguments, "new_string": "3"})
    assert changed == {"file": "a.py", "old_text": "1", "new_text": "3"}

    shell = {"command": "ls", "timeout": 5, "network": True}
    call = claude_call("shell", shell, tmp_path)
    assert call.arguments["timeout"] == 5000
    # What they do not know about stays as it was.
    assert wright_arguments("shell", shell, call.arguments, {"command": "ls -a", "timeout": 7000}) == {
        "command": "ls -a", "timeout": 7, "network": True,
    }

    cell = {"file": "a.ipynb", "cell_id": "c1", "new_source": "x"}
    call = claude_call("notebook_edit", cell, tmp_path)
    assert call.names == ("NotebookEdit",) and call.arguments["notebook_path"] == str(tmp_path / "a.ipynb")
    assert _hook(condition="NotebookEdit(*.ipynb)").condition_holds(call.names, call.subjects)

    several = {"file": "a.py", "edits": [{"old_text": "1", "new_text": "2"}, {"old_text": "3", "new_text": "eval(x)"}]}
    call = claude_call("edit", several, tmp_path)
    assert "eval(" in call.arguments["new_string"] and "MultiEdit" in call.names
    with pytest.raises(HookExecutionError):
        wright_arguments("edit", several, call.arguments, {**call.arguments, "new_string": "4"})


def test_what_an_answer_means():
    def answer(event="PreToolUse", code=0, out="", err="", **fields):
        text = out if isinstance(out, str) else json.dumps(out)
        return read_answer(_hook(event, **fields), code, text, err)

    assert answer(code=2, err="no").reason == "no" and answer(code=2, err="no").decision == "deny"
    assert answer("PostToolUse", 2, err="look again").additional_context == "look again"
    assert answer("SessionStart", out="hello").additional_context == "hello" and answer("PreToolUse", out="hello").additional_context == ""
    for value in ("allow", "ask"):
        said = answer(out={"hookSpecificOutput": {"permissionDecision": value, "permissionDecisionReason": "r"}})
        assert (said.permission, said.decision) == (value, "allow")
    assert answer(out={"decision": "block", "reason": "r"}).decision == "deny"
    assert answer("Stop", out={"decision": "block", "reason": "go on"}).reason == "go on"
    assert answer(out={"systemMessage": "careful"}).notice == "careful"
    ended = answer("PostToolUse", out={"continue": False, "stopReason": "enough"})
    assert ended.stop and ended.reason == "enough"
    assert answer("UserPromptSubmit", out={"continue": False}).decision == "deny"
    for broken in ({"code": 1, "err": "crash"}, {"out": "{not json"}):
        with pytest.raises(HookExecutionError):
            answer(**broken)
    # A script that is gone must not hold the agent forever.
    with pytest.raises(HookExecutionError):
        answer("Stop", 2, err="python3: can't open file 'x.py'")


def test_a_guard_gets_their_words_and_its_refusal_holds(manager, tmp_path):
    code = (
        "import json,os,sys; e=json.load(sys.stdin); print(e['tool_name'], e['tool_input']['command'], e['hook_event_name'],"
        " os.path.isfile(e['transcript_path']), os.environ['CLAUDE_PROJECT_DIR'], file=sys.stderr); sys.exit(2)"
    )
    loaded = manager({"PreToolUse": _entry(code, matcher="Bash")})
    decision = loaded.emit("pre_tool_use", {"tool_name": "shell", "arguments": {"command": "ls"}})
    assert decision.decision == "deny" and decision.reason == f"Bash ls PreToolUse True {tmp_path}"
    assert loaded.emit("pre_tool_use", {"tool_name": "read", "arguments": {"file": "a"}}).decision == "allow"


def test_a_broken_hook_only_blocks_when_it_says_so(manager):
    call = {"tool_name": "shell", "arguments": {"command": "ls"}}
    assert manager({"PreToolUse": _entry("raise SystemExit(1)")}).emit("pre_tool_use", call).decision == "allow"


def test_a_broken_hook_that_must_run_blocks(manager):
    call = {"tool_name": "shell", "arguments": {"command": "ls"}}
    assert manager({"PreToolUse": _entry("raise SystemExit(1)", onFailure="block")}).emit("pre_tool_use", call).decision == "deny"


def test_the_first_request_waits_for_what_a_session_starts_with(manager, tmp_path):
    session = Session.create("goal", tmp_path)
    loaded = manager({"SessionStart": _entry("import time; time.sleep(.3); print('use the skills')", matcher="startup|clear|compact")}, session)
    loaded.emit("session_start", {"resumed": False})
    agent = create_agent(ScriptLLM([_final("done")]), [], session, lifecycle=loaded)
    assert agent.run("do it") == "done"
    assert sum("use the skills" in str(message.get("content")) for message in session.messages) == 1
    # The matcher leaves out a session that goes on.
    loaded.emit("session_start", {"resumed": True})
    assert loaded.take_feedback().context == ""


def test_a_stop_hook_reads_the_conversation_and_sends_the_agent_on(manager, tmp_path):
    code = (
        "import json,sys; e=json.load(sys.stdin); lines=open(e['transcript_path']).read().splitlines();"
        " said=[l for l in lines if '\"role\":\"assistant\"' in l];"
        " print(json.dumps({} if e['stop_hook_active'] else {'decision':'block','reason':'after '+json.loads(said[-1])['message']['content'][0]['text']}))"
    )
    session = Session.create("goal", tmp_path)
    agent = create_agent(ScriptLLM([_final("first"), _final("second")]), [], session, lifecycle=manager({"Stop": _entry(code)}, session))
    assert agent.run("do it") == "second"
    assert any("after first" in str(message.get("content")) for message in session.messages)


def test_a_hook_in_the_background_wakes_the_agent(manager):
    loaded = manager({"PostToolUse": _entry("import sys; print('found a leak', file=sys.stderr); sys.exit(2)", asyncRewake=True)})
    woken = threading.Event()
    loaded.on_wake = woken.set
    result = loaded.emit("post_tool_use", {"tool_name": "write", "arguments": {"file": "a", "content": "b"}, "result": {}})
    assert result.additional_context == "" and woken.wait(10)
    assert loaded.take_feedback().context == "found a leak"


def test_a_hook_may_say_that_it_goes_on_in_the_background(manager):
    code = "import time; print('{\"async\": true, \"asyncTimeout\": 9000}', flush=True); time.sleep(1); print('{\"systemMessage\": \"ready\"}')"
    loaded = manager({"SessionStart": _entry(code)})
    told, ready = [], threading.Event()
    loaded.on_notice = lambda text: (told.append(text), ready.set())
    started = time.monotonic()
    loaded.emit("session_start", {"resumed": False})
    loaded.take_feedback()
    assert time.monotonic() - started < 0.9 and not told
    assert ready.wait(10) and told == ["release:SessionStart: ready"]


def test_a_program_the_hook_leaves_running_does_not_hold_it_up(manager):
    code = "import subprocess,sys; subprocess.Popen([sys.executable,'-c','import time; time.sleep(5)']); print('hello')"
    loaded = manager({"UserPromptSubmit": _entry(code)})
    started = time.monotonic()
    assert loaded.emit("user_prompt_submit", {"prompt": "x"}).additional_context == "hello"
    assert time.monotonic() - started < 4


def test_closing_stops_hooks_and_removes_the_transcript(manager, tmp_path, home):
    loaded = manager({"PostToolUse": _entry("import time; open('started','w').close(); time.sleep(60)", **{"async": True})})
    loaded.emit("post_tool_use", {"tool_name": "write", "arguments": {"file": "a", "content": "b"}, "result": {}})
    running = [thread for thread in threading.enumerate() if thread.name == "hook-release:PostToolUse"]
    deadline = threading.Event()
    while not Path(tmp_path / "started").exists():
        assert not deadline.wait(0.05)
    assert running and list((home / "cache" / "hook-transcripts").iterdir())
    loaded.close()
    running[0].join(10)
    assert not running[0].is_alive() and not list((home / "cache" / "hook-transcripts").iterdir())
