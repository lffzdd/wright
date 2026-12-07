from types import SimpleNamespace

from wright.application.agent import model_turn
from wright.application.composition.agent_factory import create_agent
from wright.domain.model.llm.events import ContentDelta, ContentDone, ReasoningDelta
from wright.domain.model.session import Session


def test_a_model_step_records_how_long_it_thought(tmp_path, monkeypatch):
    clock = iter(range(0, 100_000, 250))
    monkeypatch.setattr(model_turn, "time", SimpleNamespace(monotonic=lambda: next(clock) / 1_000))

    def model(_messages, **_kwargs):
        yield ReasoningDelta("Check the ")
        yield ReasoningDelta("files first.")
        yield ContentDelta("All good.")
        yield ContentDone("All good.", reasoning="Check the files first.", finish_reason="stop")

    model.context_limit = 128_000
    session = Session.create("goal", tmp_path)
    assert create_agent(model, [], session).run("look around") == "All good."

    turn = session.turns[-1]
    # Thinking runs from the first reasoning piece to the first answer piece: one tick of the clock.
    assert turn.parsed["reasoning_ms"] == 250


def test_a_step_without_reasoning_records_no_time(tmp_path):
    def model(_messages, **_kwargs):
        yield ContentDone("Hi.", finish_reason="stop")

    model.context_limit = 128_000
    session = Session.create("goal", tmp_path)
    create_agent(model, [], session).run("hello")
    assert session.turns[-1].parsed["reasoning_ms"] is None
