"""OpenAI confirms a request at once; one it never confirms is sent again soon."""

import threading
import time

import pytest

from tests.fake_model_server import FakeModelServer, _responses, answer, silent
from wright.domain.model.llm.events import ModelRetry
from wright.domain.model.llm.model_errors import NoAnswer, is_silence
from wright.infrastructure.llm import llm as llm_module
from wright.infrastructure.llm.llm import LLMClient


@pytest.fixture
def ask(monkeypatch):
    monkeypatch.setattr(llm_module, "FIRST_SIGN_SECONDS", 0.6)

    def ask(server, *, openai=True, idle=20.0, attempts=5, seen=lambda event: None):
        client = LLMClient(server.url, "test-key", "m", context_limit=100_000, transport=server.protocol,
                           base_wait=0.01, max_attempts=attempts)
        client.idle_timeout = idle
        monkeypatch.setattr(client, "_openai_host", lambda: openai)
        events = []
        for event in client([{"role": "user", "content": "hi"}]):
            seen(event)
            events.append(event)
        return events

    return ask


def slow_thinker(handler):
    """Confirms the request, then thinks for longer than the first sign may take."""
    handler.begin_stream()
    for number, event in enumerate(_responses("done", None, "call_1", "")):
        if event is not None:
            handler.event(event)
        if number == 0:
            time.sleep(1.5)


def test_a_request_that_is_never_confirmed_is_sent_again(ask):
    # Decided by what the client did, not by the order of arrival: on a busy
    # machine the first request may be given up before it reaches the server.
    retried = threading.Event()

    def silent_at_first(handler):
        (answer("done") if retried.is_set() else silent)(handler)

    with FakeModelServer("responses", [silent_at_first] * 2) as server:
        events = ask(server, seen=lambda event: retried.set() if isinstance(event, ModelRetry) else None)
    retries = [event for event in events if isinstance(event, ModelRetry)]
    assert events[-1].content == "done"
    assert [type(event.error) for event in retries] == [NoAnswer]
    assert is_silence(retries[0].error)


def test_a_model_that_thinks_long_after_confirming_is_left_alone(ask):
    with FakeModelServer("responses", [slow_thinker]) as server:
        events = ask(server)
    assert events[-1].content == "done"
    assert len(server.requests) == 1


def test_the_second_attempt_has_the_full_time(ask):
    with FakeModelServer("responses", [silent]) as server:
        started = time.monotonic()
        with pytest.raises(Exception):  # noqa: B017 - the SDK's own timeout
            ask(server, idle=2.0)
    assert len(server.requests) == 2
    assert time.monotonic() - started > 2.4


@pytest.mark.parametrize(("protocol", "openai", "attempts"), [("responses", False, 5), ("chat", True, 5), ("responses", True, 1)])
def test_other_servers_and_a_single_attempt_wait_as_set(ask, protocol, openai, attempts):
    """A local model may take minutes to read a long prompt before its first word."""
    def late(handler):
        time.sleep(1.2)
        answer("done")(handler)

    with FakeModelServer(protocol, [late]) as server:
        events = ask(server, openai=openai, attempts=attempts)
    assert events[-1].content == "done"
    assert len(server.requests) == 1
