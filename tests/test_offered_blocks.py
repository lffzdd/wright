"""A block that the agent offers waits for the user, and comes in within the same turn."""

from __future__ import annotations

import threading

import pytest

from tests.responses import event, response
from tests.test_blocks import opened, project  # noqa: F401
from wright.application.composition.works import WorkSettings
from wright.application.session.dispatch import _run_turn
from wright.application.session.service import SessionService
from wright.application.session_runtime.interaction import RoutedPrompter
from wright.domain.model.session.block_marks import block_mark
from wright.interfaces.i18n import set_locale, t
from wright.interfaces.interaction import InteractionBroker
from wright.interfaces.rendering.offers import meant, worded
from wright.interfaces.rendering.tool import outcome


class Asked(InteractionBroker):
    """Somebody who answers each question with ``answer``, which may also do something first."""

    def __init__(self, answer):
        super().__init__()
        self.answer, self.asked = answer, []

    def request(self, kind, payload, *, validator=None, cancelled=None):
        self.asked.append(payload)
        return self.answer(cancelled) if callable(self.answer) else self.answer


def _agent(runtime, answer, blocks=("edit",)):
    """The agent offers ``blocks`` and then ends. Returns what was asked, and what each request had."""
    hub = Asked(answer)
    runtime.session_tools._prompter = RoutedPrompter(hub)
    requests = []

    class Model:
        context_limit = 128_000

        def __call__(self, messages, *, tools):
            requests.append(({tool["name"] for tool in tools}, str(messages)))
            first = len(requests) == 1
            yield event(response(calls=[{"name": "suggest_blocks", "arguments": {"blocks": list(blocks)}}]) if first
                        else response(content="done"))

    runtime.agent.llm = runtime.agent._model_turn.llm = Model()
    return hub, requests


def _result(runtime):
    return next(record.result.data for record in runtime.session_state.tool_executions.values()
                if record.call.name == "suggest_blocks")


def test_it_goes_on_with_the_block_in_the_same_turn(opened):  # noqa: F811
    runtime = opened()
    SessionService(runtime).set_blocks(["read"])
    hub, requests = _agent(runtime, "add")
    assert runtime.agent.run("change it") == "done"
    assert hub.asked[0]["blocks"] == ["edit"] and hub.asked[0]["call_id"]
    (before, _), (after, said) = requests
    assert "edit" not in before and "edit" in after and "The user added it" in said
    assert {"read", "edit"} <= {*runtime.session_state.blocks}
    assert _result(runtime)["added"] == ["edit"]
    # The card tells it, so the next message does not; taking it off again is news.
    messages = [record.message for record in runtime.session_state.message_records]
    now = runtime.session_tools.next_blocks()
    assert block_mark(messages, now, None) is None
    assert block_mark(messages, [name for name in now if name != "edit"], None)["removed"] == ["edit"]


def test_one_put_into_the_preset_comes_in_without_a_set_of_the_conversation(opened):  # noqa: F811
    runtime = opened()
    made = WorkSettings("en").save(None, {"name": "One", "blocks": ["read"]})
    SessionService(runtime).set_work(made["id"])

    def keep(_):
        WorkSettings("en").save(made["id"], {"blocks": ["read", "edit"]})
        return "add"

    _, requests = _agent(runtime, keep)
    assert runtime.agent.run("change it") == "done"
    assert "edit" in requests[1][0] and runtime.session_state.blocks is None


@pytest.mark.parametrize(("answer", "said"), [
    ("skip", "does not want it added"), ("just tell me how", "just tell me how"),
])
def test_without_it_the_agent_hears_so_and_goes_on(opened, answer, said):  # noqa: F811
    runtime = opened()
    SessionService(runtime).set_blocks(["read"])
    _, requests = _agent(runtime, answer)
    assert runtime.agent.run("change it") == "done"
    assert "edit" not in requests[1][0] and said in requests[1][1]
    assert _result(runtime)["added"] == [] and "edit" not in runtime.session_state.blocks


def test_a_message_takes_the_offer_back(opened):  # noqa: F811
    runtime = opened()
    SessionService(runtime).set_blocks(["read"])

    hub, requests = _agent(runtime, None)
    waiting = []
    queued = []
    runtime.agent.tool_dispatcher.message_check = lambda: bool(queued)

    def types(cancelled):
        waiting.append(cancelled())
        queued.append("something else")
        waiting.append(cancelled())

    hub.answer = types
    assert runtime.agent.run("change it") == "done"
    assert waiting == [False, True] and "wrote something else instead" in requests[1][1]


def test_nobody_is_waited_for_when_the_turn_started_by_itself(opened):  # noqa: F811
    runtime = opened()
    SessionService(runtime).set_blocks(["read"])
    hub, requests = _agent(runtime, "add")
    runtime.session_tools.nobody_there = True
    assert runtime.agent.run("change it") == "done"
    assert not hub.asked and "edit" not in requests[1][0] and "added" not in _result(runtime)


def test_a_turn_beside_another_waits_for_the_directory_before_it_can_change_files(opened):  # noqa: F811
    runtime = opened()
    made = WorkSettings("en").save(None, {"name": "One", "blocks": ["read"]})
    SessionService(runtime).set_work(made["id"])
    root = runtime.project_context.execution_root
    other = runtime.directory_coordinator.acquire(root, kind="turn", holder_id="o", session_id="other", label="session other")
    asked = threading.Event()

    def add(_):
        asked.set()
        return "add"

    _, requests = _agent(runtime, add)
    turn = threading.Thread(target=_run_turn, args=(runtime, lambda: runtime.agent.run("change it"), {"prompt": "change it"}))
    turn.start()
    try:
        assert asked.wait(10)
        turn.join(0.5)
        assert turn.is_alive() and len(requests) == 1
    finally:
        other.release()
    turn.join(10)
    assert len(requests) == 2 and "edit" in requests[1][0]
    assert not runtime.directory_coordinator.occupied(root)


def test_the_terminal_words_the_question_and_reads_the_answer():
    set_locale("en")
    payload = {"question": "x", "options": ["add", "skip"], "blocks": ["web"]}
    shown = worded(payload)
    assert "Web and search" in shown["question"] and shown["options"] == ["Add", "Don't add"]
    assert [meant(payload, said) for said in ("Add", "Don't add", "do it by hand", None)] == ["add", "skip", "do it by hand", None]
    other = {"question": "Which?", "options": ["Add"]}
    assert worded(other) is other and meant(other, "Add") == "Add"
    assert outcome("suggest_blocks", {"suggested": ["web"], "added": ["web"]}).summary == t("tool.suggest_added", names="Web and search")
