"""Connecting Wright to the browser the user works in: what the settings page and ``wright browser`` do."""

from __future__ import annotations

import sys
from dataclasses import asdict
from typing import Any

from ...infrastructure.browser import INSTALL_HINT, ExtensionSetup, browser_available


class UserBrowserSetup:
    def __init__(self) -> None:
        self._setup = ExtensionSetup()

    def view(self) -> dict[str, Any]:
        """Where the setup stands. ``support`` is what has to be installed first, empty when nothing."""
        return {**asdict(self._setup.state()), "available": sys.platform in {"darwin", "linux"},
                "support": "" if browser_available() else INSTALL_HINT}

    def install(self) -> dict[str, Any]:
        self._setup.install()
        return self.view()

    def remove(self) -> dict[str, Any]:
        self._setup.remove()
        return self.view()


__all__ = ["UserBrowserSetup"]
