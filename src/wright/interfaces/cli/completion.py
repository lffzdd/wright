"""The menu under the line: commands after ``/`` and files after ``@``."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from prompt_toolkit.completion import CompleteEvent, Completer, Completion
from prompt_toolkit.document import Document

from ...application.session.dispatch import slash_command_matches
from ...application.workspace.references import active_mention_query
from ..command_names import mcp_prompt_commands, skill_commands, terminal_commands

_FILES = 8


def offers(text: str) -> bool:
    """Whether what stands before the cursor may have a menu."""
    if text.startswith("/"):
        return not any(char.isspace() for char in text)
    return active_mention_query(text) is not None


class LineCompleter(Completer):
    """``session`` gives the service and the directory of the session in view, which /new and /resume change."""

    def __init__(self, session: Callable[[], tuple[Any, Any]]) -> None:
        self._session = session

    def get_completions(self, document: Document, complete_event: CompleteEvent) -> Iterable[Completion]:
        text = document.text_before_cursor
        if not offers(text):
            return
        service, directory = self._session()
        if text.startswith("/"):
            commands = terminal_commands()
            skills = getattr(service, "skills", list)()
            prompts = mcp_prompt_commands(getattr(service, "mcp_servers", list)())
            for command in slash_command_matches(text, (*commands, *skill_commands(skills, commands), *prompts)):
                yield Completion(command.name, start_position=-len(text), display_meta=command.description)
            return
        query = active_mention_query(text) or ""
        search = getattr(directory, "search_references", None)
        for item in list(search(query))[:_FILES] if search is not None else ():
            path = str(item.get("path") or "")
            if path and "]" not in path:  # ``@[path]`` ends at the first bracket
                yield Completion(f"@[{path}] ", start_position=-len(query) - 1, display=path)


__all__ = ["LineCompleter", "offers"]
