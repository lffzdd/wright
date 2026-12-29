"""Parsed permission rules. Persistence of the settings file is not this module."""

from __future__ import annotations

import re
import shlex
from collections.abc import Callable
from dataclasses import dataclass, field, fields
from fnmatch import fnmatch
from itertools import product
from pathlib import PurePosixPath, PureWindowsPath
from typing import Literal, NamedTuple
from urllib.parse import urlsplit

from ....core.true_paths import FOLDS_NAMES, alike
from ...model.mcp import MCP_TOOL_PREFIX
from ...model.tool_names import (
    BROWSER_OPEN,
    CREATE_PULL_REQUEST,
    GIT_PUSH,
    SHELL,
    WIDER_TOOL_NAMES,
    canonical_tool_name,
    names_tool,
)
from .hosts import format_authority, host_matches, is_private_literal, normalize_host
from .scope import path_module

PermissionMode = Literal["default", "acceptEdits", "auto", "bypass", "plan"]
_VALID_MODES = ("default", "acceptEdits", "auto", "bypass", "plan")
# How a written rule names shell commands that run outside the sandbox.
OUTSIDE_SANDBOX = "outside_sandbox"
# How a rule names a website in the user's own browser.
USER_BROWSER = "user_browser"
_NETWORK_TOOLS = frozenset({"http_request", "web_fetch", BROWSER_OPEN})
# Host rules bind every channel that names a host: HTTP tools and Shell egress.
HOST_RULE_TOOLS = frozenset({*_NETWORK_TOOLS, SHELL})
PUBLISH_TOOLS = frozenset({GIT_PUSH, CREATE_PULL_REQUEST})
ANY_TOOL = "*"
# In every new permission file. It is about Shell commands, whose text says little
# about what they send; a push by Wright itself has its own question.
STOCK_PUSH_ASK = "*git push*"
# These find a program anywhere in the text. Output of a substitution could be any
# text, so the ask rules are compared with each program the line runs instead:
# otherwise every `echo "$(date)"` would need an approval.
_ASKS_ABOUT_PROGRAM = {STOCK_PUSH_ASK: "git push*", "* sudo *": "sudo *"}
# Programs that run what their arguments say, so unknown ones may be anything.
_RUN_ARGUMENTS = frozenset({"find", "fd", "parallel", "watch", "ssh", "entr", "script", "flock", "strace", "chroot", "doas"})
_HTTP_SCHEMES = frozenset({"http", "https"})


@dataclass(frozen=True)
class MatchContext:
    """Canonical resources the execution backend already resolved.

    File and network rules match these identities. Raw argument strings are
    not a second, wider identity.
    """

    session_origin: str = ""
    files: tuple[tuple[str, str], ...] = ()
    url: str = ""
    method: str = ""
    cwd: str = ""
    sandbox_key: str = ""
    operations: tuple[str, ...] = ()
    executable: str = ""
    executable_target: str = ""
    execution_mode: str = ""
    # The session is sandboxed, and this one command asks to run outside.
    leaves_sandbox: bool = False
    # Shell egress: the host and port a sandboxed command connects to, and
    # whether that destination is local or private (by literal or lookup).
    network_host: str = ""
    network_port: int = 0
    network_private: bool = False
    # A website in the user's own browser, without ``www``.
    site: str = ""
    # A push or pull request: where it goes, and whether that is the project's own origin.
    destination: str = ""
    own_destination: bool = False
    # Every file of the call is in the session's own temporary folder.
    session_temp: bool = False
    # Every program the shell command runs is a known reader (see read_only.py),
    # installed outside the session's directories. Only the sandbox trusts this.
    read_only: bool = False
    # Every file outside the session's folders is one that a sandboxed command can read as well.
    open_read: bool = False
    # The call comes from a side conversation while the main task works in the same directory.
    beside_task: bool = False
    # Ports of this computer the command asks to listen on.
    ports: tuple[str, ...] = ()
    # What a hook answered for this call ("allow" or "ask"), and why.
    hook_answer: tuple[str, str] = ("", "")
    # The user wrote the address that web_fetch or browser_open is to open.
    named_link: bool = False
    # web_fetch is to read a page of a site that publishes documentation.
    documentation: bool = False
    # The address is on this computer: a command of this session serves it ("session"),
    # or commands in the sandbox can reach it as well ("commands").
    local_service: str = ""
    # The address is a package registry that commands in the sandbox can reach as well.
    package_registry: bool = False


@dataclass(frozen=True)
class ShellAnalysis:
    simple: bool
    analyzable: bool
    segments: tuple[str, ...]


def analyze_shell(command: str) -> ShellAnalysis:
    """Split a command into simple segments, or mark it unanalyzable.

    Unanalyzable syntax (newlines, substitutions, process substitution,
    unclosed quotes) must not be treated as a simple allow. Deny and ask
    still apply to it.
    """

    if any(token in command for token in ("$(", "`", "<(", ">(", "${", "\n", "\r")):
        return ShellAnalysis(False, False, ())
    segments: list[str] = []
    buf: list[str] = []
    quote = ""
    saw_redirect = False
    i = 0
    length = len(command)

    def flush() -> None:
        text = "".join(buf).strip()
        buf.clear()
        if text:
            segments.append(text)

    while i < length:
        ch = command[i]
        if quote:
            buf.append(ch)
            # Only double quotes have escapes: \\ escapes itself, so \\" still closes.
            if quote == '"' and ch == "\\" and i + 1 < length:
                buf.append(command[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch == "\\" and i + 1 < length:
            buf.extend((ch, command[i + 1]))
            i += 2
            continue
        if ch == "#" and (not buf or buf[-1].isspace()):
            break
        if ch in {"'", '"'}:
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if command.startswith("&&", i) or command.startswith("||", i):
            flush()
            i += 2
            continue
        if ch in {";", "|", "&"}:
            flush()
            i += 1
            continue
        if ch in {"<", ">"} or (
            ch.isdigit() and _redirect_after_fd(command, i)
        ):
            if ch.isdigit():
                while buf and buf[-1].isdigit():
                    buf.pop()
                while i < length and command[i].isdigit():
                    i += 1
            flush()
            saw_redirect = True
            while i < length and command[i] in "<>&":
                i += 1
            while i < length and command[i] == " ":
                i += 1
            while i < length and command[i] not in " \t;|&<>":
                if command.startswith("&&", i) or command.startswith("||", i):
                    break
                i += 1
            continue
        buf.append(ch)
        i += 1
    if quote:
        return ShellAnalysis(False, False, ())
    flush()
    if not segments:
        return ShellAnalysis(False, False, ())
    return ShellAnalysis(len(segments) == 1 and not saw_redirect, True, tuple(segments))


def _redirect_after_fd(command: str, index: int) -> bool:
    cursor = index
    while cursor < len(command) and command[cursor].isdigit():
        cursor += 1
    return cursor < len(command) and command[cursor] in {"<", ">"}


def shell_rule_certain(pattern: str | None, command: str) -> bool:
    """Whether a deny rule covers the command whatever its unknown parts turn out to be.

    ``shell_rule_matches`` also counts what cannot be told from the text. That is
    a question for the user, not something they have forbidden.
    """
    if pattern is None:
        return True
    analysis = analyze_shell(command)
    if any(fnmatch(segment, pattern) for segment in analysis.segments or (command,)):
        return True
    programs = _deny_candidates(command)
    if programs is None:
        # Unreadable as a whole, yet a forbidden command written out in it stays forbidden.
        programs = tuple(
            " ".join(words[start:])
            for words in (piece.split() for piece in _COMMAND_BREAKS.split(command))
            for start in range(min(len(words), _MAX_PLAIN_WORDS))
        )
    return any(fnmatch(text, pattern) for text in programs)


class Spelling(str):
    """A command as one text, with the words it was made of: a word may hold spaces."""

    words: tuple[str, ...]

    def __new__(cls, text: str, words: tuple[str, ...]) -> Spelling:
        spelling = super().__new__(cls, text)
        spelling.words = words
        return spelling


def certain_programs(command: str) -> tuple[Spelling, ...]:
    """Each program the text certainly runs, in every spelling; none when the text cannot be read.

    The spellings of one command follow each other and share one ``words``.
    """
    return _deny_candidates(command) or ()


def shell_rule_matches(pattern: str | None, command: str, *, effect: str) -> bool:
    """Allow only a simple command. Deny and ask survive compound syntax."""

    if pattern is None:
        return True
    analysis = analyze_shell(command)
    if effect == "allow":
        return bool(analysis.simple and analysis.segments and fnmatch(analysis.segments[0], pattern))
    # Several lines have no segments; the programs they run are found below.
    if any(fnmatch(segment, pattern) for segment in analysis.segments or (command,)):
        return True
    programs = _deny_candidates(command)
    if programs is None:
        return True
    program = _ASKS_ABOUT_PROGRAM.get(pattern) if effect == "ask" else None
    return any(
        _spelling_matches(text, program if program and _UNKNOWN in text
                          and _program_name(text.split(" ", 1)[0]) not in _RUN_ARGUMENTS else pattern)
        for text in programs
    )


_COMMAND_BREAKS = re.compile(r"[;&|()`\n\r'\"]+")
_MAX_PLAIN_WORDS = 200
_CONTROL_WORDS = frozenset({"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "esac", "{", "}", "!"})
_PREFIX_COMMANDS = frozenset({"env", "command", "builtin", "exec", "nohup", "nice", "ionice", "time", "timeout", "sudo", "doas", "su", "xargs", "stdbuf", "setsid", "caffeinate", "coproc"})
_SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh"})
_READS_COMMANDS = _SHELLS | {"eval", "source", ".", "ssh", "su", "sudo", "doas"}
_GIT_VALUE_OPTIONS = frozenset({"-c", "-C", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env", "--super-prefix"})


def _program_name(word: str) -> str:
    name = PurePosixPath(word).name or word  # the program "." has no name as a path
    return name[:-4] if name.lower().endswith(".exe") else name


_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\+?=")
_HEREDOC = re.compile(r"<<(?P<tabs>-?)[ \t]*(?P<quote>['\"]?)(?P<end>[A-Za-z0-9_]+)(?P=quote)(?=[ \t\n;|&<>]|$)")
# Stands in a word for text known only at runtime: any characters, or none.
_UNKNOWN = "\ufdd0"
UNKNOWN_TEXT = _UNKNOWN
# Arithmetic whose end is certain; its words are still read as commands.
_ARITHMETIC = re.compile(
    r"\(\((?:[^()'\"\\`#\n$]|\$[A-Za-z0-9_]+|\((?:[^()'\"\\`#\n$]|\$[A-Za-z0-9_]+)*\))*\)\)"
)
_PLAIN_PARAMETER = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*|[0-9]+|[@*?$!#-])\}")
# No ${!x}, ${x@P} or computed subscript and offset: their values may run as code.
_PARAMETER = re.compile(
    r"\$\{(?:#[A-Za-z_][A-Za-z0-9_]*(?:\[[@*]\])?(?=\})"
    r"|(?:[A-Za-z_][A-Za-z0-9_]*(?:\[(?:[@*]|[0-9]+)\])?|[0-9]+|[@*])"
    r"(?:(?=\})|:?[-=?+]|%%?|##?|/[/#%]?|\^\^?|,,?|:(?: ?-)?[0-9]+(?::[0-9]+)?(?=\})))"
)
_PARAMETER_TEXT = re.compile(r"[^'\"\\`$#{}()<>\n]*")
_ANSI_QUOTED = re.compile(r"\$'((?:[^'\\]|\\[^'])*)'")
_ANSI_ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"'}
# What stands in a word for the number that arithmetic gives.
_NUMBER = "$((0))"
_MAX_NESTING = 8
_MAX_SUBSTITUTIONS = 100


class _Unclear(Exception):
    """What the command runs cannot be told from its text."""


class _Word(NamedTuple):
    text: str
    dynamic: bool = False  # changes at runtime
    splits: bool = False  # has unknown text outside quotes: may be several words, or none
    loose: bool = False  # has a variable or other expansion outside quotes
    stream: bool = False  # names the output of commands: <(...)


@dataclass
class _Commands:
    """The commands of one shell and, in ``inner``, of the substitutions in them."""

    entries: list[tuple[_Word, ...]] = field(default_factory=list)
    # The text of here-documents and here-strings: input, not commands.
    bodies: list[str] = field(default_factory=list)
    inner: list[_Commands] = field(default_factory=list)

    def nested(self) -> list[_Commands]:
        return [level for child in self.inner for level in (child, *child.nested())]


def _legacy_end(
    text: str, index: int, opening: str, *, comments: bool, braces: bool, escapes: bool = True, depth: int = 0,
) -> int | None:
    """Where bash 3.2 sees the end of a quote or bracket opened before ``index``.

    It counts quotes and brackets without reading the commands between them, so
    an apostrophe in a here-document opens a quote. Whether it skips comments,
    and ``${ }`` and ``$[ ]`` as a whole, differs between its passes over the
    text. None if it finds no end, which it reports as a syntax error.
    """
    if depth > 4 * _MAX_NESTING:
        raise _Unclear
    closing = {"(": ")", "{": "}", "[": "]"}.get(opening, opening)
    start, count, dollar = index, 1, False
    while index < len(text):
        char = text[index]
        if comments and opening == "(" and char == "#" and (index == start or text[index - 1] in " \t\n"):
            newline = text.find("\n", index)
            if newline < 0:
                return None
            index = newline
            continue
        if char == "\\" and escapes:
            index += 2
            dollar = False
            continue
        if char == closing:
            count -= 1
            index += 1
            if not count:
                return index
            dollar = False
            continue
        nests = (char in "'\"`" and opening != closing) or (char == "`" and opening == '"')
        if nests or (dollar and char in ("({[" if braces else "(") and opening not in "'`"):
            end = _legacy_end(
                text, index + 1, char, comments=comments, braces=braces,
                escapes=char != "'" or dollar, depth=depth + 1,
            )
            if end is None:
                return None
            index = end
            dollar = False
            continue
        if char == opening and opening != "{":
            count += 1
        dollar = char == "$" and not dollar
        index += 1
    return None


class _ShellReader:
    """Reads a command as bash does; raises ``_Unclear`` where versions or readings may differ."""

    def __init__(self, text: str, nesting: int = 0, budget: list[int] | None = None) -> None:
        if "\r" in text or _UNKNOWN in text or nesting > _MAX_NESTING:
            raise _Unclear
        self.text = text
        self.index = 0
        self.nesting = nesting
        self.budget = [_MAX_SUBSTITUTIONS] if budget is None else budget

    def commands(self, *, substitution: bool = False) -> _Commands:
        """The commands up to the end, or up to the ``)`` that ends a substitution."""
        text, length = self.text, len(self.text)
        level = _Commands()
        pending: list[re.Match[str]] = []
        # Inside (( )) and a[ ] the sign << shifts a number instead of starting a here-document.
        brackets = False
        parentheses = 0
        words: list[_Word] = []
        word: list[str] = []
        started = dynamic = splits = loose = stream = skip_target = here_string = False

        def end_word() -> None:
            nonlocal started, dynamic, splits, loose, stream, skip_target, here_string
            if started:
                value = "".join(word)
                if not skip_target:
                    # A lone [ or [[ is a program, not a file pattern.
                    words.append(_Word(value, dynamic and value not in ("[", "[["), splits, loose, stream))
                elif here_string or stream:
                    level.bodies.append(value)
                skip_target = here_string = False
            word.clear()
            started = dynamic = splits = loose = stream = False

        def end_operand() -> None:
            """End the word before < or >; a number there is a file descriptor, unless it is a target."""
            nonlocal started
            if not skip_target and "".join(word).isdigit():
                word.clear()
                started = False
            end_word()

        def end_command() -> None:
            end_word()
            if words:
                if substitution and any(item.text == "case" for item in words):
                    raise _Unclear  # its patterns end in ) as well
                level.entries.append(tuple(words))
                words.clear()

        def inside_brackets() -> bool:
            """Whether a[ or [[ is still open, where ) and # may be plain text."""
            current = [*(item.text for item in words), "".join(word)]
            return any(re.match(r"[A-Za-z_][A-Za-z0-9_]*\[[^\]]*$", item) for item in current) or (
                "[[" in current and "]]" not in current
            )

        while self.index < length:
            begin = self.index
            char = text[begin]
            following = text[begin + 1] if begin + 1 < length else ""
            brackets = brackets or char in "(["
            if char == "\\":
                if not following:
                    raise _Unclear
                self.index += 2
                if following == "\n":  # the line goes on; this adds nothing to the word
                    if pending or (begin and text[begin - 1] in "$<>({"):
                        raise _Unclear  # it may join two signs into another one
                    continue
                word.append(following)
                started = True
            elif char == "'":
                end = text.find("'", begin + 1)
                if end < 0:
                    raise _Unclear
                word.append(text[begin + 1:end])
                started = True
                self.index = end + 1
            elif char == '"':
                self.index += 1
                value = self.quoted(level, '"')
                word.append(value)
                started = True
                dynamic = dynamic or "$" in value or _UNKNOWN in value
            elif char in "$`":
                value = self.expansion(level, quoted=False)
                word.append(value)
                started = True
                dynamic = dynamic or "$" in value or _UNKNOWN in value
                splits = splits or _UNKNOWN in value
                loose = True
            elif char in " \t":
                end_word()
                self.index += 1
            elif char == "#" and not started:
                if substitution or parentheses or inside_brackets():
                    raise _Unclear
                while self.index < length and text[self.index] != "\n":
                    self.index += 1
            elif char in "<>" and following == "(":
                word.append(self.substitution(level))
                started = dynamic = stream = True
            elif char in "<>" or (char == "&" and following == ">"):
                if text.startswith("<<", begin) and not text.startswith("<<<", begin):
                    heredoc = _HEREDOC.match(text, begin)
                    if heredoc is None or brackets:
                        raise _Unclear
                    end_operand()
                    pending.append(heredoc)
                    self.index = heredoc.end()
                    continue
                end_operand()
                here_string = text.startswith("<<<", begin)
                self.index += 1
                while self.index < length and text[self.index] in "<>&|":
                    self.index += 1
                skip_target = True
            elif char in ";&|()\n":
                if char == "(":
                    if following == "(" and not _ARITHMETIC.match(text, begin):
                        end_command()
                        self.arithmetic(level, begin + 2)
                        continue
                    parentheses += 1
                elif char == ")" and parentheses:
                    parentheses -= 1
                elif char == ")" and substitution:
                    if pending or inside_brackets():
                        raise _Unclear
                    end_command()
                    self.index += 1
                    return level
                end_command()
                self.index += 1
                if char == "\n" and pending:
                    for heredoc in pending:
                        self.heredoc(level, heredoc, substitution)
                    pending.clear()
            else:
                if char in "*?[" or (char == "{" and following not in " \t\n"):
                    dynamic = True
                word.append(char)
                started = True
                self.index += 1
            if pending and "\n" in text[begin:self.index]:
                raise _Unclear  # where the text of the here-document starts is unclear
        if pending or substitution:
            raise _Unclear
        end_command()
        return level

    def quoted(self, level: _Commands, end: str) -> str:
        """The text up to the closing double quote, or all of a here-document when ``end`` is empty."""
        text, parts = self.text, []
        while self.index < len(text):
            char = text[self.index]
            if char == end:
                self.index += 1
                return "".join(parts)
            if char == "\\":
                following = text[self.index + 1:self.index + 2]
                if following in ("$", "`", "\\") or (following and following == end):
                    parts.append(following)
                elif following != "\n":
                    parts.append(char + following)
                self.index += 2
            elif char in "$`":
                parts.append(self.expansion(level, quoted=True))
            else:
                parts.append(char)
                self.index += 1
        if end:
            raise _Unclear
        return "".join(parts)

    def heredoc(self, level: _Commands, heredoc: re.Match[str], substitution: bool) -> None:
        """Read the lines up to the end marker into ``level``."""
        text, start = self.text, self.index
        while self.index < len(text):
            begin = self.index
            newline = text.find("\n", begin)
            stop = len(text) if newline < 0 else newline
            line = text[begin:stop]
            if heredoc["tabs"]:
                line = line.lstrip("\t")
            self.index = stop + 1
            if line == heredoc["end"]:
                body = text[start:begin]
                # Without quotes around the marker the shell runs substitutions in the text.
                if not heredoc["quote"]:
                    if "\\\n" in body:
                        raise _Unclear
                    body = _ShellReader(body, self.nesting, self.budget).quoted(level, "")
                level.bodies.append(body)
                return
            if substitution and line.startswith(heredoc["end"]):
                raise _Unclear  # some versions end the text at "EOF)"
        raise _Unclear

    def expansion(self, level: _Commands, *, quoted: bool) -> str:
        """Read what starts with $ or a backtick; the commands in it go to ``level.inner``."""
        text, begin = self.text, self.index
        following = text[begin + 1:begin + 2]
        if text[begin] == "`":
            return self.backticks(level, quoted)
        if text.startswith("((", begin + 1):
            return self.arithmetic(level, begin + 3)
        if following == "(":
            return self.substitution(level)
        if following == "{":
            plain = _PLAIN_PARAMETER.match(text, begin)
            if plain:
                self.index = plain.end()
                return "$" + plain[1]
            parameter = _PARAMETER.match(text, begin)
            if parameter is None:
                raise _Unclear
            self.index = parameter.end()
            while True:
                operand = _PARAMETER_TEXT.match(text, self.index)
                self.index = operand.end() if operand else self.index
                char = text[self.index:self.index + 1]
                if char == "}":
                    self.index += 1
                    return _UNKNOWN
                if char not in ("$", "`") or text.startswith("$'", self.index) or text.startswith('$"', self.index):
                    raise _Unclear
                self.expansion(level, quoted=quoted)
        if following == "[" or text.startswith("\\\n", begin + 1):
            raise _Unclear
        if following == "$":
            if text[begin + 2:begin + 3] in ("(", "{", "["):
                raise _Unclear
            self.index += 2
            return "$$"
        if not quoted and following == "'":
            ansi = _ANSI_QUOTED.match(text, begin)
            if ansi is None:
                raise _Unclear
            self.index = ansi.end()
            if any(escape not in _ANSI_ESCAPES for escape in re.findall(r"\\(.)", ansi[1], re.DOTALL)):
                return _UNKNOWN
            return re.sub(r"\\(.)", lambda escape: _ANSI_ESCAPES[escape[1]], ansi[1])
        self.index += 1
        if not quoted and following == '"':  # translated text
            return _UNKNOWN
        if following in ("#", "*", "?"):
            self.index += 1
            return "$" + following
        return "$"

    def substitution(self, level: _Commands) -> str:
        """Read ``$(...)``, ``<(...)`` or ``>(...)``; its commands go to ``level.inner``."""
        begin = self.index
        self.budget[0] -= 1
        if self.budget[0] < 0 or self.nesting >= _MAX_NESTING:
            raise _Unclear
        self.index += 2
        self.nesting += 1
        level.inner.append(self.commands(substitution=True))
        self.nesting -= 1
        self.agree_on_end(begin + 2)
        return _UNKNOWN

    def agree_on_end(self, start: int) -> None:
        """Every version of bash must end the bracket opened before ``start`` where this reader did."""
        for comments, braces in product((False, True), repeat=2):
            if _legacy_end(self.text, start, "(", comments=comments, braces=braces) not in (None, self.index):
                raise _Unclear

    def arithmetic(self, level: _Commands, start: int) -> str:
        """Read the expression between ``((`` and ``))``; the commands substituted in it go to ``level.inner``.

        Without a certain ``))`` at its end this is a subshell in brackets instead.
        """
        text, depth = self.text, 0
        self.index = start
        while self.index < len(text):
            char = text[self.index]
            if char in "$`":
                self.expansion(level, quoted=True)
                continue
            if char in "'\"\\\n" or (char == "#" and not text[self.index - 1].isdigit()):
                raise _Unclear
            self.index += 1
            if char == "(":
                depth += 1
            elif char == ")" and depth:
                depth -= 1
            elif char == ")":
                if text[self.index:self.index + 1] != ")" or not _balanced(text[start:self.index - 1]):
                    raise _Unclear
                self.agree_on_end(start)
                self.index += 1
                self.agree_on_end(start - 1)
                return _NUMBER
        raise _Unclear

    def backticks(self, level: _Commands, quoted: bool) -> str:
        text, index, parts = self.text, self.index + 1, []
        self.budget[0] -= 1
        if self.budget[0] < 0:
            raise _Unclear
        while index < len(text) and text[index] != "`":
            if text[index] == "\\":
                following = text[index + 1:index + 2]
                if quoted and following == '"':
                    raise _Unclear
                parts.append(following if following in ("$", "`", "\\") else "\\" + following)
                index += 2
            else:
                parts.append(text[index])
                index += 1
        if index >= len(text):
            raise _Unclear
        self.index = index + 1
        level.inner.append(_ShellReader("".join(parts), self.nesting + 1, self.budget).commands())
        return _UNKNOWN


def _balanced(text: str) -> bool:
    """Whether brackets pair up without regard to quotes, as bash checks before it calls text arithmetic."""
    depth = 0
    for char in text:
        depth += (char == "(") - (char == ")")
        if depth < 0:
            return False
    return not depth


def _deny_candidates(command: str) -> tuple[Spelling, ...] | None:
    """Every spelling a deny rule should see; None when the program cannot be known.

    Names programs through paths, quoting, wrappers, substitutions and ``sh -c``.
    ``_UNKNOWN`` in a spelling stands for any text. Code a program runs for itself
    (``python -c``, or a here-document given to it) stays outside what command
    text can show; one that a shell may run is searched as well.
    """
    try:
        return tuple(_spellings(command, 0))
    except _Unclear:
        return None


def _spellings(command: str, depth: int) -> list[Spelling]:
    if depth > 3:
        raise _Unclear
    return _level_spellings(_ShellReader(command).commands(), depth)


def _level_spellings(level: _Commands, depth: int) -> list[Spelling]:
    result: list[Spelling] = []
    nested = level.nested()
    own = [word for entry in level.entries for word in entry]
    bodies: list[str] = []
    if any(_program_name(word.text).casefold() in _READS_COMMANDS for item in (level, *nested) for entry in item.entries for word in entry):
        bodies = [body for item in (level, *nested) for body in item.bodies]
    elif any(word.dynamic for word in own) and any(_program_name(word.text).casefold() in _RUN_ARGUMENTS | _PREFIX_COMMANDS for word in own):
        bodies = level.bodies  # one of these may start a shell under an unknown name
    for body in bodies:
        result.extend(_spellings(body, depth + 1))
    # A shell that reads its commands from a pipe may be given the unknown text.
    if any(_UNKNOWN in word.text for word in own) and any(_reads_input(entry) for entry in level.entries):
        raise _Unclear
    for entry in level.entries:
        index = 0
        while index < len(entry) and (entry[index].text in _CONTROL_WORDS or _ASSIGNMENT.match(entry[index].text)):
            index += 1
        if index < len(entry) and entry[index].text == "function":
            index += 2
            while index < len(entry) and entry[index].text in _CONTROL_WORDS:
                index += 1
        if index >= len(entry):
            continue
        if entry[index].dynamic and not _names_program(entry[index]):
            raise _Unclear
        result.extend(_command_spellings(entry[index:], depth))
    for child in level.inner:
        result.extend(_level_spellings(child, depth))
    return result


def _names_program(word: _Word) -> bool:
    """Whether only the folder of the program is unknown, as in ``"$HOME/bin/tool"``."""
    folder, slash, name = word.text.rpartition("/")
    return bool(slash and not word.loose and not word.stream and re.fullmatch(r"[A-Za-z0-9_.+-]+", name)
                and not re.search(r"[*?\[{]", folder.replace("${", "")))


def _reads_input(entry: tuple[_Word, ...]) -> bool:
    """Whether this may be a shell without a script or ``-c``."""
    names = [_program_name(word.text).casefold() for word in entry if word.text not in _CONTROL_WORDS and not _ASSIGNMENT.match(word.text)]
    if not names or names[0] not in _SHELLS | _PREFIX_COMMANDS or not _SHELLS.intersection(names):
        return False
    operands = [name for name in names if not name.startswith("-")]
    return operands[-1] in _SHELLS or "-s" in names


def _join(name: str, arguments: tuple[_Word, ...]) -> str:
    # A word that may vanish takes the space before it along.
    return name + "".join(
        word.text if word.splits and word.text.startswith(_UNKNOWN) else " " + word.text for word in arguments
    )


def _command_spellings(argv: tuple[_Word, ...], depth: int) -> list[Spelling]:
    if _UNKNOWN in argv[0].text:
        if not _names_program(argv[0]):
            raise _Unclear
        # The folder reads like a variable: known to be one word, and not its value.
        argv = (argv[0]._replace(text=argv[0].text.replace(_UNKNOWN, "$")), *argv[1:])
    name = _program_name(argv[0].text)
    arguments = argv[1:]
    if name == "git":
        while arguments and arguments[0].text.startswith(("-", _UNKNOWN)):
            takes_value = arguments[0].text in _GIT_VALUE_OPTIONS
            if _UNKNOWN in arguments[0].text or (takes_value and len(arguments) > 1 and arguments[1].splits):
                arguments = (_Word(_UNKNOWN, True, True),)  # any subcommand may follow
                break
            arguments = arguments[2 if takes_value else 1:]
    joined = _join(name, arguments)
    # The trailing space lets `rm *` see a bare `rm`, whose arguments may come from a pipe.
    words = tuple(word.text for word in argv)
    result = [Spelling(text, words) for text in (_join(argv[0].text, argv[1:]), joined, joined + " ")]
    if name != name.casefold():  # macOS finds `rm` under `RM` as well
        result.extend(_command_spellings((_Word(name.casefold()), *argv[1:]), depth))
    if name in _PREFIX_COMMANDS:
        result.extend(_prefixed_spellings(name, argv, depth))
    if name == "eval":
        text = arguments[1:] if arguments and arguments[0].text == "--" else arguments
        result.extend(_spellings(" ".join(word.text for word in text), depth + 1))
    if name in ("source", ".") and any(word.stream for word in arguments):
        raise _Unclear  # runs what the commands print
    if name == "trap":
        handler = next((word.text for word in arguments if not word.text.startswith("-")), "")
        result.extend(_spellings(handler, depth + 1))
    if name in _SHELLS:
        result.extend(_shell_spellings(arguments, depth))
    return result


def _prefixed_spellings(name: str, argv: tuple[_Word, ...], depth: int) -> list[Spelling]:
    """The program that ``env``, ``sudo`` and the like run may start at any word."""
    result: list[Spelling] = []
    if name == "su" and any(_UNKNOWN in word.text for word in argv):
        raise _Unclear
    # Up to the word that is certainly the program, an unknown one could be it.
    found = name == "command" and len(argv) > 1 and argv[1].text in ("-v", "-V")
    variable = option = covered = False
    operands = 1 if name in ("timeout", "coproc") else 0
    for start in range(1, len(argv)):
        word = argv[start]
        unknown = _UNKNOWN in word.text
        assignment = _ASSIGNMENT.match(word.text)
        if unknown and not found and (word.splits or not assignment):
            raise _Unclear
        if word.text.startswith("-") or assignment:
            option = not assignment
            continue
        if not unknown and not covered:
            result.extend(_command_spellings(argv[start:], depth))
            covered = _program_name(word.text) in _PREFIX_COMMANDS  # it spells the later ones itself
        if word.dynamic and not found and not option and not operands:
            raise _Unclear
        variable = variable or word.dynamic
        if not option and word.text not in _CONTROL_WORDS:
            found = found or not operands
            operands = 0
        option = False
    if variable and not found:
        raise _Unclear
    return result


def _shell_spellings(arguments: tuple[_Word, ...], depth: int) -> list[Spelling]:
    result: list[Spelling] = []
    commands = option = False
    for word in arguments:
        if _UNKNOWN in word.text:
            raise _Unclear  # may be -c, or the text after it
        if re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", word.text):
            commands = True
            option = word.text[-1] in "oO"
            continue
        if commands:
            result.extend(_spellings(word.text, depth + 1))
        if not word.text.startswith(("-", "+")) and not option:
            return result  # a script, or the text of -c; the rest are its arguments
        option = bool(re.fullmatch(r"[-+][A-Za-z]*[oO]", word.text)) or word.text in ("--rcfile", "--init-file")
    if commands and not result:
        raise _Unclear
    return result


def _pattern_items(pattern: str) -> list[str]:
    """The pieces of an ``fnmatch`` pattern, each matching one character except ``*``."""
    items: list[str] = []
    index = 0
    while index < len(pattern):
        end = index + 1
        if pattern[index] == "[":
            close = index + 1
            close += pattern.startswith("!", close)
            close = pattern.find("]", close + pattern.startswith("]", close))
            end = close + 1 if close >= 0 else end
        items.append(pattern[index:end])
        index = end
    return items


def _spelling_matches(text: str, pattern: str) -> bool:
    """``fnmatch``, true as well when some value of the unknown parts would match."""
    if _UNKNOWN not in text:
        return fnmatch(text, pattern)
    items = _pattern_items(pattern)

    def skip_stars(positions: set[int]) -> set[int]:
        reached = set(positions)
        for position in sorted(positions):
            while position < len(items) and items[position] == "*":
                position += 1
                reached.add(position)
        return reached

    positions = skip_stars({0})
    for char in text:
        if char == _UNKNOWN:
            positions = set(range(min(positions), len(items) + 1))
        else:
            positions = skip_stars({
                position if items[position] == "*" else position + 1
                for position in positions
                if position < len(items) and (items[position] == "*" or fnmatch(char, items[position]))
            })
        if not positions:
            return False
    return len(items) in positions


def direct_command_argv(command: str, *, dialect: str = "posix") -> tuple[str, ...] | None:
    """Decode one literal POSIX command, never interpret shell syntax as argv.

    Quoted script arguments may contain shell punctuation. Expansions, shell
    control syntax and wrappers require the exact whole-command approval path.
    """
    if dialect != "posix" or "\x00" in command:
        return None
    quote = ""
    escaped = False
    for index, char in enumerate(command):
        if char == "\\" and quote != "'" and index + 1 < len(command) and (command[index + 1] in "\n\r" or (quote == '"' and command[index + 1] in "$`")):
            return None
        if escaped:
            escaped = False
            continue
        if char == "\\" and quote != "'":
            escaped = True
            continue
        if quote == "'":
            if char == "'":
                quote = ""
            continue
        if quote == '"':
            if char == '"':
                quote = ""
            elif char in "$`":
                return None
            continue
        if char in "\"'":
            quote = char
        elif char in ";|&<>()$`\n\r*?[]{}~#":
            return None
    if quote or escaped:
        return None
    try:
        argv = tuple(shlex.split(command, posix=True))
    except ValueError:
        return None
    if not argv or not argv[0] or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", argv[0]):
        return None
    # These words alter command resolution or execution context, rather than
    # directly naming the program the user is being offered authority for.
    if PurePosixPath(argv[0]).name in _SHELL_WRAPPERS or argv[0].startswith("-"):
        return None
    return argv


_SHELL_WRAPPERS = frozenset({"env", "command", "exec", "sudo", "su", "doas", "nohup", "nice", "time", "timeout", "xargs", "eval", "source", ".", "cd", "export", "unset", "alias", "unalias", "set", "builtin", "function", "if", "then", "for", "while", "until", "case", "!"})
# Harmless glue in a compound command: covered once the real programs are.
_NEUTRAL_COMMANDS = frozenset({"cd", "echo", "printf", "pwd", "true", "false", ":", "test", "[", "[[", "type", "break", "continue", "exit"})
_DISCARD_REDIRECT = re.compile(r"(?:\d|&)?>>?\s*/dev/null(?=$|[\s;&|])|\d>&\d(?=$|[\s;&|])")


# Expansions that only insert text. Bash evaluates subscripts, offsets and ``@P`` as code.
_HIDDEN_CODE = re.compile(r"\$\[|\$\{(?!#?[A-Za-z_][A-Za-z0-9_]*(?:\}|:?[-+]|[#%/]))")
_ARITHMETIC_TESTS = frozenset({"-eq", "-ne", "-lt", "-le", "-gt", "-ge"})
# As the variable of a loop these change which program a name stands for, or how a line is split.
_POWERFUL_VARIABLE = re.compile(r"(?:PATH|IFS|ENV|BASH_ENV|SHELLOPTS|BASHOPTS|(?:LD|DYLD|GIT|PYTHON).*)$")


# Stands for ``<`` in a piece, so that a quoted ``<`` stays text.
_INPUT = "\ue0f1"


def _without_input(argv: tuple[str, ...]) -> tuple[str, ...] | None:
    """The words without ``< file``, which reads like an argument; None when no plain file follows."""
    words = list(argv)
    while _INPUT in words:
        at = words.index(_INPUT)
        name = words[at + 1] if at + 1 < len(words) else ""
        # Bash opens a connection for these names, and a name of several words is an error.
        if not name or name == _INPUT or name.startswith(("/dev/tcp", "/dev/udp")):
            return None
        del words[at:at + 2]
    return tuple(words) or None


def _word_runs_code(argv: tuple[str, ...]) -> bool:
    """Whether a word of the shell sets a variable or evaluates its arguments."""
    word, args = argv[0], argv[1:]
    if word == "printf":
        return args[:1] != () and args[0].startswith("-v")
    if word in ("test", "[", "[["):
        # ``[[ a -eq b ]]`` evaluates both sides, so there only numbers and plain variables pass.
        return "-v" in args or (word == "[[" and not _ARITHMETIC_TESTS.isdisjoint(args) and not all(
            re.fullmatch(r"-?\w*|\$[?#]|&&|\|\||!|\]\]", arg) and not re.match(r"[A-Za-z_]", arg) for arg in args))
    return False


# Variables that commonly stand before a command and cannot make it run something else.
_PLAIN_VARIABLE = re.compile(r"(LC_[A-Z]+|LANG|LANGUAGE|TZ|TERM|COLUMNS|LINES|CI|DEBUG|NO_COLOR|FORCE_COLOR|CLICOLOR|NODE_ENV"
                             r"|RUST_BACKTRACE|RUST_LOG|CGO_ENABLED|PYTHONUNBUFFERED|PYTHONDONTWRITEBYTECODE|PYTHONUTF8|PYTHONIOENCODING)=")
# Decides which code Python loads, which matters only outside the sandbox.
_PYTHON_PATH = re.compile(r"PYTHONPATH=")
_DURATION = re.compile(r"\d+(?:\.\d+)?[smhd]?$")


def _after_prefixes(argv: tuple[str, ...], *, sandboxed: bool) -> tuple[tuple[str, ...], bool]:
    """The program behind plain variables, ``time`` and ``timeout``, and whether ``timeout`` starts it."""
    while argv and (_PLAIN_VARIABLE.match(argv[0]) or (sandboxed and _PYTHON_PATH.match(argv[0]))):
        argv = argv[1:]
    timed = False
    while argv[:1] in (("time",), ("timeout",)):
        timeout, rest = argv[0] == "timeout", argv[1:]
        if timeout:
            while rest[:1] and rest[0].startswith("-"):
                if rest[0] in ("-k", "-s"):
                    rest = rest[2:]
                elif rest[0] == "--foreground" or rest[0].startswith(("--signal=", "--kill-after=")):
                    rest = rest[1:]
                else:
                    return argv, timed
            if not rest or not _DURATION.match(rest[0]):
                return argv, timed
            rest = rest[1:]
        elif rest[:1] == ("-p",):
            rest = rest[1:]
        if not rest:
            return argv, timed
        argv, timed = rest, timed or timeout
    return argv, timed


def command_segments(command: str, *, dialect: str = "posix", sandboxed: bool = False) -> tuple[tuple[str, ...], ...] | None:
    """Split a shell line into the programs it runs, or None when that is unclear.

    Sequencing, pipes, comments, subshells and ``for``, ``while`` and ``if`` are understood,
    and so are ``time``, ``timeout`` and plain variables before a program, and ``< file``. Substitution,
    other redirects, background jobs and wrappers stay whole-command approvals. Neutral commands are dropped from the result, so a line
    of nothing else gives an empty one. An argument that holds the variable of a
    ``for`` holds ``UNKNOWN_TEXT`` in its place.
    """
    pieces = _command_pieces(command) if (
        dialect == "posix" and "\x00" not in command and UNKNOWN_TEXT not in command and _INPUT not in command
        and not _HIDDEN_CODE.search(command)
    ) else None
    if not pieces or not any(text.strip() for text, _end in pieces):
        return None
    segments: list[tuple[str, ...]] = []
    variables: set[str] = set()
    changes_directory = False
    for number, (piece, end) in enumerate(pieces):
        rest, keyword = _after_keywords(piece)
        if not rest:
            if not keyword and end != "\n" and number < len(pieces) - 1:
                return None
            continue
        loop = _FOR.match(rest)
        if loop is not None:
            if _POWERFUL_VARIABLE.match(loop[1]):
                return None
            variables.add(loop[1])
            continue
        try:
            argv = _without_input(tuple(shlex.split(rest, posix=True)))
        except ValueError:
            return None
        if argv is None:
            return None
        argv, timed = _after_prefixes(argv, sandboxed=sandboxed)
        if not argv:
            continue  # sets a plain variable
        program = argv[0]
        if re.search(r"[$*?\[\]{}~=]", program) and program not in ("[", "[["):
            return None
        if _word_runs_code(argv):
            return None
        if PurePosixPath(program).name == "cd":
            changes_directory = True
        # Behind ``timeout`` these are programs of that name, not words of the shell.
        if not timed and (program in _NEUTRAL_COMMANDS or (program == "command" and argv[1:2] in (("-v",), ("-V",)))):
            continue
        if PurePosixPath(program).name in _SHELL_WRAPPERS or program.startswith("-"):
            return None
        # A relative path means something else after cd than when it was resolved.
        if changes_directory and "/" in program and not program.startswith("/"):
            return None
        if variables:
            names = "|".join(sorted(variables))
            reference = re.compile(rf"\$(?:(?:{names})(?![A-Za-z0-9_])|\{{)")
            argv = tuple(UNKNOWN_TEXT if reference.search(word) else word for word in argv)
        segments.append(argv)
    return tuple(segments)


def _command_pieces(command: str) -> list[tuple[str, str]] | None:
    """The text between the signs that end a command, each with the sign after it."""
    pieces: list[tuple[str, str]] = []
    current: list[str] = []
    quote = ""
    index = 0
    depth = 0
    closed = False  # a subshell has just ended, so only a sign can follow
    while index < len(command):
        char = command[index]
        following = command[index + 1] if index + 1 < len(command) else ""
        if quote == "'":
            quote = "" if char == "'" else quote
        elif char == "\\":
            if following == "\n" and not quote:
                index += 2  # the line goes on
                continue
            if following in ("\n", "\r", ""):
                return None
            current.append(char + following)
            index += 2
            continue
        elif char == "`" or (char == "$" and following == "("):
            return None
        elif quote == '"':
            quote = "" if char == '"' else quote
        elif char in "\"'":
            quote = char
        else:
            discard = _DISCARD_REDIRECT.match(command, index)
            if discard:
                index = discard.end()
                current.append(" ")
                continue
            if char in ";|&\n\r":
                if char == "&" and following != "&":
                    return None
                sign = char * 2 if char in "&|" and following == char else char
                index += len(sign)
                if closed and not "".join(current).strip():
                    pieces[-1] = (pieces[-1][0], sign)
                else:
                    pieces.append(("".join(current), sign))
                current, closed = [], False
                continue
            if char == "(" and following != "(" and not closed and not "".join(current).strip():
                depth += 1
                index += 1
                continue
            if char == ")" and depth:
                if not closed or "".join(current).strip():
                    pieces.append(("".join(current), ")"))
                current, closed = [], True
                depth -= 1
                index += 1
                continue
            if char == "#" and (not current or current[-1][-1] in " \t"):
                newline = command.find("\n", index)
                index = len(command) if newline < 0 else newline
                continue
            if char == "<" and following not in ("<", ">", "&", "("):
                current.append(f" {_INPUT} ")
                index += 1
                continue
            if char in "<>()#":
                return None
        if closed and not char.isspace():
            return None
        current.append(char)
        index += 1
    if quote or depth:
        return None
    if not closed:
        pieces.append(("".join(current), ""))
    return pieces


# The words around the commands of a loop or a condition. Quoted they would name programs, so
# they are looked for in the text as written.
_KEYWORD = re.compile(r"(?:if|then|elif|else|while|until|do|!)(?=[ \t]|$)")
_END_KEYWORD = re.compile(r"(?:fi|done)$")
_FOR = re.compile(r"for[ \t]+([A-Za-z_][A-Za-z0-9_]*)[ \t]+in(?=[ \t]|$)")


def _after_keywords(piece: str) -> tuple[str, bool]:
    """The command in a piece without the keywords before it, and whether there were any."""
    rest, found = piece.strip(), False
    while (keyword := _KEYWORD.match(rest)) is not None:
        rest, found = rest[keyword.end():].lstrip(), True
    return ("", True) if _END_KEYWORD.match(rest) else (rest, found)


def command_dialect(cwd: str) -> str:
    # Production POSIX launchers use bash; Windows launches PowerShell and must
    # never match a rule parsed with POSIX quoting semantics.
    return "powershell" if PureWindowsPath(cwd).drive or "\\" in cwd else "posix"


def parse_http_origin(url: str) -> tuple[str, str, int] | None:
    """Return scheme, host and port. Userinfo is not part of the origin."""

    parsed = urlsplit(url.strip())
    if parsed.scheme not in _HTTP_SCHEMES or not parsed.hostname:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    host = parsed.hostname.lower().rstrip(".")
    if not host or ".." in host:
        return None
    if port is None:
        port = 443 if parsed.scheme == "https" else 80
    return parsed.scheme, host, port


def redact_http_target(url: str) -> str:
    """Show method target without userinfo, credentials or a raw body."""

    parsed = urlsplit(url.strip())
    origin = parse_http_origin(url)
    if origin is None:
        return "(unparsed url)"
    scheme, host, port = origin
    default = (scheme == "https" and port == 443) or (scheme == "http" and port == 80)
    netloc = host if default else f"{host}:{port}"
    return f"{scheme}://{netloc}{parsed.path or '/'}"


def relative_to_root(path: str, root: str) -> str | None:
    """Return a posix relative path, or None when path escapes root."""

    if not path or not root:
        return None
    try:
        module = path_module(root)
        path, root = module.normpath(path), module.normpath(root)
        if module.normcase(module.commonpath((path, root))) != module.normcase(root):
            return None
    except ValueError:
        return None
    relative = module.relpath(path, root)
    if relative == "." or relative.startswith(".."):
        return None
    return PurePosixPath(relative.replace("\\", "/")).as_posix()


def component_match(pattern: str, relative: str) -> bool:
    """Match one path segment per pattern segment.

    ``*`` is exactly one segment; a whole ``**`` segment is zero or more. Any
    other use of ``**`` inside a segment is not a pattern and never matches.
    """

    pattern_parts = PurePosixPath(pattern).parts
    path_parts = PurePosixPath(relative).parts
    if any(part in {"..", ""} for part in (*pattern_parts, *path_parts)):
        return False
    if any("**" in part and part != "**" for part in pattern_parts):
        return False

    def matches(left: tuple[str, ...], right: tuple[str, ...]) -> bool:
        if not left:
            return not right
        head, tail = left[0], left[1:]
        if head == "**":
            return any(matches(tail, right[index:]) for index in range(len(right) + 1))
        if head == "*":
            return bool(right) and matches(tail, right[1:])
        if not right or not fnmatch(right[0], head):
            return False
        return matches(tail, right[1:])

    return matches(pattern_parts, path_parts)


def lexical_relative(subject: str) -> str | None:
    """Normalize a relative subject without treating it as a filesystem lookup."""

    parts: list[str] = []
    for part in PurePosixPath(subject.replace("\\", "/")).parts:
        if part in {"", "."}:
            continue
        if part == "..":
            return None
        parts.append(part)
    if not parts or PurePosixPath(subject.replace("\\", "/")).is_absolute():
        return None
    return "/".join(parts)


def mcp_name_prefix(name: str) -> str:
    """What the names of the MCP tools begin with that a rule covers; empty for a rule that names one tool.

    ``mcp__github`` and ``mcp__github__*`` cover a server, ``mcp__github__get_*``
    some of its tools and ``mcp__*`` every server.
    """
    if not name.startswith(MCP_TOOL_PREFIX):
        return ""
    prefix = name.removesuffix("*")
    if any(char in prefix for char in "*?["):
        return ""
    if prefix != name:
        return prefix if prefix == MCP_TOOL_PREFIX or "__" in prefix[len(MCP_TOOL_PREFIX):].lstrip("_") else ""
    server = name[len(MCP_TOOL_PREFIX):]
    return f"{name}__" if server and "__" not in server else ""


def _mcp_name_matches(rule_name: str, tool_name: str, subject: str, effect: str) -> bool:
    prefix = mcp_name_prefix(rule_name)
    if not prefix or not tool_name.startswith(prefix):
        return False
    if effect != "allow" or prefix == MCP_TOOL_PREFIX:
        return True
    # A server's name may hold ``__`` itself: a rule for ``a`` allows nothing of
    # ``a__b``. The subject names the server the tool really belongs to.
    server = subject.partition(":")[0]
    return prefix.startswith(f"{MCP_TOOL_PREFIX}{server}__")


@dataclass(frozen=True)
class PermissionRule:
    """One permission rule.

    ``kind="tool"`` is an explicit full-tool rule from configuration. File,
    network and shell rules are bounded and are not the same thing.
    """

    tool_name: str
    subject_glob: str | None = None
    kind: Literal["tool", "file", "directory", "network", "shell", "command", "sandbox_network", "publication", "website"] = "tool"
    root: str = ""
    pattern: str = ""
    operations: tuple[str, ...] = ()
    scheme: str = ""
    host: str = ""
    port: int = 0
    methods: tuple[str, ...] = ()
    unresolved: bool = False
    legacy_text: str = ""
    id: str = ""
    # "run" is never stored: what the command line gives for as long as the process runs.
    lifetime: Literal["session", "project", "user", "run"] = "session"
    project_id: str = ""
    source: str = "approval"
    root_kind: Literal["absolute", "workspace"] = "absolute"
    recursive: bool = False
    exact: bool = False
    cwd: str = ""
    sandbox_key: str = ""
    execution_mode: str = "sandbox"
    argv: tuple[str, ...] = ()
    command_match: str = "executable"
    dialect: str = "posix"
    executable_target: str = ""
    path: str = ""
    path_match: str = "origin"
    host_match: str = "exact"
    allow_private: bool = False

    def __post_init__(self) -> None:
        # Legacy names (``execute_command`` …) keep their scope: a stored or
        # configured rule is matched under the tool's current name.
        canonical = canonical_tool_name(self.tool_name)
        if canonical != self.tool_name:
            object.__setattr__(self, "tool_name", canonical)

    def validate_value(self) -> None:
        # Rule values stay typed here; raw record validation belongs to codecs.
        for descriptor in fields(self):
            value = getattr(self, descriptor.name)
            if not isinstance(value, (str, int, bool, tuple, type(None))):
                raise TypeError("Session rules must contain immutable values")
            if isinstance(value, tuple) and any(
                not isinstance(item, str) for item in value
            ):
                raise TypeError("Session rule collections must contain strings")
    @property
    def is_host_rule(self) -> bool:
        """Host-level network rule: any method and path, every network channel."""
        return self.kind == "network" and self.tool_name == ANY_TOOL

    def validate_grant(self) -> None:
        self.validate_value()
        if self.is_host_rule:
            _validate_host_rule(self.host, self.port, self.host_match, self.methods, self.scheme)
        if (
            self.unresolved
            or not self.tool_name
            or self.kind not in {"tool", "file", "directory", "network", "shell", "command", "sandbox_network", "publication", "website"}
        ):
            raise ValueError("Session rules require a known, resolved resource")
        if self.execution_mode not in {"sandbox", "host"}:
            raise ValueError("execution_mode must be sandbox or host")
        if self.kind == "tool":
            if self.operations and not set(self.operations) <= {
                "file_read",
                "file_write",
                "shell",
                "network_read",
                "network_write",
            }:
                raise ValueError("Tool rules require valid operations")
        if self.kind == "command":
            if (self.tool_name != SHELL or self.command_match not in {"executable", "argv_prefix"}
                or self.dialect != "posix" or not self.argv or not self.argv[0] or any(not isinstance(arg, str) for arg in self.argv)
                or not PurePosixPath(self.argv[0]).is_absolute() or not PurePosixPath(self.executable_target).is_absolute() or not self.cwd or not self.sandbox_key
                or (self.command_match == "executable" and len(self.argv) != 1)
                or (self.command_match == "argv_prefix" and len(self.argv) < 2)
                or self.operations != ("shell",)) :
                raise ValueError("Command grants require literal argv, cwd and sandbox capabilities")
        if self.kind == "sandbox_network":
            if (
                self.tool_name != SHELL
                or self.execution_mode != "sandbox"
                or self.operations != ("network_read", "network_write")
            ):
                raise ValueError("Sandbox network grants apply to sandboxed shell only")
        if self.kind == "publication" and (
            self.tool_name not in PUBLISH_TOOLS or not self.pattern or not self.pattern.isprintable() or self.operations != ("publish",)
        ):
            raise ValueError("Publication grants name a push or pull request tool and one destination")
        if self.kind == "website":
            named = normalize_host(self.host) == self.host and not self.host.startswith("www.") if self.host_match != "any" else not self.host
            if self.tool_name != USER_BROWSER or not named or self.host_match not in {"exact", "subdomains", "any"}:
                raise ValueError("Write a website as example.com, *.example.com, or * for every website")
        if self.kind in {"file", "directory"}:
            if not self.operations or not set(self.operations) <= {
                "file_read",
                "file_write",
            }:
                raise ValueError("File rules require file operations")
            if self.root_kind == "absolute":
                if not (
                    PurePosixPath(self.root).is_absolute()
                    or PureWindowsPath(self.root).is_absolute()
                ):
                    raise ValueError("Session resource roots must be absolute")
            elif self.root_kind != "workspace" or self.root:
                raise ValueError("Workspace rules cannot contain an absolute root")
            pattern = self.pattern.replace("\\", "/")
            if (
                ".." in PurePosixPath(pattern).parts
                or PureWindowsPath(pattern).drive
                or PurePosixPath(pattern).is_absolute()
            ):
                raise ValueError("Resource pattern must stay within its root")
            if self.kind == "file" and not pattern:
                raise ValueError("File rules require a resource pattern")

    @classmethod
    def parse(cls, raw: str, *, effect: str = "allow") -> PermissionRule:
        raw = raw.strip()
        if effect != "allow":
            named = raw.partition("(")[0].strip()
            raw = raw.replace(named, WIDER_TOOL_NAMES.get(named, named), 1) if named else raw
        if raw.endswith(")") and "(" in raw:
            name, _, rest = raw.partition("(")
            tool_name = canonical_tool_name(name.strip())
            glob = rest[:-1].strip() or None
            if tool_name == "network":
                return cls.host_grant_from_text(glob or "")
            if tool_name == USER_BROWSER:
                return cls.website_grant(glob or "")
            if tool_name == SHELL:
                return cls(tool_name, glob, kind="shell", pattern=glob or "")
            if tool_name == OUTSIDE_SANDBOX and glob:
                return cls(SHELL, glob, kind="shell", pattern=glob, execution_mode="host", legacy_text=raw)
            if tool_name in _NETWORK_TOOLS:
                if glob in {"http://*", "https://*"} and effect != "allow":
                    return cls(tool_name, kind="network", scheme=glob.split(":")[0])
                # A remembered prefix such as ``https://example.com*`` is not
                # an origin. Allow does not keep that grant. Deny/ask stay
                # closed for the whole tool rather than being dropped.
                return cls(
                    tool_name,
                    glob,
                    kind="network",
                    unresolved=True,
                    legacy_text=raw,
                )
            return cls(
                tool_name,
                glob,
                kind="file",
                pattern=glob or "",
                unresolved=effect == "allow",
                legacy_text=raw,
            )
        return cls.website_grant("*") if raw == USER_BROWSER else cls(raw, None, kind="tool")

    @classmethod
    def from_persistent(cls, item: str | dict) -> PermissionRule:
        if isinstance(item, str):
            return cls.parse(item)
        if isinstance(item, dict):
            return cls.from_mapping(item)
        raise TypeError("permission rule must be a string or a structured record")

    @classmethod
    def from_mapping(cls, data: dict) -> PermissionRule:
        kind = data.get("kind")
        tool_name = data.get("tool_name", "")
        if not isinstance(tool_name, str):
            raise TypeError("tool_name must be a string")
        for key in ("recursive", "exact", "unresolved"):
            if key in data and not isinstance(data[key], bool):
                raise ValueError(f"{key} must be a boolean")
        if kind not in {"tool", "file", "directory", "network", "shell", "command", "sandbox_network", "publication", "website"} or not tool_name:
            raise ValueError("a permission rule requires a known kind and a tool_name")
        lifetime = data.get("lifetime", "session")
        root_kind = data.get("root_kind", "absolute")
        if lifetime not in {"session", "project", "user"} or root_kind not in {"absolute", "workspace"}:
            raise ValueError("invalid permission lifetime or root kind")
        operations = data.get("operations", [])
        methods = data.get("methods", [])
        argv = data.get("argv", [])
        if not isinstance(argv, (list, tuple)) or any(not isinstance(arg, str) for arg in argv):
            raise TypeError("argv must be an array of strings")
        if not isinstance(operations, (list, tuple)) or not isinstance(methods, (list, tuple)):
            raise TypeError("operations and methods must be arrays")
        if any(op not in {"file_read", "file_write", "shell", "network_read", "network_write", *(("publish",) if kind == "publication" else ())} for op in operations):
            raise ValueError("invalid permission operation")
        if kind in {"file", "directory"}:
            root = data.get("root", "")
            pattern = data.get("pattern", "")
            if not isinstance(root, str) or not isinstance(pattern, str) or not operations:
                raise ValueError("file permissions require a root, pattern and operations")
            if root_kind == "absolute" and not (PurePosixPath(root).is_absolute() or PureWindowsPath(root).is_absolute()):
                raise ValueError("permission root must be absolute")
            if root_kind == "workspace" and root:
                raise ValueError("Workspace rules cannot contain an absolute root")
            if ".." in PurePosixPath(pattern.replace("\\", "/")).parts or PureWindowsPath(pattern).drive or PurePosixPath(pattern).is_absolute():
                raise ValueError("Resource pattern must stay within its root")
            if kind == "file" and not pattern:
                raise ValueError("file pattern must stay within its root")
        for key in ("id", "project_id", "source", "cwd", "sandbox_key", "execution_mode", "scheme", "host", "pattern", "command_match", "dialect", "executable_target", "path", "path_match", "host_match"):
            if key in data and not isinstance(data[key], str):
                raise TypeError(f"{key} must be a string")
        if any(not isinstance(method, str) or not method.isalpha() for method in methods):
            raise ValueError("HTTP methods must be nonempty names")
        if kind == "network" and tool_name == ANY_TOOL:
            host, port = data.get("host", ""), data.get("port", 0)
            if not isinstance(port, int) or isinstance(port, bool) or not isinstance(data.get("allow_private", False), bool):
                raise ValueError("Invalid network host rule")
            _validate_host_rule(host, port, data.get("host_match", "exact"), tuple(methods), data.get("scheme", ""))
        elif kind == "network":
            scheme, host, port = data.get("scheme", ""), data.get("host", ""), data.get("port", 0)
            if scheme not in _HTTP_SCHEMES or not isinstance(port, int) or isinstance(port, bool) or not 0 <= port <= 65535:
                raise ValueError("Invalid network scheme or port")
            if host and (not port or any(char in host for char in "/@* ") or not methods):
                raise ValueError("Network authorizations require an exact host, port and methods")
        path_match = data.get("path_match", "origin")
        path = data.get("path", "")
        if kind == "network" and (path_match not in {"origin", "exact"} or not isinstance(path, str) or (path_match == "exact" and (not path.startswith("/") or "?" in path or "#" in path))):
            raise ValueError("Network paths require exact absolute URL paths or origin scope")
        common = {"source": data.get("source", "approval"), "id": data.get("id", ""), "lifetime": lifetime,
                  "project_id": data.get("project_id", ""), "root_kind": root_kind, "recursive": data.get("recursive", False),
                  "exact": data.get("exact", False), "cwd": data.get("cwd", ""), "sandbox_key": data.get("sandbox_key", ""), "execution_mode": data.get("execution_mode", "sandbox")}

        if data.get("unresolved"):
            raise ValueError("Ambiguous permission records are unsupported; approve access again")
        if kind in {"file", "directory"}:
            return cls(
                tool_name,
                None,
                kind=kind,
                root=str(data.get("root", "")),
                pattern=str(data.get("pattern", "")),
                operations=tuple(str(item) for item in data.get("operations", ())),
                **common,
            )
        if kind == "network":
            return cls(
                tool_name,
                None,
                kind="network",
                scheme=str(data.get("scheme", "")),
                host=str(data.get("host", "")),
                port=int(data.get("port", 0)),
                methods=tuple(str(item).upper() for item in data.get("methods", ())),
                path=path, path_match=path_match,
                host_match=str(data.get("host_match", "exact")),
                allow_private=bool(data.get("allow_private", False)),
                **common,
            )
        if kind == "command":
            rule = cls(tool_name, kind="command", argv=tuple(argv), command_match=data.get("command_match", "executable"), dialect=data.get("dialect", "posix"), executable_target=data.get("executable_target", ""), operations=tuple(operations), **common)
            rule.validate_grant()
            return rule
        if kind == "sandbox_network":
            rule = cls(
                tool_name,
                kind="sandbox_network",
                operations=tuple(str(item) for item in operations) or ("network_read", "network_write"),
                **common,
            )
            rule.validate_grant()
            return rule
        if kind == "publication":
            rule = cls(tool_name, kind="publication", pattern=data.get("pattern", ""), operations=tuple(operations), **common)
            rule.validate_grant()
            return rule
        if kind == "website":
            rule = cls(tool_name, kind="website", host=data.get("host", ""), host_match=data.get("host_match", "exact"), **common)
            rule.validate_grant()
            return rule
        if kind == "shell":
            pattern = str(data.get("pattern", ""))
            if common["exact"] and (not pattern or not common["cwd"]):
                raise ValueError("remembered shell commands require an exact command and cwd")
            return cls(tool_name, pattern or None, kind="shell", pattern=pattern, **common)
        rule = cls(tool_name, None, kind="tool", operations=tuple(operations), **common)
        rule.validate_grant()
        return rule

    @classmethod
    def file_grant(
        cls,
        tool_name: str,
        root: str,
        pattern: str,
        operations: tuple[str, ...],
    ) -> PermissionRule:
        return cls(
            tool_name,
            None,
            kind="file",
            root=root,
            pattern=pattern,
            operations=operations,
        )

    @classmethod
    def network_grant(
        cls,
        tool_name: str,
        scheme: str,
        host: str,
        port: int,
        methods: tuple[str, ...],
    ) -> PermissionRule:
        return cls(
            tool_name,
            None,
            kind="network",
            scheme=scheme,
            host=host,
            port=port,
            methods=tuple(method.upper() for method in methods),
        )

    @classmethod
    def host_grant(
        cls,
        host: str,
        port: int,
        *,
        subdomains: bool = False,
        allow_private: bool = False,
    ) -> PermissionRule:
        """Host-level rule shared by Shell egress and web_fetch."""
        normalized = normalize_host(host)
        if normalized is None:
            raise ValueError("Network host rules require a plain host name or IP address")
        rule = cls(ANY_TOOL, kind="network", host=normalized, port=port,
                   host_match="subdomains" if subdomains else "exact", allow_private=allow_private)
        rule.validate_grant()
        return rule

    @classmethod
    def host_grant_from_text(cls, text: str) -> PermissionRule:
        """``example.com``, ``*.example.com``, ``example.com:8443`` or ``[::1]:80``."""
        value = text.strip()
        subdomains = value.startswith("*.")
        if subdomains:
            value = value[2:]
        port = 0
        if value.startswith("["):
            host, _, rest = value[1:].partition("]")
            if rest:
                if not rest.startswith(":") or not rest[1:].isdigit():
                    raise ValueError("Invalid network host rule port")
                port = int(rest[1:])
        elif value.count(":") == 1:
            host, _, raw_port = value.partition(":")
            if not raw_port.isdigit():
                raise ValueError("Invalid network host rule port")
            port = int(raw_port)
        else:
            host = value
        return cls.host_grant(host, port, subdomains=subdomains)

    @classmethod
    def sandbox_network_grant(cls) -> PermissionRule:
        return cls(
            SHELL,
            kind="sandbox_network",
            operations=("network_read", "network_write"),
            execution_mode="sandbox",
        )

    @classmethod
    def publication_grant(cls, tool_name: str, destination: str) -> PermissionRule:
        """Pushes, or pull requests, to one destination."""
        rule = cls(tool_name, kind="publication", pattern=destination, operations=("publish",))
        rule.validate_grant()
        return rule

    @classmethod
    def website_grant(cls, text: str) -> PermissionRule:
        """``example.com``, ``*.example.com`` or ``*``, in the user's own browser."""
        name = text.strip()
        under = name.startswith("*.")
        host = "" if name == "*" else normalize_host(name.removeprefix("*.").removeprefix("www.")) or name
        rule = cls(USER_BROWSER, kind="website", host=host, host_match="any" if name == "*" else "subdomains" if under else "exact")
        rule.validate_grant()
        return rule

    def to_persistent(self) -> dict[str, object]:
        payload: dict[str, object] = {"kind": self.kind, "tool_name": self.tool_name}
        if self.kind in {"file", "directory"}:
            payload.update(
                root=self.root,
                pattern=self.pattern,
                operations=list(self.operations),
            )
        elif self.kind == "network":
            payload.update(
                scheme=self.scheme,
                host=self.host,
                port=self.port,
                methods=list(self.methods),
                path=self.path, path_match=self.path_match,
            )
            if self.is_host_rule:
                payload.update(host_match=self.host_match, allow_private=self.allow_private)
        elif self.kind == "command":
            payload.update(argv=list(self.argv), command_match=self.command_match, dialect=self.dialect, executable_target=self.executable_target, operations=list(self.operations))
        elif self.kind == "sandbox_network":
            payload.update(operations=list(self.operations))
        elif self.kind == "publication":
            payload.update(pattern=self.pattern, operations=list(self.operations))
        elif self.kind == "website":
            payload.update(host=self.host, host_match=self.host_match)
        elif self.kind == "tool" and self.operations:
            payload.update(operations=list(self.operations))
        elif self.kind == "shell":
            payload.update(pattern=self.subject_glob or self.pattern)
        if self.unresolved:
            payload["unresolved"] = True
            payload["legacy_text"] = self.legacy_text or self.tool_name
        payload.update(id=self.id, lifetime=self.lifetime, project_id=self.project_id, source=self.source, root_kind=self.root_kind,
                       recursive=self.recursive, exact=self.exact, cwd=self.cwd, sandbox_key=self.sandbox_key)
        if self.kind in {"shell", "command", "sandbox_network"}:
            payload["execution_mode"] = self.execution_mode
        return payload

    def resource_root(self, workspace: str) -> str:
        root = workspace if self.root_kind == "workspace" else self.root
        return path_module(root).normpath(path_module(root).join(root, self.pattern)) if self.kind == "directory" and self.pattern else root

    def display_target(self, workspace: str) -> str:
        if self.kind == "file":
            root = self.resource_root(workspace)
            return path_module(root).normpath(path_module(root).join(root, self.pattern))
        if self.kind == "directory":
            return self.resource_root(workspace)
        if self.is_host_rule:
            return self.host_text()
        if self.kind == "website":
            return self.host_text() if self.host else "*"
        if self.kind == "network":
            return (f"{self.scheme}://{self.host}:{self.port}" + (self.path if self.path_match == "exact" else "")) if self.host else f"{self.scheme}://*"
        if self.kind == "command":
            return shlex.join(self.argv)
        if self.kind == "sandbox_network":
            return "sandbox network"
        if self.kind in {"shell", "publication"}:
            return self.pattern
        return self.tool_name

    def describe(self) -> str:
        if self.kind == "command":
            scope = "any arguments" if self.command_match == "executable" else "argv prefix"
            boundary = "on the host without OS isolation" if self.execution_mode == "host" else "within the sandbox"
            return f"{shlex.join(self.argv)} ({scope}; includes scripts and subprocesses {boundary})"
        if self.is_host_rule:
            private = "; includes local and private addresses" if self.allow_private else ""
            return f"network {self.host_text()} (any method and path; Shell and web_fetch{private})"
        if self.kind == "network" and not self.unresolved:
            methods = ", ".join(self.methods) or "no methods"
            return (
                f"{self.tool_name} {methods} {self.scheme}://{self.host}:{self.port}{self.path if self.path_match == 'exact' else ''} "
                f"({self.path_match} scope and these methods only; userinfo is not part of the grant)"
            )
        if self.kind in {"file", "directory"} and not self.unresolved:
            operations = ", ".join(self.operations) or "the approved file operation"
            return (
                f"{self.tool_name} under {self.root or 'current workspace'} matching {self.pattern or '(directory tree)'} "
                f"for {operations} only"
            )
        if self.kind == "shell" and self.subject_glob:
            return f"{self.tool_name} one simple command matching {self.subject_glob}"
        if self.kind == "publication":
            what = "push any branch, never with force," if self.tool_name == GIT_PUSH else "open pull requests"
            return f"{what} to {self.pattern}"
        if self.kind == "website":
            return f"use {self.host_text() if self.host else 'every website'} in your own browser, signed in as you"
        if self.kind == "sandbox_network":
            return "sandbox commands may use the network; file isolation remains"
        if self.kind == "tool":
            if self.operations:
                return f"{self.tool_name} ({', '.join(self.operations)} only)"
            if mcp_name_prefix(self.tool_name):
                return f"{self.tool_name} (every tool whose name begins so)"
            return f"{self.tool_name} (explicit full-tool rule)"
        return self.legacy_text or self.tool_name

    def host_text(self) -> str:
        host = f"*.{self.host}" if self.host_match == "subdomains" else self.host
        return format_authority(host, self.port) if self.port else host

    def covers(self, executable: str, executable_target: str, arguments: tuple[str, ...], execution_mode: str) -> bool:
        """Program identity only: Shell cwd stays in scope and the sandbox still bounds it.

        The program is the file its path leads to, under the name it was called
        by: one shim serves many names. The folder it was found in does not
        count, since version managers give every terminal its own.
        """
        return (self.kind == "command" and execution_mode == self.execution_mode
                and executable_target == self.executable_target
                and PurePosixPath(executable).name == PurePosixPath(self.argv[0]).name
                and arguments[:len(self.argv) - 1] == self.argv[1:])

    def matches(
        self,
        tool_name: str,
        subject: str,
        *,
        effect: str = "allow",
        context: MatchContext | None = None,
    ) -> bool:
        if self.is_host_rule:
            return tool_name in HOST_RULE_TOOLS and _host_rule_matches(self, effect, context)
        if self.kind == "website":
            return context is not None and bool(context.site) and (not self.host or host_matches(self.host, self.host_match, context.site))
        if (not names_tool(self.tool_name, tool_name) and not (self.kind in {"file", "directory"} and self.tool_name == "*")
                and not (self.kind == "tool" and _mcp_name_matches(self.tool_name, tool_name, subject, effect))):
            return False
        if self.unresolved:
            # Ambiguous legacy allow must not grant anything. Ambiguous
            # deny/ask stays in force for this tool instead of being dropped.
            return effect != "allow"
        if self.kind == "sandbox_network":
            # Capability only: evaluate() checks this separately so a network
            # grant cannot become a full-tool allow for every command.
            return False
        if self.kind == "publication":
            return context is not None and bool(context.destination) and context.destination == self.pattern
        if self.kind == "tool":
            return not self.operations or (context is not None and set(context.operations) <= set(self.operations))
        if self.kind == "command":
            if context is None or command_dialect(context.cwd) != self.dialect:
                return False
            argv = direct_command_argv(subject, dialect=self.dialect)
            return argv is not None and self.covers(context.executable, context.executable_target, argv[1:], context.execution_mode)
        if self.kind == "shell":
            if self.exact:
                return subject == self.pattern and context is not None and context.cwd == self.cwd and (not self.sandbox_key or context.sandbox_key == self.sandbox_key)
            if self.execution_mode == "host" and (context is None or context.execution_mode != "host"):
                return False
            return shell_rule_matches(self.subject_glob, subject, effect=effect)
        if self.kind == "network":
            if effect != "allow" and self.scheme and not self.host:
                origin = parse_http_origin(context.url if context else subject)
                return origin is not None and origin[0] == self.scheme
            return _network_matches(self, subject, context)
        if self.kind in {"file", "directory"}:
            return _file_matches(self, subject, effect, context)
        if self.subject_glob is None:
            return True
        return effect != "allow"

    def certain(self, subject: str) -> bool:
        """Whether a restriction that matches ``subject`` does so beyond doubt, rather than because its text is unclear."""
        return self.kind != "shell" or self.exact or shell_rule_certain(self.subject_glob, subject)


def _validate_host_rule(host: object, port: object, host_match: object, methods: tuple, scheme: object) -> None:
    if (not isinstance(host, str) or normalize_host(host) != host or host_match not in {"exact", "subdomains"}
            or not isinstance(port, int) or isinstance(port, bool) or not 0 <= port <= 65535 or methods or scheme):
        raise ValueError("Network host rules require a normalized host, a port (0 = any) and no methods")
    if host_match == "subdomains" and "." not in host:
        raise ValueError("Subdomain rules require a registrable domain such as example.com")


def network_destination(context: MatchContext | None) -> tuple[str, int, bool] | None:
    """Host, port and private flag of the destination a call reaches."""
    if context is None:
        return None
    if context.network_host:
        return context.network_host, context.network_port, context.network_private
    origin = parse_http_origin(context.url) if context.url else None
    if origin is None:
        return None
    host = normalize_host(origin[1])
    if host is None:
        return None
    return host, origin[2], is_private_literal(host)


def _host_rule_matches(rule: PermissionRule, effect: str, context: MatchContext | None) -> bool:
    destination = network_destination(context)
    if destination is None:
        return False
    host, port, private = destination
    if not host_matches(rule.host, rule.host_match, host) or (rule.port and rule.port != port):
        return False
    # Local and private destinations need a rule that says so; deny and ask
    # bind them regardless.
    return effect != "allow" or rule.allow_private or not private


def _network_matches(rule: PermissionRule, subject: str, context: MatchContext | None) -> bool:
    if not rule.scheme or not rule.host or not rule.port:
        return False
    target = context.url if context is not None and context.url else subject
    origin = parse_http_origin(target)
    if origin is None:
        return False
    if origin != (rule.scheme, rule.host, rule.port):
        return False
    method = (context.method if context is not None and context.method else "GET").upper()
    if rule.path_match == "exact" and (urlsplit(target).path or "/") != rule.path:
        return False
    if rule.methods and method not in rule.methods:
        return False
    return True


def _as_written(name: str) -> str:
    return name


def _file_matches(rule: PermissionRule, subject: str, effect: str, context: MatchContext | None) -> bool:
    """Whether a file rule covers the call.

    macOS keeps one file for ``.env`` and ``.ENV``, so a rule that forbids or asks
    about either holds for both. What a rule allows stays what it says.
    """
    if _file_matches_spelled(rule, subject, effect, context, _as_written):
        return True
    return FOLDS_NAMES and effect != "allow" and _file_matches_spelled(rule, subject, effect, context, alike)


def _file_matches_spelled(
    rule: PermissionRule,
    subject: str,
    effect: str,
    context: MatchContext | None,
    spelled: Callable[[str], str],
) -> bool:
    files = [(spelled(path), operation) for path, operation in context.files] if context is not None else []
    if rule.kind == "directory":
        if context is None or not files:
            return False
        root = spelled(rule.resource_root(context.session_origin))
        matches = [
            (path_module(root).normcase(path) == path_module(root).normcase(root) or (relative_to_root(path, root) is not None and (rule.recursive or path_module(root).dirname(path) == root)))
            and (not rule.operations or operation in rule.operations)
            for path, operation in files
        ]
        return all(matches) if effect == "allow" else any(matches)
    pattern = spelled(rule.pattern or rule.subject_glob or "")
    if not pattern or ".." in PurePosixPath(pattern).parts:
        return effect != "allow"
    if "**" in pattern and (effect == "allow" or any("**" in part and part != "**" for part in PurePosixPath(pattern).parts)):
        # Allow stays bounded; a malformed recursive deny/ask stays closed.
        return effect != "allow"
    root = context.session_origin if context and rule.root_kind == "workspace" else rule.root
    if root:
        if context is None:
            return False
        root = spelled(root)
        matches = []
        for path, operation in files:
            relative = relative_to_root(path, root)
            matches.append(bool((not rule.operations or operation in rule.operations) and relative and (
                path_module(root).normcase(relative) == path_module(root).normcase(pattern) if rule.exact else component_match(pattern, relative)
            )))
        return bool(matches) and (all(matches) if effect == "allow" else any(matches))
    if effect == "allow":
        return False
    if context is not None and files and context.session_origin:
        for path, _operation in files:
            if pattern.startswith("/"):
                if path == pattern:
                    return True
                continue
            relative = relative_to_root(path, spelled(context.session_origin))
            if relative and component_match(pattern, relative):
                return True
        return False
    subject = spelled(subject)
    if pattern.startswith("/"):
        return subject == pattern
    relative = lexical_relative(subject)
    if relative and component_match(pattern, relative):
        return True
    if ".." in subject or subject.startswith(("/", "~")):
        return True
    return False


@dataclass
class PermissionSettings:
    """一份权限配置:模式 + allow/deny/ask 规则。

    三张表的关系:deny 最强(永远拒),ask 次之(强制询问,压过 allow 与各模式的自动放行),
    allow 最弱(自动放行)。ask 的用处是"在一片宽 allow 里挖个洞"。
    """

    mode: PermissionMode = "default"
    allow: list[PermissionRule] = field(default_factory=list)
    deny: list[PermissionRule] = field(default_factory=list)
    ask: list[PermissionRule] = field(default_factory=list)
    project_rules: list[PermissionRule] = field(default_factory=list)
    managed: bool = False
    revision: str = ""
    # Sandboxed read-only commands (read_only.py) run without a prompt.
    # Only the user file sets it; a project file cannot turn it back on.
    read_only_commands: bool = True

    @classmethod
    def from_dict(cls, data: dict) -> PermissionSettings:
        if not isinstance(data, dict) or data.get("version") != 2:
            raise ValueError("permissions require version 2")
        mode = data.get("mode", "default")
        if mode not in _VALID_MODES:
            raise ValueError(
                f"Unknown permission mode {mode!r}; choices: {', '.join(_VALID_MODES)}"
            )
        perms = data.get("permissions", {})
        if not isinstance(perms, dict):
            raise TypeError("permissions must be an object")
        if "additionalDirectories" in perms:
            raise ValueError("Use bounded directory authorization records instead of additionalDirectories")
        if not isinstance(perms, dict) or any(not isinstance(perms.get(key, []), list) for key in ("allow", "deny", "ask")):
            raise ValueError("permission allow/deny/ask must be arrays")
        read_only_commands = data.get("readOnlyCommands", True)
        if not isinstance(read_only_commands, bool):
            raise TypeError("readOnlyCommands must be true or false")
        return cls(
            mode=mode,
            read_only_commands=read_only_commands,
            revision=str(data.get("revision", "")),
            allow=[_load_rule(item, "allow") for item in perms.get("allow", [])],
            deny=[_load_rule(item, "deny") for item in perms.get("deny", [])],
            ask=[_load_rule(item, "ask") for item in perms.get("ask", [])],

        )


def _load_rule(item: object, effect: str) -> PermissionRule:
    if isinstance(item, str):
        rule = PermissionRule.parse(item, effect=effect)
    elif isinstance(item, dict):
        rule = PermissionRule.from_mapping(item)
    else:
        raise TypeError("permission rule must be a string or an object")
    if rule.unresolved:
        raise ValueError("Ambiguous permission syntax is unsupported; use a bounded resource record")
    if effect == "allow" and rule.kind in {"file", "directory"} and "**" in rule.pattern:
        raise ValueError("`**` is only supported in deny and ask rules; grant a directory instead")
    if effect == "allow" and rule.tool_name == SHELL:
        if rule.kind == "command":
            pass
        elif rule.kind == "shell":
            if not rule.exact or rule.lifetime != "session" or not rule.sandbox_key:
                raise ValueError(
                    "Shell grants require an exact session command, cwd and sandbox capability"
                )
        elif rule.kind == "sandbox_network":
            rule.validate_grant()
        else:
            raise ValueError(
                "shell allow rules must be command grants, exact session shell grants, or sandbox network grants"
            )
    return rule


@dataclass(frozen=True)
class PermissionConfiguration:
    """Immutable policy input; mutable settings exist only at the decoding boundary."""
    mode: PermissionMode
    allow: tuple[PermissionRule, ...]
    deny: tuple[PermissionRule, ...]
    ask: tuple[PermissionRule, ...]
    project_rules: tuple[PermissionRule, ...]
    revision: str
    read_only_commands: bool = True
    # The part of ``allow`` that a script wrote down for this run; see ``_restrictions``.
    run_allow: tuple[PermissionRule, ...] = ()

    def __post_init__(self) -> None:
        for name in ("allow", "deny", "ask", "project_rules", "run_allow"):
            rules = tuple(getattr(self, name))
            for rule in rules:
                if not isinstance(rule, PermissionRule):
                    raise TypeError("Policy input requires permission rule values")
                rule.validate_value()
            object.__setattr__(self, name, rules)

    @classmethod
    def from_settings(cls, settings: PermissionSettings, run_allow: tuple[PermissionRule, ...] = ()) -> PermissionConfiguration:
        return cls(settings.mode, tuple(settings.allow), tuple(settings.deny), tuple(settings.ask), tuple(settings.project_rules),
                   settings.revision, settings.read_only_commands, run_allow)
