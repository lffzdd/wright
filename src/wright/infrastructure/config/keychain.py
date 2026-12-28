"""The system's own place for passwords: Keychain on macOS, Credential Manager on Windows, Secret Service on Linux."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Protocol

from ...core.lazy_import import lazy_module
from ...core.paths import wright_home

# Not installed on macOS, which has a program for this.
keyring = lazy_module("keyring") if sys.platform != "darwin" else None

_SECURITY = Path("/usr/bin/security")
_NOT_FOUND = 44
# ``security -i`` reads lines of up to 4096 bytes and cuts longer ones without a word.
_LINE_LIMIT = 4000
# A locked keychain asks the person for the password; without a screen nobody answers.
_TIMEOUT = 20
# What Windows keeps of one entry, in UTF-16.
MAX_VALUE = 1200


class KeychainError(Exception):
    """The keychain could not be read or written."""


class Keychain(Protocol):
    id: str

    def get(self, name: str) -> str | None: ...

    def set(self, name: str, value: str) -> None: ...

    def delete(self, name: str) -> None: ...


def _service() -> str:
    """One set of entries for each Wright home, so a second one does not overwrite the first."""
    home = wright_home()
    return "Wright" if home == Path.home() / ".wright" else f"Wright {home}"


class MacKeychain:
    """Through the system's ``security`` program, as Claude Code does.

    An entry belongs to the program that made it. Made by Python itself, macOS would ask
    the person again after every update of Python.
    """

    id = "macos"

    def __init__(self, path: Path | None = None) -> None:
        # Another keychain than the person's own, for tests.
        self._path = [str(path)] if path is not None else []

    def get(self, name: str) -> str | None:
        found = self._run("find-generic-password", "-a", name, "-s", _service(), "-w", *self._path)
        if found.returncode == _NOT_FOUND:
            return None
        return self._checked(found).stdout.rstrip("\n")

    def set(self, name: str, value: str) -> None:
        words = ["add-generic-password", "-U", "-a", name, "-s", _service(), "-X", value.encode().hex(), *self._path]
        line = " ".join(f'"{word}"' for word in words) + "\n"
        if len(line) > _LINE_LIMIT:
            raise KeychainError("the value is too long")
        # Through its input: other programs can see arguments.
        self._checked(self._run("-i", given=line))

    def delete(self, name: str) -> None:
        gone = self._run("delete-generic-password", "-a", name, "-s", _service(), *self._path)
        if gone.returncode != _NOT_FOUND:
            self._checked(gone)

    @staticmethod
    def _run(*words: str, given: str = "") -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run([str(_SECURITY), *words], input=given, capture_output=True, text=True, timeout=_TIMEOUT)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise KeychainError(type(exc).__name__) from None

    @staticmethod
    def _checked(done: subprocess.CompletedProcess[str]) -> subprocess.CompletedProcess[str]:
        if done.returncode:
            raise KeychainError(done.stderr.strip().rpartition(": ")[2] or f"security ended with {done.returncode}")
        return done


class LibraryKeychain:
    def __init__(self, backend: object, id: str) -> None:
        self._backend = backend
        self.id = id

    def get(self, name: str) -> str | None:
        return self._call("get_password", _service(), name)

    def set(self, name: str, value: str) -> None:
        self._call("set_password", _service(), name, value)

    def delete(self, name: str) -> None:
        if self.get(name) is not None:
            self._call("delete_password", _service(), name)

    def _call(self, method: str, *words: str) -> str | None:
        try:
            return getattr(self._backend, method)(*words)
        except Exception as exc:  # each system has errors of its own
            raise KeychainError(f"{type(exc).__name__}: {exc}") from None


def system_keychain() -> Keychain | None:
    """The keychain of this system, or None where there is none, such as on a server without a desktop."""
    if sys.platform == "darwin":
        return MacKeychain() if _SECURITY.is_file() else None
    try:
        chosen = keyring.get_keyring()
        backends = [chosen, *getattr(chosen, "backends", ())]
    except Exception:
        return None
    # The library may also offer files of its own, which protect nothing more than Wright's.
    systems = {"keyring.backends.Windows": "windows", "keyring.backends.SecretService": "linux",
               "keyring.backends.libsecret": "linux", "keyring.backends.kwallet": "linux"}
    return next((
        LibraryKeychain(backend, systems[type(backend).__module__]) for backend in backends if type(backend).__module__ in systems
    ), None)


__all__ = ["MAX_VALUE", "Keychain", "KeychainError", "LibraryKeychain", "MacKeychain", "system_keychain"]
