"""A turn that an event starts, not a person, is shown, can be stopped and ends like any other."""

import queue
import threading
from types import SimpleNamespace

import pytest

from tests.responses import event, response
from wright.application.composition.agent_factory import create_agent
from wright.application.session.dispatch import process_session_event
from wright.application.session.history_projection import project_history, seed_ids
from wright.application.session_runtime.events import SessionEvents
from wright.application.session_runtime.loops import SessionLoopRegistry
from wright.application.session_runtime.publisher import EventPublisher
from wright.application.workspace.timeline import project_timeline
from wright.domain.model.session import Session


class Host:
    """A session with a real agent, its event queue consumer and what every interface is told."""

    def __init__(self, folder, answers):
        self.session = Session.create("root", folder)
        self.publisher = EventPublisher(project_id="project", session_id=self.session.session_id)
        self.stop = threading.Event()
        self.answers, self.asked, self.notices = list(answers), [], []
        self.done = {}
        host = self

        class Model:
            context_limit = 128_000

            def __call__(self, messages, **kwargs):
                answer = host.answers.pop(0)
                host.asked.append(answer)
                if callable(answer):
                    answer = answer()
                yield event(response(content=answer, calls=[]))

        self.agent = create_agent(
            Model(), [], self.session, SessionEvents(self.publisher), cancellation_check=self.stop.is_set,
        )
        idle = threading.Event()
        idle.set()
        self.due = queue.Queue()
        self.loops = SessionLoopRegistry(self.due, idle, min_interval=0.05)
        self.rt = SimpleNamespace(
            session_state=self.session, agent=self.agent, agent_idle=idle, publisher=self.publisher,
            cancellation_event=self.stop, lifecycle=SimpleNamespace(has_context=lambda: False),
            services=SimpleNamespace(loop_registry=self.loops, job_scheduler=None, agent_background=None),
            runtime_resources=SimpleNamespace(commands=SimpleNamespace(notice=self.done.get)),
            event_renderer=SimpleNamespace(on_system_notice=lambda text, **_: self.notices.append(text)),
        )

    def say(self, text):
        process_session_event(self.rt, "USER_INPUT", {"prompt": text, "command_id": "typed"})
        return self.session.active_run_id

    def ended(self, command, run_id):
        self.done[command] = {"type": "task_notification", "task": {
            "object": "command", "command_id": command, "run_id": run_id, "status": "completed", "description": f"run {command}",
        }}
        process_session_event(self.rt, "TASK_DONE", command)

    def loop(self, prompt):
        self.loops.start()
        try:
            self.loops.create(prompt=prompt, interval_seconds=0.05)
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
