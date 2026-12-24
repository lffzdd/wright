"""What Wright's own ask and deny rules still have to say about a sandboxed command.

They stand for caution in general. The sandbox already keeps a command from
everything but the project, the folders the user opened and temporary ones, and
from the user's sign-ins; a script that deletes files is not asked about either.
So inside the sandbox they count only when the command certainly does what they
are about, and ``rm`` only when it takes away more than ordinary work does.
Rules of the user's own are not looked at here.
"""

from __future__ import annotations

from fnmatch import fnmatch
from pathlib import Path

from .scope import is_under, path_module
from .settings import MatchContext, certain_programs, command_dialect

STOCK_RM_ASK = "rm *"
_ABOUT_PROGRAM = {"* sudo *": "sudo *", "*git push*": "git push*"}
_WHOLE_FOLDER = frozenset({"*", ".*", "{*,.*}", "{.*,*}"})
_TEMPORARY = ("/tmp", "/private/tmp", "/var/tmp", "/private/var/tmp", "/var/folders", "/private/var/folders")


def sandbox_settles(pattern: str, command: str, context: MatchContext | None) -> bool:
    """Whether the sandbox makes the question of this stock rule needless."""
    if context is None or context.execution_mode != "sandbox" or command_dialect(context.cwd) != "posix":
        return False
    programs = certain_programs(command)
    if pattern == STOCK_RM_ASK:
        return not any(_deletes_widely(text.split(), context) for text in programs)
    return not any(fnmatch(text, _ABOUT_PROGRAM.get(pattern, pattern)) for text in programs)


def _deletes_widely(words: list[str], context: MatchContext) -> bool:
    if not words or words[0] != "rm":
        return False
    options = [word for word in words[1:] if word.startswith("-")]
    if not any(word == "--recursive" or (not word.startswith("--") and set(word) & {"r", "R"}) for word in options):
        return False
    return any(_is_wide(word, context) for word in words[1:] if not word.startswith("-"))


def _is_wide(target: str, context: MatchContext) -> bool:
    """The project itself, its Git history, or a folder that is neither in the project nor temporary."""
    paths = path_module(context.cwd)
    for name, value in (("$HOME", str(Path.home())), ("${HOME}", str(Path.home())), ("~", str(Path.home())),
                        ("$PWD", context.cwd), ("${PWD}", context.cwd)):
        if target == name or target.startswith(name + "/"):
            target = value + target[len(name):]
            break
    folder, _, last = target.rstrip("/").rpartition("/")
    if last in _WHOLE_FOLDER:
        target = folder or ("/" if target.startswith("/") else ".")
    if "$" in target or not target.isprintable():
        return False  # only known when it runs, and the sandbox bounds it
    path = paths.normpath(paths.join(context.cwd, target))
    root = context.session_origin or context.cwd
    if paths.basename(path) == ".git" or is_under(root, path):
        return True
    return not is_under(path, root) and not any(is_under(path, folder) for folder in _TEMPORARY)


__all__ = ["sandbox_settles"]
