"""Load a heavy third-party library when it is first used.

SDKs such as openai, anthropic and mcp build hundreds of schema classes on
import and take most of a second, although one run needs at most one or two of
them. This is for third-party packages only: an import cycle inside Wright is
fixed by moving code, never by hiding the import here.
"""

from __future__ import annotations

import importlib
import sys
import threading
from importlib.util import find_spec
from types import ModuleType
from typing import Any

# One first load at a time, whatever the library. Python locks each module on its own, so two
# threads entering a package with import cycles (mcp, anyio) at different places
# see half-loaded modules or are told of a deadlock.
_loading = threading.RLock()
# These load their transport, and anyio with it, only when a client is made. That is
# outside the lock, so it is brought forward.
_LOADED_LATE = {"httpx": "httpcore", "httpx2": "httpcore2"}


class LazyModule(ModuleType):
    """Stands in for a module and imports it at the first attribute access."""

    def __getattr__(self, name: str) -> Any:
        # A library that is installed but broken raises its own error here.
        return getattr(_load(self.__name__), name)


def _load(name: str) -> ModuleType:
    module = sys.modules.get(name)
    if module is not None and not getattr(getattr(module, "__spec__", None), "_initializing", False):
        return module  # without waiting for another library's first load
    with _loading:
        module = importlib.import_module(name)
        for library, late in _LOADED_LATE.items():
            if library in sys.modules and find_spec(late) is not None:
                importlib.import_module(late)
        return module


def lazy_module(name: str) -> Any:
    """``import name`` without running the library yet.

    A package that is not installed still fails right here, at startup.
    """
    package = name.partition(".")[0]
    if find_spec(package) is None:
        raise ModuleNotFoundError(f"No module named {package!r}", name=package)
    return LazyModule(name)


__all__ = ["LazyModule", "lazy_module"]
