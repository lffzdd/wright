"""``/context`` and ``/diff``: what the conversation holds, costs and changed."""

from __future__ import annotations

import os

import pytest
from rich.text import Text

from tests.test_session_switching import directory as directory_fixture
from tests.test_session_switching import model as model_fixture
from wright.application.session.controls import apply_control, interpret_control
from wright.application.session_runtime.errors import SessionServiceError
from wright.application.workspace.journal import SessionChangeJournal
from wright.domain.model.llm.usage import UsageRecord
from wright.interfaces.commands import control_text
from wright.interfaces.i18n import error_text, set_locale
from wright.interfaces.interaction import InteractionHub

model, directory = model_fixture, directory_fixture


@pytest.fixture
def service(directory):
    return directory.open(environment="local", interaction_broker=InteractionHub()).service


def _run(service, line):
    action = interpret_control(line)
    return control_text(action, apply_control(service, action), {})


def test_a_document_is_looked_for_in_the_project(service, tmp_path, monkeypatch):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    project = service.runtime.session_state.workspace_dir
    (project / "my notes.txt").write_text("notes")

    def attach(typed):
        return apply_control(service, interpret_control(f"/doc {typed}"))["filename"]

    assert attach("my notes.txt") == attach('"my notes.txt"') == attach(str(project / "my notes.txt")) == "my notes.txt"
    if os.name != "nt":
        assert attach("my\\ notes.txt") == "my notes.txt"


def test_a_file_that_cannot_be_attached_says_why(service, tmp_path):
    set_locale("zh-CN")
    project = service.runtime.session_state.workspace_dir
    (project / "empty.txt").touch()
    (project / "folder").mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("x")

    def refused(line):
        with pytest.raises((ValueError, SessionServiceError)) as caught:
            apply_control(service, interpret_control(line))
        return error_text(caught.value)

    assert refused("/doc") == "用法：/doc 路径"
    for command in ("/doc", "/ref"):
        assert refused(f"{command} gone.txt") == f"{project / 'gone.txt'} 不存在。"
        assert refused(f"{command} folder") == f"{project / 'folder'} 是文件夹，不是文件。"
    assert refused("/doc empty.txt") == "empty.txt 是空文件。"
    assert "/doc" in refused(f"/ref {outside}")


def _write(service, name, after, before=None):
    path = service.runtime.session_state.workspace_dir / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(after)
    SessionChangeJournal(service.runtime.session_state).note_text(
        path, before=before, after=after, existed=before is not None, call_id=name, tool_name="write",
    )


def test_context_shows_what_fills_it_and_what_was_used(service):
    state = service.runtime.session_state
    assert "This conversation" not in _run(service, "/context")
    state.add_usage(UsageRecord(prompt_tokens=1_234_567, completion_tokens=890, total_tokens=1_235_457, cache_read_tokens=1_000_000, cost_usd=0.5))
    text = _run(service, "/context")
    assert "System prompt" in text and "Tools" in text and "█" not in text.splitlines()[0]
    assert "1.23M tokens in (1.00M from the cache), 890 out" in text
    assert "Cost: $0.5000" in text
    # What is kept free is told apart from what is used.
    assert text.index("Kept free for the reply") > text.index("System prompt") and "Reply reserve" not in text
    state.add_usage(UsageRecord(prompt_tokens=1, unpriced_requests=1))
    assert "Cost: unknown" in _run(service, "/context")


def test_diff_lists_the_changes_and_shows_the_wanted_ones(service):
    assert "has not changed any files" in _run(service, "/diff")
    _write(service, "a.txt", "new\n", "old\n")
    _write(service, "src/b.txt", "one\ntwo\n")
    listing = _run(service, "/diff")
    assert "1  a.txt  +1 -1" in listing and "2  src/b.txt  +2 -0" in listing
    for wanted in ("2", "src/b.txt", "./src/b.txt", "b.txt"):
        shown = _run(service, f"/diff {wanted}")
        assert isinstance(shown, Text) and "+two" in shown.plain and "-old" not in shown.plain
    every = _run(service, "/diff all").plain
    assert "-old" in every and "+two" in every
    assert "No changed file matches c.txt" in _run(service, "/diff c.txt")


def test_a_very_long_diff_is_cut_and_says_so(service):
    _write(service, "long.txt", "line\n" * 3_000)
    shown = _run(service, "/diff 1").plain
    assert "more lines" in shown and shown.count("\n") == 1_000
