"""How the terminals draw an answer, which people read there and copy from there."""

from __future__ import annotations

import re
from typing import Any, ClassVar

from rich.console import Console, ConsoleOptions, RenderResult
from rich.markdown import CodeBlock, Heading, ListItem, Markdown
from rich.segment import Segment
from rich.style import Style
from rich.syntax import Syntax
from rich.theme import Theme

# Rich puts code on black, and a quote in magenta, which looks like a warning.
_STYLES = Theme({"markdown.code": "bold cyan", "markdown.block_quote": "dim"})
_TASK = re.compile(r"^(\s*(?:[-*+]|\d+[.)])\s+)\[([ xX])\](?=\s)", re.MULTILINE)
_FENCED = re.compile(r"(^[ \t]*(`{3,}|~{3,}).*?(?:^[ \t]*\2[`~]*[ \t]*$|\Z))", re.MULTILINE | re.DOTALL)


def _with_boxes(text: str) -> str:
    """``- [x]`` as a ticked box, which Rich would leave as it is written. Code keeps its brackets."""
    parts = _FENCED.split(text)  # text, block, its fence, text, ...
    parts[::3] = [_TASK.sub(lambda m: f"{m[1]}{'☐' if m[2] == ' ' else '☑'}", part) for part in parts[::3]]
    del parts[2::3]
    return "".join(parts)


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


class _Code(CodeBlock):
    """In the colours of the terminal, whose background Rich's own theme would cover with a brown one."""

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        code = Syntax(str(self.text).rstrip(), self.lexer_name, theme="ansi_dark", word_wrap=True, padding=(0, 2))
        for segment in console.render(code, options):
            style = segment.style or Style()
            yield Segment(segment.text, Style(color=style.color, bold=style.bold, italic=style.italic), segment.control)


class AnswerMarkdown(Markdown):
    def __init__(self, markup: str, **options: Any) -> None:
        super().__init__(_with_boxes(markup), **options)

    elements: ClassVar = {
        **Markdown.elements, "list_item_open": _Item, "heading_open": _Heading, "fence": _Code, "code_block": _Code}

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        with console.use_theme(_STYLES):
            drawn = list(super().__rich_console__(console, options))
        yield from drawn


__all__ = ["AnswerMarkdown"]
