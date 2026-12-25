"""The clipboard of the computer that Wright runs on."""

from __future__ import annotations

import base64
import binascii
import os
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

from .host import person_environment

_SECONDS = 5
# Its own idea of the encoding would be the one of the console.
_POWERSHELL = (
    "[Console]::InputEncoding = [Text.UTF8Encoding]::new($false); "
    "Set-Clipboard -Value ([Console]::In.ReadToEnd())"
)

_IMAGE_SECONDS = 15
# Both print the path of a copied file, or the picture as base64. A copied file
# comes first: with it, Finder also offers a picture of the file's icon.
_MACOS_IMAGE = """
ObjC.import("AppKit");
const board = $.NSPasteboard.generalPasteboard;
const url = board.stringForType("public.file-url");
let png = board.dataForType("public.png");
if (!url.isNil()) {
  "file " + ObjC.unwrap($.NSURL.URLWithString(url).path);
} else {
  if (png.isNil()) {
    const tiff = board.dataForType("public.tiff");
    if (!tiff.isNil()) png = $.NSBitmapImageRep.imageRepWithData(tiff).representationUsingTypeProperties(4, $());
  }
  png.isNil() ? "" : "data " + ObjC.unwrap(png.base64EncodedStringWithOptions(0));
}
"""
_WINDOWS_IMAGE = """
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$files = [Windows.Forms.Clipboard]::GetFileDropList()
if ($files.Count) { "file " + $files[0]; exit }
$image = [Windows.Forms.Clipboard]::GetImage()
if ($image) {
  $out = [IO.MemoryStream]::new()
  $image.Save($out, [Drawing.Imaging.ImageFormat]::Png)
  "data " + [Convert]::ToBase64String($out.ToArray())
}
"""


def copied_image() -> Path | bytes | None:
    """The copied picture, or the path of a copied file. None when the clipboard has neither or is out of reach."""
    environment = person_environment()
    for command in _image_commands(environment):
        program = shutil.which(command[0])
        if program is None:
            continue
        try:
            done = subprocess.run(
                [program, *command[1:]], env=environment, timeout=_IMAGE_SECONDS, check=False,
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if done.returncode == 0 and (found := _printed_image(done.stdout)) is not None:
            return found
    return None


def _printed_image(output: bytes) -> Path | bytes | None:
    kind, _, rest = output.partition(b" ")
    if kind == b"file":
        return Path(rest.decode("utf-8", "replace").strip())
    if kind == b"data":
        try:
            return base64.b64decode(rest)
        except binascii.Error:
            return None
    return output if output.strip() else None  # the picture itself, from the tools of a Linux desktop


def _image_commands(environment: Mapping[str, str]) -> list[list[str]]:
    if _is_remote(environment):
        return []
    if sys.platform == "darwin":
        return [["osascript", "-l", "JavaScript", "-e", _MACOS_IMAGE]]
    powershell = ["powershell.exe", "-NoProfile", "-NonInteractive", "-STA", "-Command", _WINDOWS_IMAGE]
    if os.name == "nt":
        return [powershell]
    found = [["wl-paste", "--type", "image/png"]] if environment.get("WAYLAND_DISPLAY") else []
    if environment.get("DISPLAY"):
        found.append(["xclip", "-selection", "clipboard", "-t", "image/png", "-o"])
    return [*found, *([powershell] if environment.get("WSL_DISTRO_NAME") else [])]


def _is_remote(environment: Mapping[str, str]) -> bool:
    """Whether the clipboard of this computer is not the one in front of the person."""
    return bool(environment.get("SSH_CONNECTION") or environment.get("SSH_TTY"))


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
    if _is_remote(environment):
        return []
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


__all__ = ["copied_image", "copy_text"]
