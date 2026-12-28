"""Puts Wright's browser extension where a browser can load it, and tells the browsers which program it talks to.

The person loads the extension from the folder themselves: no program can add
one to a browser. Everything else is done here, and undone by ``remove``.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import sys
from pathlib import Path

from ...core.paths import wright_home
from ...domain.gateway.browser import ExtensionState
from .native_host import connected_folder

HOST_NAME = "dev.wright.browser"
# Follows from "key" in the extension's manifest, so it is the same on every computer.
EXTENSION_ID = "flnpfoacmijfaghmjlpaigaiiehkbjdg"
SOURCE = Path(__file__).with_name("extension")

_BROWSERS = {
    "darwin": ("Library/Application Support", {
        "Chrome": "Google/Chrome", "Edge": "Microsoft Edge", "Brave": "BraveSoftware/Brave-Browser", "Arc": "Arc/User Data",
        "Vivaldi": "Vivaldi", "Tabbit": "Tabbit", "Chromium": "Chromium",
    }),
    "linux": (".config", {
        "Chrome": "google-chrome", "Edge": "microsoft-edge", "Brave": "BraveSoftware/Brave-Browser", "Vivaldi": "vivaldi",
        "Chromium": "chromium",
    }),
}


class ExtensionSetup:
    def __init__(self, home: Path | None = None) -> None:
        self._home = home or Path.home()

    @property
    def folder(self) -> Path:
        return wright_home() / "browser" / "extension"

    def state(self) -> ExtensionState:
        return ExtensionState(
            folder=str(self.folder), browsers=tuple(name for name, path in self._profiles() if _manifest(path).is_file()),
            connected=tuple(item["browser"] for item in connections()),
        )

    def install(self) -> ExtensionState:
        found = self._profiles()
        self.refresh()
        launcher = self._write_launcher()
        manifest = json.dumps({
            "name": HOST_NAME, "description": "Connects Wright's extension to Wright", "path": str(launcher), "type": "stdio",
            "allowed_origins": [f"chrome-extension://{EXTENSION_ID}/"],
        }, indent=2)
        for _name, path in found:
            _manifest(path).parent.mkdir(exist_ok=True)
            _manifest(path).write_text(manifest + "\n", encoding="utf-8")
        return self.state()

    def refresh(self) -> None:
        """The extension's files as this version of Wright has them."""
        self.folder.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(SOURCE, self.folder, dirs_exist_ok=True)

    def remove(self) -> None:
        for _name, path in self._profiles():
            _manifest(path).unlink(missing_ok=True)
        shutil.rmtree(self.folder, ignore_errors=True)
        self._launcher.unlink(missing_ok=True)

    @property
    def _launcher(self) -> Path:
        return wright_home() / "browser" / "connect"

    def _write_launcher(self) -> Path:
        # A browser started from the desktop has none of the shell's variables.
        start = f"from {__package__}.native_host import main; main()"
        command = f"exec {shlex.quote(sys.executable)} -I -c {shlex.quote(start)}"
        text = f"#!/bin/sh\nexport WRIGHT_HOME={shlex.quote(str(wright_home()))}\n{command}\n"
        self._launcher.write_text(text, encoding="utf-8")
        self._launcher.chmod(0o700)
        return self._launcher

    def _profiles(self) -> list[tuple[str, Path]]:
        """Every browser of the person's that takes such extensions."""
        base, browsers = _BROWSERS.get(sys.platform, ("", {}))
        return [(name, path) for name, folder in browsers.items() if (path := self._home / base / folder).is_dir()]


def _manifest(profile: Path) -> Path:
    return profile / "NativeMessagingHosts" / f"{HOST_NAME}.json"


def connections() -> list[dict[str, str]]:
    """The browsers whose extension is connected now, the latest first."""
    found = []
    for notice in connected_folder().glob("*.json"):
        try:
            os.kill(int(notice.stem), 0)
            found.append((notice.stat().st_mtime, json.loads(notice.read_text(encoding="utf-8"))))
        except (OSError, ValueError):
            notice.unlink(missing_ok=True)  # its browser crashed
    return [item for _time, item in sorted(found, key=lambda pair: pair[0], reverse=True)]


def shipped_version() -> str:
    return json.loads((SOURCE / "manifest.json").read_text(encoding="utf-8"))["version"]


__all__ = ["EXTENSION_ID", "HOST_NAME", "ExtensionSetup", "connections", "shipped_version"]
