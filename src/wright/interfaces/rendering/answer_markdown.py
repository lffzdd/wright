"""How the terminals draw an answer, which people read there and copy from there."""

from __future__ import annotations

from typing import ClassVar

from rich.console import Console, ConsoleOptions, RenderResult
from rich.markdown import Heading, ListItem, Markdown
from rich.segment import Segment


class _Item(ListItem):
    """``1.`` where Rich writes a bare ``1``, which looks like part of the text."""

    def render_number(self, console: Console, options: ConsoleOptions, number: int, last_number: int) -> RenderResult:
        width = len(str(last_number)) + 3
        style = console.get_style("markdown.item.number", default="none")
        lines = console.render_lines(self.elements, options.update(width=options.max_width - width), style=self.style)
        for index, line in enumerate(lines):
            yield Segment(" " * width if index else f"{number}. ".rjust(width), style)
            yield from line
            yield Segment.line()


class _Heading(Heading):
    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        text = self.text.copy()
        text.justify = "left"  # Rich centers the largest one, far from the text it belongs to
        yield text


class AnswerMarkdown(Markdown):
    elements: ClassVar = {**Markdown.elements, "list_item_open": _Item, "heading_open": _Heading}


__all__ = ["AnswerMarkdown"]
