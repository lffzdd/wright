"""A question beside the conversation: it sees the conversation and leaves it as it was."""

import json
import threading

import pytest

from tests.test_session_service import _runtime
from wright.application.agent.aside import AsideError, closed_calls
from wright.application.composition.agent_factory import create_agent
from wright.application.session.service import SessionService
from wright.application.session_runtime.errors import SessionServiceError
from wright.domain.model.llm.events import ContentDelta, ContentDone
from wright.domain.model.session import Session


class Model:
    """Streams scripted replies; one that is an event waits for it after the first piece."""

    context_limit = 128_000
    model = "fake"

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []

    def __call__(self, request, **_kwargs):
        self.requests.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, ContentDone):
            yield reply
            return
        text, started, gate = reply if isinstance(reply, tuple) else (reply, None, None)
        half = len(text) // 2
        yield ContentDelta(text[:half])
        if gate is not None:
            started.set()
            assert gate.wait(5)
        yield ContentDelta(text[half:])
        yield ContentDone(text, finish_reason="stop")


def _ask(agent, question, earlier=(), **options):
    return agent.answer_aside(
        question, earlier, **{"running": False, "on_piece": lambda _piece: None, "is_cancelled": lambda: False, **options},
    )


def test_the_answer_sees_the_conversation_and_is_not_written_to_it(tmp_path):
    session = Session.create("aside", tmp_path)
    model = Model("I changed total() because of rounding.", "Rounding.")
    agent = create_agent(model, [], session)
    agent.run("fix the total")
    before = json.dumps(session.messages)

    assert _ask(agent, "why that file?", [("what else?", "nothing")]) == "Rounding."

    assert json.dumps(session.messages) == before
    main, aside = model.requests
    sent = [message["content"] for message in aside.messages]
    assert "I changed total() because of rounding." in sent
    assert sent[-1].endswith("why that file?")
    assert "what else?" in sent[-1] and "nothing" in sent[-1]
    # The same beginning, tools and key, so the provider's cached prefix is used.
    assert aside.messages[0] == main.messages[0]
    assert aside.tools == main.tools
    assert aside.metadata == main.metadata


def test_asking_while_the_reply_is_written_leaves_that_reply_alone(tmp_path):
    session = Session.create("aside", tmp_path)
    started, gate = threading.Event(), threading.Event()
    model = Model(("Reading the cart first.", started, gate), "It is reading.")
    agent = create_agent(model, [], session)
    turn = threading.Thread(target=agent.run, args=("fix the total",))
    turn.start()
    try:
        assert started.wait(5)
        assert _ask(agent, "what now?", running=True) == "It is reading."
    finally:
        gate.set()
        turn.join(5)
    asked = model.requests[1].messages[-1]["content"]
    assert "Reading the" in asked and "not interrupted" in asked
    replies = [message["content"] for message in session.messages if message["role"] == "assistant"]
    assert replies == ["Reading the cart first."]


def test_calls_without_a_result_yet_get_a_stand_in():
    call = {"role": "assistant", "content": "", "tool_calls": [{"id": "a"}, {"id": "b"}]}
    done = {"role": "tool", "tool_call_id": "a", "content": "ok"}
    note = {"role": "user", "content": "note"}

    closed = closed_calls([call, done, note])

    assert closed[:2] == [call, done] and closed[3] == note
    assert closed[2]["tool_call_id"] == "b" and "not finished" in closed[2]["content"]
    assert closed_calls([call, done, {**done, "tool_call_id": "b"}, note])[2:] == [{**done, "tool_call_id": "b"}, note]


def test_a_reply_that_only_calls_a_tool_is_asked_for_words(tmp_path):
    call = ContentDone("", tool_calls=[{"id": "x", "function": {"name": "read", "arguments": "{}"}}], finish_reason="tool_calls")
    session = Session.create("aside", tmp_path)
    model = Model(call, "In words.", call, call)
    agent = create_agent(model, [], session)

    assert _ask(agent, "why?") == "In words."
    assert "did not run" in model.requests[1].messages[-1]["content"]
    with pytest.raises(AsideError):
        _ask(agent, "why?")


class Answers:
    """Stands in for the agent: answers when told to."""

    def __init__(self):
        self.gate = threading.Event()
        self.error = None
        self.earlier = []

    def __call__(self, question, earlier, *, running, on_piece, is_cancelled):
        self.earlier.append(list(earlier))
        on_piece("half ")
        while not self.gate.wait(0.01):
            if is_cancelled():
                return "half"
        if self.error:
            raise self.error
        return f"half of {question}"


@pytest.fixture
def desk():
    runtime = _runtime()
    runtime.agent.answer_aside = answers = Answers()
    service = SessionService(runtime, event_processor=lambda *_: False, shutdown=lambda _: None)
    changed = threading.Event()
    runtime.publisher.add_sink(lambda event: changed.set() if event and event.type == "aside.updated" else None)

    def settled():
        while True:
            items = runtime.publisher.display.view()["asides"]
            if all(item["status"] != "running" for item in items):
                return items
            changed.clear()
            assert changed.wait(5)

    return service.asides, answers, settled


def test_questions_are_answered_in_turn_and_know_the_earlier_ones(desk):
    asides, answers, settled = desk
    asides.ask("one")
    with pytest.raises(SessionServiceError) as refused:
        asides.ask("two")
    assert refused.value.display_code == "error.aside_busy"
    answers.gate.set()
    assert [(item["answer"], item["status"]) for item in settled()] == [("half of one", "done")]
    asides.ask("two")
    assert [item["answer"] for item in settled()] == ["half of one", "half of two"]
    assert answers.earlier[1] == [("one", "half of one")]


def test_a_stopped_answer_keeps_what_arrived(desk):
    asides, _answers, settled = desk
    asides.ask("one")
    asides.stop()
    (item,) = settled()
    assert (item["answer"], item["status"]) == ("half", "stopped")


def test_a_failed_answer_says_why(desk):
    asides, answers, settled = desk
    answers.error = RuntimeError("the line is down")
    answers.gate.set()
    asides.ask("one")
    (item,) = settled()
    assert item["status"] == "failed" and item["answer"] == "half "
    assert item["error_code"] == "error.aside_failed" and "the line is down" in item["error_params"]["detail"]


def test_clearing_while_an_answer_is_written_leaves_nothing_behind(desk):
    asides, answers, settled = desk
    asides.ask("one")
    asides.clear()
    assert settled() == []
    answers.gate.set()
    asides.ask("two")
    assert [item["question"] for item in settled()] == ["two"]
    assert answers.earlier[-1] == []
