"""Stand-in for the ripgrep calls Wright makes, for computers without ``rg``.

Run as its own process, like ``rg``, so the caller's time limit and
cancellation also stop a slow pattern. It understands only the arguments that
``local.py`` passes and prints what that module reads. Slower than ``rg``, and
patterns follow Python's syntax, which agrees with ripgrep's for common ones.

It must not import the rest of Wright: it is started by path, with ``-I``.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections import deque
from collections.abc import Sequence
from itertools import islice

# More of one line than any caller shows.
MAX_LINE_MATCHES = 2_000
failed = False


def report(path, exc: OSError) -> None:
    """In ripgrep's words, which the caller reads."""
    global failed
    failed = True
    print(f"rg: {os.fsdecode(path)!r}: {exc.strerror} (os error {exc.errno})", file=sys.stderr)


def glob_regex(pattern: str) -> str:
    """A gitignore-style glob: without a slash it matches names at any depth."""
    anchored = "/" in pattern.rstrip("/")
    pattern = pattern.strip("/")
    out, i, depth = "", 0, 0
    while i < len(pattern):
        char = pattern[i]
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
            continue
        if pattern.startswith("**", i):
            out, i = out + ".*", i + 2
            continue
        end = pattern.find("]", i + 2) if char == "[" else -1
        if end > 0:
            body = pattern[i + 1:end].replace("\\", "\\\\")
            out, i = out + "[" + ("^" + body[1:] if body[0] in "!^" else body) + "]", end + 1
            continue
        if char == "{":
            out, depth = out + "(?:", depth + 1
        elif char == "}" and depth:
            out, depth = out + ")", depth - 1
        elif char == "," and depth:
            out += "|"
        else:
            out += {"*": "[^/]*", "?": "[^/]"}.get(char) or re.escape(char)
        i += 1
    return ("" if anchored else "(?:.*/)?") + out


def _git_files(root: str) -> list[str] | None:
    """Files below ``root`` that Git does not ignore; None outside a repository and in an ignored folder."""
    # The repository is untrusted: fsmonitor could name a program to run.
    git = ["git", "-c", "core.fsmonitor=", "-C", root]
    try:
        ignored = subprocess.run([*git, "check-ignore", "-q", "."], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        if ignored.returncode == 0:
            return None  # named by the caller, so it is searched
        done = subprocess.run(
            [*git, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False,
        )
    except OSError:
        return None
    return None if done.returncode else [os.fsdecode(name) for name in done.stdout.split(b"\0") if name]


def _walked_files(root: str):
    for folder, folders, names in os.walk(root, onerror=lambda exc: report(exc.filename or root, exc)):
        folders[:] = sorted(name for name in folders if not name.startswith("."))
        for name in sorted(names):
            yield os.path.relpath(os.path.join(folder, name), root)


def list_files(root: str, glob: str | None) -> int:
    exclude = bool(glob) and glob.startswith("!")
    wanted = re.compile(glob_regex(glob.lstrip("!")), re.DOTALL) if glob else None
    names = _git_files(root)
    out = sys.stdout.buffer
    seen = set()
    for name in names if names is not None else _walked_files(root):
        path = os.path.join(root, name)
        shown = name.replace(os.sep, "/")
        if name in seen or any(part.startswith(".") for part in shown.split("/")):
            continue
        seen.add(name)
        if wanted is not None and bool(wanted.fullmatch(shown)) == exclude:
            continue
        if os.path.isfile(path) and not os.path.islink(path):
            out.write(os.fsencode(path) + b"\0")
    out.flush()
    return 2 if failed else 0


def byte_offsets(line: str, starts: Sequence[int]):
    offset = counted = 0
    for start in starts:
        offset += len(line[counted:start].encode("utf-8"))
        counted = start
        yield offset


def show(kind: str, path: str, number: int, line: str, starts: Sequence[int] = ()) -> None:
    print(json.dumps({"type": kind, "data": {
        "path": {"text": path}, "lines": {"text": line}, "line_number": number,
        "submatches": [{"start": start} for start in byte_offsets(line, starts)],
    }}), flush=True)


def search(pattern: str, paths: list[str], *, ignore_case: bool, fixed: bool, context: int = 0) -> int:
    if "\n" in pattern:
        print("a pattern cannot contain a line break: files are searched line by line", file=sys.stderr)
        return 2
    try:
        wanted = re.compile(re.escape(pattern) if fixed else pattern, re.IGNORECASE if ignore_case else 0)
    except re.error as exc:
        print(f"invalid pattern: {exc}", file=sys.stderr)
        return 2
    # Going through a file line by line is slow. Plain text that is nowhere in it is in no line of it.
    plain = fixed or not set(pattern) & set(".^$*+?{}[]\\|()")
    for path in paths:
        try:
            with open(path, "rb") as source:
                data = source.read()
        except OSError as exc:
            report(path, exc)
            continue
        if b"\0" in data:  # binary
            continue
        if plain and not wanted.search(data.decode("utf-8", errors="replace")):
            continue
        # Lines before a match wait here until there is one; ``after`` lines are still to be shown behind the last.
        before: deque[tuple[int, str]] = deque(maxlen=context)
        after = 0
        lines = data.split(b"\n")
        if not lines[-1]:
            lines.pop()  # what follows the last line break is no line
        for number, raw in enumerate(lines, 1):
            line = raw.decode("utf-8", errors="replace")
            found = list(islice((match for match in wanted.finditer(line.rstrip("\r")) if match.group()), MAX_LINE_MATCHES))
            if found:
                for near in before:
                    show("context", path, *near)
                before.clear()
                after = context
                show("match", path, number, line, [match.start() for match in found])
            elif after:
                after -= 1
                show("context", path, number, line)
            else:
                before.append((number, line))
    print(json.dumps({"type": "summary"}), flush=True)
    return 2 if failed else 0


def main(argv: list[str]) -> int:
    split = argv.index("--")
    options, paths = argv[:split], argv[split + 1:]
    if "--files" in options:
        return list_files(paths[0], options[options.index("--glob") + 1] if "--glob" in options else None)
    at = options.index("-e")
    flags = options[:at]
    return search(
        options[at + 1], paths, ignore_case="--ignore-case" in flags, fixed="--fixed-strings" in flags,
        context=int(flags[flags.index("--context") + 1]) if "--context" in flags else 0,
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
