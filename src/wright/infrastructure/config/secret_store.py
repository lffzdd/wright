"""API keys in the system keychain, or in ``~/.wright/.env`` where there is none.

Edits of the file keep every other line and comment, write the file atomically with
owner-only permissions, and update the process environment so the next
session sees the change without a restart.
"""

from __future__ import annotations

import json
import os
import re
import threading
from collections.abc import Callable, Iterable, Mapping, MutableMapping
from pathlib import Path
from typing import Any

from dotenv import dotenv_values

from ...core.file_lock import FileLock
from ...core.json_file import replace_text
from ...core.logger import get_logger
from ...core.paths import wright_home
from ...domain.gateway.secrets import SecretPlace
from . import keychain as keychain_module
from .keychain import MAX_VALUE, Keychain, KeychainError

logger = get_logger(__name__)

_LOCK = threading.RLock()
# What was last read from the keychain, for the list it was read with.
_READ: dict[tuple, dict[str, str]] = {}


class DotenvSecretStore:
    def __init__(self, path: Path | None = None, *, environ: MutableMapping[str, str] | None = None) -> None:
        self._path = path
        self._environ = environ

    def path(self) -> Path:
        return self._path or wright_home() / ".env"

    def stored(self) -> Mapping[str, str]:
        target = self.path()
        if not target.is_file():
            return {}
        return {name: value for name, value in dotenv_values(target).items() if value}

    def environment(self) -> MutableMapping[str, str]:
        return self._environ if self._environ is not None else os.environ

    def write(self, name: str, value: str | None) -> None:
        self._edit_file(name, value)
        self._show(name, value)

    def _edit_file(self, name: str, value: str | None) -> None:
        target = self.path()
        if value is None and not target.is_file():
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        with _LOCK, FileLock(target.with_name(f"{target.name}.lock")):
            lines = target.read_text(encoding="utf-8").splitlines() if target.is_file() else []
            _replace(target, _edit(lines, name, value))

    def _show(self, name: str, value: str | None) -> None:
        environ = self.environment()
        if value is None:
            environ.pop(name, None)
        else:
            environ[name] = value


def _edit(lines: list[str], name: str, value: str | None) -> list[str]:
    assignment = re.compile(rf"^\s*(?:export\s+)?{re.escape(name)}\s*=")
    kept = [line for line in lines if not assignment.match(line)]
    if value is not None:
        # Single quotes keep the value literal; the service refuses quotes and newlines.
        kept.append(f"{name}='{value}'")
    return kept


def _replace(target: Path, lines: list[str]) -> None:
    replace_text(target, "\n".join(lines) + ("\n" if lines else ""), mode=0o600)


class UserSecretStore(DotenvSecretStore):
    """The keychain first, the file where the keychain does not do.

    ``keychain.json`` names the keys in the keychain, never their values. Without that
    file the keychain is not touched, so nobody is asked to unlock it for nothing. A key
    in both places counts as the file has it: that is where a person writes one by hand.
    """

    def __init__(
        self, path: Path | None = None, *, environ: MutableMapping[str, str] | None = None,
        keychain: Callable[[], Keychain | None] | None = None, prefer_keychain: Callable[[], bool] = lambda: True,
    ) -> None:
        super().__init__(path, environ=environ)
        self._open = keychain or (lambda: keychain_module.system_keychain())
        self._prefer = prefer_keychain

    def keychain(self) -> str:
        found = self._open()
        return found.id if found is not None else ""

    def prefers_keychain(self) -> bool:
        return self._prefer()

    def stored(self) -> Mapping[str, str]:
        return {**self.in_keychain(), **super().stored()}

    def place(self, name: str) -> SecretPlace | None:
        if name in super().stored():
            return "file"
        return "keychain" if name in self._names() else None

    def in_keychain(self) -> dict[str, str]:
        """The keys that could be read there."""
        names = self._names()
        if not names:
            return {}
        # Asked for on every command; the keychain is read again only when its list changed.
        mark = (str(self._list()), tuple(names), self._version())
        with _LOCK:
            if mark not in _READ:
                found = self._open()
                values: dict[str, str] = {}
                for name in names if found is not None else ():
                    try:
                        value = found.get(name)
                    except KeychainError as exc:
                        logger.warning("%s could not be read from the system keychain: %s", name, exc)
                        continue
                    if value:
                        values[name] = value
                if len(values) < len(names):
                    return values  # It may be unlocked by the next time.
                _READ.clear()
                _READ[mark] = values
            return dict(_READ[mark])

    def write(self, name: str, value: str | None) -> None:
        if value is not None and self._prefer() and self._keep(name, value):
            self._edit_file(name, None)
        else:
            self._edit_file(name, value)
            self._forget(name)
        self._show(name, value)

    def move(self, names: Iterable[str], to: SecretPlace) -> dict[str, str]:
        """Take keys to the other place. Returns why each one that stays where it was could not go.

        The old copy goes only after the new one was read back and is the same.
        """
        failed: dict[str, str] = {}
        in_file, in_keychain = super().stored(), self.in_keychain()
        for name in names:
            if to == "keychain" and name in in_file:
                if problem := self._try_keep(name, in_file[name]):
                    failed[name] = problem
                else:
                    self._edit_file(name, None)
            elif to == "file" and name in self._names() and name not in in_file:
                if name not in in_keychain:
                    failed[name] = "it could not be read from the keychain"
                    continue
                self._edit_file(name, in_keychain[name])
                if super().stored().get(name) == in_keychain[name]:
                    self._forget(name)
                else:
                    failed[name] = "it could not be written to the file"
        return failed

    def _keep(self, name: str, value: str) -> bool:
        problem = self._try_keep(name, value)
        if problem:
            logger.warning("%s is kept in %s, not in the system keychain: %s", name, self.path(), problem)
        return not problem

    def _try_keep(self, name: str, value: str) -> str:
        found = self._open()
        if found is None:
            return "this system has no keychain Wright can use"
        if len(value) > MAX_VALUE or not value.isascii():
            return "the keychain does not take a value like this"
        try:
            found.set(name, value)
            if found.get(name) != value:
                return "it was not the same when read back"
        except KeychainError as exc:
            return str(exc)
        self._note(name, kept=True)
        return ""

    def _forget(self, name: str) -> None:
        if name not in self._names():
            return
        found = self._open()
        try:
            if found is not None:
                found.delete(name)
        except KeychainError as exc:
            logger.warning("%s could not be removed from the system keychain: %s", name, exc)
        self._note(name, kept=False)

    def _list(self) -> Path:
        return self.path().with_name("keychain.json")

    def _document(self) -> dict[str, Any]:
        try:
            document = json.loads(self._list().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return document if isinstance(document, dict) else {}

    def _names(self) -> list[str]:
        names = self._document().get("keys")
        return [name for name in names if isinstance(name, str)] if isinstance(names, list) else []

    def _version(self) -> int:
        version = self._document().get("version")
        return version if isinstance(version, int) else 0

    def _note(self, name: str, *, kept: bool) -> None:
        target = self._list()
        target.parent.mkdir(parents=True, exist_ok=True)
        with _LOCK, FileLock(target.with_name(f"{target.name}.lock")):
            names = set(self._names()) - {name} | ({name} if kept else set())
            # The version tells other processes that a value changed, too.
            document = {"version": self._version() + 1, "keys": sorted(names)}
            replace_text(target, json.dumps(document) + "\n", mode=0o600)


__all__ = ["DotenvSecretStore", "UserSecretStore"]
