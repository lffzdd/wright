"""Shell programs that only read, judged from their literal arguments.

A sandboxed call made only of these runs without a prompt. The table is kept
short on purpose: a program qualifies only when none of its arguments can make
it write files, run other programs or change repository state. Anything not
recognised here keeps the normal approval path.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from pathlib import PurePosixPath

_Args = Sequence[str]


def _no_flag(*flags: str) -> Callable[[_Args], bool]:
    """Read-only unless one of these options appears, in any spelling a program accepts.

    That includes ``--opt=value``, a shortened ``--op``, and a letter with its
    value attached or behind others, as in ``-ofile`` and ``-uo``. An argument
    that only looks like one of these asks once too often, which is harmless.
    """
    letters = {flag[1] for flag in flags if not flag.startswith("--")}
    names = [flag for flag in flags if flag.startswith("--")]

    def blocked(arg: str) -> bool:
        if arg.startswith("--"):
            name = arg.split("=", 1)[0]
            # ``--text`` is an option of git, not short for ``--textconv``.
            return name not in {"--", "--text"} and any(flag.startswith(name) for flag in names)
        return arg.startswith("-") and not letters.isdisjoint(arg[1:])

    return lambda args: not any(map(blocked, args))


# sed: only explicit print scripts like ``5p``, ``1,20p`` or ``/re/p``.
_SED_PRINT = re.compile(r"^(?:\d+|\$|/[^/]*/)(?:,(?:\d+|\$|/[^/]*/))?p$")


def _sed(args: _Args) -> bool:
    if "-n" not in args and "--quiet" not in args and "--silent" not in args:
        return False
    scripts: list[str] = []
    rest = list(args)
    while rest:
        arg = rest.pop(0)
        if arg in {"-n", "--quiet", "--silent", "-E", "-r", "--regexp-extended"}:
            continue
        if arg in {"-e", "--expression"}:
            if not rest:
                return False
            scripts.append(rest.pop(0))
        elif arg.startswith("-"):
            return False  # -i, -f, --in-place, -s ...
        elif not scripts:
            scripts.append(arg)
    return bool(scripts) and all(_SED_PRINT.match(script) for script in scripts)


_GIT_READ = frozenset({"status", "diff", "log", "show", "ls-files", "rev-parse", "blame", "grep"})


# Without a name, ``git branch`` and ``git remote`` only list. A name would create something.
_GIT_BRANCH_LIST = frozenset({
    "-a", "--all", "-r", "--remotes", "-v", "-vv", "--verbose", "--list", "--show-current", "--no-color",
    "--merged", "--no-merged", "-i", "--ignore-case",
})
_GIT_BRANCH_VALUES = ("--sort=", "--format=", "--contains=", "--merged=", "--no-merged=", "--points-at=")


def _git(args: _Args) -> bool:
    # Global options (-c, -C, --exec-path ...) come before the subcommand and
    # can make git run other programs, so the subcommand must come first.
    if not args:
        return False
    command, rest = args[0], args[1:]
    if command == "branch":
        return all(arg in _GIT_BRANCH_LIST or arg.startswith(_GIT_BRANCH_VALUES) for arg in rest)
    if command == "remote":
        return all(arg in {"-v", "--verbose"} for arg in rest)
    if command not in _GIT_READ:
        return False
    # ``git grep -O<pager>`` runs the pager it names, also as ``-nO<pager>``.
    if any(arg.startswith("-O") for arg in rest) or (command == "grep" and not _no_flag("-O")(rest)):
        return False
    return _no_flag("--output", "--ext-diff", "--textconv", "--open-files-in-pager")(rest)


_FIND_ACTIONS = frozenset({
    "-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls",
})

_PROGRAMS: dict[str, Callable[[_Args], bool]] = {
    "rg": _no_flag("--pre", "--hostname-bin"),
    "grep": _no_flag(),
    "egrep": _no_flag(),
    "fgrep": _no_flag(),
    "sed": _sed,
    "cat": _no_flag(),
    "head": _no_flag(),
    "tail": _no_flag(),
    "wc": _no_flag(),
    "nl": _no_flag(),
    "ls": _no_flag(),
    "pwd": _no_flag(),
    "stat": _no_flag(),
    "file": _no_flag("-C", "--compile"),
    "du": _no_flag(),
    # With -H, -R writes a page into every directory at the depth limit.
    "tree": _no_flag("-o", "-R"),
    "diff": _no_flag(),
    "cut": _no_flag(),
    "sort": _no_flag("-o", "--output", "--compress-program"),
    "basename": _no_flag(),
    "dirname": _no_flag(),
    "realpath": _no_flag(),
    "find": lambda args: not _FIND_ACTIONS.intersection(args),
    "git": _git,
}


# What Settings shows for each program: the rule text and what still asks.
_EXCLUDED: dict[str, str] = {
    "rg": "--pre, --hostname-bin",
    "sed": "only -n with print scripts such as 10,20p; never -i, -f or w",
    "tree": "-o, -R",
    "sort": "-o, --output, --compress-program",
    "file": "-C, --compile",
    "find": ", ".join(sorted(_FIND_ACTIONS)),
    "git": ("status, diff, log, show, ls-files, rev-parse, blame and grep only, right after git, "
            "and branch and remote when they only list; "
            "never -c or other global options, --output, --ext-diff, --textconv, -O"),
}


def read_only_catalog() -> tuple[tuple[str, str], ...]:
    """(program, what still needs approval) for every built-in reader."""
    return tuple((name, _EXCLUDED.get(name, "")) for name in _PROGRAMS)


def read_only_program(executable: str, args: _Args) -> bool:
    """True when this resolved program, with these arguments, only reads."""
    check = _PROGRAMS.get(PurePosixPath(executable).name)
    return check is not None and check(args)


__all__ = ["read_only_catalog", "read_only_program"]
