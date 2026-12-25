"""One running language server and the files it has been shown."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import threading
import time
from collections import Counter, OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from ...core.logger import get_logger
from ...domain.gateway.runtime_types import (
    CodeAnswer,
    CodeLookupFailed,
    CodeProblem,
    CodeQuery,
)
from .catalog import LanguageServer
from .connection import Connection, RequestRefused, ServerGone
from .lookup import look_up

logger = get_logger(__name__)

_MAX_OPEN = 30
# A server that reports on its own may do so in steps: syntax first, then types. One that
# does not say which version of a file it means may also still be busy with the last one.
_SETTLE_UNVERSIONED = 0.4
_SETTLE = 0.1
# How long a server must say nothing about being busy before it counts as having read the project.
_READ_SETTLE = 0.3
# Servers collect changes of files for a moment before they look at them; Pyright and gopls take half a second.
_CHANGES_SETTLE = 1.0
# The code of the error for an answer that a change of the files has overtaken.
_CONTENT_MODIFIED = "-32801"
_TSSERVER = "typescript.tsserverRequest"

_CAPABILITIES = {
    "textDocument": {
        "synchronization": {"didSave": True},
        "publishDiagnostics": {"versionSupport": True, "relatedInformation": False},
        "diagnostic": {"dynamicRegistration": False, "relatedDocumentSupport": False},
        "definition": {}, "references": {}, "implementation": {},
        "hover": {"contentFormat": ["markdown", "plaintext"]},
        "documentSymbol": {"hierarchicalDocumentSymbolSupport": True},
    },
    "workspace": {"configuration": True, "workspaceFolders": True, "didChangeConfiguration": {}},
    "window": {"workDoneProgress": True},
    # rust-analyzer says with it whether it has read the whole project.
    "experimental": {"serverStatusNotification": True},
}


@dataclass
class _Document:
    text: str
    version: int = 1
    modified_ns: int = 0
    # How often the server has reported on the current text, and when last.
    reports: int = 0
    reported_at: float = 0.0
    versioned: bool = False
    problems: tuple[CodeProblem, ...] = ()
    # What the model was told, or what was there before Wright's first edit. None: not known yet.
    known: Counter[tuple[str, str]] | None = field(default=None)


class RunningServer:
    """Use it from one thread at a time, through ``lock``."""

    def __init__(self, server: LanguageServer, project: Path, process: Any, scratch: Path) -> None:
        self.server, self.project = server, project
        self.lock = threading.Lock()
        self.used_at = time.monotonic()
        self.alive = True
        self._process, self._scratch = process, scratch
        self._settings = server.all_settings(project, scratch)
        self._documents: OrderedDict[Path, _Document] = OrderedDict()
        self._changed = threading.Condition()
        self.ready = False
        # How to ask for the problems of a file. None: the server reports them on its own.
        self._ask: Callable[[Path, float], tuple[CodeProblem, ...]] | None = None
        self._abilities: dict[str, Any] = {}
        # What the server says it is doing, such as reading the project, and since when it says nothing of the kind.
        self._busy: set[str] = set()
        self._quiet_since = time.monotonic()
        # When each file of the project last changed, as far as the server knows.
        self._started_ns = time.time_ns()
        self._files: dict[Path, int] | None = None
        self._connection = Connection(
            process.stdout, process.stdin,
            on_notification=self._notified, on_request=self._asked, on_end=self._ended,
        )
        threading.Thread(target=self._shake_hands, name="wright-language-start", daemon=True).start()

    # --- life

    def _shake_hands(self) -> None:
        """In a thread of its own: a slow server is ready for a later edit when it misses the first one."""
        uri = self.project.as_uri()
        try:
            answer = self._connection.request("initialize", {
                # The server may not see Wright's process in the sandbox and would take it for dead.
                "processId": None, "clientInfo": {"name": "wright"}, "rootUri": uri, "rootPath": str(self.project),
                "workspaceFolders": [{"uri": uri, "name": self.project.name}],
                "capabilities": _CAPABILITIES,
                "initializationOptions": {**self.server.options, **self._settings.get(self.server.first_section, {})},
            }, timeout=self.server.start_seconds)
        except (ServerGone, TimeoutError) as exc:
            logger.warning("language server %s did not start: %s %s", self.server.name, exc, self._last_words())
            self._ended()
            return
        abilities = self._abilities = answer.get("capabilities") or {}
        if abilities.get("diagnosticProvider") not in (None, False):  # an empty object is a yes
            self._ask = self._ask_server
        elif _TSSERVER in (abilities.get("executeCommandProvider") or {}).get("commands", ()):
            # It says nothing at all when a file without problems still has none.
            self._ask = self._ask_tsserver
        self._connection.notify("initialized", {})
        self._connection.notify("workspace/didChangeConfiguration", {"settings": self._settings})
        with self._changed:
            self.ready = True
            self._quiet_since = time.monotonic()
            self._changed.notify_all()

    def _last_words(self) -> str:
        try:
            return (self._scratch / "stderr.log").read_text(encoding="utf-8", errors="replace")[-500:].strip()
        except OSError:
            return ""

    def stop(self, grace: float = 1.0) -> None:
        self.alive = False
        try:
            if self.ready:
                self._connection.request("shutdown", None, timeout=grace)
                self._connection.notify("exit", None)
        except (ServerGone, TimeoutError):
            pass
        self._connection.close()
        try:
            self._process.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            pass
        # Also what the server started itself, such as tsserver.
        try:
            os.killpg(self._process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            self._process.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            logger.warning("language server %s did not end", self.server.name)
        shutil.rmtree(self._scratch, ignore_errors=True)

    # --- checking an edit

    def check_edit(
        self, path: Path, before: str | None, after: str, *, limit: float, cancelled: Callable[[], bool],
    ) -> list[tuple[Path, CodeProblem]]:
        """Problems that this edit brought, in this file or in others that are open.

        ``before`` is None for a new file. Empty as well when the server has no answer in time.
        """
        deadline = time.monotonic() + limit
        self.used_at = time.monotonic()
        with self._changed:
            while self.alive and not self.ready and not cancelled() and time.monotonic() < deadline:
                self._changed.wait(0.1)
            if not self.ready or not self.alive:
                return []
        self._reload_others(path)
        document = self._documents.get(path)
        if before is not None and (document is None or document.text != before or document.known is None):
            self._show(path, before)
            document = self._documents[path]
            self._look(document, path, deadline, cancelled)
            with self._changed:
                document.known = _counted(document.problems) if document.reports else None
        self._show(path, after, saved=True)
        document = self._documents[path]
        if before is None:
            document.known = Counter()
        self._look(document, path, deadline, cancelled)
        if self._ask is not None:
            for other, shown in list(self._documents.items()):
                if other != path and time.monotonic() < deadline and not cancelled():
                    self._look(shown, other, deadline, cancelled)
        self.used_at = time.monotonic()
        return self._news(path)

    # --- answering a question

    def look_up(
        self, query: CodeQuery, path: Path, text: str, *, files: Callable[[], dict[Path, int]], limit: float,
        cancelled: Callable[[], bool],
    ) -> CodeAnswer:
        """Raises CodeLookupFailed when there is no answer in time, or the server refuses the question."""
        deadline = time.monotonic() + limit
        self.used_at = time.monotonic()
        self._wait_until_read(deadline, cancelled)
        self._reload_others(path)
        if self._tell_changes(files()):
            time.sleep(min(_CHANGES_SETTLE, max(deadline - time.monotonic(), 0)))
            self._wait_until_read(deadline, cancelled)
        if path not in self._documents:
            # tsserver reads a project only now that a file of it is open.
            with self._changed:
                self._quiet_since = time.monotonic()
            self._show(path, text)
            self._wait_until_read(deadline, cancelled)
        self._show(path, text)

        def ask(method: str, params: dict[str, Any]) -> Any:
            for again in (True, False):
                try:
                    return self._connection.request(
                        method, params, timeout=max(deadline - time.monotonic(), 0), cancelled=cancelled)
                except RequestRefused as exc:
                    if not again or _CONTENT_MODIFIED not in str(exc):
                        raise CodeLookupFailed(f"The language server refused the question: {exc}") from exc
                    self._wait_until_read(deadline, cancelled)
            return None

        try:
            return look_up(query, path, text, abilities=self._abilities, ask=ask)
        except TimeoutError as exc:
            raise CodeLookupFailed("The language server did not answer in time. Use grep instead") from exc
        finally:
            self.used_at = time.monotonic()

    def _wait_until_read(self, deadline: float, cancelled: Callable[[], bool]) -> None:
        """Before it has read the project, a server answers with a part of the truth, or with nothing."""
        with self._changed:
            while self.alive and not cancelled():
                now = time.monotonic()
                if self.ready and not self._busy and now - self._quiet_since >= _READ_SETTLE:
                    return
                if now >= deadline:
                    raise CodeLookupFailed(
                        "The language server is still reading the project. Use grep for now, or ask again later")
                self._changed.wait(0.1)
        if not self.alive:
            raise ServerGone(self.server.name)
        raise CodeLookupFailed("Cancelled")

    def _tell_changes(self, files: dict[Path, int]) -> bool:
        """Files that nobody opened change as well, by a command or a person; few servers watch them themselves."""
        known, self._files = self._files, files
        changes: list[tuple[Path, int]] = []
        if known is None:
            # New or only changed, that is not known here.
            changes = [(path, kind) for path, changed in files.items() if changed >= self._started_ns for kind in (1, 2)]
        else:
            changes += [(path, 1 if path not in known else 2) for path, changed in files.items() if known.get(path) != changed]
            changes += [(path, 3) for path in known.keys() - files.keys()]
        if changes:
            self._connection.notify("workspace/didChangeWatchedFiles", {
                "changes": [{"uri": path.as_uri(), "type": kind} for path, kind in changes]})
        return bool(changes)

    def _news(self, edited: Path) -> list[tuple[Path, CodeProblem]]:
        found = []
        with self._changed:
            for path, document in sorted(self._documents.items(), key=lambda item: item[0] != edited):
                if not document.reports:
                    continue
                now = _counted(document.problems)
                if document.known is not None:
                    extra = now - document.known
                    # Of several alike, the later ones; which of them is new cannot be told.
                    for problem in reversed(document.problems):
                        if extra[key := (problem.code, problem.message)] > 0:
                            extra[key] -= 1
                            found.append((path, problem))
                document.known = now
        order = {path: index for index, path in enumerate(dict.fromkeys(path for path, _ in found))}
        return sorted(found, key=lambda item: (order[item[0]], item[1].line, item[1].column))

    def _show(self, path: Path, text: str, *, saved: bool = False) -> None:
        """Make ``text`` what the server has for ``path``."""
        uri = path.as_uri()
        document = self._documents.get(path)
        if document is None:
            document = self._documents[path] = _Document(text)
            self._connection.notify("textDocument/didOpen", {"textDocument": {
                "uri": uri, "languageId": self.server.language_of(path), "version": 1, "text": text,
            }})
            self._close_oldest()
        elif document.text != text:
            with self._changed:
                document.text = text
                document.version += 1
                document.reports = 0
            self._connection.notify("textDocument/didChange", {
                "textDocument": {"uri": uri, "version": document.version}, "contentChanges": [{"text": text}],
            })
        self._documents.move_to_end(path)
        document.modified_ns = _modified(path)
        if saved:
            self._connection.notify("workspace/didChangeWatchedFiles", {"changes": [{"uri": uri, "type": 2}]})
            self._connection.notify("textDocument/didSave", {"textDocument": {"uri": uri}, "text": text})

    def _close_oldest(self) -> None:
        while len(self._documents) > _MAX_OPEN:
            with self._changed:
                path, _document = self._documents.popitem(last=False)
            self._connection.notify("textDocument/didClose", {"textDocument": {"uri": path.as_uri()}})

    def _reload_others(self, edited: Path) -> None:
        """Commands and people change files as well."""
        for path, document in list(self._documents.items()):
            if path == edited or _modified(path) == document.modified_ns:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                with self._changed:
                    del self._documents[path]
                self._connection.notify("textDocument/didClose", {"textDocument": {"uri": path.as_uri()}})
                continue
            self._show(path, text)

    def _look(self, document: _Document, path: Path, deadline: float, cancelled: Callable[[], bool]) -> None:
        """Get the problems of the current text into ``document``, when the server has them in time."""
        if self._ask is None:
            self._wait(document, deadline, cancelled)
            return
        try:
            problems = self._ask(path, max(deadline - time.monotonic(), 0))
        except TimeoutError:
            return
        with self._changed:
            document.problems = problems
            document.reports += 1

    def _ask_server(self, path: Path, timeout: float) -> tuple[CodeProblem, ...]:
        report = self._connection.request(
            "textDocument/diagnostic", {"textDocument": {"uri": path.as_uri()}}, timeout=timeout) or {}
        return _errors(report.get("items"))

    def _ask_tsserver(self, path: Path, timeout: float) -> tuple[CodeProblem, ...]:
        deadline, found = time.monotonic() + timeout, []
        for kind in ("syntacticDiagnosticsSync", "semanticDiagnosticsSync"):
            answer = self._connection.request("workspace/executeCommand", {
                "command": _TSSERVER, "arguments": [kind, {"file": str(path)}],
            }, timeout=max(deadline - time.monotonic(), 0)) or {}
            found += [
                CodeProblem(item["start"]["line"], item["start"]["offset"], str(item.get("text") or ""), str(item.get("code") or ""))
                for item in answer.get("body") or [] if item.get("category") == "error"
            ]
        return tuple(found)

    def _wait(self, document: _Document, deadline: float, cancelled: Callable[[], bool]) -> None:
        with self._changed:
            while self.alive and not cancelled():
                now = time.monotonic()
                quiet = _SETTLE if document.versioned else _SETTLE_UNVERSIONED
                if document.reports and now - document.reported_at >= quiet:
                    return
                if now >= deadline:
                    return
                self._changed.wait(min(0.1, deadline - now))

    # --- what the server says

    def _notified(self, method: str, params: dict[str, Any]) -> None:
        if method == "$/progress":
            kind = (params.get("value") or {}).get("kind")
            self._says_busy(str(params.get("token")), kind != "end")
        elif method == "experimental/serverStatus":
            self._says_busy(method, params.get("quiescent") is False)
        if method != "textDocument/publishDiagnostics" or self._ask is not None:
            return
        path = Path(unquote(urlsplit(str(params.get("uri"))).path))
        problems = _errors(params.get("diagnostics"))
        with self._changed:
            document = self._documents.get(path)
            if document is None:
                return
            version = params.get("version")
            document.versioned = isinstance(version, int)
            if document.versioned and version != document.version:
                return
            document.problems = problems
            document.reports += 1
            document.reported_at = time.monotonic()
            self._changed.notify_all()

    def _says_busy(self, work: str, busy: bool) -> None:
        with self._changed:
            (self._busy.add if busy else self._busy.discard)(work)
            self._quiet_since = time.monotonic()
            self._changed.notify_all()

    def _asked(self, method: str, params: Any) -> Any:
        if method == "workspace/configuration":
            return [self._section(str(item.get("section") or "")) for item in params.get("items") or []]
        if method == "workspace/workspaceFolders":
            return [{"uri": self.project.as_uri(), "name": self.project.name}]
        if method == "workspace/applyEdit":
            return {"applied": False}
        return None

    def _section(self, name: str) -> Any:
        found: Any = self._settings
        for part in filter(None, name.split(".")):
            found = found.get(part) if isinstance(found, dict) else None
        return found

    def _ended(self) -> None:
        with self._changed:
            self.alive = False
            self._changed.notify_all()


def _errors(items: Any) -> tuple[CodeProblem, ...]:
    return tuple(_problem(item) for item in items or [] if item.get("severity", 1) == 1)


def _problem(item: dict[str, Any]) -> CodeProblem:
    start = item.get("range", {}).get("start", {})
    return CodeProblem(
        line=int(start.get("line", 0)) + 1, column=int(start.get("character", 0)) + 1,
        message=str(item.get("message") or "").replace("\xa0", " ").strip(), code=str(item.get("code") or ""),
    )


def _counted(problems: tuple[CodeProblem, ...]) -> Counter[tuple[str, str]]:
    return Counter((problem.code, problem.message) for problem in problems)


def _modified(path: Path) -> int:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0
