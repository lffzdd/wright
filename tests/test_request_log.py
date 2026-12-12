import json
import os
import time

from wright.application.agent.context import (
    ContextEntry,
    ContextView,
    request_numbers,
    view_from_request,
)
from wright.application.composition.agent_factory import create_agent
from wright.application.workspace.timeline import turn_request_ids
from wright.domain.model.llm.events import ContentDone, UsageEvent
from wright.domain.model.session import Session
from wright.infrastructure.persistence.request_log import (
    FileRequestLog,
    prune_request_logs,
)


def _entry(text, role="user"):
    return {"record_id": None, "source": "", "message": {"role": role, "content": text}}


def test_a_request_is_stored_as_a_change_on_the_previous_one(tmp_path):
    log = FileRequestLog(tmp_path / "s.jsonl")
    tools = [{"name": "read"}]
    first = log.record({"model": "m", "entries": [_entry("a"), _entry("b")], "tools": tools})
    second = log.record({"model": "m", "entries": [_entry("a"), _entry("b"), _entry("c")], "tools": tools})
    log.finish(second, {"content": "done"})

    lines = [json.loads(line) for line in (tmp_path / "s.jsonl").read_text().splitlines()]
    assert lines[1]["keep"] == 2 and len(lines[1]["append"]) == 1
    # The tool list is written once and shared by hash.
    assert "tools" in lines[0] and "tools" not in lines[1]

    whole = log.read(second)
    assert [entry["message"]["content"] for entry in whole["entries"]] == ["a", "b", "c"]
    assert whole["tools"] == tools and whole["response"] == {"at": whole["response"]["at"], "content": "done"}
    assert [entry["message"]["content"] for entry in log.read(first)["entries"]] == ["a", "b"]
    assert log.read("req_missing") is None


def test_a_subagent_between_main_requests_keeps_both_stored_as_changes(tmp_path):
    path = tmp_path / "s.jsonl"
    log = FileRequestLog(path)
    main = [_entry("system"), _entry("task")]
    child = [_entry("child system"), _entry("child task")]
    first = log.record({"entries": main, "tools": []})
    sub = log.record({"entries": child, "tools": [], "agent_task_id": "a001"})
    sub_next = log.record({"entries": [*child, _entry("child step")], "tools": [], "agent_task_id": "a001"})
    second = log.record({"entries": [*main, _entry("step")], "tools": []})

    lines = [json.loads(line) for line in path.read_text().splitlines()]
    # Each agent's request builds on that agent's previous one, not on the other's.
    assert [line["keep"] for line in lines] == [0, 0, 2, 2]
    assert [entry["message"]["content"] for entry in log.read(second)["entries"]] == ["system", "task", "step"]
    assert [entry["message"]["content"] for entry in log.read(sub_next)["entries"]] == [
        "child system", "child task", "child step",
    ]
    assert log.read(first)["entries"] == main and log.read(sub)["entries"] == child


def test_a_changed_earlier_entry_is_stored_from_that_point(tmp_path):
    log = FileRequestLog(tmp_path / "s.jsonl")
    log.record({"entries": [_entry("a"), _entry("long tool result")], "tools": []})
    folded = log.record({"entries": [_entry("a"), _entry("[folded]"), _entry("c")], "tools": []})
    assert [entry["message"]["content"] for entry in log.read(folded)["entries"]] == ["a", "[folded]", "c"]


def test_a_new_process_starts_with_a_full_request_and_half_lines_are_skipped(tmp_path):
    path = tmp_path / "s.jsonl"
    FileRequestLog(path).record({"entries": [_entry("a")], "tools": []})
    with path.open("a") as handle:
        handle.write('{"kind": "request", "id": "broken"\n')
    again = FileRequestLog(path).record({"entries": [_entry("a"), _entry("b")], "tools": []})
    assert [entry["message"]["content"] for entry in FileRequestLog(path).read(again)["entries"]] == ["a", "b"]


def test_old_request_logs_are_pruned(tmp_path):
    old, fresh = tmp_path / "old.jsonl", tmp_path / "fresh.jsonl"
    old.write_text("{}\n")
    fresh.write_text("{}\n")
    stale = time.time() - 20 * 86_400
    os.utime(old, (stale, stale))
    prune_request_logs(tmp_path, 14)
    assert not old.exists() and fresh.exists()


def test_a_stored_view_reads_back_the_same():
    view = ContextView(
        entries=(ContextEntry("msg_1", {"role": "user", "content": "hi"}, "user_input"),),
        tools=({"name": "read"},), estimated_tokens=10, history_tokens=6, transient_tokens=1,
        tool_schema_tokens=3, output_reserve_tokens=100, folded_record_ids=("msg_0",), folded_tokens=4,
    )
    stored = {
        "entries": [{"record_id": e.record_id, "source": e.source, "message": e.message} for e in view.entries],
        "tools": list(view.tools), "numbers": request_numbers(view),
    }
    assert view_from_request(json.loads(json.dumps(stored))) == view


def test_each_model_step_is_logged_and_linked_to_its_turn(tmp_path):
    def model(_messages, **_kwargs):
        yield ContentDone("Hi there.", finish_reason="stop")
        yield UsageEvent({"prompt_tokens": 321, "completion_tokens": 5, "total_tokens": 326})

    model.context_limit = 128_000
    session = Session.create("goal", tmp_path)
    log = FileRequestLog(tmp_path / "requests.jsonl")
    agent = create_agent(model, [], session, request_log=log)
    agent.run("hello")
    agent.run("again")

    first, second = (turn_request_ids(session, index) for index in (0, 1))
    assert len(first) == 1 and len(second) == 1 and first != second
    assert session.turns[-1].parsed["request_id"] == second[0]

    stored = agent.recorded_request(second[0])
    contents = [message.get("content") for message in stored["messages"]]
    assert "hello" in contents and "again" in contents and "Hi there." in contents
    assert stored["response"]["content"] == "Hi there."
    assert stored["response"]["usage"]["prompt_tokens"] == 321
    assert stored["report"]["used"] > 0
    assert turn_request_ids(session, 2) == []


def test_without_a_log_nothing_is_linked(tmp_path):
    def model(_messages, **_kwargs):
        yield ContentDone("Hi.", finish_reason="stop")

    model.context_limit = 128_000
    session = Session.create("goal", tmp_path)
    agent = create_agent(model, [], session)
    agent.run("hello")
    assert session.turns[-1].parsed["request_id"] == ""
    assert agent.recorded_request("req_x") is None
