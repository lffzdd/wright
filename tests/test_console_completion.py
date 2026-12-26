"""The menu under the line of ``--ui cli``."""

from __future__ import annotations

from types import SimpleNamespace

from prompt_toolkit.application import create_app_session
from prompt_toolkit.completion import CompleteEvent
from prompt_toolkit.document import Document
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from wright.interfaces.cli.completion import LineCompleter, offers
from wright.interfaces.cli.main_prompt import main_prompt

SKILL = {"id": "tidy", "name": "Tidy", "description": "Tidy up", "enabled": True}


def _completer():
    files = [{"path": "src/calc.py"}, {"path": "app/[id].tsx"}]
    service = SimpleNamespace(skills=lambda: [SKILL], mcp_servers=list)
    directory = SimpleNamespace(search_references=lambda query: [item for item in files if query in item["path"]])
    return LineCompleter(lambda: (service, directory))


def _offered(text):
    return [item.text for item in _completer().get_completions(Document(text), CompleteEvent())]


def test_commands_skills_and_files_are_offered():
    assert set(_offered("/mod")) == {"/model", "/mode"}
    assert _offered("/ti") == ["/tidy"]
    assert _offered("see @calc") == ["@[src/calc.py] "]
    assert _offered("see @id") == []  # ``@[path]`` cannot name it
    for text in ("", "hello", "/model gpt", "a@b.com"):
        assert _offered(text) == [] and not offers(text)


def test_no_session_yet_still_offers_the_commands():
    found = LineCompleter(lambda: (None, None)).get_completions(Document("/hel"), CompleteEvent())
    assert [item.text for item in found] == ["/help"]


def _line(keys, *then):
    """Types ``keys``, and each of ``then`` once the menu has followed what is there."""
    with create_pipe_input() as typed, create_app_session(input=typed, output=DummyOutput()):
        session = main_prompt(None, completer=_completer())
        waiting = list(then)

        def go_on(_buffer):
            if waiting:
                typed.send_text(waiting.pop(0))

        session.default_buffer.on_completions_changed += go_on
        typed.send_text(keys)
        return session.prompt("> ")


def test_tab_takes_the_first_and_enter_alone_sends_what_was_typed():
    assert _line("/ti", "\t\r") == "/tidy"
    assert _line("see @calc", "\tnow\r") == "see @[src/calc.py] now"
    assert _line("/mode", "\r") == "/mode"
