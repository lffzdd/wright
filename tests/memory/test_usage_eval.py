"""The usage scorer must judge the answer's prose, not its code or quotes."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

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
