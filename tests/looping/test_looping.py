import json
import queue
import threading
import time
from types import SimpleNamespace

import pytest

from tests.responses import event, response
from wright.application.composition.agent_factory import create_agent
from wright.application.session.dispatch import (
    dispatch_slash,
    process_session_event,
)
from wright.application.session_runtime.loops import (
    LoopError,
    SessionLoops,
    parse_interval,
    parse_loop_command,
    short_interval,
)
from wright.domain.model.scheduling import TriggerSpec, ends_at
from wright.domain.model.session import Session
from wright.infrastructure.persistence.autonomy_store import AutonomyStore
from wright.interfaces.i18n import present, set_locale

PAST = TriggerSpec("once", run_at=1.0)


class ScriptLLM:
    context_limit = 128_000

    def __init__(self, answers):
        self.answers = list(answers)

    def __call__(self, messages, **kwargs):
        yield event(response(content=self.answers.pop(0), calls=[]))


class Conversation:
    """One conversation of a project, as a process has it open."""

    def __init__(self, tmp_path, session_id="talk", stop_turn=lambda: None):
        self.store = AutonomyStore(tmp_path / "tasks.sqlite3", session_id=session_id, workspace_dir=tmp_path)
        self.events = queue.Queue()
        self.idle = threading.Event()
        self.idle.set()
        self.loops = SessionLoops(self.store, self.events, self.idle, poll_interval=0.02, stop_turn=stop_turn)

    def due(self):
        kind, run_id = self.events.get(timeout=10)
        assert kind == "LOOP_DUE"
        return run_id

    def close(self):
        self.loops.close()
        self.store.close()


@pytest.fixture
def talk(tmp_path):
    opened = Conversation(tmp_path)
    yield opened
    opened.close()


def _runtime(session, talk, agent):
    return SimpleNamespace(
        session_state=session, agent=agent, agent_idle=talk.idle, cancellation_event=threading.Event(),
        services=SimpleNamespace(loop_registry=talk.loops, job_scheduler=None, agent_background=None),
        publisher=SimpleNamespace(publish=lambda *_a, **_k: None),
        event_renderer=SimpleNamespace(on_system_notice=lambda *_a, **_k: None),
    )


def test_it_goes_on_in_the_conversation_without_resetting_goal_or_plan(tmp_path, talk):
    session = Session.create("keep this goal", tmp_path)
    agent = create_agent(ScriptLLM(["initial answer", "the deploy is fine"]), [], session)
    assert agent.run("keep this goal") == "initial answer"
    session.plan_manager.apply_steps([{"title": "watch ci", "status": "pending"}])
    original_plan = session.plan_manager.snapshot()
    created = talk.store.create_job(name="deploy", prompt="check deploy", trigger=PAST, action="here")

    talk.loops.start()
    process_session_event(_runtime(session, talk, agent), "LOOP_DUE", talk.due())

    assert session.current_goal() == "keep this goal"
    assert session.plan_manager.snapshot() == original_plan
    told = json.loads(session.wire_messages()[-2]["content"])["runtime_event"]
    assert told["type"] == "loop_due"
    assert told["loop"] == {"id": created.id, "name": "deploy", "prompt": "check deploy", "tick": 1}
    [run] = talk.store.list_runs(created.id).records
    assert (run.status, run.result) == ("completed", "the deploy is fine")
    assert talk.idle.is_set()


def test_what_repeats_ends_after_thirty_days_and_the_agent_is_told(talk):
    job = talk.store.create_job(name="CI", prompt="Look at CI", trigger=TriggerSpec("interval", every_seconds=600), action="here")
    end = job.created_at + 30 * 86_400
    [run_id] = talk.store.due_here(now=end - 700)
    assert "last" not in talk.loops.runtime_event(talk.store.start_here(run_id))["loop"]
    talk.store.finish_here(run_id, status="completed", now=end - 600)

    [run_id] = talk.store.due_here(now=end + 5)
    assert "30 days" in talk.loops.runtime_event(talk.store.start_here(run_id))["loop"]["last"]
    talk.store.finish_here(run_id, status="completed", now=end + 6)

    assert talk.store.get_job(job.id).status == "completed"
    assert talk.store.due_here(now=end + 90 * 86_400) == []


def test_only_what_repeats_in_a_conversation_ends_by_itself(talk):
    daily = TriggerSpec("cron", cron="0 9 * * *")
    later = time.time() + 40 * 86_400
    reminder = talk.store.create_job(name="a", prompt="a", trigger=daily, action="notify")
    alone = talk.store.create_job(name="b", prompt="b", trigger=daily, action="new")
    once = talk.store.create_job(name="c", prompt="c", trigger=TriggerSpec("once", run_at=later), action="here")
    assert [ends_at(job) for job in (reminder, alone, once)] == [None, None, None]
    [run_id] = talk.store.due_here(now=later)
    assert "last" not in talk.store.get_run(run_id).trigger_payload


def test_a_busy_conversation_makes_up_for_what_it_missed_once(talk):
    talk.idle.clear()
    job = talk.store.create_job(name="ci", prompt="poll ci", trigger=TriggerSpec("interval", every_seconds=5, start_at=1.0), action="here")
    talk.loops.start()
    time.sleep(0.2)
    assert talk.events.empty()
    talk.idle.set()
    run_id = talk.due()
    time.sleep(0.2)
    assert talk.events.empty()
    assert talk.loops.begin(run_id).job_id == job.id
    before = time.time()
    talk.loops.finish(run_id, status="completed")
    # The pause counts from the end of a turn, however long that took.
    assert talk.store.get_job(job.id).next_run_at >= before + 5


def test_what_came_due_while_it_was_closed_waits_for_it(tmp_path):
    first = Conversation(tmp_path)
    job = first.store.create_job(name="ci", prompt="poll ci", trigger=TriggerSpec("interval", every_seconds=60, start_at=1.0), action="here")
    first.close()

    other = Conversation(tmp_path, "another")
    other.loops.start()
    time.sleep(0.2)
    assert other.events.empty() and other.loops.list_loops() == []
    other.close()

    again = Conversation(tmp_path)
    again.loops.start()
    assert again.loops.begin(again.due()).job_id == job.id
    time.sleep(0.1)
    assert again.events.empty()
    again.close()


def test_what_a_crash_left_running_is_not_repeated(tmp_path):
    first = Conversation(tmp_path)
    first.store.create_job(name="once", prompt="publish", trigger=PAST, action="here")
    first.loops.start()
    run_id = first.due()
    first.loops.begin(run_id)
    first.close()

    again = Conversation(tmp_path)
    again.loops.start()
    time.sleep(0.1)
    assert again.events.empty()
    assert again.store.get_run(run_id).status == "unknown"
    again.close()


def test_one_that_was_stopped_while_it_waited_does_not_start(talk):
    job = talk.store.create_job(name="ci", prompt="poll", trigger=TriggerSpec("interval", every_seconds=5, start_at=1.0), action="here")
    talk.loops.start()
    run_id = talk.due()
    talk.loops.stop(job.id)
    assert talk.loops.begin(run_id) is None
    assert talk.loops.list_loops() == []


def test_stopping_its_run_on_the_page_stops_the_turn(tmp_path):
    stopped = threading.Event()
    talk = Conversation(tmp_path, stop_turn=stopped.set)
    talk.store.create_job(name="ci", prompt="poll", trigger=PAST, action="here")
    talk.loops.start()
    run_id = talk.due()
    talk.idle.clear()
    talk.loops.begin(run_id)
    assert not stopped.is_set()
    talk.store.cancel_run(run_id, "enough")
    assert stopped.wait(10)
    talk.loops.finish(run_id, status="cancelled")
    assert talk.store.get_run(run_id).status == "cancelled"
    talk.close()


def test_close_stops_the_thread(talk):
    talk.loops.start()
    thread = talk.loops._thread
    assert thread is not None and thread.is_alive()
    talk.loops.close()
    assert not thread.is_alive()


def test_a_short_interval_and_too_many_are_refused(talk):
    with pytest.raises(LoopError, match=">= 5"):
        talk.loops.create(prompt="too fast", interval_seconds=4)
    for index in range(20):
        talk.loops.create(prompt=f"job {index}", interval_seconds=5)
    with pytest.raises(LoopError, match="at most 20"):
        talk.loops.create(prompt="one more", interval_seconds=5)


def test_parse_loop_command_and_interval_units():
    assert parse_interval("30s") == 30
    assert parse_interval("5m") == 300
    assert parse_interval("2h") == 7200
    assert parse_loop_command("/loop list") == ("list", None)
    action, payload = parse_loop_command("/loop 10s check deploy")
    assert action == "create"
    assert payload == (10.0, "check deploy")
    action, loop_id = parse_loop_command("/loop stop loop_ab12")
    assert action == "stop" and loop_id == "loop_ab12"
    assert parse_loop_command("/loop") == ("list", None)  # nothing else could be meant
    with pytest.raises(ValueError, match="Usage:"):
        parse_loop_command("/loop 5m")
    assert [short_interval(seconds) for seconds in (45, 90, 300, 7200, 86400)] == ["45s", "90s", "5m", "2h", "1d"]


def _typed(talk):
    """A session for typed commands, and what it says to the person."""
    said = []
    return SimpleNamespace(
        services=SimpleNamespace(loop_registry=talk.loops, job_scheduler=None),
        event_renderer=SimpleNamespace(
            on_system_notice=lambda text, code="", params=None: said.append(present(code, params, fallback=text))),
    ), said


@pytest.mark.parametrize(("text", "shown"), [
    ("/loop", "没有正在运行的循环。用 /loop 5m 要做的事 创建一个。"),
    ("/loop 5m", "用法：/loop 5m 要做的事  |  /loop list  |  /loop stop ID"),
    ("/loop soon check", "soon 不是有效的间隔。写成 30s、5m 或 2h 这样。"),
    ("/loop 1s check", "间隔至少要 5s。"),
    ("/loop stop nope", "没有循环 nope。用 /loop list 查看正在运行的循环。"),
    ("/event", "用法：/event 名称 [JSON 对象]"),
    ("/event deploy {", '事件名称后面要写 JSON 对象，例如 {"key": 1}。'),
    ("/event deploy", "这个会话不能用 /event。"),
])
def test_what_a_command_answers_is_in_the_language_of_the_person(text, shown, talk):
    set_locale("zh-CN")
    rt, said = _typed(talk)
    assert dispatch_slash(text, rt)
    assert said == [shown]


def test_a_loop_says_how_to_stop_it(talk):
    set_locale("en")
    rt, said = _typed(talk)
    dispatch_slash("/loop 5m check the build", rt)
    dispatch_slash("/loop", rt)
    loop_id = talk.loops.list_loops()[0].id
    assert said == [
        f"Loop {loop_id} runs every 5m: check the build\nTo stop it: /loop stop {loop_id}",
        f"  {loop_id}  every 5m  ·  ran 0 times  ·  check the build",
    ]
