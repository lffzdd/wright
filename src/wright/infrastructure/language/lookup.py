"""Where a symbol is defined and used, asked by name instead of by line and column."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from ...domain.gateway.runtime_types import (
    CodeAnswer,
    CodeLookupFailed,
    CodePlace,
    CodeQuery,
    ExecutionPath,
)

# Asks the server and waits for its answer.
Ask = Callable[[str, dict[str, Any]], Any]

_METHODS = {
    "definition": ("textDocument/definition", "definitionProvider"),
    "references": ("textDocument/references", "referencesProvider"),
    "implementations": ("textDocument/implementation", "implementationProvider"),
    "describe": ("textDocument/hover", "hoverProvider"),
    "outline": ("textDocument/documentSymbol", "documentSymbolProvider"),
}
_KINDS = (
    "", "file", "module", "namespace", "package", "class", "method", "property", "field", "constructor", "enum",
    "interface", "function", "variable", "constant", "string", "number", "boolean", "array", "object", "key", "null",
    "enum member", "struct", "event", "operator", "type parameter",
)
# A local variable says little about a file, and there are many.
_LOCAL_KINDS = frozenset({"variable", "constant"})
_CALLABLE_KINDS = frozenset({"function", "method", "constructor"})
# How many places of a name in a file are tried when the outline does not know it.
_TRIES = 6


@dataclass(frozen=True)
class _Symbol:
    name: str
    kind: str
    line: int  # from 0, like the column, which counts UTF-16 units
    column: int
    parents: tuple[tuple[str, str], ...] = ()


def look_up(query: CodeQuery, path: Path, text: str, *, abilities: dict[str, Any], ask: Ask) -> CodeAnswer:
    """The answer to ``query`` about ``path``, which the server has open as ``text``. Places have no text yet."""
    method, ability = _METHODS[query.action]
    if abilities.get(ability) in (None, False):
        raise CodeLookupFailed(f"The language server for this file cannot answer {query.action}")
    document = {"textDocument": {"uri": path.as_uri()}}
    outline = []
    if abilities.get("documentSymbolProvider") not in (None, False) and (query.action == "outline" or query.line is None):
        outline = list(_symbols(ask("textDocument/documentSymbol", document) or []))
    if query.action == "outline":
        return CodeAnswer(tuple(
            CodePlace(_place(path), symbol.line + 1, symbol.column + 1, name=symbol.name, kind=symbol.kind,
                      parent=".".join(name for name, _ in symbol.parents))
            for symbol in outline
            if not (symbol.kind in _LOCAL_KINDS and any(kind in _CALLABLE_KINDS for _, kind in symbol.parents))
        ))
    defined = _named(query.symbol, outline)
    starts = [(symbol.line, symbol.column) for symbol in defined] or _occurrences(query, text)
    params = {**document, **({"context": {"includeDeclaration": False}} if query.action == "references" else {})}
    note = ""
    if len(defined) > 1:
        others = ", ".join(str(symbol.line + 1) for symbol in defined[1:])
        note = f"This is about line {defined[0].line + 1}. The file also defines the name on line {others}; pass line to ask about that one."
    for line, column in starts[:_TRIES]:
        found = ask(method, {**params, "position": {"line": line, "character": column}})
        if query.action == "describe":
            if said := _hover_text(found):
                return CodeAnswer(text=said, note=note)
        elif places := tuple(_places(found)):
            return CodeAnswer(places, note=note)
        if defined:  # the name itself was found, and nothing else is to be said about it
            break
    return CodeAnswer(note=note)


def _symbols(items: list[dict[str, Any]], parents: tuple[tuple[str, str], ...] = ()) -> Iterator[_Symbol]:
    """Both forms of the answer: a tree, or a flat list that names each parent."""
    for item in items:
        name, number = str(item.get("name") or ""), int(item.get("kind") or 0)
        kind = _KINDS[number] if 0 < number < len(_KINDS) else ""
        where = item.get("selectionRange") or (item.get("location") or {}).get("range") or {}
        start = where.get("start") or {}
        above = parents or (((str(item["containerName"]), ""),) if item.get("containerName") else ())
        yield _Symbol(name, kind, int(start.get("line", 0)), int(start.get("character", 0)), above)
        yield from _symbols(item.get("children") or [], (*parents, (name, kind)))


def _named(asked: str, outline: list[_Symbol]) -> list[_Symbol]:
    """The symbols called ``name`` or ``Parent.name``. Go writes ``(*Parent).name`` itself, Rust ``impl Parent``."""
    *parents, name = _parts(asked)
    found = [symbol for symbol in outline if _parts(symbol.name)[-1:] == [name]]
    if not parents:
        return found
    return [
        symbol for symbol in found
        if parents[-1] in _parts(symbol.name)[:-1] or any(parents[-1] in _parts(above) for above, _ in symbol.parents[-1:])
    ]


def _parts(name: str) -> list[str]:
    return re.findall(r"[\w$#@]+", name) or [name]


def _occurrences(query: CodeQuery, text: str) -> list[tuple[int, int]]:
    """Where the name stands in the file, in the protocol's terms."""
    name = _parts(query.symbol)[-1]
    word = re.compile(rf"(?<![\w$]){re.escape(name)}(?![\w$])")
    lines = text.splitlines()
    found = [
        (number, len(line[:match.start()].encode("utf-16-le")) // 2)
        for number, line in enumerate(lines) for match in word.finditer(line)
    ]
    if not found:
        raise CodeLookupFailed(f"{name} does not appear in this file. Name a file where it is defined or used")
    if query.line is None:
        return found
    on_line = [place for place in found if place[0] == query.line - 1]
    if not on_line:
        near = sorted(dict.fromkeys(line + 1 for line, _ in found), key=lambda line: abs(line - query.line))[:5]
        raise CodeLookupFailed(f"{name} is not on line {query.line}. It is on line {', '.join(map(str, sorted(near)))}")
    return on_line


def _places(found: Any) -> Iterator[CodePlace]:
    seen = set()
    for item in [found] if isinstance(found, dict) else found or []:
        address = urlsplit(str(item.get("targetUri") or item.get("uri") or ""))
        if address.scheme != "file":
            continue
        start = (item.get("targetSelectionRange") or item.get("range") or {}).get("start") or {}
        place = CodePlace(
            _place(Path(unquote(address.path))), int(start.get("line", 0)) + 1, int(start.get("character", 0)) + 1)
        if place not in seen:
            seen.add(place)
            yield place


def _place(path: Path) -> ExecutionPath:
    return ExecutionPath("local", str(path))


def _hover_text(found: Any) -> str:
    contents = found.get("contents") if isinstance(found, dict) else None
    parts = contents if isinstance(contents, list) else [contents]
    said = [str(part.get("value") or "") if isinstance(part, dict) else str(part or "") for part in parts]
    return "\n".join(part.strip() for part in said if part.strip())
