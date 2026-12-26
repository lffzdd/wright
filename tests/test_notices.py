"""What a session says to the person has a code, so that every interface can say it in their language."""

from __future__ import annotations

import ast

from tests.paths import PACKAGE_ROOT
from wright.interfaces.i18n import catalog

# A hook speaks in the words of whoever wrote it.
OWN_WORDS = {"application/lifecycle/manager.py"}


def _calls():
    for path in sorted((PACKAGE_ROOT / "application").rglob("*.py")):
        name = path.relative_to(PACKAGE_ROOT).as_posix()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and name not in OWN_WORDS:
                called = getattr(node.func, "attr", getattr(node.func, "id", ""))
                if called in {"_notice", "on_system_notice", "on_notice"}:
                    yield f"{name}:{node.lineno}", {word.arg: word.value for word in node.keywords}


def test_no_notice_is_sent_in_english_only():
    # The terminals answer /help and /status themselves; what the session says is for other callers.
    bare = [place for place, words in _calls() if "code" not in words]
    source = (PACKAGE_ROOT / "application/session/dispatch.py").read_text(encoding="utf-8").splitlines()
    unanswered = [place for place in bare if not _is_answered_by_the_terminals(source, int(place.rsplit(":", 1)[1]))]
    assert unanswered == []


def _is_answered_by_the_terminals(source: list[str], line: int) -> bool:
    function = next(text for text in reversed(source[:line]) if text.startswith("def "))
    return function.startswith(("def _cmd_help(", "def _cmd_status("))


def test_every_code_that_is_written_out_has_a_text_in_both_languages():
    codes = {
        words["code"].value for _, words in _calls()
        if isinstance(words.get("code"), ast.Constant) and words["code"].value
    }
    assert len(codes) > 15
    assert not codes - catalog.EN.keys() and not codes - catalog.ZH.keys()
