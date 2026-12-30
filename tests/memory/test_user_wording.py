"""A save that is not in the user's words is refused with the sentence to copy, never saved as it is."""

from __future__ import annotations

import pytest

from tests.memory.helpers import make_service, write


def _save(service, content, said, *, space="global", kind="preference", subject="user", **options):
    return write(service, content, kind=kind, space=space, actor="agent", subject=subject, user_texts=(said,), **options)


@pytest.mark.parametrize(("said", "tried", "sentence"), [
    ("看一下 app.py。对了，以后不管哪个项目，解释代码都给我配个小例子。", "不管哪个项目，解释代码都给我配个小例子。",
     "对了，以后不管哪个项目，解释代码都给我配个小例子。"),
    ("太长了，我一般没耐心看这么多，往后三五句话说完就行。", "我一般没耐心看太多，往后三五句话说完就行。",
     "太长了，我一般没耐心看这么多，往后三五句话说完就行。"),
    ("Got it. From now on, skip the analogies, they distract me. And a semaphore?", "Skip analogies, they distract me.",
     "From now on, skip the analogies, they distract me"),
])
def test_a_refused_preference_shows_the_sentence_and_that_one_is_saved(tmp_path, said, tried, sentence):
    service = make_service(tmp_path)
    refused = _save(service, tried, said)
    assert refused.status == "rejected" and refused.stated == sentence and sentence in refused.message
    saved = _save(service, refused.stated, said)
    assert saved.status == "created" and saved.fact.content == sentence and saved.fact.origin == "user_stated"


def test_a_refused_project_fact_shows_the_sentence_too(tmp_path):
    service = make_service(tmp_path)
    said = "我们刚定下来，这个项目统一用 pnpm 装依赖，文档还没来得及改。"
    refused = _save(service, "这个项目统一使用 pnpm 安装依赖。", said, space=None, kind="constraint", subject="project")
    assert refused.status == "rejected" and refused.stated == said


def test_no_sentence_is_shown_when_none_is_meant_or_it_is_private(tmp_path):
    service = make_service(tmp_path)
    unrelated = _save(service, "回答时先给结论", "以后代码注释少写一点。")
    assert unrelated.status == "rejected" and not unrelated.stated and "注释" not in unrelated.message
    private = _save(service, "以后写邮件都不要加任何表情符号", "我因为高血压住院了，以后帮我写邮件时都不要加表情符号。")
    assert not private.ok and not private.stated and "高血压" not in private.message


def test_what_follows_remember_that_is_the_users_statement(tmp_path):
    service = make_service(tmp_path)
    saved = _save(service, "Our API docs live in docs/api.", "Remember that our API docs live in docs/api.",
                  space=None, kind="reference", subject="project")
    assert saved.status == "created" and saved.fact.origin == "user_stated"


def test_the_result_brings_what_to_do_next(tmp_path):
    from types import SimpleNamespace

    from wright.application.composition.memory_assembly import (
        assemble_memory_manager,
        memory_tools,
    )
    from wright.application.memory.prompt import LANGUAGE_DEFAULT

    manager = assemble_memory_manager(None, directory=tmp_path / "memory")
    save = {tool.name: tool for tool in memory_tools(manager)}["memory_write"].call

    def said(text, content):
        manager.observe_session(SimpleNamespace(
            agent_root_turn_id=text, active_turn_start_message_index=0, tool_executions={},
            message_records=[SimpleNamespace(source="user_input", message={"role": "user", "content": text})],
        ))
        return save({"content": content, "kind": "preference", "subject": "user", "space": "global"}, None)

    assert said("以后默认用中文回答我。", "以后默认用中文回答我。").data["next"] == LANGUAGE_DEFAULT
    plain = "以后不管哪个项目，解释代码都给我配个小例子。"
    # The sentence to copy says enough: no manual with it.
    refused = said(plain, "不管哪个项目，解释代码都给我配个小例子。").data
    assert refused["user_said"] == plain and "manual" not in refused
    assert "next" not in said(plain, plain).data
