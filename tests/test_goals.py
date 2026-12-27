"""A goal keeps the session at work until a separate check says it is reached, and stops when that cannot help."""

import json
import queue
import time
from types import SimpleNamespace

import pytest

from tests.responses import event, response
from tests.test_wakeups import Host
from wright.application.session import goals
from wright.application.session.controls import interpret_control
from wright.application.session.dispatch import process_session_event
from wright.application.session.title import first_user_request
from wright.application.session_runtime.goal_clock import GoalClock
from wright.domain.model.llm.model_errors import limit_reset_at, model_error_display
from wright.domain.model.session import Session
from wright.domain.model.session.goal import Goal, GoalError, parse_goal_command
from wright.domain.model.session.session import INTERACTIVE_SESSION_LABEL
from wright.infrastructure.persistence.session.codec import (
    _deserialize_session,
    _serialize_session,
)
from wright.infrastructure.persistence.session.repository import _checkpoint_title
from wright.interfaces.rendering.goal import goal_state, goal_text
from wright.interfaces.rendering.subscriber import RendererEventSubscriber


class LimitError(Exception):
    status_code = 429

    def __init__(self, **more):
        super().__init__("limit")
        self.body = {"error": {"type": "usage_limit_reached", "message": "The usage limit has been reached", **more}}


class ServerError(Exception):
    status_code = 400

    def __init__(self):
        super().__init__("busy")
        self.body = {"error": {"code": "server_error", "message": "busy"}}


def raising(error):
    def answer():
        raise error
    return answer


class GoalHost(Host):
    def __init__(self, folder, answers, verdicts):
        super().__init__(folder, answers)
        self.verdicts, self.records = list(verdicts), []
        host = self

        class Judge:
            model = "small"

            def __call__(self, messages, **_kwargs):
                host.records.append(messages[1]["content"])
                verdict = host.verdicts.pop(0)
                if callable(verdict):
                    verdict = verdict()
                if not isinstance(verdict, str):
                    verdict = json.dumps({"verdict": verdict[0], "reason": verdict[1]})
                yield event(response(content=verdict, calls=[]))

        self.rt.text_llm = Judge()
        self.rt.services.goal_clock = GoalClock(self.rt.event_queue)
        self.rt.runtime_resources.commands.unfinished = lambda: self.running
        self.running = []

    @property
    def goal(self):
        return self.session.goal

    def goal_is(self, text):
        self.say(f"/goal {text}")
        self.catch_up()


@pytest.fixture
def host(tmp_path):
    made = []

    def make(answers, verdicts=()):
        made.append(GoalHost(tmp_path, answers, verdicts))
        return made[-1]

    yield make
    for item in made:
        item.rt.services.goal_clock.close()


def work():
    return {"name": "work", "arguments": {"ends": "nothing"}, "id": f"call_{time.monotonic_ns()}"}


def test_it_goes_on_until_the_check_says_the_goal_is_reached(host):
    host = host(["Half of it.", "All of it."], [("not_met", "The tests were not run."), ("met", "The tests pass.")])
    host.goal_is("make the tests pass")

    assert (host.goal.status, host.goal.code, host.goal.reason, host.goal.turns) == ("done", "met", "The tests pass.", 2)
    started = [item.payload for item in host.turns() if item.type == "turn.started"]
    # The first turn is the goal as a message, the next one says why it goes on.
    assert (started[0]["prompt"], started[0].get("wake")) == ("make the tests pass", None)
    assert started[1]["wake"] == {"name": "goal", "text": "The tests were not run."}
    assert "The tests were not run." in host.requests[1][-1]["content"] or any(
        "The tests were not run." in str(message.get("content")) for message in host.requests[1]
    )
    # The agent knows from the start that all of it counts, and the check sees what was said.
    assert any("This session has a goal" in str(message.get("content")) for message in host.requests[0])
    assert "make the tests pass" in host.records[0] and "AGENT: Half of it." in host.records[0]
    assert host.rt.agent_idle.is_set()


def test_a_reached_goal_leaves_the_next_message_alone(host):
    host = host(["Done.", "Hello."], [("met", "ok")])
    host.goal_is("write it")
    host.say("hi")
    host.catch_up()
    assert host.answers == [] and host.goal.turns == 1
    assert not any("This session has a goal" in str(message.get("content")) for message in host.requests[1])


def test_it_stops_and_says_what_it_needs_and_an_answer_puts_it_back_to_work(host):
    host = host(["Which key?", "Done."], [("blocked", "A key is needed."), ("met", "ok")])
    host.goal_is("deploy it")
    assert (host.goal.status, host.goal.reason) == ("blocked", "A key is needed.")
    host.say("use the staging key")
    host.catch_up()
    assert (host.goal.status, host.goal.turns) == ("done", 2)


@pytest.mark.parametrize("answer", ["not json", "[]", ("perhaps", "?"), ("not_met", "")])
def test_an_unclear_answer_of_the_check_does_not_count_as_reached(host, answer):
    host = host(["One.", "Two."], [answer, ("met", "ok")])
    host.goal_is("write it")
    assert host.goal.turns == 2


def test_the_turn_limit_pauses_and_going_on_allows_as_many_again(host):
    host = host(["1", "2", "3", "4"], [("not_met", "more")] * 4)
    host.goal_is("--turns 2 count")
    assert (host.goal.status, host.goal.code, host.goal.turns) == ("paused", "turn_limit", 2)
    host.say("/goal resume")
    host.catch_up()
    assert (host.goal.code, host.goal.turns) == ("turn_limit", 4)


def test_the_token_limit_tells_the_agent_to_wrap_up_and_then_pauses(host):
    host = host(["1"], [("not_met", "more")])
    goals.set_goal(host.rt, "count", max_tokens=5)
    host.session.total_usage.completion_tokens += 10
    host.say("begin")
    host.catch_up()
    assert any("token limit the user set" in str(message.get("content")) for message in host.requests[0])
    assert host.goal.code == "token_limit"


def test_turns_that_do_nothing_end_in_a_pause(host):
    host = host(["1", "2", "3", "4"], [("not_met", "more")] * 4)
    host.goal_is("count")
    assert (host.goal.code, host.goal.turns) == ("no_progress", 3)


def test_stopping_a_turn_pauses_the_goal_until_the_user_goes_on(host):
    host = host([lambda: host_ref[0].stop.set() or "partly", "else", "Done."], [("met", "ok")])
    host_ref = [host]
    host.goal_is("write it")
    assert (host.goal.status, host.goal.code) == ("paused", "stopped")
    host.say("something else")
    host.catch_up()
    assert host.goal.status == "paused" and host.records == []
    host.say("/goal resume")
    host.catch_up()
    assert host.goal.status == "done"


def test_pausing_during_the_check_counts(host):
    host = host(["1"], [lambda: goals.pause_goal(host_ref[0].rt) and ("not_met", "more")])
    host_ref = [host]
    host.goal_is("count")
    assert (host.goal.status, host.goal.code) == ("paused", "user")
    assert host.rt.event_queue.empty()


def test_a_used_up_plan_waits_for_its_reset_and_then_goes_on(host):
    host = host([raising(LimitError(resets_at=time.time() + 3_600)), "Done."], [("met", "ok")])
    host.goal_is("write it")
    assert (host.goal.status, host.goal.code) == ("waiting", "usage_limit")
    assert 3_600 < host.goal.resume_at - time.time() < 3_700
    assert host.rt.event_queue.empty()

    host.goal.resume_at = time.time()  # the hour is over
    goals.restore_goal(host.rt)
    host.catch_up()
    assert host.goal.status == "done"
    resumed = next(item for item in host.turns() if item.payload.get("wake"))
    assert resumed.payload["wake"] == {"name": "goal", "text": ""}


def test_a_limit_without_an_end_and_an_error_nobody_can_wait_for_only_pause(host):
    first = host([raising(LimitError())])
    first.goal_is("write it")
    assert (first.goal.status, first.goal.code) == ("paused", "usage_limit")


def test_a_failure_that_passes_is_tried_again_a_few_times(host, monkeypatch):
    monkeypatch.setattr(goals, "_RETRY_SECONDS", (0.0, 0.0))
    host = host([raising(ServerError()), raising(ServerError()), raising(ServerError())])
    host.goal_is("write it")
    assert (host.goal.status, host.goal.code, host.answers) == ("paused", "error", [])


def test_a_check_that_fails_is_no_verdict(host):
    host = host(["1"], [raising(LimitError(resets_at=time.time() + 60))])
    host.goal_is("write it")
    assert (host.goal.status, host.goal.code) == ("waiting", "usage_limit")


def test_a_check_that_breaks_pauses_instead_of_hanging(host, monkeypatch):
    monkeypatch.setattr(goals, "work_record", lambda *_: 1 / 0)
    host = host(["1"])
    host.goal_is("write it")
    assert (host.goal.status, host.goal.code) == ("paused", "error") and not host.rt.services.goal_clock.judging


def test_the_check_waits_for_background_work(host):
    host = host(["Started.", "It passed."], [("met", "ok")])
    host.running = ["pytest"]
    host.goal_is("run the tests")
    assert host.goal.status == "active" and host.records == []
    host.running = []
    host.ended("tests", host.session.active_run_id)
    assert (host.goal.status, host.goal.turns) == ("done", 2)


def test_work_that_ends_without_a_turn_does_not_leave_the_goal_waiting(host):
    host = host(["Started."], [("met", "ok")])
    host.running = ["pytest"]
    host.goal_is("run the tests")
    host.running = []
    process_session_event(host.rt, "TASK_DONE", "unknown")
    assert (host.goal.status, host.goal.turns) == ("done", 1)


def test_long_background_work_is_looked_at(host):
    host = host(["Started.", "Still going."])
    host.running = ["pytest"]
    host.goal_is("run the tests")
    host.rt.services.goal_clock.ask()  # half an hour later
    host.catch_up()
    assert any("Background work" in str(message.get("content")) for message in host.requests[1])


def test_it_needs_agent_mode(host):
    host = host(["1"])
    modes = host.session.authorization
    host.answers[0] = lambda: modes.set_modes(permission_mode=None, interaction_mode="plan") or "1"
    host.goal_is("write it")
    assert (host.goal.status, host.goal.code) == ("paused", "mode")
    goals.clear_goal(host.rt)
    host.goal_is("write it")
    assert host.goal is None and any("Agent mode" in text for text in host.notices)


def test_only_the_latest_time_counts():
    events = queue.Queue()
    clock = GoalClock(events)
    clock.ask()
    clock.ask()
    first, second = events.get()[1], events.get()[1]
    assert (clock.is_current(first), clock.is_current(second)) == (False, True)
    clock.cancel()
    assert not clock.is_current(second)
    clock.ask(time.time() + 0.05)
    assert clock.is_current(events.get(timeout=5)[1])
    clock.close()
    clock.ask()
    assert events.empty()


def test_a_saved_goal_is_there_again_and_does_not_start_by_itself(tmp_path):
    session = Session.create("root", tmp_path)
    session.goal = Goal("write it", max_turns=5, turns=2, missing="the tests")
    saved = json.loads(json.dumps(_serialize_session(session)))
    opened = _deserialize_session(saved)
    assert opened.goal == session.goal
    events = queue.Queue()
    goals.restore_goal(SimpleNamespace(session_state=opened, services=SimpleNamespace(goal_clock=GoalClock(events))))
    assert (opened.goal.status, opened.goal.code) == ("paused", "restarted") and events.empty()
    # A session saved before there were goals, or with one that cannot be read, still opens.
    for broken in (None, {"objective": "x", "status": "?"}, {"objective": "x", "status": "active", "turns": "2"}):
        saved["session"]["goal"] = broken
        assert _deserialize_session(saved).goal is None


def test_a_goal_names_a_session_whose_first_turn_never_began(tmp_path):
    session = Session.create(INTERACTIVE_SESSION_LABEL, tmp_path)
    session.goal = Goal("write it")
    session.begin_run("goal_continues", source="runtime_event")
    assert session.display_title() == "write it" and first_user_request(session) == "write it"
    assert _checkpoint_title(_serialize_session(session)["session"]) == "write it"


def test_the_command():
    assert parse_goal_command("/goal") == ("show", {})
    assert parse_goal_command("/goal  PAUSE ") == ("pause", {})
    assert parse_goal_command("/goal stop") == ("clear", {})
    assert parse_goal_command("/goal stop using yarn") == ("set", {"objective": "stop using yarn"})
    assert parse_goal_command("/goal --turns 20 --tokens=1.5m fix it\nall") == (
        "set", {"objective": "fix it\nall", "max_turns": 20, "max_tokens": 1_500_000},
    )
    for wrong in ("/goal --turns 2k x", "/goal --tokens lots x", "/goal --turns 0 x", "/goal --turns 3", "/goal --turns", "/goal --turns 3 --tokens", "/goal " + "x" * 4_001):
        with pytest.raises(GoalError):
            parse_goal_command(wrong)
    assert interpret_control("/goal pause").argument == "pause"
    assert interpret_control("/goal fix it") is None


def test_the_reset_time_of_a_plan_is_read():
    assert limit_reset_at(model_error_display(LimitError(resets_at=1_800_000_000), "m")[1]) == 1_800_000_000
    assert abs(limit_reset_at(model_error_display(LimitError(resets_in_seconds=60), "m")[1]) - time.time() - 60) < 5
    assert limit_reset_at(model_error_display(LimitError(), "m")[1]) is None


def test_the_record_for_the_check_keeps_the_newest_work(tmp_path):
    session = Session.create("root", tmp_path)
    for number in range(30):
        session.append_message({"role": "assistant", "content": f"{number}:" + "x" * 5_000}, source="assistant")
    record = goals.work_record(session, 0)
    assert record.startswith("[earlier work left out]") and "29:" in record and " 0:" not in record


def test_terminals_say_how_it_stands(host):
    said = []
    host = host(["1", "2"], [("not_met", "more"), ("blocked", "A key is needed.")])
    subscriber = RendererEventSubscriber(SimpleNamespace(on_system_notice=lambda text, **_: said.append(text)))
    host.goal_is("deploy it")
    for item in host.publisher.retained_events():
        if item.type == "session.goal_updated":
            subscriber(item)
    assert len(said) == 1 and said[0].endswith("A key is needed.")
    view = goals.goal_view(host.rt)
    assert goal_text(view).startswith("deploy it\n" + goal_state(view))
