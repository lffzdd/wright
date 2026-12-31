"""Going on hours later leaves old tool results out, once, and loses nothing that was said."""

from __future__ import annotations

import json
from dataclasses import replace
from io import BytesIO

import pytest
from PIL import Image

from tests.responses import response
from tests.test_compaction import ScriptLLM as _ScriptLLM
from tests.test_compaction import _final
from wright.application.agent import ContextBuilder, ContextCompactor
from wright.application.agent.kept_requests import saved_context
from wright.application.agent.long_pause import (
    LONG_PAUSE_SECONDS,
    long_pause_seconds,
    results_to_leave_out,
)
from wright.application.agent.prompt import AgentPromptManager
from wright.application.composition.agent_factory import create_agent
from wright.application.tool_execution.read_result import read_result, read_result_tool
from wright.domain.gateway.tool_capabilities import RunScope, ToolCapabilities
from wright.domain.model.llm.model_adapters import _with_tool_images
from wright.domain.model.session import Session
from wright.domain.model.session.request_places import ToolChange
from wright.domain.model.tool import ArtifactRef, ToolResult
from wright.domain.model.tool_runtime import LastRequest, ToolRuntime
from wright.infrastructure.persistence.request_log import FileRequestLog
from wright.infrastructure.persistence.session import FileSessionRepository
from wright.infrastructure.storage.artifacts import ArtifactStore
from wright.utils.token_counter import estimate_message_tokens, estimate_tokens

BIG = "row of a large file\n" * 1_500


class ScriptLLM(_ScriptLLM):
    """Also keeps the tools of every request."""

    def __init__(self, script, **options):
        super().__init__(script, **options)
        self.seen_tools: list[list[dict]] = []

    def __call__(self, messages, **kwargs):
        self.seen_tools.append(list(kwargs.get("tools") or ()))
        yield from super().__call__(messages, **kwargs)


def _call(session: Session, call_id: str, data, *, name: str = "read", arguments: str | dict = "{}", **retention) -> str:
    session.append_message({"role": "assistant", "content": "", "tool_calls": [
        {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}]})
    result = ToolResult.success(data, **retention)
    return session.append_message(
        {"role": "tool", "tool_call_id": call_id, "content": json.dumps(result.to_dict())})


def _worked(tmp_path, count: int = 12) -> Session:
    session = Session.create("pause", tmp_path)
    session.append_user_message("Never touch legacy/billing.")
    _call(session, "skill", "SKILL-TEXT " * 2_000, retention="instruction", retention_key="skill:x")
    _call(session, "asked", {"question": "Which port?", "answer": "THE-USER-SAID-8123 " + "because " * 600}, name="ask_user")
    _call(session, "asked2", {"question": "Which host?", "answer": "THE-USER-SAID-BETA " + "because " * 600},
          name="call_tool", arguments='{"name": "ask_user", "arguments": {"question": "Which host?"}}')
    _call(session, "asked3", {"question": "Who?", "answer": "THE-USER-SAID-GAMMA " + "because " * 600},
          name="call_tool", arguments={"name": "ask_user", "arguments": {}})
    _call(session, "asked4", {"question": "When?", "answer": "THE-USER-SAID-DELTA " + "because " * 600},
          name="call_tool", arguments='{"name": "ask\\u005fuser", "arguments": {}}')
    _call(session, "short", "212 passed")
    for number in range(count):
        _call(session, f"big{number}", f"FILE-{number}\n{BIG}")
    session.append_message({"role": "assistant", "content": "All of it is read."})
    return session


def _went_on(session: Session, *, hours: float, replies: int = 1, **options):
    session.talked_at -= hours * 3600
    llm = ScriptLLM([_final("ok") for _ in range(replies)], context_limit=400_000)
    return llm, create_agent(llm, [], session, **{"summary_at": 0.9, **options})


def _sent(llm, index: int = -1) -> str:
    return json.dumps(llm.seen_messages[index], ensure_ascii=False)


def test_after_a_long_pause_old_results_are_left_out_and_words_stay(tmp_path):
    session = _worked(tmp_path)
    llm, agent = _went_on(session, hours=5)
    agent.run("go on")

    sent = _sent(llm)
    for kept in ("Never touch legacy/billing.", "SKILL-TEXT", "THE-USER-SAID-8123", "THE-USER-SAID-BETA", "THE-USER-SAID-GAMMA",
                 "THE-USER-SAID-DELTA", "212 passed", "All of it is read.",
                 "FILE-11", "FILE-10", "FILE-9"):
        assert kept in sent
    assert "FILE-0\\" not in sent and "FILE-5\\" not in sent
    # The records keep all of it.
    assert all(any(f"FILE-{n}\\n" in str(r.message.get("content")) for r in session.message_records) for n in range(12))


@pytest.mark.parametrize(("hours", "count", "options"), [
    (LONG_PAUSE_SECONDS / 3600 - 0.5, 12, {}),  # the cache is probably still there
    (5, 4, {}),  # too little to gain
    (5, 12, {"summary_at": None}),  # automatic compaction is off
])
def test_otherwise_nothing_changes(tmp_path, hours, count, options):
    session = _worked(tmp_path, count)
    llm, agent = _went_on(session, hours=hours, **options)
    agent.run("go on")
    assert session.left_out_results == []
    assert "FILE-0\\" in _sent(llm)


@pytest.mark.parametrize(("base_url", "hours"), [
    ("https://api.anthropic.com/v1/", 1), ("https://api.moonshot.cn/v1", 1),
    ("https://chatgpt.com/backend-api/codex", 3), ("https://api.deepseek.com", 3), ("", 3),
])
def test_how_long_a_pause_is_long_depends_on_the_provider(base_url, hours):
    assert long_pause_seconds(base_url) == hours * 3600


def _found(session, call_id, *names):
    schemas = [{"name": name, "description": "Does it.", "parameters": {"type": "object"}} for name in names]
    return _call(session, call_id, {"tools": schemas, "note": "SCHEMAS-OF-" + "-".join(names)}, name="tool_search",
                 retention="instruction", retention_key="tool_search:" + ",".join(names))


def test_tools_only_a_search_brought_in_go_when_nobody_used_them_lately(tmp_path):
    session = _worked(tmp_path)
    _found(session, "s1", "old_tool")
    _call(session, "used", "done", name="old_tool")
    _found(session, "s2", "mcp__docs__read", "mcp__docs__list")
    for number in range(4):
        session.append_user_message(f"question {number}")
        if number == 2:
            _call(session, "through", "done", name="call_tool", arguments={"name": "mcp__docs__read", "arguments": {}})
            _found(session, "s3", "new_tool")
        session.append_message({"role": "assistant", "content": "Yes."})
    llm, agent = _went_on(session, hours=5)
    agent.run("go on")
    sent = _sent(llm)
    assert "SCHEMAS-OF-old_tool" not in sent and "tools found here are no longer loaded" in sent
    assert "SCHEMAS-OF-mcp__docs__read" in sent and "SCHEMAS-OF-new_tool" in sent
    assert "SKILL-TEXT" in sent


@pytest.mark.parametrize(("count", "tidied"), [(12, True), (4, False)])
def test_what_came_partway_goes_to_the_start_only_when_something_is_left_out(tmp_path, count, tidied):
    session = _worked(tmp_path, count)
    llm, agent = _went_on(session, hours=0, replies=2)
    llm.takes_tool_changes = True
    agent.run("hello")
    [(way, state)] = session.request_tools.items()
    change = ToolChange(session.message_records[-1].id, {
        "role": "system", "content": "NEWS", "tools_added": [], "tools_removed": ["gone"]}, frozenset(), ())
    session.request_tools = {way: replace(state, changes=(change,))}
    session.talked_at -= 5 * 3600
    agent.run("go on")
    still_there, left_out = "NEWS" in _sent(llm), bool(session.left_out_results)
    assert (still_there, left_out) == (not tidied, tidied)


def test_the_same_results_stay_out_afterwards_and_after_a_restart(tmp_path):
    session = _worked(tmp_path)
    llm, agent = _went_on(session, hours=5, replies=2)
    agent.run("go on")
    agent.run("and on")
    first, second = llm.seen_messages
    old = [m for m in first if m["role"] == "tool"]
    assert [m for m in second if m["role"] == "tool"] == old

    checkpoints = FileSessionRepository(tmp_path / "checkpoints")
    checkpoints.save(session)
    again = checkpoints.load(session.session_id)
    assert again.left_out_results == session.left_out_results != []
    llm, agent = _went_on(again, hours=0)
    agent.run("still on")
    assert [m for m in llm.seen_messages[0] if m["role"] == "tool"] == old


def test_going_back_forgets_what_was_dropped(tmp_path):
    session = _worked(tmp_path)
    session.append_user_message("second")
    late = _call(session, "late", BIG)
    early = next(r.id for r in session.message_records if "FILE-0" in str(r.message.get("content")))
    session.left_out_results = [early, late]
    end = next(i for i, r in enumerate(session.message_records) if r.message.get("content") == "second")
    session.truncate_history(end)
    assert session.left_out_results == [early]


def test_an_older_copy_of_an_instruction_is_there_again_after_going_back(tmp_path):
    session = _worked(tmp_path)
    old = next(r.id for r in session.message_records if "SKILL-TEXT" in str(r.message.get("content")))
    _call(session, "again", "NEWER-TEXT " * 2_000, retention="instruction", retention_key="skill:x")
    session.append_message({"role": "assistant", "content": "Loaded again."})
    ids, saved = results_to_leave_out(session, ContextCompactor())
    assert saved and old not in ids


def _folding(session, compactor, left_out=()):
    return ContextBuilder(compactor).build(
        session.message_records, tools=[], context_limit=56_000, output_reserve_tokens=0,
        conversation_key=session.session_id, left_out=left_out)


def test_what_is_folded_already_does_not_come_back(tmp_path):
    session = _worked(tmp_path)
    compactor = ContextCompactor()
    before = _folding(session, compactor)
    assert before.folded_record_ids
    for number in range(8):
        _call(session, f"more{number}", BIG)
    session.append_message({"role": "assistant", "content": "Read."})
    ids, _ = results_to_leave_out(session, compactor)
    assert set(before.folded_record_ids) <= set(ids)
    otherwise = _folding(session, compactor.detached()).estimated_tokens
    assert _folding(session, compactor, ids).estimated_tokens <= otherwise


def test_a_result_the_model_never_saw_is_not_called_seen(tmp_path):
    session = Session.create("unseen", tmp_path)
    session.append_user_message("Read all of it.")
    ids = [_call(session, f"c{number}", BIG) for number in range(6)]
    # All six came with one reply.
    session.message_records = [r for r in session.message_records if not r.message.get("tool_calls")]
    session.message_records.insert(1, type(session.message_records[0])("reply", {"role": "assistant", "content": "calling"}))
    compactor = ContextCompactor(keep_recent_tool_results=0)
    unseen = ContextBuilder(compactor).build(
        session.message_records, tools=[], context_limit=22_000, output_reserve_tokens=0,
        conversation_key=session.session_id).folded_record_ids
    assert unseen and set(unseen) < set(ids)
    session.append_message({"role": "assistant", "content": "Read."})
    session.unseen_results = compactor.unseen()
    # Also by a program that was started again.
    sessions = FileSessionRepository(tmp_path / "sessions")
    sessions.save(session)
    again = sessions.load(session.session_id)
    for opened, folding in ((session, compactor), (again, ContextCompactor(keep_recent_tool_results=0))):
        left, _ = results_to_leave_out(opened, folding)
        assert not set(unseen) & set(left)
    view = ContextBuilder(ContextCompactor(keep_recent_tool_results=0)).build(
        again.message_records, tools=[], context_limit=22_000, output_reserve_tokens=0,
        conversation_key=again.session_id, unseen=again.unseen_results)
    told = {entry.record_id for entry in view.entries if "have not seen" in str(entry.message.get("content"))}
    assert set(unseen) <= told


def test_what_another_conversation_folded_is_not_taken_for_this_one(tmp_path):
    session = _worked(tmp_path)
    compactor = ContextCompactor()
    folded = _folding(session, compactor).folded_record_ids
    other = _worked(tmp_path)
    assert [r.id for r in other.message_records] == [r.id for r in session.message_records]
    assert results_to_leave_out(other, compactor) == results_to_leave_out(other, ContextCompactor())
    assert folded


def _reading(call_id: str, **arguments):
    return response(calls=[{"id": call_id, "name": "read_result", "arguments": arguments}])


def test_what_was_left_out_can_be_read_as_it_was(tmp_path):
    session = _worked(tmp_path)
    asked = next(record.id for record in session.message_records if "FILE-3\\n" in str(record.message.get("content")))
    session.talked_at -= 5 * 3600
    llm = ScriptLLM([_reading("r1", id=asked), _reading("r2", id="msg_1"), _final("ok")], context_limit=400_000)
    create_agent(llm, [read_result_tool], session, summary_at=0.9).run("What did the fourth file say?")

    assert f"read_result with id {asked}" in _sent(llm, 0) and "FILE-3" not in _sent(llm, 0)
    results = {message["tool_call_id"]: message["content"] for message in llm.seen_messages[-1] if message["role"] == "tool"}
    assert "FILE-3" in results["r1"] and "row of a large file" in results["r1"]
    # What people said is no tool result.
    assert '"ok": false' in results["r2"] and "legacy" not in results["r2"]


def test_what_was_folded_for_room_can_be_read_as_it_was_too(tmp_path):
    session = _worked(tmp_path)
    asked = next(record.id for record in session.message_records if "FILE-3\\n" in str(record.message.get("content")))
    llm = ScriptLLM([_reading("r1", id=asked), _final("ok"), _final("again")], context_limit=60_000)
    agent = create_agent(llm, [read_result_tool], session, summary_at=0.9)
    agent.run("What did the fourth file say?")

    # The request that folds it has the tool already.
    assert f"read_result with id {asked}" in _sent(llm, 0) and "FILE-3" not in _sent(llm, 0)
    assert "read_result" in [tool["name"] for tool in llm.seen_tools[0]]
    results = {message["tool_call_id"]: message["content"] for message in llm.seen_messages[1] if message["role"] == "tool"}
    assert "FILE-3" in results["r1"]
    agent.run("Go on.")
    assert llm.seen_tools[-1] == llm.seen_tools[0]


def test_the_tool_comes_and_goes_with_what_is_folded_and_the_preview_knows(tmp_path):
    session = _worked(tmp_path)
    llm = ScriptLLM([_final("ok"), _final("ok")], context_limit=60_000)
    agent = create_agent(llm, [read_result_tool], session, summary_at=0.9)
    said = []
    agent.compactor.on_compact = lambda *args: said.append(args)

    def offered(tools):
        return "read_result" in [tool["name"] for tool in tools]

    assert offered(agent._model_turn.request_context()["tools"])
    assert said == []
    agent.run("Go on.")
    assert offered(llm.seen_tools[-1]) and len(said) == 1
    # With a larger window nothing is folded any more.
    llm.context_limit = 400_000
    agent.run("Go on.")
    assert not offered(llm.seen_tools[-1]) and "FILE-3" in _sent(llm)


def test_a_result_from_before_a_summary_can_be_read_as_it_was(tmp_path):
    session = Session.create("summed", tmp_path)
    session.append_user_message("Measure it.")
    record = _call(session, "c", "P95-272\n" * 200, name="shell", arguments='{"command": "./bench.sh"}')
    session.append_message({"role": "assistant", "content": "Measured."})
    llm = ScriptLLM([_final("A summary."), _reading("r1", id=record), _final("272"), _final("ok")])
    agent = create_agent(llm, [read_result_tool], session)
    agent._model_turn.compact()
    agent.run("What was the p95?")

    assert f"shell: ./bench.sh -> {record}" in _sent(llm, 1) and "P95-272" not in _sent(llm, 1)
    assert "read_result" in [tool["name"] for tool in llm.seen_tools[1]]
    assert "P95-272" in _sent(llm, 2)
    # An id is easily mistaken for another.
    assert "shell: ./bench.sh" in next(m["content"] for m in llm.seen_messages[2] if m.get("tool_call_id") == "r1")
    agent.run("Go on.")
    assert llm.seen_tools[-1] == llm.seen_tools[1]


def test_an_automatic_summary_brings_the_tool_it_names(tmp_path):
    session = Session.create("auto", tmp_path)
    session.append_user_message("Measure it.")
    record = _call(session, "c", "P95-272\n" * 200, name="shell", arguments='{"command": "./bench.sh"}')
    session.append_message({"role": "assistant", "content": "y" * 12_000})
    llm = ScriptLLM([_final("A summary."), _reading("r1", id=record), _final("272")], context_limit=8_000)
    create_agent(llm, [read_result_tool], session, summary_at=0.3).run("What was the p95?")

    assert f"-> {record}" in _sent(llm, 1)
    assert "read_result" in [tool["name"] for tool in llm.seen_tools[1]]
    assert "P95-272" in _sent(llm, 2)


def test_without_the_tool_a_folded_result_names_no_way_to_read_it(tmp_path):
    llm = ScriptLLM([_final("ok")], context_limit=60_000)
    create_agent(llm, [], _worked(tmp_path), summary_at=0.9).run("Go on.")
    assert '"folded": true' in _sent(llm).replace('\\"', '"') and "read_result" not in _sent(llm)


def test_a_long_result_is_read_in_parts(tmp_path):
    session = Session.create("parts", tmp_path)
    text = "".join(f"line {number}\n" for number in range(9_000))
    record = _call(session, "c", {"output": text})
    runtime = ToolRuntime(capabilities=ToolCapabilities(RunScope("parts"), recorded_result=session.recorded_result))
    whole, offset = "", 0
    while offset is not None:
        part = read_result(record, offset, runtime=runtime).data
        whole, offset = whole + part["content"], part.get("next_offset")
    assert text in whole


def test_a_part_keeps_to_its_room_in_any_language(tmp_path):
    session = Session.create("parts", tmp_path)
    text = "".join(f"第{number}行：测试通过\n" for number in range(3_000))
    record = _call(session, "c", {"output": text})
    runtime = ToolRuntime(
        capabilities=ToolCapabilities(RunScope("parts"), recorded_result=session.recorded_result),
        last_request=LastRequest(result_tokens=1_000),
    )
    whole, offset = "", 0
    while offset is not None:
        part = read_result(record, offset, runtime=runtime).data
        assert 0 < estimate_tokens(part["content"]) <= 1_000
        whole, offset = whole + part["content"], part.get("next_offset")
    assert text in whole


def test_a_picture_comes_back_with_its_result(tmp_path):
    store = ArtifactStore(tmp_path / "artifacts")
    picture = BytesIO()
    Image.new("RGB", (8, 8), "red").save(picture, "PNG")
    ref = store.register_bytes(picture.getvalue(), name="page.png", media_type="image/png", run_id="r", call_id="shot")
    session = Session.create("picture", tmp_path)
    record = _call(session, "shot", {"url": "http://localhost"}, artifacts=(ref,))
    runtime = ToolRuntime(
        tool_call_id="again", capabilities=ToolCapabilities(RunScope("picture"), recorded_result=session.recorded_result))

    message = {"role": "tool", "tool_call_id": "again", "content": json.dumps(read_result(record, runtime=runtime).to_dict())}
    sent = list(_with_tool_images([message], lambda found: store.image_data_url(ArtifactRef(**found))))
    assert [part["type"] for part in sent[-1]["parts"]] == ["text", "image"]


def test_many_pictures_come_in_parts_and_never_those_of_another_call(tmp_path):
    def picture(number, call_id="shots"):
        return ArtifactRef(f"artifact_{number}", "image/png", "page.png", 10, "r", call_id, f"artifact_{number}")

    session = Session.create("pictures", tmp_path)
    record = _call(session, "shots", {"pages": 8}, artifacts=(*map(picture, range(8)), picture(99, "somebody")))
    runtime = ToolRuntime(
        tool_call_id="again", last_request=LastRequest(result_tokens=2_000),
        capabilities=ToolCapabilities(RunScope("pictures"), recorded_result=session.recorded_result),
    )
    seen, offset = [], 0
    while offset is not None:
        result = read_result(record, offset, runtime=runtime)
        assert estimate_message_tokens({"role": "tool", "content": json.dumps(result.to_dict())}) <= 2_000
        assert all(shown.call_id == "again" for shown in result.artifacts)
        seen += [shown.id for shown in result.artifacts]
        offset = result.data.get("next_offset")
    assert seen == [f"artifact_{number}" for number in range(8)]


def test_a_closed_session_shows_the_note_only_when_the_model_had_the_tool(tmp_path):
    def shown(tools):
        session = _worked(tmp_path)
        session.talked_at -= 5 * 3600
        log = FileRequestLog(tmp_path / f"requests-{len(tools)}")
        llm = ScriptLLM([_final("ok")], context_limit=400_000)
        create_agent(llm, tools, session, summary_at=0.9, request_log=log).run("Go on.")
        kept = saved_context(session, log)
        assert kept["kept"] and session.left_out_results
        return "read_result with id" in json.dumps(kept["messages"])

    assert shown([read_result_tool])
    assert not shown([])


def test_the_tool_for_it_is_only_there_once_something_is_left_out(tmp_path):
    def offered(session):
        prompt = AgentPromptManager(session, schema_tools=[read_result_tool])
        return [tool.name for tool in prompt.visible_schema_tools()]

    session = _worked(tmp_path)
    assert offered(session) == []
    session.left_out_results = ["msg_3"]
    assert offered(session) == ["read_result"]
