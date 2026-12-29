"""Questions about symbols, answered by the language server of the file."""

from __future__ import annotations

import re
import time
from typing import Any

from ....domain.gateway.runtime_types import (
    CodeAnswer,
    CodeLookupFailed,
    CodePlace,
    CodeQuery,
    ExecutionPath,
)
from ....domain.model.tool import AccessTarget, ToolAccess, ToolResult
from ....domain.model.tool_definition import ALL_ROLES, Tool
from ....domain.model.tool_names import CODE_LOOKUP
from ....domain.model.tool_runtime import ToolRuntime
from .common import _backend, _describe_file_read, _safe_path
from .listing_text import with_places_as_text
from .search import SEARCH_SECONDS

_MAX_PLACES = 200
_MAX_SYMBOLS = 500
_MAX_TEXT = 6_000
_NOTHING = {
    "definition": "The language server knows no definition of this name here.",
    "references": "The language server finds no use of it in the project. Code that builds the name at run time is not seen.",
    "implementations": "The language server finds no implementation.",
    "describe": "The language server has nothing to say about this name here.",
    "outline": "The language server finds no symbols in this file.",
}


# What stands before the name where most languages define something.
_DEFINES = (
    r"\b(?:class|def|fn|func|function|interface|struct|type|enum|trait|union|namespace|module|object|record|protocol|const|let|var|val|static)"
    r"\s+(?:\([^)]*\)\s*)?"
)
_MAX_FILES = 8


def look_up_code(
    action: str, file: str = ".", symbol: str = "", line: int | None = None, runtime: ToolRuntime | None = None,
) -> ToolResult:
    try:
        assert runtime is not None
        runtime.raise_if_cancelled()
        if action not in _NOTHING:
            return ToolResult.fail(f"action must be one of {', '.join(_NOTHING)}")
        if action != "outline" and not symbol.strip():
            return ToolResult.fail("symbol is needed: the name to ask about, as it is written in the file")
        backend = _backend(runtime)
        path = _safe_path(file, runtime)
        kind = backend.metadata(path).kind
        if kind == "missing":
            return ToolResult.fail(f"Path does not exist: {file}")
        if kind == "directory":
            if action == "outline":
                return ToolResult.fail("outline needs a file")
            path, line = _defining_file(symbol, path, runtime), None
        answer = backend.look_up_code(
            CodeQuery(action, path, symbol.strip(), None if line is None else int(line)),  # type: ignore[arg-type]
            cancelled=runtime.is_cancelled,
        )
        runtime.raise_if_cancelled()
        data = _result(action, answer, backend)
        return ToolResult.success(data, model_data=with_places_as_text(data))
    except CodeLookupFailed as exc:
        return ToolResult.fail(str(exc))
    except Exception as exc:
        return ToolResult.fail(str(exc))


def _defining_file(symbol: str, folder: ExecutionPath, runtime: ToolRuntime) -> ExecutionPath:
    """The file that defines ``symbol``, or the class before its dot, going by the text."""
    name = next(iter(re.findall(r"[\w$]+", symbol)), symbol)
    backend = _backend(runtime)
    deadline = time.monotonic() + SEARCH_SECONDS
    files: dict[ExecutionPath, int] = {}
    try:
        candidates = backend.iter_search_candidates(folder, deadline=deadline, cancellation_check=runtime.is_cancelled)
        for match in backend.search_files(
            candidates, rf"{_DEFINES}{re.escape(name)}\b", case_sensitive=True, deadline=deadline,
            cancellation_check=runtime.is_cancelled,
        ):
            files.setdefault(match.path, match.line)
    except TimeoutError:
        pass  # what was found may be enough
    if not files:
        raise CodeLookupFailed(f"No definition of {name} was found in this folder. Pass a file where it is defined or used")
    if len(files) > 1:
        found = sorted(f"{backend.display_path(path)}:{line}" for path, line in files.items())
        more = f" and {len(found) - _MAX_FILES} more" if len(found) > _MAX_FILES else ""
        raise CodeLookupFailed(
            f"{name} is defined in several files: {', '.join(found[:_MAX_FILES])}{more}. Pass the one you mean as file")
    return next(iter(files))


def _result(action: str, answer: CodeAnswer, backend: Any) -> dict[str, Any]:
    notes = [answer.note] if answer.note else []
    if action == "outline":
        result: dict[str, Any] = {"symbols": [_symbol_line(place) for place in answer.places[:_MAX_SYMBOLS]]}
        limit = _MAX_SYMBOLS
    elif action == "describe":
        result = {"description": answer.text[:_MAX_TEXT]}
        limit = 0
    else:
        names = {path: backend.display_path(path) for path in {place.path for place in answer.places}}
        places = sorted(answer.places, key=lambda place: (names[place.path], place.line, place.column))
        result = {"matches": [
            {"path": names[place.path], "line": place.line, "column": place.column, "text": place.text}
            for place in places[:_MAX_PLACES]
        ]}
        limit = _MAX_PLACES
    if limit and len(answer.places) > limit:
        result["truncated"] = True
        notes.append(f"Only the first {limit} of {len(answer.places):,} are listed.")
    if not answer.places and not answer.text:
        notes.append(_NOTHING[action])
    return {**result, **({"note": " ".join(notes)} if notes else {})}


def _symbol_line(place: CodePlace) -> str:
    name = f"{place.parent}.{place.name}" if place.parent else place.name
    return f"{place.line}: {place.kind} {name}" if place.kind else f"{place.line}: {name}"


def _describe_access(args: dict) -> ToolAccess:
    access = _describe_file_read(args)
    everywhere = AccessTarget("directory", ".", "file_read", True, "directory")
    return ToolAccess(access.operations, (*access.targets, everywhere), access.subject, access.risk_flags, access.reason)


code_lookup_tool = Tool(
    name=CODE_LOOKUP,
    roles=ALL_ROLES,
    description=(
        "Ask the project's language server about a symbol. It knows scopes, imports and types, so it tells apart "
        "different things with the same name, which a text search cannot. Use it to find every caller before changing a "
        "function or type, and to jump to a definition; search the text for strings, comments and names you only half know. "
        "Every place it returns is about exactly this symbol, whatever the variable before the dot is called. "
        "definition, references and implementations return places; describe returns the signature, type and "
        "documentation; outline lists the symbols of a file."
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": list(_NOTHING)},
            "file": {"type": "string", "description": "A file where the symbol is defined or used. When you do not know one, leave it out or pass a folder: the definition is looked for there"},
            "symbol": {"type": "string", "description": "The name as written in the file; Class.method also works. Not needed for outline"},
            "line": {"type": "integer", "minimum": 1, "description": "The line of the file with the use that is meant, when the name stands for several things"},
        },
        "required": ["action"],
    },
    call=lambda args, runtime: look_up_code(**args, runtime=runtime),
    access_descriptor=_describe_access,
    is_concurrency_safe=lambda args: True,
    required_capabilities=frozenset({"execution"}),
)

__all__ = ["code_lookup_tool", "look_up_code"]
