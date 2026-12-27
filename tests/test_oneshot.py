"""``wright --prompt``: one run without an interface, for scripts."""

import io
import json
import os
import re
import shlex
import signal
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.model_helpers import use_local_provider
from tests.responses import event, response
from tests.runtime_helpers import free_port, posix_only
from wright.application.composition import runtime as composition
from wright.application.memory.llm_util import SideQueryResult
from wright.application.session import goals
from wright.core import temp_files
from wright.core.local_ports import port_in_use
from wright.core.paths import user_permission_settings_path
from wright.domain.model.llm import UsageRecord
from wright.domain.model.llm.events import ContentDelta
from wright.domain.model.session import Session
from wright.domain.model.session.records import VerificationRecord
from wright.domain.model.settings import SETTING_SPECS
from wright.domain.prompt import SINGLE_RUN_INSTRUCTION
from wright.infrastructure.persistence.session.codec import _serialize_session
from wright.infrastructure.persistence.session.repository import FileSessionRepository
from wright.infrastructure.runtime.sandbox import sandbox_status
from wright.interfaces import oneshot
from wright.interfaces.cli.args import parse_cli_args
from wright.interfaces.i18n import set_locale
from wright.interfaces.oneshot import ProgressLines, run_once
from wright.interfaces.run_report import final_answers


class Model:
    """Plays its replies in order, whatever it is sent."""

    context_limit = 128_000
    model = "local/m"
    transport_name = "chat"
    fast_client = None

    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts = []

    def __call__(self, messages, **_kwargs):
        self.prompts.append([str(item.get("content")) for item in messages if item.get("role") == "user"])
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if callable(reply):
            reply = reply(messages)
        done = event(reply)
        if done.content:
            yield ContentDelta(done.content)
        yield done


class Quiet(Model):
    """Memory lookups and other side requests get an empty answer."""

    def __call__(self, messages, **_kwargs):
        yield event(response(content="{}"))


@pytest.fixture
def once(tmp_path, monkeypatch, capsys):
    for spec in SETTING_SPECS:
        for name in spec.env:
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("WRIGHT_AUTO_TITLE", "0")
    use_local_provider(monkeypatch, models=("m",))
    set_locale("en")
    workspace = tmp_path / "work"
    workspace.mkdir()

    def run(*argv, replies):
        model = Model(replies)
        monkeypatch.setattr(composition, "_create_llm_clients", lambda *_args, **_kwargs: (model, Quiet([])))
        monkeypatch.setattr(sys, "argv", ["wright", "--workspace", str(workspace), "--model", "local/m", *argv])
        code = run_once(parse_cli_args())
        out, err = capsys.readouterr()
        return code, out, err, model

    run.workspace = workspace
    return run


WRITE = {"name": "write", "arguments": {"file": "a.txt", "content": "hi\n"}}


def test_text_output_is_only_thefinal_answers(once):
    code, out, _err, model = once("-p", "say hi", replies=[response(content="hi there")])
    assert (code, out) == (0, "hi there\n")
    assert any("say hi" in text for text in model.prompts[0])


def test_the_agent_knows_that_the_run_ends_with_its_answer(once):
    systems = []

    def answer(messages):
        systems.append(messages[0]["content"])
        return response(content="hi there")

    once("-p", "say hi", replies=[answer])
    assert SINGLE_RUN_INSTRUCTION in systems[0]


@posix_only
def test_a_renamed_file_is_reported_once(once):
    (once.workspace / "old.txt").write_text("one\ntwo\n")
    move = {"name": "shell", "arguments": {"command": "mv old.txt new.txt; echo three > other.txt"}}
    _code, out, _err, _model = once(
        "-p", "rename it", "--output", "json", "--permission-mode", "bypass",
        replies=[response(calls=[move]), response(content="renamed")],
    )
    assert json.loads(out)["changes"] == [
        {"path": "new.txt", "additions": 0, "deletions": 0, "renamed_from": "old.txt"},
        {"path": "other.txt", "additions": 1, "deletions": 0},
    ]


def test_a_continued_session_reports_only_what_this_run_changed(once):
    def run(*options, replies):
        _code, out, _err, _model = once("-p", "go", "--output", "json", "--permission-mode", "acceptEdits", *options, replies=replies)
        return json.loads(out)

    first = run(replies=[response(calls=[WRITE]), response(content="written")])
    follow = ("--resume", first["session_id"])
    assert run(*follow, replies=[response(content="only an answer")])["changes"] == []
    more = {"name": "edit", "arguments": {"file": "a.txt", "old_text": "hi\n", "new_text": "hi\nyou\n"}}
    third = run(*follow, replies=[response(calls=[more]), response(content="edited")])
    assert third["changes"] == [{"path": "a.txt", "additions": 1, "deletions": 0}]


def test_json_output_describes_the_run_and_permitted_edits_happen(once):
    code, out, _err, _model = once(
        "-p", "write it", "--output", "json", "--permission-mode", "acceptEdits",
        replies=[response(calls=[WRITE]), response(content="written")],
    )
    result = json.loads(out)
    assert code == 0
    assert (result["status"], result["answer"], result["steps"], result["refused"]) == ("completed", "written", 2, [])
    assert [change["path"] for change in result["changes"]] == ["a.txt"]
    assert (once.workspace / "a.txt").read_text() == "hi\n"
    assert result["session_id"] and "total_tokens" in result["usage"]


@pytest.mark.usefixtures("asks_first")
def test_stream_json_reports_progress_and_ends_with_the_result(once):
    code, out, _err, _model = once(
        "-p", "write it", "--output", "stream-json",
        replies=[response(content="Writing the file.", calls=[WRITE]), response(content="could not write")],
    )
    lines = [json.loads(line) for line in out.splitlines()]
    assert code == 0
    assert [line["type"] for line in lines] == ["start", "message", "tool_start", "tool_end", "result"]
    start, message, planned, ended, result = lines
    assert start["session_id"] == result["session_id"]
    assert message["text"] == "Writing the file."
    assert (planned["tool"], planned["arguments"]) == ("write", WRITE["arguments"])
    assert (ended["id"], ended["ok"]) == (planned["id"], False) and ended["error"]
    assert result["answer"] == "could not write" and result["refused"]


def test_a_reader_that_goes_away_does_not_stop_the_run(monkeypatch):
    class Closed(io.StringIO):
        def write(self, _text):
            raise BrokenPipeError

    progress = ProgressLines()
    monkeypatch.setattr(sys, "stdout", Closed())
    progress.write("start")
    progress.write("message", text="more")


@pytest.mark.usefixtures("asks_first")
def test_what_needs_approval_is_refused_and_reported(once):
    code, out, err, _model = once(
        "-p", "write it", replies=[response(calls=[WRITE]), response(content="could not write")],
    )
    assert (code, out) == (0, "could not write\n")
    assert "write a.txt" in err and err.rstrip().endswith("--allow write")
    assert not (once.workspace / "a.txt").exists()


def test_a_goal_is_worked_on_until_the_check_agrees_and_the_result_says_how_it_ended(once, monkeypatch):
    verdicts = ["not_met", "met", "blocked"]
    monkeypatch.setattr(goals, "check", lambda *_: (verdicts.pop(0), "A key is needed.", SideQueryResult("{}", False, "", None, 0, "")))
    code, out, _err, _model = once("-p", "/goal both", "--output", "json", replies=[response(content="1"), response(content="2")])
    result = json.loads(out)
    assert (code, result["status"], result["answer"]) == (0, "completed", "1\n\n2")
    assert (result["goal"]["status"], result["goal"]["turns"]) == ("done", 2)

    code, out, err, _model = once("-p", "/goal publish it", replies=[response(content="Which key?")])
    assert (code, out) == (1, "Which key?\n") and "The goal needs you" in err and "A key is needed." in err


def test_a_goal_that_cannot_be_read_says_why(once):
    code, out, err, _model = once("-p", "/goal --turns", replies=[])
    assert (code, out) == (1, "") and "Usage: /goal" in err


def test_a_failed_run_exits_with_an_error(once):
    code, out, err, _model = once("-p", "go", replies=[RuntimeError("model is down")])
    assert (code, out) == (1, "")
    assert "model is down" in err


def test_the_prompt_can_come_from_standard_input(once, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO("from a pipe\n"))
    _code, out, _err, model = once("-p", "-", replies=[response(content="ok")])
    assert out == "ok\n"
    assert any("from a pipe" in text for text in model.prompts[0])


def test_a_saved_session_can_be_continued_with_its_own_counts(once):
    _code, first, _err, _model = once("-p", "one", "--output", "json", replies=[response(content="1")])
    session_id = json.loads(first)["session_id"]
    _code, second, _err, model = once(
        "-p", "two", "--output", "json", "--resume", session_id, replies=[response(content="2")],
    )
    result = json.loads(second)
    assert (result["session_id"], result["answer"], result["steps"]) == (session_id, "2", 1)
    assert any("one" in text for text in model.prompts[0])


def test_the_usage_includes_subagents_and_nothing_from_before(once, monkeypatch):
    totals = iter([UsageRecord(100, 10, 110), UsageRecord(400, 30, 430)])
    monkeypatch.setattr(Session, "session_usage", lambda _session: next(totals))
    _code, out, _err, _model = once("-p", "one", "--output", "json", replies=[response(content="1")])
    usage = json.loads(out)["usage"]
    assert (usage["prompt_tokens"], usage["completion_tokens"], usage["total_tokens"]) == (300, 20, 320)


@pytest.mark.parametrize("argv", [["--output", "json"], ["--max-steps", "3"], ["-p", "x", "--max-steps", "0"]])
def test_options_that_make_no_sense_are_rejected(monkeypatch, argv):
    monkeypatch.setattr(sys, "argv", ["wright", *argv])
    with pytest.raises(SystemExit) as caught:
        parse_cli_args()
    assert caught.value.code == 2


def test_a_remark_after_background_work_does_not_replace_thefinal_answers():
    turns = [SimpleNamespace(parsed=parsed, verification=None) for parsed in (
        {"final_answer": ""}, None, {"final_answer": "Fixed calc.py."}, {"final_answer": "The tests finished."},
    )]
    assert final_answers(turns) == "Fixed calc.py.\n\nThe tests finished."


@pytest.mark.parametrize(("later", "shown"), [
    ([None, "Fixed, all steps done."], "Before.\n\nFixed, all steps done."),
    ([None, ""], "Before.\n\nFixed."),  # the run ended without a better answer
])
def test_an_answer_sent_back_for_completion_is_shown_only_without_a_later_one(later, shown):
    def turn(answer, approved=True):
        return SimpleNamespace(parsed={"final_answer": answer}, verification=VerificationRecord(approved, []))

    assert final_answers([turn("Before."), turn("Fixed.", approved=False), *map(turn, later)]) == shown


def test_a_run_in_plan_mode_only_reads_and_the_next_one_can_act(once):
    code, out, _err, _model = once(
        "-p", "plan it", "--output", "json", "--permission-mode", "plan",
        replies=[response(calls=[WRITE]), response(content="the plan")],
    )
    first = json.loads(out)
    assert (code, first["answer"]) == (0, "the plan") and not (once.workspace / "a.txt").exists()
    again = {"name": "write", "arguments": {"file": "b.txt", "content": "hi\n"}}
    once(
        "-p", "go ahead", "--resume", first["session_id"], "--permission-mode", "acceptEdits",
        replies=[response(calls=[again]), response(content="done")],
    )
    assert (once.workspace / "b.txt").exists()


@pytest.mark.usefixtures("asks_first")
@pytest.mark.parametrize("mode", ["acceptEdits", "bypass"])
def test_the_permission_mode_is_never_saved_with_the_session(once, monkeypatch, mode):
    seen = []
    save = FileSessionRepository.save

    def spy(self, session, *args, **kwargs):
        result = save(self, session, *args, **kwargs)
        stored = _serialize_session(session)["session"]["authorization"]
        seen.append((stored["permission_mode"], stored["rules"]))
        return result

    monkeypatch.setattr(FileSessionRepository, "save", spy)
    _code, out, _err, _model = once(
        "-p", "write it", "--output", "json", "--permission-mode", mode,
        replies=[response(calls=[WRITE]), response(content="written")],
    )
    first = json.loads(out)
    assert (once.workspace / "a.txt").exists() and first["refused"] == []
    # Checked at every save: a crash during the run must not leave the mode behind either.
    assert seen and all(state == ("default", []) for state in seen)

    again = {"name": "write", "arguments": {"file": "b.txt", "content": "hi\n"}}
    _code, out, _err, _model = once(
        "-p", "and again", "--output", "json", "--resume", first["session_id"],
        replies=[response(calls=[again]), response(content="refused")],
    )
    assert [item["tool"] for item in json.loads(out)["refused"]] == ["write"]
    assert not (once.workspace / "b.txt").exists()


def test_the_folder_named_in_the_prompt_is_the_one_the_agent_may_write_to(once, tmp_path, monkeypatch):
    monkeypatch.setattr(temp_files, "_parent", lambda: tmp_path.resolve())

    def write_where_the_prompt_says(messages):
        folder = re.search(r"Temporary folder: (.+?) \(", messages[0]["content"]).group(1)
        return response(calls=[{"name": "write", "arguments": {"file": f"{folder}/note.txt", "content": "kept\n"}}])

    code, _out, err, _model = once("-p", "note it", "--permission-mode", "acceptEdits",
                                   replies=[write_where_the_prompt_says, response(content="done")])
    assert code == 0 and "Refused" not in err, err
    [folder] = (temp_files.temp_base() / "sessions").iterdir()
    assert (folder / "note.txt").read_text() == "kept\n"


def _shell(command):
    return {"name": "shell", "arguments": {"command": command}}


def test_rules_of_the_command_line_hold_for_this_run_only(once, tmp_path):
    ask_first = [_shell("rm -rf .git"), WRITE]
    code, out, _err, _model = once(
        "-p", "go", "--output", "json", "--allow", "write", "--allow", "shell(rm *)", "--deny", "edit",
        replies=[response(calls=ask_first), response(content="done")],
    )
    first = json.loads(out)
    # Naming ``rm`` answers the confirmation that Wright itself asks for.
    assert (code, first["refused"]) == (0, []) and (once.workspace / "a.txt").exists()
    told = []

    def answer(messages):
        told.extend(str(item.get("content")) for item in messages if item.get("role") == "tool")
        return response(content="refused")

    _code, out, _err, _model = once(
        "-p", "again", "--output", "json", "--resume", first["session_id"], "--allow", "write", "--deny", "write",
        replies=[response(calls=ask_first), answer],
    )
    assert [item["tool"] for item in json.loads(out)["refused"]] == ["shell"]
    assert any("Matched a deny rule" in text for text in told)
    assert any("say in your answer what you could not do" in text for text in told)
    assert not list(tmp_path.rglob("*-once.json"))


def test_an_added_folder_opens_files_but_confirms_no_command(once, tmp_path):
    other = tmp_path / "library"
    other.mkdir()
    write = {"name": "write", "arguments": {"file": str(other / "b.txt"), "content": "hi\n"}}
    _code, out, _err, _model = once(
        "-p", "go", "--output", "json", "--permission-mode", "acceptEdits", "--add-dir", str(other),
        replies=[response(calls=[write, _shell("rm -rf .git")]), response(content="done")],
    )
    assert (other / "b.txt").exists()
    assert [item["tool"] for item in json.loads(out)["refused"]] == ["shell"]


@pytest.mark.skipif(sys.platform == "win32", reason="PowerShell commands are not taken apart")
@pytest.mark.parametrize(("rules", "runs"), [(["shell(touch *)", "shell(rm *)"], True), (["shell(touch *)"], False)])
def test_every_program_of_a_longer_command_needs_a_rule(once, rules, runs):
    options = [part for rule in rules for part in ("--allow", rule)]
    _code, out, _err, _model = once(
        "-p", "go", "--output", "json", *options,
        replies=[response(calls=[_shell("touch b.txt && rm -rf .git")]), response(content="done")],
    )
    assert (json.loads(out)["refused"] == []) is runs
    assert (once.workspace / "b.txt").exists() is runs


def test_an_ask_rule_of_the_users_own_outlasts_the_command_line(once):
    path = user_permission_settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 2, "permissions": {"ask": ["shell(touch *)"]}}))
    _code, out, _err, _model = once(
        "-p", "go", "--output", "json", "--allow", "shell(touch *)",
        replies=[response(calls=[_shell("touch b.txt")]), response(content="refused")],
    )
    assert [item["tool"] for item in json.loads(out)["refused"]] == ["shell"]


@pytest.mark.parametrize(("option", "rule", "told"), [
    ("--allow", "Bash(npm test:*)", "did you mean shell(npm test *)?"),
    ("--deny", "Raed", "did you mean read?"),
    ("--allow", "edit(src/*)", "cannot be limited this way"),
])
def test_a_rule_that_would_do_nothing_stops_the_run(once, option, rule, told):
    with pytest.raises(SystemExit) as caught:
        once("-p", "go", option, rule, replies=[])
    assert told in str(caught.value) and rule in str(caught.value)


SCHEMA = {
    "type": "object", "properties": {"tests": {"type": "integer"}, "ok": {"type": "boolean"}},
    "required": ["tests", "ok"], "additionalProperties": False,
}


def _submit(**values):
    return response(calls=[{"name": "submit_result", "arguments": values}])


def test_a_result_of_the_asked_shape_is_all_that_is_printed(once, tmp_path):
    path = tmp_path / "schema.json"
    path.write_text(json.dumps(SCHEMA))
    code, out, _err, model = once("-p", "count", "--json-schema", str(path), replies=[
        response(content="There are three."),  # Sent back: the script gets no data from it.
        _submit(tests="three", ok=True),  # Refused: it does not fit.
        _submit(tests=3, ok=True),
        response(content="Done."),
    ])
    assert (code, json.loads(out)) == (0, {"tests": 3, "ok": True})
    assert any("submit_result" in text for text in model.prompts[1]) and model.replies == []


def test_the_report_holds_only_the_result_of_this_run(once):
    options = ("--output", "json", "--json-schema", json.dumps(SCHEMA))
    code, out, _err, _model = once("-p", "count", *options, replies=[_submit(tests=3, ok=True), response(content="Done.")])
    first = json.loads(out)
    assert (code, first["structured_output"], first["answer"]) == (0, {"tests": 3, "ok": True}, "Done.")
    code, out, _err, _model = once(
        "-p", "again", *options, "--resume", first["session_id"], replies=[response(content=f"no {n}") for n in range(3)],
    )
    second = json.loads(out)
    assert (code, second["status"], second["error_code"], second["structured_output"]) == (1, "failed", "error.result_missing", None)


@pytest.mark.parametrize(("schema", "told"), [
    ("no-such-file.json", "no-such-file.json"),
    ("{", "Expecting"),
    ('{"type": "array"}', '"type": "object"'),
    ('{"type": "object", "properties": {"a": {"type": "text"}}}', "'text' is not valid"),
    ('{"type": "object", "properties": {"a": {"$ref": "https://example.com/a.json"}}}', "another document"),
])
def test_a_schema_that_cannot_be_used_stops_the_run(once, schema, told):
    with pytest.raises(SystemExit) as caught:
        once("-p", "go", "--json-schema", schema, replies=[])
    assert told in str(caught.value)


@pytest.mark.parametrize("kept", [True, False])
def test_saved_tool_results_go_with_a_session_that_is_not_kept(once, kept):
    folders = []

    def reply(_messages):
        folder = max((temp_files.temp_base() / "sessions").iterdir(), key=lambda path: path.stat().st_mtime_ns)
        folders.append(folder)
        (folder / "mcp-result-x.txt").write_text("saved")
        (folder / "notes.txt").write_text("the model's own file")
        return response(content="done")

    code, *_ = once("-p", "hi", *(() if kept else ("--no-session-persistence",)), replies=[reply])
    assert code == 0
    assert (folders[0] / "mcp-result-x.txt").exists() is kept
    assert (folders[0] / "notes.txt").exists()


@pytest.mark.skipif(
    sys.platform == "win32" or not sandbox_status()["available"], reason="needs a sandbox that can serve ports",
)
def test_a_server_the_run_started_does_not_keep_it_open(once):
    port = free_port()
    # Not python3 from PATH: under `uv run` that is this checkout's .venv, which the sandbox hides.
    python = shlex.quote(str(Path(sys._base_executable).resolve()))
    serve = {"name": "shell", "arguments": {
        "command": f"{python} -m http.server --bind 127.0.0.1 {port}", "ports": [port],
    }}
    results = []

    def answer(messages):
        results.append(messages[-1]["content"])
        return response(content="It works.")

    started = time.monotonic()
    code, out, _err, _model = once(
        "-p", "check the page", "--permission-mode", "bypass",
        replies=[response(calls=[serve]), answer],
    )
    assert (code, out) == (0, "It works.\n") and time.monotonic() - started < 20
    assert f"http://localhost:{port}" in results[0], results[0]
    assert not port_in_use(port)


@posix_only
def test_a_server_whose_port_was_not_named_does_not_keep_the_run_open(once):
    port = free_port()
    python = shlex.quote(str(Path(sys._base_executable).resolve()))
    serve = {"name": "shell", "arguments": {
        "command": f"sleep 1; {python} -m http.server --bind 127.0.0.1 {port}; true", "run_in_background": True,
    }}
    started = time.monotonic()
    code, out, _err, _model = once(
        "-p", "start it", "--permission-mode", "bypass", "--output", "json",
        replies=[response(calls=[serve]), response(content="It runs.")],
    )
    result = json.loads(out)
    assert (code, result["answer"], result["unfinished"]) == (0, "It runs.", [])
    assert time.monotonic() - started < 20
    assert not port_in_use(port)


@posix_only
def test_a_command_that_never_ends_is_stopped_after_the_wait(once):
    watch = {"name": "shell", "arguments": {"command": "tail -f /dev/null", "run_in_background": True}}
    started = time.monotonic()
    code, out, err, _model = once(
        "-p", "watch", "--permission-mode", "bypass", "--background-wait", "1",
        replies=[response(calls=[watch]), response(content="Watching.")],
    )
    assert (code, out) == (0, "Watching.\n") and "tail -f /dev/null" in err
    assert time.monotonic() - started < 20


@posix_only
def test_files_written_by_a_command_that_was_stopped_at_the_end_are_reported(once):
    watch = {"name": "shell", "arguments": {
        "command": "sleep 1; echo built > out.txt; tail -f /dev/null", "run_in_background": True,
    }}
    code, out, _err, _model = once(
        "-p", "watch", "--permission-mode", "bypass", "--background-wait", "3", "--output", "json",
        replies=[response(calls=[watch]), response(content="Watching.")],
    )
    result = json.loads(out)
    assert code == 0 and len(result["unfinished"]) == 1
    assert [change["path"] for change in result["changes"]] == ["out.txt"]


@posix_only
def test_the_result_of_a_command_in_the_background_is_waited_for(once):
    build = {"name": "shell", "arguments": {"command": "sleep 2; echo built", "run_in_background": True}}
    code, out, _err, model = once(
        "-p", "build", "--permission-mode", "bypass", "--output", "json",
        replies=[response(calls=[build]), response(content="Started."), response(content="It is built.")],
    )
    result = json.loads(out)
    assert code == 0 and "It is built." in result["answer"] and result["unfinished"] == []
    assert not model.replies


def test_a_command_that_does_not_exist_is_not_sent_to_the_model(once):
    with pytest.raises(SystemExit, match="/no-such:skill"):
        once("-p", "/no-such:skill now", replies=[])


def test_a_file_and_the_prompt_reach_the_model_together(once, tmp_path):
    log = tmp_path / "server.log"
    log.write_text("ERROR disk full")
    code, _out, _err, model = once("-p", "--attach", str(log), "what failed?", replies=[response(content="the disk")])
    asked = next(text for text in model.prompts[0] if "what failed?" in text)
    assert code == 0 and "attached file server.log" in asked and "ERROR disk full" in asked


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
@pytest.mark.parametrize(("name", "code"), [("SIGTERM", 143), ("SIGHUP", 129), ("SIGINT", 130)])
def test_a_run_that_is_told_to_stop_still_reports(once, monkeypatch, name, code):
    number = getattr(signal, name)
    # A runner started in the background ignores SIGINT.
    before = signal.default_int_handler if name == "SIGINT" else signal.SIG_DFL
    outside = signal.signal(number, before)

    def stopped(*_args):
        os.kill(os.getpid(), number)
        time.sleep(5)
        raise AssertionError("the signal did not end the wait")

    monkeypatch.setattr(oneshot, "_wait", stopped)
    status, out, _err, _model = once("-p", "hello", "--output", "json", replies=[response(content="Hi")])
    assert status == code
    assert json.loads(out)["status"] == "cancelled"
    assert signal.signal(number, outside) == before


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_a_run_that_is_told_to_stop_while_it_opens_reports_too(once, monkeypatch):
    monkeypatch.setattr(oneshot.SessionDirectory, "open", lambda *_a, **_k: os.kill(os.getpid(), signal.SIGTERM) or time.sleep(5))
    status, out, _err, _model = once("-p", "hello", "--output", "json", replies=[])
    assert (status, json.loads(out)["status"]) == (143, "cancelled")


@pytest.mark.skipif(sys.platform == "win32", reason="PowerShell commands are not taken apart")
@pytest.mark.parametrize(("command", "rule"), [
    ("rm -rf .git", "shell(rm *)"),
    ("git tag v1", "shell(git tag *)"),
    ("rm -rf .git && touch b.txt", None),  # no single rule covers both programs
])
def test_a_refusal_names_the_rule_that_allows_it(once, command, rule):
    told = []

    def answer(messages):
        told.extend(str(item.get("content")) for item in messages if item.get("role") == "tool")
        return response(content="refused")

    run = ("-p", "go", "--output", "json", "--permission-mode", "default")
    _code, out, _err, _model = once(*run, replies=[response(calls=[_shell(command)]), answer])
    [refused] = json.loads(out)["refused"]
    assert refused.get("allow") == rule
    assert any(f"--allow '{rule}'" in text for text in told) is (rule is not None)
    if rule is not None:
        _code, out, _err, _model = once(*run, "--allow", rule, replies=[response(calls=[_shell(command)]), response(content="done")])
        assert json.loads(out)["refused"] == []


def test_no_rule_is_named_when_a_rule_of_the_users_own_asks(once):
    path = user_permission_settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 2, "permissions": {"ask": ["write"]}}))
    _code, out, _err, _model = once(
        "-p", "go", "--output", "json", replies=[response(calls=[WRITE]), response(content="refused")],
    )
    [refused] = json.loads(out)["refused"]
    assert "allow" not in refused


def test_a_plan_comes_with_the_command_that_carries_it_out(once):
    steps = {"name": "update_plan", "arguments": {"objective": "write it", "steps": [{"title": "Write a.txt", "status": "pending"}]}}
    # Models write short plans down in the answer alone.
    for replies in ([response(calls=[steps]), response(content="the plan")], [response(content="the plan")]):
        code, out, err, _model = once("-p", "write it", "--permission-mode", "plan", replies=replies)
        assert (code, out) == (0, "the plan\n")
        assert re.search(r"wright --workspace \S+ --resume \w+ --permission-mode acceptEdits -p 'Go ahead'", err)
    _code, _out, err, _model = once("-p", "hello", replies=[response(content="hi")])
    assert "--resume" not in err


def test_the_command_for_a_plan_names_the_workspace_it_was_made_in(once, tmp_path):
    other = tmp_path / "other project"
    other.mkdir()
    _code, _out, err, _model = once(
        "-p", "write it", "--permission-mode", "plan", "--workspace", str(other), replies=[response(content="the plan")],
    )
    assert f"wright --workspace '{other}' --resume " in err


@pytest.mark.parametrize("woken", [False, True])
def test_a_run_waits_for_a_follow_up_only_when_one_can_come(monkeypatch, woken):
    now = [0.0]
    monkeypatch.setattr(oneshot, "time", SimpleNamespace(monotonic=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s)))
    service = SimpleNamespace(is_finished=lambda: now[0] >= 1, waits_only_for_commands=lambda: False, may_be_woken=lambda: woken)
    assert oneshot._wait(service, 5) == []
    assert now[0] >= 1 + oneshot._SETTLE_SECONDS if woken else now[0] < 1.1
