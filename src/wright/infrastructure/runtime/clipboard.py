"""The clipboard of the computer that Wright runs on."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Mapping

from .host import person_environment

_SECONDS = 5
# Its own idea of the encoding would be the one of the console.
_POWERSHELL = (
    "[Console]::InputEncoding = [Text.UTF8Encoding]::new($false); "
    "Set-Clipboard -Value ([Console]::In.ReadToEnd())"
)


def copy_text(text: str) -> bool:
    """Put ``text`` on the clipboard. False when only the terminal can reach the person's clipboard."""
    environment = person_environment()
    for command in _commands(environment):
        program = shutil.which(command[0])
        if program is None:
            continue
        try:
            # xclip stays to serve the text, so nobody may wait for the end of its output.
            done = subprocess.run(
                [program, *command[1:]], input=text.encode("utf-8"), env=environment, timeout=_SECONDS, check=False,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if done.returncode == 0:
            return True
    return False


def _commands(environment: dict[str, str]) -> list[list[str]]:
    if environment.get("SSH_CONNECTION") or environment.get("SSH_TTY"):
        return []  # that clipboard is not in front of the person
    if sys.platform == "darwin":
        environment["LC_CTYPE"] = "UTF-8"  # else other letters than English ones are garbled
        return [["pbcopy"]]
    powershell = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _POWERSHELL]
    if os.name == "nt":
        return [powershell]
    return [*_of_the_desktop(environment), *([powershell] if environment.get("WSL_DISTRO_NAME") else [])]


def _of_the_desktop(environment: Mapping[str, str]) -> list[list[str]]:
    found = [["wl-copy"]] if environment.get("WAYLAND_DISPLAY") else []
    if environment.get("DISPLAY"):
        found += [["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]]
    return found


__all__ = ["copy_text"]
