"""How the terminals draw an answer, which people read there and copy from there."""

from __future__ import annotations

from typing import ClassVar

from rich.console import Console, ConsoleOptions, RenderResult
from rich.markdown import CodeBlock, Heading, ListItem, Markdown
from rich.segment import Segment
from rich.style import Style
from rich.syntax import Syntax
from rich.theme import Theme

_INLINE_CODE = Theme({"markdown.code": "bold cyan"})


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
    elements: ClassVar = {
        **Markdown.elements, "list_item_open": _Item, "heading_open": _Heading, "fence": _Code, "code_block": _Code}

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        with console.use_theme(_INLINE_CODE):  # Rich puts it on black
            drawn = list(super().__rich_console__(console, options))
        yield from drawn


__all__ = ["AnswerMarkdown"]
