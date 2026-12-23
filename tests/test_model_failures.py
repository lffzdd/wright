"""What a failing model endpoint does to a turn, over real HTTP and all three protocols."""

import json
import threading
import time

import pytest

from tests.fake_model_server import (
    PROTOCOLS,
    FakeModelServer,
    answer,
    drop,
    failure,
    raw,
    silent,
)
from wright.application.agent import model_turn
from wright.application.composition.agent_factory import create_agent
from wright.application.session_runtime.events import SessionEvents
from wright.application.session_runtime.publisher import EventPublisher
from wright.domain.model.llm.events import ContentDelta, ContentDone, ModelRetry
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolAccess, ToolResult
from wright.domain.model.tool_definition import Tool
from wright.infrastructure.llm.attempts import server_wait
from wright.infrastructure.llm.llm import LLMClient

pytestmark = pytest.mark.parametrize("protocol", PROTOCOLS)
FILTERED = {"chat": "content_filter", "responses": "content_filter", "messages": "refusal"}
TOO_LONG = {"chat": "length", "responses": "max_output_tokens", "messages": "max_tokens"}


def client(server, *, base_wait=0.01, idle=5.0, attempts=5):
    llm = LLMClient(
        server.url, "test-key", "m", context_limit=100_000, transport=server.protocol,
        base_wait=base_wait, max_attempts=attempts,
    )
    llm.idle_timeout = idle
    return llm


def ask(llm):
    return list(llm([{"role": "user", "content": "hi"}]))


def wait_until(ready, seconds=10):
    deadline = time.monotonic() + seconds
    while not ready():
        assert time.monotonic() < deadline
        time.sleep(0.02)


class Turn:
    """One agent turn against the server, with every event it published."""

    def __init__(self, tmp_path, llm, tools=()):
        self.session = Session.create("hi", tmp_path)
        self.session.model_name = "local/m"
        self.publisher = EventPublisher(project_id="p", session_id=self.session.session_id)
        self.events = []
        self.publisher.add_listener(self.events.append)
        self.stop = threading.Event()
        self.agent = create_agent(llm, list(tools), self.session, events=SessionEvents(self.publisher))

    def run(self):
        self.answer = self.agent.run("hi", cancellation_check=self.stop.is_set)
        return self

    @property
    def error(self):
        return self.session.run_failure()[0]

    def notices(self):
        return [event.payload.get("code") for event in self.events if event.type == "system.notice"]


@pytest.mark.parametrize("step", [failure(503, "busy"), failure(429, "slow", code="rate_limit_exceeded"), drop])
def test_a_passing_failure_is_retried_and_announced(protocol, step):
    with FakeModelServer(protocol, [step, step, answer("done")]) as server:
        events = ask(client(server))
    assert [(e.attempt, e.attempts) for e in events if isinstance(e, ModelRetry)] == [(2, 5), (3, 5)]
    assert events[-1].content == "done"
    assert len(server.requests) == 3


@pytest.mark.parametrize(("step", "requests"), [
    (failure(500), 5),
    (failure(429, "over quota", code="insufficient_quota"), 1),
    (failure(429, "slow", headers={"retry-after": "3600"}), 1),
    (failure(401), 1), (failure(403), 1), (failure(400), 1),
    (raw(200, b"<html>sign in</html>"), 2),
])
def test_how_often_a_lasting_failure_is_sent(protocol, step, requests):
    with FakeModelServer(protocol, [step]) as server, pytest.raises(Exception):  # noqa: B017 - the SDK's own types
        ask(client(server))
    assert len(server.requests) == requests


def test_the_wait_the_provider_asks_for_is_kept(protocol):
    with FakeModelServer(protocol, [failure(429, headers={"retry-after-ms": "400"}), answer("done")]) as server:
        ask(client(server))
    assert 0.4 <= server.times[1] - server.times[0] < 1.5


@pytest.mark.parametrize("step", [answer("part", cut="hang"), silent, failure(429, headers={"retry-after": "30"})])
def test_stop_works_while_the_model_is_silent_or_wright_waits(protocol, step, tmp_path):
    with FakeModelServer(protocol, [step]) as server:
        turn = Turn(tmp_path, client(server, idle=60))
        stopped = []

        def stop():
            wait_until(lambda: server.requests)
            time.sleep(0.3)
            stopped.append(time.monotonic())
            turn.stop.set()

        threading.Thread(target=stop, daemon=True).start()
        turn.run()
        assert time.monotonic() - stopped[0] < 2
    assert turn.session.current_run_status() == "cancelled"
    assert len(server.requests) == 1


def test_a_silent_model_is_mentioned_and_then_given_up(protocol, tmp_path, monkeypatch):
    monkeypatch.setattr(model_turn, "SILENCE_NOTICE_SECONDS", 0.2)
    with FakeModelServer(protocol, [silent]) as server:
        turn = Turn(tmp_path, client(server, idle=1.5)).run()  # far apart, for a busy computer
    assert turn.error == "error.model_silent"
    assert turn.notices() == ["notice.model_silent", "notice.model_retry", "notice.model_silent"]


def test_a_broken_reply_is_kept_and_asked_for_again(protocol, tmp_path):
    with FakeModelServer(protocol, [answer("first half ", cut="drop"), answer("the whole answer")]) as server:
        turn = Turn(tmp_path, client(server)).run()
    assert turn.answer == "the whole answer"
    assert "notice.model_reply_cut" in turn.notices()
    assert "first half" in json.dumps(server.requests[1])
    # Two separate model turns, so no interface joins the two texts.
    signals = [event for event in turn.events if event.payload.get("turn_signal") == "model_turn_started"]
    assert len(signals) == 2


def test_a_reply_that_goes_silent_midway_is_treated_as_broken(protocol, tmp_path):
    with FakeModelServer(protocol, [answer("half ", cut="hang"), answer("whole")]) as server:
        assert Turn(tmp_path, client(server, idle=0.5)).run().answer == "whole"


@pytest.mark.parametrize("arguments", ['{"value": "x', "[1]"])
def test_a_tool_runs_only_from_a_whole_call_and_only_once(protocol, arguments, tmp_path):
    ran = []
    tool = Tool(
        "echo", "", {"type": "object", "properties": {"value": {"type": "string"}}},
        lambda args, runtime: ran.append(args["value"]) or ToolResult.success("ok"),
        access_descriptor=lambda args: ToolAccess.internal_read(),
    )
    steps = [
        answer("", call=("echo", arguments)),
        answer("looking ", call=("echo", '{"value": "x"}'), cut="drop"),
        failure(503),
        answer("", call=("echo", '{"value": "x"}'), call_id="call_2"),
        failure(503),
        answer("done"),
    ]
    with FakeModelServer(protocol, steps) as server:
        turn = Turn(tmp_path, client(server), [tool]).run()
    assert (turn.answer, ran) == ("done", ["x"])
    assert len(server.requests) == len(steps)


@pytest.mark.parametrize(("make", "code", "requests"), [
    (lambda protocol: answer("part ", cut="drop"), "error.reply_cut", 3),
    (lambda protocol: answer(""), "error.reply_invalid", 3),
    (lambda protocol: answer("part", finish=TOO_LONG[protocol]), "error.reply_too_long", 3),
    (lambda protocol: answer("", finish=FILTERED[protocol]), "error.model_refused", 1),
    (lambda protocol: failure(400, "prompt is too long: 9 tokens > 8 maximum"), "error.context_full", 1),
    (lambda protocol: failure(500), "error.model_server", 5),
])
def test_a_turn_that_gives_up_says_why(protocol, make, code, requests, tmp_path):
    with FakeModelServer(protocol, [make(protocol)]) as server:
        turn = Turn(tmp_path, client(server)).run()
        assert (turn.error, len(server.requests)) == (code, requests)
        assert turn.session.current_run().error
        # The conversation is still usable.
        server.steps = [answer("back")]
        assert turn.agent.run("continue") == "back"


def test_a_reply_cut_at_the_limit_tells_the_model_so(protocol, tmp_path):
    with FakeModelServer(protocol, [answer("part", finish=TOO_LONG[protocol]), answer("short")]) as server:
        assert Turn(tmp_path, client(server)).run().answer == "short"
    assert "output limit" in json.dumps(server.requests[1])


def test_a_stopped_stream_hangs_up(protocol):
    with FakeModelServer(protocol, [answer("part", cut="hang")]) as server:
        events = client(server, idle=1)([{"role": "user", "content": "hi"}])
        assert isinstance(next(e for e in events if isinstance(e, ContentDelta)), ContentDelta)
        events.close()
        assert server.hung_up.wait(5)


def test_a_fallback_model_takes_over_after_the_retries(protocol):
    with FakeModelServer(protocol, [failure(503)]) as broken, FakeModelServer(protocol, [answer("spare")]) as spare:
        llm = client(broken, attempts=2)
        llm.fallback_client = client(spare)
        events = ask(llm)
    assert [e.content for e in events if isinstance(e, ContentDone)] == ["spare"]


@pytest.mark.parametrize(("headers", "seconds"), [
    ({}, None), ({"retry-after": "7"}, 7), ({"retry-after-ms": "1500"}, 1.5), ({"retry-after": "soon"}, None),
    ({"retry-after": "-1"}, None), ({"retry-after": "Mon, 01 Jan 2001 00:00:00 GMT"}, None),
])
def test_retry_after_forms(protocol, headers, seconds):
    del protocol
    assert server_wait(headers) == seconds
