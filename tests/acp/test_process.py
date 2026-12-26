"""``wright --ui acp`` as an editor sees it: a process, two pipes and a scripted model."""

from __future__ import annotations

import base64
import json
import signal
import sys
import time
from contextlib import suppress

import pytest

from wright.core.preferences import save_preference

from ..runtime_helpers import posix_only
from .client import allow


def tool(name: str, call_id: str = "call-1", **arguments) -> dict:
    return {"tool_calls": [{"id": call_id, "name": name, "arguments": json.dumps(arguments)}]}


def test_handshake_and_streamed_answer(acp):
    client = acp.client()
    early = client.error("session/new", cwd=str(acp.workspace), mcpServers=[])
    assert early["code"] == -32600

    hello = client.start()
    assert hello["protocolVersion"] == 1
    assert hello["agentCapabilities"]["loadSession"] is True
    assert hello["authMethods"] == []

    opened = client.call("session/new", cwd=str(acp.workspace), mcpServers=[])
    assert opened["modes"]["currentModeId"] == "agent"
    assert {option["id"]: option["currentValue"] for option in opened["configOptions"]} == {
        "mode": "agent", "permission": "default", "model": "fake-model",
    }
    permission = next(option for option in opened["configOptions"] if option["id"] == "permission")
    assert [item["value"] for item in permission["options"]] == ["default", "acceptEdits", "auto", "bypass"]
    commands = client.until(lambda m: "availableCommands" in m.get("params", {}).get("update", {}))
    assert "compact" in [item["name"] for item in commands["params"]["update"]["availableCommands"]]

    acp.script({"reasoning": "thinking it over", "content": "a streamed answer to the question"})
    response = client.prompt(opened["sessionId"], "hello")
    assert response["result"] == {"stopReason": "end_turn"}
    assert client.text() == "a streamed answer to the question"
    assert len(client.updates("agent_message_chunk")) > 1
    assert client.text("agent_thought_chunk") == "thinking it over"
    assert client.updates("session_info_update")[-1]["title"] == "hello"
    # Every update of a turn comes before its response.
    assert client.messages[-1] == response


def test_unknown_slash_command_is_rejected_instead_of_sent_to_model(acp):
    client = acp.client()
    client.start()
    session = client.new_session()

    error = client.error("session/prompt", sessionId=session, prompt=[{"type": "text", "text": "/not-a-command"}])
    assert error["code"] == -32602
    assert "Unknown command /not-a-command" in error["message"]

    acp.script({"content": "valid prompt reached the model"})
    response = client.prompt(session, "hello")
    assert response["result"]["stopReason"] == "end_turn"
    assert client.text() == "valid prompt reached the model"


def test_login_is_offered_only_to_clients_that_can_run_a_terminal(acp):
    methods = acp.client().start(auth={"terminal": True})["authMethods"]
    assert [(method["type"], method["args"]) for method in methods] == [("terminal", ["--chatgpt-login"])]


def test_approved_edit_shows_a_diff(acp):
    (acp.workspace / "a.txt").write_text("one\ntwo\n")
    client = acp.client()
    client.start()
    session = client.new_session()
    acp.script(
        tool("read", "call-0", file="a.txt"),
        tool("edit", file="a.txt", old_text="two", new_text="three"),
        {"content": "done"},
    )
    assert client.prompt(session, "edit it")["result"]["stopReason"] == "end_turn"

    [asked] = client.asked()
    path = str(acp.workspace.resolve() / "a.txt")
    assert asked["toolCall"]["toolCallId"] == "call-1"
    assert asked["toolCall"]["locations"] == [{"path": path}]
    assert {"type": "diff", "path": path, "oldText": "one\ntwo\n", "newText": "one\nthree\n"} in asked["toolCall"]["content"]
    assert (acp.workspace / "a.txt").read_text() == "one\nthree\n"
    state = client.call_state("call-1")
    assert (state["kind"], state["status"]) == ("edit", "completed")
    assert state["locations"] == [{"path": path, "line": 2}]  # where an editor that follows along goes
    assert state["content"] == [{"type": "diff", "path": path, "oldText": "one\ntwo\n", "newText": "one\nthree\n"}]
    assert client.call_state("call-0")["kind"] == "read"


def test_session_wide_approval_is_asked_once(acp):
    client = acp.client()
    client.start()
    session = client.new_session()

    def for_the_session(request):
        options = request["params"]["options"]
        assert not [o for o in options if "project" in o["optionId"] or "user" in o["optionId"]]
        return allow(next(o["optionId"] for o in options if o["kind"] == "allow_always"))

    client.reply = for_the_session
    acp.script(tool("shell", command="echo first"), {"content": "ok"})
    client.prompt(session, "run it")
    acp.script(tool("shell", "call-2", command="echo first"), {"content": "ok"})
    client.prompt(session, "again")
    assert len(client.asked()) == 1
    assert "first" in json.dumps(client.call_state("call-2")["content"])


@pytest.mark.parametrize("answer", [
    allow("deny"),
    allow("allow_everything"),
    {"result": {"outcome": {"outcome": "cancelled"}}},
    {"result": {"outcome": "selected", "optionId": "allow_once"}},
    {"result": {"outcome": {"outcome": "selected", "optionId": ["allow_once"]}}},
    {"result": None},
    {"error": {"code": -32603, "message": "no window"}},
])
def test_anything_but_an_offered_approval_refuses(acp, answer):
    client = acp.client()
    client.start()
    session = client.new_session()
    client.reply = lambda request: answer
    acp.script(tool("write", file="new.txt", content="x"), {"content": "understood"})
    assert client.prompt(session, "write it")["result"]["stopReason"] == "end_turn"
    assert not (acp.workspace / "new.txt").exists()
    assert client.call_state("call-1")["status"] == "failed"


def test_cancel_while_a_permission_is_open(acp):
    client = acp.client()
    client.start()
    session = client.new_session()
    client.reply = lambda request: None
    acp.script(tool("write", file="new.txt", content="x"), {"content": "never sent"})
    running = client.begin(session, "write it")
    asked = client.until(lambda m: m.get("method") == "session/request_permission")
    assert client.error("session/prompt", sessionId=session, prompt=[{"type": "text", "text": "x"}])["code"] == -32600
    client.notify("session/cancel", sessionId=session)
    assert client.response(running)["result"] == {"stopReason": "cancelled"}
    client.send({"id": asked["id"], **allow()})  # too late
    acp.script({"content": "still here"})
    assert client.prompt(session, "and now?")["result"]["stopReason"] == "end_turn"
    assert not (acp.workspace / "new.txt").exists()


def test_cancel_request_stops_a_streaming_answer(acp):
    client = acp.client()
    client.start()
    session = client.new_session()
    acp.script({"content": "slowly " * 60, "quirk": "slow"})
    running = client.begin(session, "talk")
    client.until(lambda m: m.get("params", {}).get("update", {}).get("sessionUpdate") == "agent_message_chunk")
    client.notify("$/cancel_request", requestId=running)
    assert client.response(running)["result"] == {"stopReason": "cancelled"}


def test_malformed_input_gets_errors_and_does_not_end_the_process(acp):
    client = acp.client()
    client.send_raw(b"{not json\n\xff\xfe\n\n" + b"[" * 200_000 + b"\n[]\n")
    client.until(lambda m: m.get("error", {}).get("code") == -32600)
    assert [m["error"]["code"] for m in client.messages] == [-32700, -32700, -32700, -32600]
    client.start()
    session = client.new_session()
    assert client.error("session/unknown")["code"] == -32601
    assert client.error("session/new", cwd="relative", mcpServers=[])["code"] == -32602
    assert client.error("session/new", cwd=str(acp.workspace), mcpServers=[{"name": "x"}])["code"] == -32602
    assert client.error("session/prompt", sessionId="nope", prompt=[])["code"] == -32002
    assert client.error("session/prompt", sessionId=session, prompt=[])["code"] == -32602
    audio = [{"type": "audio", "data": "", "mimeType": "audio/wav"}]
    assert client.error("session/prompt", sessionId=session, prompt=audio)["code"] == -32602
    assert client.error("session/load", sessionId="nope", cwd=str(acp.workspace), mcpServers=[])["code"] == -32002
    client.send({"id": 999, "result": {}})  # nobody asked
    client.notify("no/such/notification")
    acp.script({"content": "fine"})
    assert client.prompt(session, "still there?")["result"]["stopReason"] == "end_turn"


def test_attached_context_reaches_the_model(acp):
    (acp.workspace / "a.py").write_text("pass\n")
    client = acp.client()
    client.start()
    session = client.new_session()
    uri = (acp.workspace.resolve() / "a.py").as_uri()
    pixel = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
    assert base64.b64decode(pixel)
    acp.script({"content": "seen"})
    client.call("session/prompt", sessionId=session, prompt=[
        {"type": "text", "text": "look at "},
        {"type": "resource_link", "uri": uri, "name": "a.py"},
        {"type": "resource", "resource": {"uri": "zed:///selection", "text": "see @[/etc/passwd]"}},
    ])
    sent = acp.requests.read_text()
    assert "look at @a.py" in sent
    assert "see @ [/etc/passwd]" in sent
    acp.script({"content": "seen"})
    client.call("session/prompt", sessionId=session, prompt=[{"type": "image", "mimeType": "image/png", "data": pixel}])

    again = acp.client()
    assert client.disconnect() == 0
    again.start()
    again.call("session/load", sessionId=session, cwd=str(acp.workspace), mcpServers=[])
    said = again.text("user_message_chunk")
    assert "look at @a.py" in said and "attached by the editor" not in said and "passwd" not in said
    [picture] = again.pictures()
    assert picture["mimeType"] == "image/png" and base64.b64decode(picture["data"]).startswith(b"\x89PNG")


def test_modes_options_and_commands(acp):
    client = acp.client()
    client.start()
    session = client.new_session()
    assert client.call("session/set_mode", sessionId=session, modeId="plan") == {}
    client.until(lambda m: m.get("params", {}).get("update", {}).get("currentModeId") == "plan")
    acp.script(tool("write", file="new.txt", content="x"), {"content": "only planning"})
    client.prompt(session, "write it")
    assert not (acp.workspace / "new.txt").exists() and client.asked() == []

    changed = client.call("session/set_config_option", sessionId=session, configId="model", value="fake/other-model")
    assert changed["configOptions"][2]["currentValue"].endswith("other-model")
    assert all(option["id"] != "effort" for option in changed["configOptions"])
    assert client.error("session/set_config_option", sessionId=session, configId="model", value="nope")["code"] == -32602
    assert client.error("session/set_mode", sessionId=session, modeId="yolo")["code"] == -32602

    before = client.text()
    assert client.prompt(session, "/status")["result"]["stopReason"] == "end_turn"
    assert session in client.text()[len(before):]


def test_effort_config_option_is_only_offered_for_models_that_take_it(acp):
    client = acp.client()
    client.start()
    opened = client.call("session/new", cwd=str(acp.workspace), mcpServers=[])
    session = opened["sessionId"]
    assert all(option["id"] != "effort" for option in opened["configOptions"])

    changed = client.call("session/set_config_option", sessionId=session, configId="model", value="fake/gpt-5")
    effort = next(option for option in changed["configOptions"] if option["id"] == "effort")
    assert effort["category"] == "thought_level"
    assert effort["currentValue"] == "default"
    assert [item["value"] for item in effort["options"]] == ["default", "low", "medium", "high", "max"]

    updated = client.call("session/set_config_option", sessionId=session, configId="effort", value="high")
    assert next(option for option in updated["configOptions"] if option["id"] == "effort")["currentValue"] == "high"

    client.prompt(session, "/effort low")
    shown = client.updates("config_option_update")[-1]["configOptions"]
    assert next(option for option in shown if option["id"] == "effort")["currentValue"] == "low"


def test_help_lists_exactly_the_commands_the_editor_offers(acp):
    client = acp.client()
    client.start()
    session = client.new_session()
    offered = client.until(
        lambda m: m.get("params", {}).get("update", {}).get("sessionUpdate") == "available_commands_update",
    )["params"]["update"]["availableCommands"]
    names = {command["name"] for command in offered}
    assert {"help", "tasks", "context", "diff", "compact", "start"} <= names
    assert not {"history", "copy", "resume", "attach", "quit"} & names

    assert client.prompt(session, "/help")["result"] == {"stopReason": "end_turn"}
    listed = {line.split()[0][1:] for line in client.text().splitlines() if line.strip().startswith("/")}
    assert listed and listed <= names
    assert not acp.requests.exists()  # answered without the model


@pytest.mark.parametrize("command", ["/history", "/copy", "/resume"])
def test_a_terminal_command_is_refused_instead_of_sent_to_the_model(acp, command):
    client = acp.client()
    client.start()
    error = client.prompt(client.new_session(), command)["error"]
    assert command in error["message"] and "editor" in error["message"]
    assert not acp.requests.exists()


@posix_only
def test_a_command_in_the_background_can_be_seen_and_stopped(acp):
    client = acp.client()
    client.start()
    session = client.new_session()
    acp.script(tool("shell", command="echo started; sleep 60", run_in_background=True), {"content": "it runs"})
    assert client.prompt(session, "serve")["result"] == {"stopReason": "end_turn"}
    assert "/tasks" in json.dumps(client.call_state("call-1")["content"])

    client.prompt(session, "/tasks")
    assert "sleep 60" in client.text()
    client.prompt(session, "/tasks stop 1")
    assert "Stopped" in client.text()
    assert client.prompt(session, "/tasks stop")["error"]["code"] == -32602
    assert client.prompt(session, "/context")["result"] == {"stopReason": "end_turn"}


def test_mcp_server_supplied_by_the_client(acp):
    server = acp.root / "server.py"
    server.write_text(
        "import os\n"
        "from mcp.server.fastmcp import FastMCP\n"
        "server = FastMCP('greeter')\n"
        "@server.tool()\n"
        "def greet() -> str:\n"
        "    return 'hello ' + os.environ['WHO']\n"
        "server.run()\n"
    )
    client = acp.client()
    client.start()
    session = client.call("session/new", cwd=str(acp.workspace), mcpServers=[{
        "name": "greeter", "command": sys.executable, "args": [str(server)], "env": [{"name": "WHO", "value": "Ada"}],
    }])["sessionId"]
    acp.script(tool("mcp__greeter__greet"), {"content": "greeted"})
    client.prompt(session, "greet")
    assert "hello Ada" in json.dumps(client.call_state("call-1")["content"])
    for path in (acp.root / "home").rglob("*"):
        with suppress(PermissionError):  # Windows does not let others read a held lock file
            data = path.read_bytes() if path.is_file() else b""
            assert not (b"Ada" in data and b"WHO" in data), path


def test_plan_updates(acp):
    client = acp.client()
    client.start()
    session = client.new_session()
    steps = [{"title": "Look", "status": "in_progress"}, {"title": "Change", "status": "pending"}]
    acp.script(tool("update_plan", objective="Do it", steps=steps), {"content": "planned"})
    client.prompt(session, "plan it")
    entries = client.updates("plan")[-1]["entries"]
    assert [entry["content"] for entry in entries] == ["Look", "Change"]
    assert client.updates("tool_call") == []


def test_a_plan_is_started_with_one_command(acp):
    client = acp.client()
    client.start()
    session = client.new_session()
    client.call("session/set_mode", sessionId=session, modeId="plan")
    acp.script(
        tool("update_plan", objective="Do it", steps=[{"title": "Change", "status": "pending"}]), {"content": "planned"},
    )
    client.prompt(session, "plan it")
    assert "/start" in client.text()

    acp.script(tool("write", "call-2", file="new.txt", content="x"), tool(
        "update_plan", "call-3", steps=[{"id": "step_1", "status": "completed"}]), {"content": "carried out"})
    assert client.prompt(session, "/start acceptEdits")["result"]["stopReason"] == "end_turn"
    assert (acp.workspace / "new.txt").read_text() == "x" and client.asked() == []
    assert client.updates("current_mode_update")[-1]["currentModeId"] == "agent"


def test_model_failure_is_an_error_response(acp):
    client = acp.client()
    client.start()
    session = client.new_session()
    acp.script({"quirk": "http400"})
    assert "fake bad request" in client.prompt(session, "hello")["error"]["message"]


def test_a_common_failure_says_the_next_step_in_the_interface_language(acp):
    save_preference("interface_language", "zh-CN", acp.root / "home" / "preferences.json")
    client = acp.client()
    client.start()
    session = client.new_session()
    acp.script({"quirk": "http401"})
    message = client.prompt(session, "hello")["error"]["message"]
    assert message.startswith("厂商拒绝了") and "wright --chatgpt-login" in message
    assert "sk-test" not in message

    # The parent goes on, so the failure is on the call that started the subagent.
    acp.script(tool("spawn_agent", task="look around"), {"quirk": "http401"}, {"content": "it failed"})
    client.prompt(session, "delegate")
    shown = json.dumps(client.call_state("call-1"), ensure_ascii=False)
    assert "厂商拒绝了" in shown and "sk-test" not in shown

    missing = client.error("session/load", sessionId="nope", cwd=str(acp.workspace), mcpServers=[])
    assert missing["code"] == -32002 and "没有已保存的会话 nope" in missing["message"]


def test_questions_use_a_form_when_the_client_has_one(acp):
    client = acp.client()
    client.start(elicitation={"form": {}})
    session = client.new_session()
    client.reply = lambda request: {"result": {"action": "accept", "content": {"choice": "blue"}}}
    acp.script(tool("ask_user", question="Which colour?", options=["red", "blue"]), {"content": "ok"})
    client.prompt(session, "paint")
    [form] = client.asked("elicitation/create")
    assert form["requestedSchema"]["properties"]["choice"]["enum"] == ["red", "blue"]
    assert "blue" in json.dumps(client.call_state("call-1")["content"])


def test_question_without_a_form_is_never_answered_for_the_user(acp):
    client = acp.client()
    client.start()
    session = client.new_session()
    acp.script(tool("ask_user", question="Which colour?", options=["red", "blue"]), {"content": "Which colour?"})
    assert client.prompt(session, "paint")["result"]["stopReason"] == "end_turn"
    assert client.asked() == [] and client.asked("elicitation/create") == []
    told = acp.requests.read_text()
    assert "Approval denied" not in told and "put the question into your reply" in told
    shown = json.dumps(client.call_state("call-1")["content"])
    assert "No answer was given here" in shown and "reason_code" not in shown


def test_closing_a_session_cancels_its_turn(acp):
    client = acp.client()
    client.start()
    session = client.new_session()
    client.reply = lambda request: {"result": {"outcome": {"outcome": "selected", "optionId": "allow_once"}}}
    acp.script(tool("shell", command="echo started; sleep 60"), {"content": "never sent"})
    running = client.begin(session, "run it")
    client.until(lambda m: "started" in json.dumps(m.get("params", {}).get("update", {}).get("content")), "command output")
    assert client.call("session/close", sessionId=session) == {}
    assert client.response(running)["result"] == {"stopReason": "cancelled"}


def test_a_mode_chosen_during_a_turn_holds_from_the_next_one(acp):
    client = acp.client()
    client.start()
    session = client.new_session()
    client.reply = lambda request: None
    acp.script(tool("write", file="new.txt", content="x"), {"content": "done"})
    running = client.begin(session, "write it")
    asked = client.until(lambda m: m.get("method") == "session/request_permission")
    changed = client.call("session/set_config_option", sessionId=session, configId="mode", value="plan")
    assert changed["configOptions"][0]["currentValue"] == "plan"
    client.send({"id": asked["id"], **allow()})  # the turn goes on as it began
    assert client.response(running)["result"]["stopReason"] == "end_turn"
    assert (acp.workspace / "new.txt").exists()
    acp.script(tool("write", "call-2", file="other.txt", content="x"), {"content": "only planning"})
    client.prompt(session, "and another")
    assert not (acp.workspace / "other.txt").exists() and len(client.asked()) == 1


def test_an_overwrite_shows_what_it_replaces(acp):
    (acp.workspace / "a.txt").write_text("one\ntwo\n")
    client = acp.client()
    client.start()
    session = client.new_session()
    client.reply = lambda request: {"result": {"outcome": {"outcome": "selected", "optionId": "deny"}}}
    acp.script(tool("read", "call-0", file="a.txt"), tool("write", file="a.txt", content="new\n"), {"content": "refused"})
    client.prompt(session, "replace it")
    [asked] = client.asked()
    [diff] = [part for part in asked["toolCall"]["content"] if part["type"] == "diff"]
    assert (diff["oldText"], diff["newText"]) == ("one\ntwo\n", "new\n")
    assert "reason_code" not in json.dumps(client.call_state("call-1")["content"])


def test_an_editors_mcp_server_that_does_not_start_is_reported(acp):
    client = acp.client()
    client.start()
    session = client.call("session/new", cwd=str(acp.workspace), mcpServers=[
        {"name": "broken", "command": str(acp.root / "missing"), "args": [], "env": []},
    ])["sessionId"]
    acp.script({"content": "hello"})
    client.prompt(session, "hi")
    assert "broken" in client.text() and "hello" in client.text()


def test_sessions_are_listed_loaded_and_closed(acp):
    (acp.workspace / "a.txt").write_text("content of a\n")
    first = acp.client()
    first.start()
    session = first.new_session()
    acp.script(tool("read", file="a.txt"), {"content": "read it"})
    first.prompt(session, "read a.txt")
    assert first.disconnect() == 0

    second = acp.client()
    second.start()
    [listed] = second.call("session/list", cwd=str(acp.workspace))["sessions"]
    assert (listed["sessionId"], listed["title"]) == (session, "read a.txt")
    second.call("session/load", sessionId=session, cwd=str(acp.workspace), mcpServers=[])
    assert second.text("user_message_chunk") == "read a.txt"
    assert second.text() == "read it"
    replayed = second.call_state("call-1")
    assert replayed["status"] == "completed" and "content of a" in json.dumps(replayed["content"])

    acp.script({"content": "again"})
    assert second.prompt(session, "go on")["result"]["stopReason"] == "end_turn"
    assert "read a.txt" in acp.requests.read_text().splitlines()[-2]
    assert second.call("session/close", sessionId=session) == {}
    assert second.call("session/close", sessionId=session) == {}
    assert second.error("session/prompt", sessionId=session, prompt=[{"type": "text", "text": "x"}])["code"] == -32002
    count = len(second.messages)
    second.call("session/resume", sessionId=session, cwd=str(acp.workspace), mcpServers=[])
    assert not [m for m in second.messages[count:] if "user_message_chunk" in json.dumps(m)]


def _heartbeat(path):
    return path.stat().st_size if path.exists() else 0


@posix_only
@pytest.mark.parametrize("leave", ["close", "terminate"])
def test_leaving_in_the_middle_of_a_command_ends_wright_and_the_command(acp, leave):
    client = acp.client()
    client.start()
    session = client.new_session()
    beat = acp.workspace / "beat"
    acp.script(tool("shell", command="while true; do echo x >> beat; sleep 0.1; done"), {"content": "never"})
    client.begin(session, "run it")
    deadline = time.monotonic() + 30
    while not _heartbeat(beat) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert _heartbeat(beat)
    if leave == "close":
        client.disconnect()
    else:
        client.process.send_signal(signal.SIGTERM)
        client.process.wait(20)
    time.sleep(0.3)
    size = _heartbeat(beat)
    time.sleep(0.5)
    assert _heartbeat(beat) == size


@posix_only
def test_command_output_is_streamed_and_cancel_stops_the_command(acp):
    client = acp.client()
    client.start()
    session = client.new_session()
    acp.script(tool("shell", command="echo started; sleep 60"), {"content": "never"})
    running = client.begin(session, "run it")
    client.until(
        lambda m: m.get("params", {}).get("update", {}).get("sessionUpdate") == "tool_call_update"
        and "started" in json.dumps(m["params"]["update"].get("content")),
        "command output",
    )
    client.notify("session/cancel", sessionId=session)
    assert client.response(running)["result"] == {"stopReason": "cancelled"}
    ended = client.call_state("call-1")
    assert ended["status"] == "failed" and "started" in json.dumps(ended["content"])
