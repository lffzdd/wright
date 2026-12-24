"""What the command line gives a session to start with: a task, files, and text piped in.

Everything is read before a session opens, so a file that cannot be used ends
Wright without leaving an empty session behind.
"""

from __future__ import annotations

import argparse
import os
import stat
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..application.composition.terminal_input import image_from_file
from .i18n import t
from .pasted_images import is_image

PIPED_NAME = "piped-input.txt"
# A program that starts Wright may hand down an input that nobody ever writes to or closes.
_FIRST_BYTE_SECONDS = 3.0
_CHUNK = 1 << 16
# More than a session stores (MAX_DOCUMENT_BYTES), so what is too long is refused there and not cut short here.
_MOST = 40_000_001


@dataclass(frozen=True)
class FirstMessage:
    text: str
    images: tuple[tuple[str, bytes], ...] = ()
    documents: tuple[tuple[str, bytes], ...] = ()

    def store_documents(self, service: Any) -> list[str]:
        """Give the session its files; returns their ids for the message."""
        return [str(service.add_document(service.session_id, name, data)["id"]) for name, data in self.documents]

    def store_images(self, service: Any) -> list[str]:
        return [str(service.add_attachment(service.session_id, name, data)["id"]) for name, data in self.images]


def first_message(args: argparse.Namespace) -> FirstMessage | None:
    """What an interface starts with; None when the person will type it."""
    task = str(getattr(args, "task", None) or "").strip()
    return _with_files(args, task) if task else None


def one_shot_message(args: argparse.Namespace) -> FirstMessage:
    """The message of ``--prompt``. Text piped in is the prompt itself, or goes with the one on the command line."""
    if args.prompt == "-":
        return _with_files(args, sys.stdin.read())
    piped = piped_input()
    return _with_files(args, args.prompt, ((PIPED_NAME, piped),) if piped.strip() else ())


def _with_files(
    args: argparse.Namespace, text: str, documents: tuple[tuple[str, bytes], ...] = (),
) -> FirstMessage:
    images = []
    files = list(documents)
    for name in getattr(args, "attach", None) or ():
        path = Path(name).expanduser()
        try:
            if is_image(path):
                images.append(image_from_file(path))
            else:
                files.append((path.name, path.read_bytes()))
        except (OSError, ValueError) as exc:
            raise SystemExit(t("cli.attach_unusable", path=name, reason=getattr(exc, "strerror", None) or exc)) from exc
    return FirstMessage(text, tuple(images), tuple(files))


def piped_input(wait: float = _FIRST_BYTE_SECONDS) -> bytes:
    """What another program or a file sends to standard input; empty at a terminal."""
    try:
        source = sys.stdin.fileno()
        mode = os.fstat(source).st_mode
    except (AttributeError, OSError, ValueError):
        return b""
    if not (stat.S_ISFIFO(mode) or stat.S_ISREG(mode) or stat.S_ISSOCK(mode)):
        return b""
    chunks: list[bytes] = []
    begun, ended = threading.Event(), threading.Event()

    def read() -> None:
        # Not sys.stdin: a thread waiting in it would keep Python from exiting.
        size = 0
        try:
            while size < _MOST and (chunk := os.read(source, _CHUNK)):
                chunks.append(chunk)
                size += len(chunk)
                begun.set()
        except OSError:
            pass
        finally:
            ended.set()
            begun.set()

    threading.Thread(target=read, name="wright-piped-input", daemon=True).start()
    if not begun.wait(wait):
        print(t("cli.once.no_piped", seconds=round(wait)), file=sys.stderr)
        return b""
    ended.wait()
    return b"".join(chunks)


__all__ = ["PIPED_NAME", "FirstMessage", "first_message", "one_shot_message", "piped_input"]
