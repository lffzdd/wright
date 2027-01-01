"""The fonts installed on this computer, as its own programs list them."""

from __future__ import annotations

import subprocess
import sys

from ...core.logger import get_logger

logger = get_logger(__name__)

_TIMEOUT_SECONDS = 10
_MACOS = "ObjC.import('AppKit'); ObjC.deepUnwrap($.NSFontManager.sharedFontManager.availableFontFamilies).join('\\n')"
_WINDOWS = (
    "[Console]::OutputEncoding = [Text.Encoding]::UTF8; Add-Type -AssemblyName System.Drawing; "
    "(New-Object System.Drawing.Text.InstalledFontCollection).Families | ForEach-Object { $_.Name }"
)


def _command() -> list[str]:
    if sys.platform == "darwin":
        return ["/usr/bin/osascript", "-l", "JavaScript", "-e", _MACOS]
    if sys.platform == "win32":
        return ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _WINDOWS]
    return ["fc-list", "--format", "%{family[0]}\n"]


def installed_font_families() -> list[str]:
    """Names in alphabetical order; empty when this computer cannot tell."""
    try:
        result = subprocess.run(
            _command(), stdin=subprocess.DEVNULL, capture_output=True, timeout=_TIMEOUT_SECONDS, check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("The installed fonts could not be listed: %s", exc)
        return []
    names = {line.strip() for line in result.stdout.decode("utf-8", errors="replace").splitlines()}
    # A leading dot or @ marks what the system keeps for itself, or a turned copy for vertical text.
    return sorted((name for name in names if name and name[0] not in ".@"), key=str.casefold)


__all__ = ["installed_font_families"]
