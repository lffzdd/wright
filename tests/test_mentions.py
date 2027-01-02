"""Presets and other conversations named with ``@`` in a message."""

from __future__ import annotations

import pytest

from tests.responses import event, response
from tests.test_blocks import opened, project  # noqa: F401
from wright.application.composition.works import WorkSettings
from wright.application.session.service import SessionService, SessionServiceError
from wright.application.workspace.mentions import (
    capture_turn,
    find_mentions,
    without_notes,
)
from wright.application.workspace.references import shown_words, split_captures
from wright.domain.model.session import Session
from wright.domain.model.session.user_text import request_title, user_words
from wright.infrastructure.persistence.session.codec import (
    _deserialize_session,
    _serialize_session,
)

PRESETS = {"写作": "writing", "Review": "review", "Review code": "code"}


@pytest.mark.parametrize(("text", "ids"), [
    ("@[写作] 改短点", ["writing"]), ("@写作帮我改短", ["writing"]), ("让@写作 来写，@Review. Then @写作", ["writing", "review"]),
    ("@Review code please", ["code"]), ("mail me@Review.com, @Review/index.js, @Reviews, `@Review`", []), ("no one", []),
])
def test_presets_are_found_by_their_names(text, ids):
    found, tokens = find_mentions(text, PRESETS, list, lambda path: False)
    assert [item["id"] for item in found] == ids
    assert tokens == ({"写作"} if "@[" in text else set())


def test_a_file_of_that_name_is_a_file_and_an_unknown_conversation_an_error():
    assert find_mentions("@[Review]", PRESETS, list, lambda path: True) == ([], set())
    rows = [{"session_id": "ab12cd34ef56"}]
    found, tokens = find_mentions("like in @[Fix #1 login #ab12cd]", PRESETS, lambda: rows, lambda path: False)
    assert found == [{"kind": "conversation", "id": "ab12cd34ef56", "name": "Fix #1 login"}] and tokens == {"Fix #1 login #ab12cd"}
    with pytest.raises(ValueError, match="no such conversation"):
        find_mentions("@[Gone #ffffff]", PRESETS, lambda: rows, lambda path: False)


def _queued(service, text):
    return service.submit(text)["payload"]["references"]


def _tool(runtime, name):
    return next((tool for tool in runtime.session_tools.prepared.tools if tool.name == name), None)


def test_a_preset_that_is_named_can_be_called_from_then_on(opened):  # noqa: F811
    runtime, other = opened(), None
    made = WorkSettings("en").save(None, {"name": "写作", "blocks": ["read"], "description": "writes"})
    service, state = SessionService(runtime), runtime.session_state
    service.set_blocks(["read"])
    named = _queued(service, "@[写作] 写一句欢迎语")
    assert named == [{"kind": "preset", "id": made["id"], "name": "写作"}]

    text, files = capture_turn(runtime, "@[写作] 写一句欢迎语", named)
    assert files == [] and 'spawn_agent, agent "写作"' in text and "agent_task_id" not in text
    assert split_captures(text) == ("@[写作] 写一句欢迎语", []) and shown_words(text) == "@[写作] 写一句欢迎语"
    assert request_title(text) == "写作 写一句欢迎语" and user_words(text)[0] == "@[写作] 写一句欢迎语"
    assert without_notes(text) == "@[写作] 写一句欢迎语"
    runtime.agent.refresh_tools()
    assert "写作" in _tool(runtime, "spawn_agent").description
    # Nothing is given to it unasked, and the setting stays as it was.
    assert "put these agents here" not in str(state.messages) and state.works is None
    assert service.blocks()["works"] == [made["id"]] and "agents" in state.blocks

    other = _deserialize_session(_serialize_session(state))
    assert other.called_works == [made["id"]]
    service.set_blocks(None, [])
    assert state.called_works == [] and state.works is None and "写作" not in _tool(runtime, "spawn_agent").description


def test_one_that_worked_here_goes_on(opened):  # noqa: F811
    runtime = opened()
    made = WorkSettings("en").save(None, {"name": "写作", "blocks": ["read"]})
    named = [{"kind": "preset", "id": made["id"], "name": "写作"}]
    state = runtime.session_state
    state.begin_user_turn("first")
    record = state.control_plane.begin_task(
        root_turn_id="turn", parent_id=None, tool_call_id="c", depth=1, task="t", requested_steps=1, agent="写作", preset=True,
    )
    assert f'agent_task_id "{record.id}"' in capture_turn(runtime, "@写作", named)[0]
    WorkSettings("en").delete(made["id"])
    assert "is not there any more" in capture_turn(runtime, "@写作", named)[0]


def test_it_comes_in_while_a_turn_runs(opened):  # noqa: F811
    runtime = opened()
    made = WorkSettings("en").save(None, {"name": "写作", "blocks": ["read"]})
    SessionService(runtime).set_blocks(["read"])
    requests = []

    class Model:
        context_limit = 128_000

        def __call__(self, messages, *, tools):
            requests.append(str([tool for tool in tools if tool["name"] == "spawn_agent"]))
            if len(requests) == 1:
                capture_turn(runtime, "@写作", [{"kind": "preset", "id": made["id"], "name": "写作"}])
                yield event(response(calls=[{"name": "list_files", "arguments": {"path": "."}}]))
            else:
                yield event(response(content="done"))

    runtime.agent.llm = runtime.agent._model_turn.llm = Model()
    assert runtime.agent.run("look") == "done"
    assert requests[0] == "[]" and "写作" in requests[1]


def test_those_fitted_into_the_preset_can_be_left_out_of_one_conversation(opened):  # noqa: F811
    runtime, works = opened(), WorkSettings("en")
    one, two = (works.save(None, {"name": name, "blocks": ["read"]})["id"] for name in ("One", "Two"))
    main = works.save(None, {"name": "Main", "blocks": ["read", "agents"], "works": [one, two]})["id"]
    service = SessionService(runtime)
    service.set_work(main)
    assert service.blocks()["works"] == [one, two]
    service.set_blocks(None, [two])
    assert "One" not in _tool(runtime, "spawn_agent").description and "Two" in _tool(runtime, "spawn_agent").description
    assert runtime.session_state.works == [two] and service.blocks()["works"] == [two]
    service.set_blocks(None, [one, two])
    assert runtime.session_state.works is None


def test_another_conversation_is_a_file_to_read(opened):  # noqa: F811
    runtime = opened()
    other = Session.create("Fix the login", runtime.session_state.workspace_dir, 5, session_id="ab12cd34ef56")
    other.append_user_message("The button does nothing")
    other.append_message({"role": "assistant", "content": "It was the handler"})
    runtime.agent.checkpoint_store.save(other)
    service = SessionService(runtime)
    named = _queued(service, "Do it as in @[Fix the login #ab12cd]")
    assert [(item["kind"], item["id"]) for item in named] == [("conversation", "ab12cd34ef56")]
    text, _ = capture_turn(runtime, "Do it as in @[Fix the login #ab12cd]", named)
    assert "The button does nothing" not in text and "2 messages long" in text
    assert request_title(text) == "Do it as in Fix the login"
    path = text.split("is in ")[1].split(". Read it")[0]
    assert "The button does nothing" in open(path, encoding="utf-8").read()
    service.set_blocks(["edit"])
    assert "It was the handler" in capture_turn(runtime, "x", named)[0]
    with pytest.raises(SessionServiceError, match="no such conversation"):
        service.submit("as in @[Gone #ffffff]")
