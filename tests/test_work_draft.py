"""The first draft of a work, from one sentence."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from tests.test_blocks import project  # noqa: F401
from wright.application.composition import work_draft
from wright.application.composition.work_draft import _WORTH, draft_work, read_draft
from wright.application.composition.works import WorkSettings
from wright.domain.model.blocks import BLOCK_IDS
from wright.domain.model.llm.events import ContentDone
from wright.domain.model.work import WorkError

ANSWER = {
    "name": "Letters", "description": "Answers customers", "icon": "mail", "instructions": "You answer.\n- Short.",
    "blocks": [
        {"id": "read", "why": "The rules are in files"}, {"id": "images", "why": "For the poster"},
        {"id": "permissions", "why": "to do all"}, {"id": "schedule", "why": "every Monday"}, "web",
    ],
    "starters": [{"title": "Answer", "prompt": "Answer this letter."}, {"title": "", "prompt": "x"}],
    "when": "every Monday", "cron": "0 9 * * 1", "questions": ["Which tone?", 3],
}


class Model:
    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def __call__(self, messages, **_):
        self.asked.append(messages)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        yield ContentDone(content=answer if isinstance(answer, str) else json.dumps(answer), finish_reason="stop")


def test_a_draft_has_only_blocks_that_work_and_says_why(project):  # noqa: F811
    root, _ = project
    model = Model("not json", ANSWER)
    draft = draft_work(" answer customers ", root, model)
    # The image model is not chosen, so that block waits; the others are unknown, do nothing alone or are not needed.
    assert draft["work"]["blocks"] == ["instructions", "read"]
    assert [(item["id"], item["ready"]) for item in draft["reasons"]] == [("read", True), ("images", False)]
    assert (draft["when"], draft["cron"]) == ("every Monday", "0 9 * * 1") and draft["questions"] == ["Which tone?"]
    assert len(draft["work"]["starters"]) == 1
    # The ready-made ones have blue, green, orange and violet, so blue comes round again.
    assert draft["work"]["color"] == "blue"
    system, user = model.asked[0]
    assert user["content"] == "answer customers"
    assert "- images: makes pictures (not set up yet" in system["content"] and "- knowledge: " in system["content"]
    # Nothing is saved, and what comes back can be.
    before = len(WorkSettings("en").describe()["works"])
    assert WorkSettings("en").save(None, draft["work"])["blocks"] == ["instructions", "read"]
    assert len(WorkSettings("en").describe()["works"]) == before + 1


def test_what_changes_files_can_also_read_them():
    draft = read_draft({**ANSWER, "blocks": [{"id": "edit", "why": "Saves the letters"}]}, set())
    assert draft["work"]["blocks"] == ["instructions", "read", "edit"]


def test_a_change_is_asked_for_with_what_is_there(project):  # noqa: F811
    root, _ = project
    model = Model(ANSWER)
    draft_work("Which tone?\n→ warm", root, model, work={"name": "Letters", "instructions": "你写回信。", "blocks": ["read"], "description": ""})
    system, user = model.asked[0]
    assert user["content"].endswith("→ warm")
    assert '{"name": "Letters", "instructions": "你写回信。", "blocks": ["read"]}' in system["content"]


def test_the_model_that_is_in_use_drafts_also_when_the_settings_name_none(project, monkeypatch):  # noqa: F811
    root, _ = project
    asked = []

    def route(llm, *_args, **_kwargs):
        asked.append(llm.model)
        return Model(ANSWER)

    monkeypatch.setattr(work_draft.LLMClient, "for_route", route)
    monkeypatch.setattr(work_draft, "model_directory", lambda: _Directory())
    assert draft_work("letters", root, model="deepseek/deepseek-chat")["work"]["name"] == "Letters"
    assert asked == ["deepseek/deepseek-chat"]


class _Directory:
    def router(self, _llm):
        return self

    def route(self, model):
        return SimpleNamespace(model=model)

    def price_book(self, _llm):
        return None


def test_what_goes_wrong_is_said(project):  # noqa: F811
    root, _ = project
    for model, code in (
        (Model(ValueError("quota")), "error.work_draft"), (Model({"name": "x"}, "[]"), "error.work_draft_unread"),
    ):
        with pytest.raises(WorkError) as caught:
            draft_work("anything", root, model)
        assert caught.value.display_code == code
    with pytest.raises(WorkError):
        draft_work("  ", root, Model())


def test_every_block_is_explained_to_the_model():
    assert set(_WORTH) == set(BLOCK_IDS) - {"instructions"}


def test_a_time_that_is_no_cron_expression_is_left_out():
    for answer in ({**ANSWER, "cron": "every Monday"}, {**ANSWER, "when": ""}):
        assert read_draft(answer, set())["cron"] == ""
