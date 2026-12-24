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

from .settings import UNKNOWN_TEXT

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


# awk writes with >, runs programs with | and system(), and loads more code with @.
_AWK_ACTS = re.compile(r"[>|@]|system|getline")


def _awk(args: _Args) -> bool:
    rest = list(args)
    while rest and rest[0].startswith("-"):
        flag = rest.pop(0)
        if flag in {"-F", "-v"} and rest:
            rest.pop(0)
        elif not re.match(r"-[Fv].", flag):
            return False  # -f and -i read the script from a file
    return bool(rest) and not _AWK_ACTS.search(rest[0])


_GIT_READ = frozenset({
    "status", "diff", "log", "show", "ls-files", "rev-parse", "blame", "grep", "shortlog", "describe", "rev-list",
    "merge-base", "ls-tree",
})
# These only read when the next word says so; alone they list.
_GIT_READ_WORDS = {
    "stash": frozenset({"list", "show"}),
    "worktree": frozenset({"list"}),
    "config": frozenset({"--get", "--get-all", "--get-regexp", "--list", "-l"}),
    "tag": frozenset({"-l", "--list"}),
}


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
    if command == "reflog":
        if rest and rest[0] != "show" and not rest[0].startswith("-"):
            return False
    elif words := _GIT_READ_WORDS.get(command):
        if not (rest[:1] and rest[0] in words) and (command != "tag" or rest):
            return False
    elif command not in _GIT_READ:
        return False
    # ``git grep -O<pager>`` runs the pager it names, also as ``-nO<pager>``.
    if any(arg.startswith("-O") for arg in rest) or (command == "grep" and not _no_flag("-O")(rest)):
        return False
    return _no_flag("--output", "--ext-diff", "--textconv", "--open-files-in-pager")(rest)


def _any(_args: _Args) -> bool:
    return True


_FIND_ACTIONS = frozenset({
    "-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls",
})

_PROGRAMS: dict[str, Callable[[_Args], bool]] = {
    "rg": _no_flag("--pre", "--hostname-bin"),
    "grep": _any,
    "egrep": _any,
    "fgrep": _any,
    "sed": _sed,
    "cat": _any,
    "head": _any,
    "tail": _any,
    "wc": _any,
    "nl": _any,
    "ls": _any,
    "pwd": _any,
    "stat": _any,
    "file": _no_flag("-C", "--compile"),
    "du": _any,
    # With -H, -R writes a page into every directory at the depth limit.
    "tree": _no_flag("-o", "-R"),
    "diff": _any,
    "cut": _any,
    "sort": _no_flag("-o", "--output", "--compress-program"),
    "basename": _any,
    "dirname": _any,
    "realpath": _any,
    "sleep": _any,
    "date": _no_flag("-s", "--set"),
    "uname": _any,
    "whoami": _any,
    "id": _any,
    "hostname": lambda args: not args,
    "which": _any,
    "df": _any,
    "ps": _any,
    "tr": _any,
    # A second name is the file they write.
    "uniq": lambda args: sum(not arg.startswith("-") for arg in args) <= 1,
    "xxd": lambda args: sum(not arg.startswith("-") for arg in args) <= 1,
    "comm": _any,
    "cmp": _any,
    "column": _any,
    "rev": _any,
    "od": _any,
    "strings": _any,
    "jq": _any,
    "awk": _awk,
    "md5": _any,
    "md5sum": _any,
    "shasum": _any,
    "sha256sum": _any,
    "find": lambda args: not _FIND_ACTIONS.intersection(args),
    "git": _git,
}


# Asked for nothing but their version. Left out are those that first look in the project
# for the version to run, such as cargo, go and yarn.
_VERSIONED = frozenset({
    "python", "python3", "node", "npm", "ruby", "perl", "php", "java", "gcc", "g++", "clang", "make", "cmake", "git", "docker", "uv",
    "pip", "pip3", "bash", "zsh", "rg", "jq", "gh", "ruff",
})
_VERSION_FLAGS = frozenset({"--version", "-V"})
_SHORT_VERSION = frozenset({"node", "npm", "ruby", "perl", "php"})  # -v; for python and others it means verbose


# What Settings shows for each program: the rule text and what still asks.
_EXCLUDED: dict[str, str] = {
    "rg": "--pre, --hostname-bin",
    "sed": "only -n with print scripts such as 10,20p; never -i, -f or w",
    "tree": "-o, -R",
    "sort": "-o, --output, --compress-program",
    "file": "-C, --compile",
    "find": ", ".join(sorted(_FIND_ACTIONS)),
    "date": "-s, --set",
    "hostname": "any argument",
    "uniq": "a second file, which it writes",
    "xxd": "a second file, which it writes",
    "awk": "scripts with >, |, @, system or getline, and -f",
    "git": ("status, diff, log, show, ls-files, rev-parse, blame, grep, shortlog, describe, rev-list, merge-base and "
            "ls-tree only, right after git, and branch, reflog, remote, tag, stash, worktree and config when they only list; "
            "never -c or other global options, --output, --ext-diff, --textconv, -O"),
}


def read_only_catalog() -> tuple[tuple[str, str], ...]:
    """(program, what still needs approval) for every built-in reader."""
    return tuple((name, _EXCLUDED.get(name, "")) for name in _PROGRAMS)


def read_only_program(executable: str, args: _Args) -> bool:
    """True when this resolved program, with these arguments, only reads."""
    name = PurePosixPath(executable).name
    if len(args) == 1 and name in _VERSIONED and (args[0] in _VERSION_FLAGS or (args[0] == "-v" and name in _SHORT_VERSION)):
        return True
    check = _PROGRAMS.get(name)
    if check is None:
        return False
    # The variable of a loop may hold any option.
    return check(args) and (check is _any or UNKNOWN_TEXT not in args)


__all__ = ["read_only_catalog", "read_only_program"]
