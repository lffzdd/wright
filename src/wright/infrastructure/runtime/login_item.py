"""Have the system start a command when the person logs in: launchd on macOS, systemd on Linux.

Only files of this user are written, and they count from the next login. Whether something runs
right now is the caller's business.
"""

from __future__ import annotations

import getpass
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

_LABEL = "dev.wright.background"
_UNIT = "wright-background.service"
_SHELLS = frozenset({"bash", "fish", "zsh"})


class LoginItem:
    def __init__(self, home: Path | None = None, platform: str = sys.platform) -> None:
        self._home = home or Path.home()
        self._platform = platform

    @property
    def supported(self) -> bool:
        return self._platform == "darwin" or self._platform.startswith("linux")

    @property
    def path(self) -> Path:
        if self._platform == "darwin":
            return self._home / "Library" / "LaunchAgents" / f"{_LABEL}.plist"
        return self._home / ".config" / "systemd" / "user" / _UNIT

    @property
    def _wanted(self) -> Path:
        """What ``systemctl --user enable`` would make."""
        return self.path.parent / "default.target.wants" / _UNIT

    @property
    def enabled(self) -> bool:
        return self.path.is_file() if self._platform == "darwin" else self._wanted.is_symlink() and self.path.is_file()

    def enable(self, command: Sequence[str], shell: str = "", environment: dict[str, str] | None = None) -> None:
        """``shell`` is the person's: it sets up the ``PATH`` that the programs of their projects need."""
        shell = shell or os.environ.get("SHELL", "")
        name = Path(shell).name
        arguments = [shell, "-ilc"] if name in _SHELLS else ["/bin/sh", "-lc"]
        arguments.append(f"exec {shlex.join(command)}")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self._platform == "darwin":
            self.path.write_bytes(plistlib.dumps({
                "Label": _LABEL, "ProgramArguments": arguments, "RunAtLoad": True,
                # Ending in order, as by ``wright background stop``, is meant to last until the next login.
                "KeepAlive": {"SuccessfulExit": False},
                **({"EnvironmentVariables": environment} if environment else {}),
            }))
            return
        lines = [
            "[Unit]", "Description=Wright in the background", "",
            "[Service]", "ExecStart=" + " ".join(_unit_word(item) for item in arguments),
            *(f"Environment={_unit_word(f'{key}={value}')}" for key, value in (environment or {}).items()),
            "Restart=on-failure", "RestartSec=5", "", "[Install]", "WantedBy=default.target", "",
        ]
        self.path.write_text("\n".join(lines), encoding="utf-8")
        self._wanted.parent.mkdir(parents=True, exist_ok=True)
        self._wanted.unlink(missing_ok=True)
        self._wanted.symlink_to(self.path)

    @property
    def starts_at_boot(self) -> bool:
        """Whether systemd runs what this person set up without waiting for them to log in."""
        return self.enabled and (Path("/var/lib/systemd/linger") / getpass.getuser()).exists()

    def set_boot_start(self, on: bool) -> bool:
        """Ask systemd to run this person's services from the start of the system. False when it refuses, or there is none."""
        program = None if self._platform == "darwin" else shutil.which("loginctl")
        if program is None:
            return False
        action = "enable-linger" if on else "disable-linger"
        return subprocess.run(
            [program, "--no-ask-password", action], stdin=subprocess.DEVNULL, capture_output=True, check=False).returncode == 0

    def run_now(self) -> bool:
        """Start it through systemd, which then also starts it again should it fail."""
        program = None if self._platform == "darwin" else shutil.which("systemctl")
        if program is None:
            return False
        return all(subprocess.run(
            [program, "--user", *action], stdin=subprocess.DEVNULL, capture_output=True, check=False,
        ).returncode == 0 for action in (["daemon-reload"], ["restart", _UNIT]))

    def disable(self) -> None:
        if self._platform != "darwin":
            self._wanted.unlink(missing_ok=True)
        self.path.unlink(missing_ok=True)


def _unit_word(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$")
    return f'"{escaped}"'


__all__ = ["LoginItem"]
