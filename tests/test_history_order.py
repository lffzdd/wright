"""A conversation that is opened again reads as it did when it happened."""

import pytest

from wright.application.session.history_projection import project_history, seed_ids
from wright.domain.model.session import Session
from wright.interfaces.i18n import t
from wright.interfaces.rendering.history import collect_history_entries


@pytest.fixture
def session(tmp_path):
    return Session.create("goal", tmp_path)


def _ask(session, text):
    session.begin_user_turn(text)
    session.append_user_message(text)


def _answer(session, text):
    session.record_assistant_turn(text, {"final_answer": text}, "final")
    session.mark_completed()


def _shown(session):
    return [(user, answer) for user, answer, _labels in collect_history_entries(session)]


def test_a_stopped_message_stays_where_it_was_sent(session):
    _ask(session, "one")
    session.mark_cancelled()
    _ask(session, "two")
    _answer(session, "done")
    _ask(session, "three")
    session.mark_failed(error="no connection")
    _ask(session, "three")
    session.mark_cancelled()
    _ask(session, "four")
    _answer(session, "over")
    assert _shown(session) == [
        ("one", t("turn.stopped")), ("two", "done"), ("three", "no connection"), ("three", t("turn.stopped")), ("four", "over"),
    ]


def test_a_stopped_answer_keeps_its_text_and_says_that_it_was_stopped(session):
    _ask(session, "one")
    session.record_assistant_turn("Half", {"content": "Half", "finish_reason": "cancelled"}, "cancelled")
    session.mark_cancelled()
    assert _shown(session) == [("one", f"Half\n\n{t('turn.stopped')}")]


def test_what_was_added_while_it_worked_is_shown_with_its_message(session):
    _ask(session, "one")
    session.append_message({"role": "user", "content": "and this"}, source="user_interjection")
    _answer(session, "done")
    _ask(session, "two")
    session.append_message({"role": "user", "content": "also that"}, source="user_interjection")
    session.mark_cancelled()
    _ask(session, "three")
    _answer(session, "over")
    assert _shown(session) == [("one\n\nand this", "done"), ("two\n\nalso that", t("turn.stopped")), ("three", "over")]
    assert [item.get("added") for item in project_history(session, *seed_ids(session))] == [["and this"], ["also that"], None]
