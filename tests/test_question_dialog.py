"""Answering a question of the agent in the fullscreen interface."""

from __future__ import annotations

import pytest
from textual.app import App
from textual.widgets import Input

from wright.interfaces.tui import modals
from wright.interfaces.tui.modals import AskUserModal

_NONE = object()


async def _answer(monkeypatch, keys, *, options=("Short", "Long"), pause=0.0):
    monkeypatch.setattr(modals, "_TYPING_PAUSE", pause)
    answers = []
    app = App()
    async with app.run_test(size=(100, 30)) as pilot:
        app.push_screen(AskUserModal("Which style?", options=options), answers.append)
        await pilot.pause()
        await pilot.press(*keys)
        await pilot.pause()
        typed = app.screen.query_one("#answer", Input).value if isinstance(app.screen, AskUserModal) else None
    return (answers[0] if answers else _NONE), typed


@pytest.mark.anyio
@pytest.mark.parametrize(("keys", "answer"), [
    (["enter"], "Short"), (["down", "enter"], "Long"), (["2"], "Long"), (["escape"], None),
    ([*"Both", "enter"], "Both"), (["down", "down", *"2 of them", "enter"], "2 of them"), ([*"about 2", "enter"], "about 2"),
])
async def test_an_option_or_words_of_ones_own(monkeypatch, keys, answer):
    assert (await _answer(monkeypatch, keys))[0] == answer


@pytest.mark.anyio
async def test_a_question_without_options_takes_words(monkeypatch):
    assert (await _answer(monkeypatch, [*"blue", "enter"], options=()))[0] == "blue"


@pytest.mark.anyio
async def test_what_was_being_typed_when_it_appeared_is_no_answer(monkeypatch):
    assert await _answer(monkeypatch, ["enter"], pause=60) == (_NONE, "")
    assert await _answer(monkeypatch, [*"run 1", "enter"], pause=60) == (_NONE, "run 1")
