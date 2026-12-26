"""How the terminals draw an answer, which people read there and copy from there."""

from __future__ import annotations

import re
import unicodedata
from pathlib import PurePath
from typing import Any, ClassVar
from urllib.parse import quote, unquote

from markdown_it import MarkdownIt
from markdown_it.rules_inline import StateInline
from markdown_it.token import Token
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


_FILE_LINK = re.compile(r"\]\(file://", re.IGNORECASE)
_WEB_LINK = re.compile(r"[a-z][a-z0-9+.-]+:|#", re.IGNORECASE)
_DRIVE = re.compile(r"/[a-z]:[\\/]", re.IGNORECASE)  # as in file:///C:/repo
_LINE = re.compile(r"(?::\d+(?::\d+|[-–]\d+)?|#L\d+(?:-L?\d+)?)$")

# ``**`` around text without another ``**``, where code and escaped characters count as text.
_STRONG = re.compile(r"\*\*(?![\s*])((?:\\[^\n]|`[^`]*`|\*(?!\*)|[^\\`*])*?[^\s*\\])\*\*(?!\*)")
_CJK = re.compile(r"[\u3000-\u30ff\u3400-\u9fff\uac00-\ud7af\uff00-\uffef]")


def _cjk_strong(state: StateInline, silent: bool) -> bool:
    """Bold text that ends or begins with punctuation and touches a word: ``**注意：**先备份``.

    Markdown tells an opening mark from a closing one by the spaces around it. Chinese and
    Japanese put none there, so it would leave the asterisks in the text.
    """
    match = _STRONG.match(state.src, state.pos, state.posMax)
    if not match or not any(unicodedata.category(match[1][at])[0] in "PS" for at in (0, -1)):
        return False
    if not _CJK.search(state.src, match.start(), match.end() + 1):
        return False
    if not silent:
        end = state.posMax
        state.push("strong_open", "strong", 1).markup = "**"
        state.pos, state.posMax = match.start(1), match.end(1)
        state.md.inline.tokenize(state)
        state.posMax = end
        state.push("strong_close", "strong", -1).markup = "**"
    state.pos = match.end()
    return True


_PARSER = MarkdownIt().enable("strikethrough").enable("table")  # as Rich sets it up
_PARSER.inline.ruler.before("emphasis", "cjk_strong", _cjk_strong)


def _prepared(text: str) -> str:
    """``- [x]`` as a ticked box, which Rich would leave as it is written, and ``file:`` links in the form
    the parser lets through. Code keeps both."""
    parts = _FENCED.split(text)  # text, block, its fence, text, ...
    parts[::3] = [
        _FILE_LINK.sub("](sandbox:", _TASK.sub(lambda m: f"{m[1]}{'☐' if m[2] == ' ' else '☑'}", part)) for part in parts[::3]
    ]
    del parts[2::3]
    return "".join(parts)


def _name_files(tokens: list[Token]) -> None:
    """Write out where a link to a file leads. A terminal opens only whole addresses and shows none of them."""
    for token in tokens:
        if token.children:
            token.children = _named(token.children)


def _absolute(path: str) -> bool:
    """Also ``/repo/a.csv`` on Windows, where that names no drive but still no place in the project."""
    return path.startswith("/") or PurePath(path).is_absolute()


def _address(path: str) -> str:
    """The address of a file. The one of ``C:\\repo`` begins with ``file:///C:``."""
    plain = PurePath(_LINE.sub("", path)).as_posix()
    return "file://" + quote(plain if plain.startswith("/") else f"/{plain}", safe="/:")


def _named(tokens: list[Token]) -> list[Token]:
    shown: list[Token] = []
    start = 0  # where the text of the open link begins
    path = ""
    for token in tokens:
        if token.type == "link_open":
            href = unquote(str(token.attrs.get("href", "")))
            local = re.sub(r"^sandbox:(//(?=/))?", "", href, flags=re.IGNORECASE)
            path = "" if _WEB_LINK.match(local) else local.removeprefix("/") if _DRIVE.match(local) else local
            start = len(shown) + 1
            if path and _absolute(path):
                token.attrs["href"] = _address(path)
            elif path:
                continue
        elif token.type == "link_close" and path:
            text = "".join(part.content for part in shown[start - 1:])
            if _absolute(path):
                shown.append(token)
            if PurePath(_LINE.sub("", path)).name not in text:
                shown.append(Token("text", "", 0, content=f" ({path})"))
            path = ""
            continue
        shown.append(token)
    return shown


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
        super().__init__("", **options)
        self.markup = _prepared(markup)
        self.parsed = _PARSER.parse(self.markup)
        _name_files(self.parsed)

    elements: ClassVar = {
        **Markdown.elements, "list_item_open": _Item, "heading_open": _Heading, "fence": _Code, "code_block": _Code}

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        with console.use_theme(_STYLES):
            drawn = list(super().__rich_console__(console, options))
        yield from drawn


__all__ = ["AnswerMarkdown"]
