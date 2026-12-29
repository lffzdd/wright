"""A turn that an event starts, not a person, is shown, can be stopped and ends like any other."""

import queue
import threading
from types import SimpleNamespace

import pytest

from tests.responses import event, response
from wright.application.composition.agent_factory import create_agent
from wright.application.session.dispatch import process_session_event
from wright.application.session.history_projection import project_history, seed_ids
from wright.application.session.notices import EndedMeanwhile
from wright.application.session_runtime.events import SessionEvents
from wright.application.session_runtime.loops import SessionLoops
from wright.application.session_runtime.publisher import EventPublisher
from wright.application.workspace.timeline import project_timeline
from wright.domain.model.command import STOPPED_BY_USER
from wright.domain.model.scheduling import TriggerSpec
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolAccess, ToolResult
from wright.domain.model.tool_definition import Tool
from wright.infrastructure.persistence.autonomy_store import AutonomyStore


class Host:
    """A session with a real agent, its event queue consumer and what every interface is told."""

    def __init__(self, folder, answers):
        self.session = Session.create("root", folder)
        self.publisher = EventPublisher(project_id="project", session_id=self.session.session_id)
        self.stop = threading.Event()
        self.answers, self.asked, self.notices, self.requests = list(answers), [], [], []
        self.done = {}
        host = self

        class Model:
            context_limit = 128_000

            def __call__(self, messages, **kwargs):
                host.requests.append(list(messages))
                answer = host.answers.pop(0)
                host.asked.append(answer)
                if callable(answer):
                    answer = answer()
                if isinstance(answer, dict):
                    yield event(response(content=None, calls=[answer]))
                else:
                    yield event(response(content=answer, calls=[]))

        def work(args, _runtime):
            # Something started earlier ends while this tool runs.
            self.put(args["ends"], self.session.active_run_id)
            return ToolResult.success("worked")

        tool = Tool(
            name="work", description="work", call=work, access_descriptor=lambda _args: ToolAccess.internal_read(),
            parameters={"type": "object", "properties": {"ends": {"type": "string"}}},
        )
        self.agent = create_agent(
            Model(), [tool], self.session, SessionEvents(self.publisher), cancellation_check=self.stop.is_set,
        )
        idle = threading.Event()
        idle.set()
        self.due = queue.Queue()
        self.jobs = AutonomyStore(folder / "tasks.sqlite3", session_id=self.session.session_id, workspace_dir=folder)
        self.loops = SessionLoops(self.jobs, self.due, idle, poll_interval=0.02)
        self.rt = SimpleNamespace(
            session_state=self.session, agent=self.agent, agent_idle=idle, publisher=self.publisher,
            cancellation_event=self.stop, event_queue=queue.Queue(), lifecycle=SimpleNamespace(has_context=lambda: False),
            services=SimpleNamespace(loop_registry=self.loops, job_scheduler=None, agent_background=None),
            runtime_resources=SimpleNamespace(commands=SimpleNamespace(notice=self.done.get)),
            event_renderer=SimpleNamespace(on_system_notice=lambda text, **_: self.notices.append(text)),
        )

        self.agent.ended_meanwhile = EndedMeanwhile(self.rt)

    def say(self, text):
        process_session_event(self.rt, "USER_INPUT", {"prompt": text, "command_id": "typed"})
        return self.session.active_run_id

    def put(self, command, run_id):
        self.done[command] = {"type": "task_notification", "task": {
            "object": "command", "command_id": command, "run_id": run_id, "status": "completed", "description": f"run {command}",
        }}
        self.rt.event_queue.put(("TASK_DONE", command))

    def ended(self, command, run_id):
        self.put(command, run_id)
        self.catch_up()

    def catch_up(self):
        while not self.rt.event_queue.empty():
            process_session_event(self.rt, *self.rt.event_queue.get())

    def loop(self, prompt):
        self.loops.start()
        try:
            self.jobs.create_job(name=prompt, prompt=prompt, trigger=TriggerSpec("once", run_at=1.0), action="here")
            process_session_event(self.rt, *self.due.get(timeout=10))
        finally:
            self.loops.close()

    def turns(self):
        return [item for item in self.publisher.retained_events() if item.type.startswith("turn.")]


@pytest.fixture
def host(tmp_path):
    return lambda *answers: Host(tmp_path, answers)


def shown(items):
    return [(item["kind"], item.get("role") or item.get("name") or item.get("status"), item.get("text", "")) for item in items]


def test_every_interface_follows_a_turn_that_a_background_command_started(host):
    seen = []
    host = host("Started.", lambda: seen.append(host.publisher.display.view()["active_turn"]) or "It passed.")
    host.ended("tests", host.say("run the tests"))

    assert [(item.type, item.payload["command_id"]) for item in host.turns()] == [
        ("turn.started", "typed"), ("turn.completed", "typed"), ("turn.started", ""), ("turn.completed", ""),
    ]
    woken = host.turns()[2]
    assert woken.payload["wake"] == {"name": "command", "text": "run tests"}
    # A page that loads now sees it at work.
    assert seen[0]["turn_id"] == woken.turn_id
    assert shown(seen[0]["timeline"]) == [("wake", "command", "run tests")]
    assert host.rt.agent_idle.is_set()

    items = project_timeline(host.session)
    assert shown(items) == [
        ("text", "user", "run the tests"), ("text", "assistant", "Started."),
        ("wake", "command", "run tests"), ("text", "assistant", "It passed."),
    ]
    # Each of the two turns has its own totals and message ids.
    assert [item["id"] for item in items if "turn_elapsed_ms" in item] == [items[1]["id"], items[3]["id"]]
    assert host.turns()[3].payload["message_ids"] == [{"id": items[3]["id"], "role": "assistant"}]
    history = project_history(host.session, *seed_ids(host.session))
    assert [(item["user"], item["assistant"]) for item in history] == [("run the tests", "Started."), ("", "It passed.")]


def test_a_second_command_of_the_same_request_wakes_the_agent_too(host):
    host = host("Started both.", "One is done.", "Both are done.")
    run_id = host.say("run both")
    host.ended("one", run_id)
    host.ended("two", run_id)
    assert host.asked == ["Started both.", "One is done.", "Both are done."]


def test_a_command_of_an_earlier_request_does_not(host):
    host = host("Started.", "Something else.")
    run_id = host.say("run it")
    host.say("now this")
    host.ended("old", run_id)
    assert host.asked == ["Started.", "Something else."] and len(host.notices) == 1


def test_a_turn_nobody_typed_can_be_stopped(host):
    host = host("Started.", lambda: host.stop.set() or "never shown")
    host.ended("tests", host.say("run the tests"))
    assert host.turns()[-1].type == "turn.cancelled"
    assert shown(project_timeline(host.session))[-1] == ("status", "cancelled", "")
    # What it still waited for must not start it again.
    host.ended("more", host.session.active_run_id)
    assert host.turns()[-1].type == "turn.cancelled" and len(host.notices) == 1


def test_a_loop_runs_after_the_person_stopped_an_earlier_turn(host):
    host = host(lambda: host.stop.set() or "cut", "checked")
    host.say("do it")
    assert host.turns()[-1].type == "turn.cancelled"
    host.loop("check the deploy")
    assert host.turns()[-1].type == "turn.completed"
    assert shown(project_timeline(host.session))[-2:] == [("wake", "loop", "check the deploy"), ("text", "assistant", "checked")]


def test_a_loop_can_come_due_before_the_first_message(host):
    host = host("checked")
    host.loop("check the deploy")
    assert [item.type for item in host.turns()] == ["turn.started", "turn.completed"]
    assert host.session.current_goal() == "check the deploy"


def test_a_turn_that_cannot_run_is_reported_and_leaves_the_session_usable(host):
    host = host("Started.", "Still here.")
    run_id = host.say("go")

    def broken(_event):
        raise RuntimeError("disk full")

    works, host.agent.run_runtime_event = host.agent.run_runtime_event, broken
    host.ended("one", run_id)
    assert host.turns()[-1].type == "turn.failed" and "disk full" in host.turns()[-1].payload["error"]
    assert host.rt.agent_idle.is_set()
    host.agent.run_runtime_event = works
    host.say("hello")
    assert host.turns()[-1].type == "turn.completed"


def test_the_model_learns_during_its_turn_what_ended_in_the_background(host):
    host = host({"name": "work", "arguments": {"ends": "build"}}, {"name": "work", "arguments": {"ends": "tests"}}, "All done.")
    host.say("work on it")
    told = [[message["content"] for message in request if '"task_notification"' in str(message["content"])] for request in host.requests]
    # Each once, in the next request, after the result of the tool that ran meanwhile.
    assert [len(texts) for texts in told] == [0, 1, 2]
    assert "run build" in told[1][0] and "run tests" in told[2][1]
    assert host.requests[1][-1]["content"] == told[1][0]

    host.catch_up()
    assert [item.type for item in host.turns()] == ["turn.started", "turn.completed"]  # no turn only about them
    # The person sees one turn, not a message they never wrote.
    assert [entry[0] for entry in shown(project_timeline(host.session))] == ["text", "tool", "tool", "text"]


def test_two_endings_at_once_need_one_turn(host):
    host = host("Started both.", "Both are done.")
    run_id = host.say("run both")
    host.put("one", run_id)
    host.put("two", run_id)
    host.catch_up()
    assert host.asked == ["Started both.", "Both are done."]


def test_an_ending_too_long_to_tell_whole_is_still_told_once(host):
    host = host({"name": "work", "arguments": {"ends": "build"}}, {"name": "work", "arguments": {"ends": "tests"}}, "Done.")
    put = host.put

    def noisy(command, run_id):
        put(command, run_id)
        host.done[command]["task"]["output"] = "\x1b" * 4_000  # six characters each in JSON

    host.put = noisy
    host.say("work on it")
    host.catch_up()
    last = [message["content"] for message in host.requests[-1] if '"runtime_event"' in str(message["content"])]
    assert len(last) == 2 and "build" in last[0] and "tests" in last[1]
    assert len(host.asked) == 3


@pytest.mark.parametrize("how", ["earlier request", "stopped by the person", "turn was stopped"])
def test_what_did_not_wake_the_agent_is_told_with_the_next_message(host, how):
    host = host(*(["Started.", "Something else."] if how == "earlier request" else ["Started."]), "I know.", "Still.")
    run_id = host.say("run it")
    if how == "earlier request":
        host.say("now this")
    host.put("build", run_id)
    if how == "stopped by the person":
        host.done["build"]["task"].update(status="cancelled", cancel_reason=STOPPED_BY_USER)
    if how == "turn was stopped":
        host.session.current_run().status = "cancelled"
    host.catch_up()
    assert "run build" not in str(host.requests[-1])

    host.say("how did it go?")
    assert "run build" in host.requests[-1][-1]["content"]
    host.say("sure?")
    assert str(host.requests[-1]).count("run build") == 1  # once


def test_a_turn_that_did_its_work_may_end_without_a_word(host):
    host = host({"name": "work", "arguments": {"ends": "x"}}, "", "")
    host.say("work on it, say nothing")
    assert host.turns()[-1].type == "turn.completed"
    # Asked once, in case the reply got lost, and not to do it all again.
    assert "do not repeat" in host.requests[-1][-1]["content"].lower()


def test_an_empty_reply_without_any_work_is_still_a_failure(host):
    host = host("", "", "")
    host.say("work on it")
    assert host.turns()[-1].type == "turn.failed"
