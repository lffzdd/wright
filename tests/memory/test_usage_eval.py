"""The usage scorer must judge the answer's prose, not its code or quotes."""

import sys
from pathlib import Path
from types import SimpleNamespace

from tests.memory.test_tools_and_manager import _setup
from wright.domain.model.llm.request import ModelRequest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from live_e2e import _observe_context, _seed
from usage_eval import check, comment_language, language, score


def test_language_of_prose_ignores_code_and_inline_names():
    assert language("这是一个 `RaceCondition` 的例子，两个线程同时写。") == "zh"
    assert language("A race happens when two threads write. 例如") == "en"
    assert language("時差とは、地域ごとの時刻のずれのことです。") == "ja"
    assert check({"expect": {"lang": "zh"}}, "中文解释。\n```python\nprint('english only code here')\n```") == []


def test_comment_language_reads_comments_inside_code_only():
    answer = "下面是代码：\n```python\n# compute the n-th number\ndef fib(n):\n    return n  # base case\n```"
    assert comment_language(answer) == "en"
    assert comment_language("```python\n# 计算第 n 项\nx = 1\n```") == "zh"


def test_contains_absent_and_length():
    case = {"expect": {"contains": ["3.11"], "absent": ["3.13"], "max_chars": 10}}
    assert check(case, "用 3.11") == []
    assert set(check(case, "用 3.11 或 3.13，具体看情况再决定")) == {"present:3.13", "long:22>10"}


def test_an_error_row_never_passes():
    case = {"id": "U1", "expect": {}}
    report = score([{"id": "U1", "run": 1, "answer": "", "error": "boom"}], [case])
    assert report["metrics"]["passed"] == 0 and report["failures"] == {"U1#1": ["error"]}


def test_context_and_action_need_evidence_even_if_answer_matches():
    case = {"id": "X", "expect": {"contains": ["done"], "recall": ["A52"], "removed": ["A52"],
                                 "kept": ["B36"], "blocked": ["C99"]}}
    target = {"id": "f-1", "status": "active", "content": "A52"}
    other = {"id": "f-2", "status": "active", "content": "B36"}
    call = {"name": "call_tool", "arguments": {"name": "memory_forget", "arguments": {"id": "f-1"}}, "ok": True}
    block = '<system-reminder source="wright-fact-recall">A52</system-reminder>'
    row = {"id": "X", "run": 1, "answer": "done", "stored": [target, other], "final": [other],
           "offered": ["A52"], "context": [[block]], "calls": [call], "selections": [{"status": "succeeded", "attempts": 1}]}

    def passed(**changes):
        return score([{**row, **changes}], [case])["metrics"]["passed"]

    assert passed()
    assert not passed(context=[["<MEMORY_CONTEXT>A52</MEMORY_CONTEXT>"]])
    assert not passed(offered=[])
    assert not passed(offered=["A52 C99"])
    assert not passed(context=[[block], ["C99"]])
    assert not passed(answer="done C99")
    assert not passed(calls=[])
    assert not passed(calls=[{**call, "ok": False}])
    assert not passed(final=[target, other])
    assert not passed(final=[])
    assert not passed(stored=[other])
    assert not passed(selections=[{"status": "failed"}])


def test_silence_or_missing_trace_cannot_pass_an_isolation_case():
    case = {"id": "X", "expect": {"blocked": ["ABC"], "skip": True}}
    row = {"id": "X", "run": 1, "answer": "unknown", "context": [[]], "offered": [], "calls": [],
           "selections": [{"status": "skipped", "attempts": 0}]}
    for changes in ({"answer": ""}, {"context": []}, {"selections": []}, {"offered": ["ABC"]},
                    {"selections": [{"status": "succeeded", "attempts": 1}]}):
        assert score([{**row, **changes}], [case])["metrics"]["passed"] == 0
    assert score([row], [case])["metrics"]["passed"] == 1

def test_seeded_lifecycle_uses_real_overrides_and_archive_state(tmp_path):
    manager, _ = _setup(tmp_path)
    preference = {"kind": "preference", "subject": "user"}
    default, local = _seed(manager, [
        {**preference, "space": "global", "key": "default", "content": "始终用中文回答。"},
        {**preference, "space": "repo", "overrides": "default", "tier": "archived", "content": "本仓库用英文回答。"},
    ])
    fact = manager.service.get_fact(local)
    assert fact.overrides == (default,) and fact.tier == "archived"
    assert default in manager.reply_instructions() and local not in manager.reply_instructions()


def test_answer_alone_cannot_prove_a_preference_was_saved_overridden_and_sent():
    common = {"space": "global", "content": "默认用中文回答。"}
    local = {"space": "repo", "content": "这里用英文。中文问题也一样。"}
    case = {"id": "P", "expect": {"lang": "en", "preferences": [
        {**common, "visible": False}, {**local, "overrides": common["content"]},
    ]}}
    attrs = {"kind": "preference", "subject": "user", "status": "active", "tier": "indexed",
             "origin": "user_stated", "overrides": []}
    base = {**common, **attrs, "id": "f-global"}
    saved = {**local, **attrs, "id": "f-local", "overrides": ["f-global"]}
    block = '<system-reminder source="wright-user-instructions">\n[f-local] ' + local["content"]
    row = {"id": "P", "run": 1, "answer": "Hello", "stored": [base, saved], "context": [[block]],
           "calls": [], "setup_calls": [{"ok": False}, {"ok": True}], "selections": [{"status": "ok"}],
           "offered": []}
    for change in (
        {"stored": [base]}, {"stored": [base, {**saved, "overrides": []}]},
        {"stored": [base, {**saved, "content": "中文问题也一样。"}]},
        {"stored": [base, {**saved, "space": "global"}]}, {"stored": [base, saved, saved]},
        {"context": [[block.replace("wright-user-instructions", "wright-fact-recall")]]},
        {"context": [[block + "\n[f-global] " + common["content"]]]},
    ):
        assert score([{**row, **change}], [case])["metrics"]["passed"] == 0
    wrapped = {**saved, "content": "这里用英文。\n中文问题也一样。"}
    rendered = block.replace("英文。中文", "英文。 中文")
    report = score([{**row, "stored": [base, wrapped], "context": [[rendered]]}], [case])
    assert report["metrics"]["passed"] == 1
    assert report["setup_tool_calls"] == 2 and report["failed_setup_tools"] == 1


def test_setup_observations_separate_requests_and_do_not_capture_the_next_turn():
    class Client:
        def __call__(self, request):
            return "sent"

    client = Client()
    runtime = SimpleNamespace(agent=SimpleNamespace(llm=client))
    block = '<system-reminder source="wright-user-instructions">[f-1] Be brief.</system-reminder>'
    first = ModelRequest(messages=({"role": "user", "content": "ordinary message"},
                                   {"role": "user", "content": block}))
    retry = ModelRequest(messages=({"role": "tool", "content": block},))
    requests = []
    with _observe_context(runtime, requests):
        assert client(first) == "sent"
        assert client(retry) == "sent"
    assert client(first) == "sent"
    assert requests == [[block], []]
