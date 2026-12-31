"""Reminders stay where they first appeared, so each request adds to the last one."""

from __future__ import annotations

import json

from wright.application.agent.context import (
    ContextBuilder,
    ContextCompactor,
    since_last_summary,
)
from wright.application.agent.reminders import PLAN_QUIET_STEPS, place_reminders
from wright.domain.model.session import MessageRecord
from wright.domain.model.session.request_places import (
    reminders_from_stored,
    reminders_to_stored,
)


class Talk:
    """A growing conversation and the requests made from it."""

    def __init__(self):
        self.records = [MessageRecord("m0", {"role": "system", "content": "rules"}, "system_instruction")]
        self.placed = ()

    def add(self, role, content, source, **fields):
        self.records.append(MessageRecord(f"m{len(self.records)}", {"role": role, "content": content, **fields}, source))

    def user(self, text):
        self.add("user", text, "user_input")

    def step(self, tool="read", **arguments):
        call_id = f"c{len(self.records)}"
        function = {"name": tool, "arguments": json.dumps(arguments)}
        self.add("assistant", None, "model_output", tool_calls=[{"id": call_id, "type": "function", "function": function}])
        self.add("tool", "{}", "tool_result", tool_call_id=call_id)

    def view(self, *standing, plan="", carried=False):
        self.placed = place_reminders(self.placed, since_last_summary(self.records), standing, plan=plan, plan_carried=carried)
        return ContextBuilder(ContextCompactor()).build(self.records, tools=(), reminders=self.placed)

    def request(self, *standing, **plan):
        return [message["content"] for message in self.view(*standing, **plan).messages]


def test_each_step_only_adds_to_the_request_before():
    talk = Talk()
    talk.user("go")
    before = talk.request("ask mode", "facts")
    assert before == ["rules", "go", "ask mode", "facts"]
    for _ in range(3):
        talk.step()
        after = talk.request("ask mode", "facts")
        assert after[:len(before)] == before
        assert after.count("ask mode") == 1
        before = after


def test_after_a_restart_they_are_where_they_were_and_the_file_does_not_quote_them():
    talk = Talk()
    talk.user("go")
    before = talk.request("a fact about the user", "ask mode", plan="PLAN")
    saved = json.dumps(reminders_to_stored(talk.placed))
    assert "a fact" not in saved and "PLAN" in saved
    talk.placed = reminders_from_stored(json.loads(saved))
    talk.step()
    assert talk.request("a fact about the user", "ask mode", plan="PLAN")[:len(before)] == before
    # Forgotten while it was closed.
    talk.placed = reminders_from_stored(json.loads(saved))
    assert "a fact about the user" not in talk.request("ask mode", plan="PLAN")


def test_a_plan_the_model_just_wrote_is_not_repeated():
    talk = Talk()
    talk.user("go")
    talk.step("update_plan", steps=[])
    assert "PLAN" not in talk.request(plan="PLAN")
    talk.step("call_tool", name="update_plan", arguments={"steps": []})
    assert "PLAN" not in talk.request(plan="PLAN")


def test_a_plan_left_alone_for_long_is_mentioned_again_without_moving_anything():
    talk = Talk()
    talk.user("go")
    talk.step("update_plan", steps=[])
    before = talk.request(plan="PLAN 1")
    for _ in range(PLAN_QUIET_STEPS):
        talk.step()
        after = talk.request(plan="PLAN 1")
        assert after[:len(before)] == before
        before = after
    assert before[-1] == "PLAN 1"
    talk.step("update_plan", steps=[])
    assert talk.request(plan="PLAN 2")[:len(before)] == before


def test_a_plan_from_an_earlier_turn_is_mentioned_once():
    talk = Talk()
    talk.user("go")
    talk.step("update_plan", steps=[])
    talk.user("next")
    assert talk.request(plan="OLD", carried=True)[-1] == "OLD"
    talk.step()
    assert talk.request(plan="OLD", carried=True).count("OLD") == 1


def test_the_plan_comes_back_after_a_summary_and_goes_when_there_is_none():
    talk = Talk()
    talk.user("go")
    talk.step("update_plan", steps=[])
    talk.add("user", "summary", "compact_summary")
    assert talk.request(plan="PLAN") == ["rules", "summary", "PLAN"]
    assert talk.request() == ["rules", "summary"]


def test_a_reminder_that_changed_or_ended_is_taken_out():
    talk = Talk()
    talk.user("go")
    talk.request("plan mode")
    talk.step()
    assert "plan mode" not in talk.request("ask mode")
    assert talk.request("ask mode")[-1] == "ask mode"
    assert talk.request() == ["rules", "go", None, "{}"]


def test_a_new_message_gets_the_reminders_again():
    long = "fact " * 400
    talk = Talk()
    talk.user("one")
    talk.request("reply in English", long)
    talk.user("two")
    assert talk.request("reply in English", long) == [
        "rules", "one", "reply in English", "two", "reply in English", long,
    ]


def test_a_rewind_never_leaves_a_reminder_between_a_call_and_its_result():
    talk = Talk()
    talk.user("one")
    talk.user("two")
    talk.request("note")  # after m2
    del talk.records[2:]
    talk.step()  # m2 is now the call, m3 its result
    assert talk.request("note") == ["rules", "one", None, "{}", "note"]


def test_breakpoints_are_before_the_latest_reminders_and_at_the_end():
    talk = Talk()
    talk.user("one")
    talk.view("short", "also")
    talk.step()
    talk.user("two")
    view = talk.view("short", "also")
    contents = [message["content"] for message in view.messages]
    assert [contents[count - 1] for count in view.cache_breakpoints] == ["one", "two", "also"]


def test_an_optional_reminder_goes_first_when_the_window_is_full():
    talk = Talk()
    talk.user("go")
    episode = "episode " * 500
    placed = place_reminders((), talk.records, ["note", episode])
    view = ContextBuilder(ContextCompactor()).build(
        talk.records, tools=(), reminders=placed, optional_reminders=[episode],
        context_limit=500, output_reserve_tokens=100,
    )
    assert view.omitted_optional_reminders
    assert [message["content"] for message in view.messages] == ["rules", "go", "note"]
