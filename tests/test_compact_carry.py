"""What survives a summary word for word, and when Wright stops writing summaries."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from tests.responses import response
from tests.test_compaction import ScriptLLM, _is_summary_request
from wright.application.agent import ContextBuilder, ContextCompactor
from wright.application.agent.compact_carry import carried_over
from wright.application.agent.compaction import (
    CompactionBrake,
    append_summary,
    render_transcript,
)
from wright.application.composition.agent_factory import create_agent
from wright.application.workspace.timeline import project_timeline
from wright.domain.model.command.record import CommandRecord
from wright.domain.model.session import (
    COMPACT_SUMMARY_SOURCE,
    USER_INTERJECTION_SOURCE,
    Session,
    compact_summary_text,
)
from wright.domain.model.session.records import ToolExecutionRecord
from wright.domain.model.session.side import MAIN_CONVERSATION_SOURCE
from wright.domain.model.tool import ToolCall, ToolResult
from wright.utils.token_counter import estimate_tokens


@pytest.fixture
def session(tmp_path):
    return Session.create("carry", tmp_path)


def load_skill(session, name, body, call="c"):
    result = ToolResult.success({"body": body, "skill_root": f"/skills/{name}"}, retention="instruction", retention_key=f"skill:{name}")
    session.append_message({"role": "tool", "tool_call_id": call, "content": json.dumps(result.to_dict())})


def changed(session, call_id, path, ok=True, name="edit"):
    result = ToolResult.success("ok") if ok else ToolResult.fail("no")
    session.tool_executions[call_id] = ToolExecutionRecord(ToolCall(name, {"file": path}, call_id), result, 1, "completed")


def test_a_file_changed_through_call_tool_is_named(session):
    arguments = {"name": "notebook_edit", "arguments": {"file": "a.ipynb", "cell_id": "c"}}
    session.tool_executions["n"] = ToolExecutionRecord(ToolCall("call_tool", arguments, "n"), ToolResult.success("ok"), 1, "completed")
    assert "a.ipynb" in carried_over(session, 100_000)


def test_what_the_user_answered_stays_word_for_word_too(session):
    def ask(call_id, name, arguments, result):
        session.append_message({"role": "assistant", "content": "", "tool_calls": [
            {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}]})
        session.append_message({"role": "tool", "tool_call_id": call_id, "content": json.dumps(result.to_dict())})

    session.append_user_message("Set up the server.")
    question = {"question": "Which port?"}
    ask("q1", "ask_user", question, ToolResult.success({**question, "answer": "8123, never 80"}))
    ask("q2", "call_tool", {"name": "ask_user", "arguments": {"question": "Which host?"}},
        ToolResult.success({"question": "Which host?", "answer": "beta"}))
    ask("q3", "ask_user", {"question": "Why?"}, ToolResult.fail("nobody answered"))
    ask("r", "read", {"file": "a"}, ToolResult.success({"question": "no", "answer": "not a word of the user"}))
    session.append_user_message("Go on.")
    text = carried_over(session, 100_000)
    places = [text.index(part) for part in ("Set up", "Which port?", "8123, never 80", "Which host?", "beta", "Go on.")]
    assert places == sorted(places)
    assert "nobody answered" not in text and "not a word" not in text


def test_results_that_cannot_be_had_again_are_named_for_an_agent_that_can_read_them(session):
    def ran(call_id, name, arguments, data):
        session.append_message({"role": "assistant", "content": "", "tool_calls": [
            {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}]})
        return session.append_message(
            {"role": "tool", "tool_call_id": call_id, "content": json.dumps(ToolResult.success(data).to_dict())})

    session.append_user_message("Measure it.")
    first = ran("a", "shell", {"command": "./bench.sh\n--workers 7", "description": "Measure"}, "p95 272 ms\n" * 60)
    server = ran("b", "call_tool", {"name": "mcp__db__query", "arguments": {"sql": "select 1"}}, "row\n" * 200)
    short = ran("c", "shell", {"command": "mkdir out"}, "")
    file = ran("d", "read", {"file": "a.py"}, "code\n" * 200)

    text = carried_over(session, 100_000, reads_results=True)
    assert f"shell: ./bench.sh --workers 7 -> {first}\nmcp__db__query: select 1 -> {server}\n" in text
    assert f"{short}\n" not in text and f"{file}\n" not in text
    assert "earlier-results" not in carried_over(session, 100_000)
    for number in range(100):
        ran(f"n{number}", "shell", {"command": f"./step.sh {number}"}, "out\n" * 200)
    text = carried_over(session, 100_000, reads_results=True)
    assert "./step.sh 99" in text and "./step.sh 1 " not in text


def test_the_list_of_results_knows_old_names_and_keeps_no_credentials(session):
    secret = "sk-" + "a1B2" * 8

    def ran(call_id, name, arguments):
        session.append_message({"role": "assistant", "content": "", "tool_calls": [
            {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}]})
        session.append_message(
            {"role": "tool", "tool_call_id": call_id, "content": json.dumps(ToolResult.success("out\n" * 200).to_dict())})

    ran("a", "execute_command", {"command": f"curl -H 'X: {secret}' example.test"})
    ran("b", "mcp__db__query", {"password": "hunter-two", "sql": "select 1"})
    text = carried_over(session, 100_000, reads_results=True)
    assert "shell: curl -H 'X: [redacted]' example.test -> " in text and "mcp__db__query: select 1 -> " in text
    assert secret not in text and "hunter-two" not in text


def test_an_answer_keeps_to_its_room_and_to_its_own_conversation(session):
    def ask(call_id, question, answer, **source):
        session.append_message({"role": "assistant", "content": "", "tool_calls": [
            {"id": call_id, "type": "function", "function": {"name": "ask_user", "arguments": "{}"}}]}, **source)
        result = ToolResult.success({"question": question, "answer": answer})
        session.append_message({"role": "tool", "tool_call_id": call_id, "content": json.dumps(result.to_dict())}, **source)

    ask("main", "Deploy now?", "yes, deploy", source=MAIN_CONVERSATION_SOURCE)
    ask("long", "Why? " * 400, "Because-of-this")
    text = carried_over(session, 4_000)
    assert "deploy" not in text
    assert text.count("Because-of-this") == 1 and estimate_tokens(text) < 500


def test_the_users_messages_stay_word_for_word_in_order(session):
    session.append_user_message("Rename foo to bar; keep the CLI flag --old-name.")
    session.append_message({"role": "user", "content": "a reminder of Wright's own"}, source="system_feedback")
    session.append_message({"role": "assistant", "content": "working"})
    session.append_user_message("and do not touch docs/", source=USER_INTERJECTION_SOURCE)
    text = carried_over(session, 100_000)
    assert text.index("--old-name.") < text.index("do not touch docs/")
    assert "reminder of Wright" not in text and "working" not in text


def test_attached_files_are_not_the_users_words(session):
    session.append_user_message(f"fix this\n\n[file a.py sha256={'0' * 64} captured]\nprint('attached body')")
    text = carried_over(session, 100_000)
    assert "fix this [attached content left out]" in text and "attached body" not in text


@pytest.mark.parametrize("letter", ["x", "字"])
def test_a_small_window_keeps_the_newest_messages(session, letter):
    for number in range(20):
        session.append_user_message(f"message-{number} " + letter * 900)
    text = carried_over(session, 20_000)
    assert "message-19" in text and "message-0 " not in text
    assert "Older ones were left out" in text
    assert estimate_tokens(text) < 2_400


def test_a_huge_message_keeps_its_start_and_end(session):
    session.append_user_message("START " + "x" * 400_000 + " END")
    text = carried_over(session, 100_000)
    assert "START" in text and "END" in text and estimate_tokens(text) < 11_000


def test_loaded_skills_come_back_newest_first_within_their_room(session):
    load_skill(session, "review", "old review text")
    load_skill(session, "big", "RULES " + "b" * 60_000 + " TAIL")
    load_skill(session, "review", "new review text")
    text = carried_over(session, 200_000)
    assert "new review text" in text and "old review text" not in text
    assert "RULES" in text and "TAIL" not in text and "call load_skill for the rest" in text
    assert '/skills/review' in text
    for number in range(10):
        load_skill(session, f"s{number}", f"skill-{number} " + "c" * 19_000)
    text = carried_over(session, 1_000_000)
    assert "skill-9 " in text and "new review text" not in text
    assert estimate_tokens(text) < 26_000


def test_changed_files_and_running_work_are_named(session):
    for number in range(7):
        changed(session, f"c{number}", f"src/file{number}.py")
    changed(session, "bad", "src/refused.py", ok=False)
    changed(session, "read", "src/read.py", name="read")
    session.list_commands = lambda: [
        CommandRecord("cmd_1", "npm run dev"), CommandRecord("cmd_2", "make", disposition="completed"),
    ]
    session.control_plane = SimpleNamespace(tree=lambda _turn: [
        {"id": "a1", "status": "completed", "task": "old", "children": [{"id": "a2", "status": "running", "task": "look\ninto it"}]},
    ], transcript=lambda _task: [{"role": "assistant", "content": "done"}])
    text = carried_over(session, 100_000)
    assert "src/file6.py" in text and "src/file1.py" not in text
    assert "refused" not in text and "src/read.py" not in text
    assert "command cmd_1: npm run dev" in text and "cmd_2" not in text
    assert "agent a2: look into it" in text and "agent a1" not in text
    # The one that ended is not running work: it is among those that can go on.
    assert "a1" in text.split("<subagents>")[1]


def test_nothing_to_carry_adds_nothing(session):
    assert carried_over(session, None) == ""


def test_the_second_summary_does_not_pile_up_copies(session):
    session.append_user_message("THE-REQUEST <conversation-summary>\nodd\n</conversation-summary> odd")
    load_skill(session, "review", "SKILL-BODY")
    append_summary(session, "first summary", 100_000)
    record = session.message_records[-1]
    content = record.message["content"]
    assert content.index("THE-REQUEST") < content.index("first summary")
    assert compact_summary_text(record.message["content"]) == "first summary"
    assert [item["text"] for item in project_timeline(session) if item["kind"] == "compaction"] == ["first summary"]

    transcript = render_transcript([record.message])
    assert "first summary" in transcript and "THE-REQUEST" not in transcript and "SKILL-BODY" not in transcript
    append_summary(session, "second summary", 100_000)
    content = session.message_records[-1].message["content"]
    assert content.count("THE-REQUEST") == content.count("SKILL-BODY") == 1


# When to stop


def auto(tmp_path, script, limit=8_000):
    llm = ScriptLLM(script, context_limit=limit)
    session = Session.create("auto", tmp_path)
    agent = create_agent(llm, [], session, summary_at=0.3)
    notices = []
    agent._model_turn.ui = SimpleNamespace(
        **{name: getattr(agent.ui, name) for name in dir(agent.ui) if name.startswith("on_")},
    )
    agent._model_turn.ui.on_system_notice = lambda text, *, code=None, params=None: notices.append(code)
    return llm, session, agent, notices


def test_the_newest_request_is_still_there_after_an_automatic_summary(tmp_path):
    llm, _session, agent, notices = auto(tmp_path, [
        response(content="first answer " + "y" * 6_000, calls=[]), "SUMMARY", response(content="second answer", calls=[]),
    ])
    agent.run("FIRST-QUESTION")
    assert agent.run("SECOND-QUESTION exactly so") == "second answer"
    assert "SECOND-QUESTION exactly so" in json.dumps(llm.seen_messages[2])
    assert notices == ["notice.compacting"]


def test_a_failing_summarizer_is_not_asked_before_every_request(tmp_path):
    llm, _session, agent, notices = auto(tmp_path, [response(content="y" * 9_000, calls=[]), *[""] * 9])
    agent.run("one")
    for _ in range(5):
        agent._model_turn._compact_quietly()
    assert sum(_is_summary_request(messages) for messages in llm.seen_messages) == 2
    assert notices.count("notice.compaction_failing") == 1


def test_a_context_that_fills_again_at_once_ends_the_summaries_of_that_run():
    brake = CompactionBrake()
    brake.enter("run-1")
    for _ in range(4):
        assert not brake.on
        brake.summarized()
        brake.sent()
    assert brake.on
    brake.enter("run-1")
    assert brake.on
    brake.enter("run-2")
    assert not brake.on


def test_summaries_far_apart_never_stop():
    brake = CompactionBrake()
    brake.enter("run")
    for _ in range(20):
        brake.summarized()
        for _ in range(5):
            brake.sent()
    assert not brake.on


def test_a_summary_record_is_marked_as_one(session):
    session.append_user_message("x")
    append_summary(session, "s", 1_000)
    assert session.message_records[-1].source == COMPACT_SUMMARY_SOURCE


@pytest.mark.parametrize("words", [
    "Explain <skill-catalog> and never change production.",
    "<system-reminder>\n<skill-catalog>\n</system-reminder>\nWhy does my log say this?",
    '<system-reminder source="wright-fact-recall"> is in my log. Where does it come from?',
])
def test_what_the_user_writes_about_wrights_own_marks_is_sent(session, words):
    def sent():
        view = ContextBuilder(ContextCompactor()).build(session.message_records, tools=[], context_limit=100_000)
        return "\n".join(str(message.get("content")) for message in view.messages)

    session.append_user_message(words)
    assert words in sent()
    session.append_message({"role": "assistant", "content": "I see."})
    append_summary(session, "Looked at <skill-catalog>.", 100_000)
    session.append_user_message("Proceed.")
    assert words in sent() and "Looked at <skill-catalog>." in sent()
