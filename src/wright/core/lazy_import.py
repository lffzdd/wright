"""Load a heavy third-party library when it is first used.

SDKs such as openai, anthropic and mcp build hundreds of schema classes on
import and take most of a second, although one run needs at most one or two of
them. This is for third-party packages only: an import cycle inside Wright is
fixed by moving code, never by hiding the import here.
"""

from __future__ import annotations

import importlib
from importlib.util import find_spec
from types import ModuleType
from typing import Any


class LazyModule(ModuleType):
    """Stands in for a module and imports it at the first attribute access."""

    def __getattr__(self, name: str) -> Any:
        # Python caches the real module and locks its import, so threads may race here.
        # A library that is installed but broken raises its own error on this line.
        return getattr(importlib.import_module(self.__name__), name)


def lazy_module(name: str) -> Any:
    """``import name`` without running the library yet.

    A package that is not installed still fails right here, at startup.
    """
    package = name.partition(".")[0]
    if find_spec(package) is None:
        raise ModuleNotFoundError(f"No module named {package!r}", name=package)
    return LazyModule(name)


__all__ = ["LazyModule", "lazy_module"]
