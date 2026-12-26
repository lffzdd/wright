"""A conversation that is opened again reads as it did when it happened."""

from types import SimpleNamespace

import pytest

from wright.application.session.history_projection import project_history, seed_ids
from wright.domain.model.session import Session
from wright.interfaces.cli.console_renderer import ConsoleRenderer
from wright.interfaces.i18n import t
from wright.interfaces.rendering.history import collect_history_entries, shortened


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


def test_a_long_answer_is_cut_where_its_markdown_still_reads_right():
    assert shortened("short") == "short"
    assert shortened("one\n\ntwo `src/a.py` more", 12) == "one"
    assert shortened("```py\na = 1\nb = 2\nc = 3\n```", 14) == "```py\na = 1\n```"
    assert shortened("see `src/a/long/path.py` for it", 14) == "see…"
    assert shortened("see **a bold part** for it", 14) == "see…"


def test_a_resumed_session_shows_its_last_answer_in_full(capsys):
    long_answer = "\n\n".join(f"Paragraph {number} of the answer." for number in range(40))
    items = [{"turn_id": str(n), "user": f"question {n}", "assistant": long_answer} for n in (1, 2)]
    ConsoleRenderer().render_session_history(SimpleNamespace(session_id="s", turns=[]), items=items)
    first, last = capsys.readouterr().out.split("question 2")
    assert "Paragraph 39" not in first and "/history all" in first
    assert "Paragraph 39" in last and "/history all" not in last
