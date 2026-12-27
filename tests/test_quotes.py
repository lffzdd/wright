"""Quoted text is kept beside a message, and becomes text only where a model reads it."""

from __future__ import annotations

import pytest

from tests.responses import response
from tests.test_interjection import Inbox, ScriptLLM, _plan_call
from tests.test_side_session import directory, main, model, scripted, settle  # noqa: F401
from wright.application.agent.compact_carry import carried_over
from wright.application.composition.agent_factory import create_agent
from wright.application.session.history_projection import project_history, seed_ids
from wright.application.session_runtime.errors import SessionServiceError
from wright.application.workspace.references import shown_words
from wright.application.workspace.timeline import project_timeline
from wright.domain.model.session import Session
from wright.domain.model.session.quotes import clean_quotes, for_model, with_quotes
from wright.infrastructure.tools.plan_tools import update_plan_tool
from wright.interfaces.take_out import conversation_markdown

QUOTE = {"from": "side", "text": "use a cart\n\nof wood", "at": "msg_12:text", "nth": 2}
MARK = {
    "from": "page", "text": "<button>\nselector: #save", "label": "SaveButton", "note": "make it wider",
    "url": "http://localhost:5173/settings",
}
SAID = "The user quotes this from the side conversation:\n> use a cart\n>\n> of wood"


def ask(opened, text: str) -> None:
    settle(opened, opened.service.submit(text, quotes=[QUOTE])["payload"]["command_id"])


def _model_reads(messages) -> list[str]:
    return [str(message["content"]) for message in messages if message["role"] == "user"]


def test_the_model_reads_a_quote_as_text_without_its_place():
    assert with_quotes("why?", [QUOTE]) == f"{SAID}\n\nwhy?"
    assert with_quotes("/review this", [QUOTE]) == f"/review this\n\n{SAID}"
    assert with_quotes("", [QUOTE]) == SAID


@pytest.mark.parametrize("wrong", [
    "text", ["text"], [{"from": "elsewhere", "text": "a"}], [{"from": "main", "text": " "}], [{"from": "main"}],
    [{"from": "main", "text": "a" * 10_001}], [{"from": "main", "text": "a", "at": 3}],
    [{"from": "page", "text": "a", "note": 3}], [{"from": "page", "text": "a", "label": "a" * 201}],
    [{"from": "main", "text": "a", "nth": 0}], [{"from": "main", "text": "a"}] * 51,
])
def test_only_whole_quotes_are_accepted(wrong):
    with pytest.raises(ValueError):
        clean_quotes(wrong)


def test_a_quote_is_kept_apart_from_what_the_user_wrote(main):  # noqa: F811
    service, state = main.service, main.runtime.session_state
    llm = main.runtime.llm
    before = state.context_tokens
    settle(main, service.submit("why?", quotes=[{**QUOTE, "unknown": 1}])["payload"]["command_id"])
    record = next(item for item in state.message_records if item.message.get("quotes"))
    assert (record.message["content"], record.message["quotes"]) == ("why?", [QUOTE])
    assert f"{SAID}\n\nwhy?" in _model_reads(llm.requests[-1])
    assert all("quotes" not in message for message in llm.requests[-1])
    assert state.context_tokens - before > len(SAID) // 4
    # Not the user's own words for a rule that asks what the user wrote.
    assert state._user_texts()[-1] == "why?"
    shown = next(item for item in project_timeline(state) if item.get("quotes"))
    assert (shown["text"], shown["quotes"]) == ("why?", [QUOTE])
    history = project_history(state, *seed_ids(state))
    assert (history[-1]["user"], history[-1]["quotes"]) == ("why?", [QUOTE])
    assert "> use a cart\n>\n> of wood\n\nwhy?" in conversation_markdown("t", history)


def test_a_message_sent_again_keeps_its_quotes_and_one_taken_back_shows_them(main):  # noqa: F811
    service, state = main.service, main.runtime.session_state
    ask(main, "why?")
    service.rewind(service.rewind_points()[-1]["message_id"], "again", "how?")
    settle(main, "again")
    last = service.rewind_points()[-1]
    assert last["prompt"] == "how?"
    assert state.message_records[state.user_message_index(last["message_id"])].message["quotes"] == [QUOTE]
    assert service.take_back(last["message_id"])["prompt"] == "> use a cart\n>\n> of wood\n\nhow?"


def test_a_quote_alone_is_a_message_and_is_saved(main):  # noqa: F811
    service = main.service
    ask(main, "")
    assert SAID in _model_reads(main.runtime.llm.requests[-1])
    assert service.rewind_points()[-1]["prompt"] == QUOTE["text"]
    saved = main.runtime.agent.checkpoint_store.load(main.session_id)
    assert saved.message_records[-2].message["quotes"] == [QUOTE]
    with pytest.raises(SessionServiceError):
        service.submit("why?", quotes=[{"from": "main"}])


def test_a_quote_joins_the_running_turn(tmp_path):
    llm = ScriptLLM([_plan_call(), response(content="done", calls=[])])
    session = Session.create("goal", tmp_path)
    agent = create_agent(llm, [update_plan_tool], session)
    agent.interjection_inbox = Inbox([{"command_id": "c2", "prompt": "do this", "quotes": [QUOTE]}])
    assert agent.run("work") == "done"
    assert f"{SAID}\n\ndo this" in _model_reads(llm.requests[1])
    assert "do this" in carried_over(session, 128_000) and "> of wood" in carried_over(session, 128_000)


def test_terminals_show_quotes_above_the_words():
    assert shown_words("why?", [QUOTE]) == "> use a cart\n>\n> of wood\n\nwhy?"


def test_a_part_of_a_page_is_told_apart_from_what_the_user_says_about_it():
    marks = [{**MARK, "image": "att_2"}, {**MARK, "note": "", "image": "att_gone"}]
    message = {"role": "user", "content": "please", "attachments": ["att_1", "att_2"], "quotes": marks}
    described = "> <button>\n> selector: #save"
    where = "The user points at this part of the page http://localhost:5173/settings"
    assert for_model(message)["content"] == (
        f"{where}, shown in attached picture 2:\n{described}\nThe user says about it: make it wider"
        f"\n\n{where}:\n{described}\n\nplease"
    )
    assert shown_words("please", marks) == "> SaveButton: make it wider\n\n> SaveButton\n\nplease"
    # Only a part of a page has these.
    assert clean_quotes([{**QUOTE, "note": "x", "url": "y"}]) == [QUOTE]


def test_what_the_user_says_about_a_page_counts_as_their_words(main):  # noqa: F811
    service, state = main.service, main.runtime.session_state
    settle(main, service.submit("", quotes=[MARK])["payload"]["command_id"])
    assert service.rewind_points()[-1]["prompt"] == "SaveButton: make it wider"
    # The page's own text does not.
    assert state._user_texts()[-1] == "About a part of the page http://localhost:5173/settings: make it wider"
    assert "http://localhost:5173/settings" in state.authorization.user_links()
