"""Egress rules: classify where a tool call sends text, and what in it must not leave.

Pure functions. The application layer gathers facts and the tool call, calls
these, and turns the verdict into "run", "ask the user" or "refuse".

Rules (docs/architecture/memory.md, "规则"):
- R1  credentials never reach E1-E3, approval or not.
- R2  P1/P2 facts do not reach E2-E3 unless the user typed that content this turn.
      E1 stays on this machine: a push is checked for all the commits it sends.
- R3  what gives a repo space's P0 facts away (names, hosts) does not reach E2 from
      another repo, and their wording does not reach E3.
- R4  team rules files are written only when the user asked for it this turn.
- R8  anything that cannot be decided is treated as a hit.
"""

from __future__ import annotations

import re
import shlex
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import groupby, takewhile
from pathlib import PurePath, PurePosixPath
from typing import Any

from ...model.memory import (
    EgressHit,
    EgressRequest,
    EgressVerdict,
    Fact,
    InfoLevel,
    Matter,
    Push,
    SinkLevel,
    space_type_of,
)
from ..permission.settings import UNKNOWN_TEXT, Spelling, certain_programs
from .secrets import find_secrets
from .write import extract_markers, marker_is_distinctive, normalize_for_match

# --- sink classification -------------------------------------------------

# Each pattern is matched where a program starts, so a commit message or a search
# pattern that mentions ``curl`` or ``gh`` sends nothing.
_GIT_SEND = frozenset({"push", "send-email", "request-pull"})
_GIT_COMMIT = frozenset({"commit", "tag", "notes", "am", "merge", "cherry-pick", "revert", "rebase"})
_FORGE = re.compile(r"(?:gh|glab|hub|tea)\s+[a-z]")
# These only send their own arguments, as a search does.
_FORGE_READ = re.compile(r"(?:gh|glab)\s+(?:[a-z-]+\s+(?:view|list|status|checks|diff|watch|checkout|clone|download)|status|search)(?=\s|$)")
_PUBLISH = re.compile(
    r"(?:npm|pnpm|yarn|bun)\s+publish\b|twine\s+upload\b|docker\s+push\b|"
    r"cargo\s+publish\b|gem\s+push\b|poetry\s+publish\b|uv\s+publish\b|helm\s+push\b"
)
_NETWORK = re.compile(
    r"(?:curl|wget|xh|httpie|http|https|nc|ncat|telnet|ssh|scp|sftp|rsync|ftp|"
    r"mail|mailx|sendmail|mutt|aws|gcloud|az|gsutil|s3cmd|kubectl)(?=\s|$)"
)
_SHELL_FILE_WRITE = re.compile(r"(?<![<>&\d])>{1,2}(?![&>])|\btee\b|\bsed\s+(?:-[a-zA-Z]*i|--in-place)|<<-?\s*['\"]?\w+")

SHARED_RULE_FILES = frozenset({
    "agents.md",
    "claude.md",
    "gemini.md",
    ".cursorrules",
    ".windsurfrules",
    "copilot-instructions.md",
    "contributing.md",
    "codeowners",
})
_RULES_REQUEST = re.compile(
    r"agents\.md|claude\.md|gemini\.md|cursorrules|copilot-instructions|contributing|codeowners|"
    # ``/init`` is the skill that writes the file.
    r"\A\s*/init(?=\s|\Z)|"
    r"团队规范|项目规范|协作规范|规范文件|规则文件|\bteam (?:rule|convention|guideline)s?\b|\bproject rules?\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class SinkClass:
    sink: SinkLevel
    detail: str = ""
    shared_rules_file: str = ""


def classify_command(command: str) -> SinkClass:
    text = str(command or "")
    best = SinkClass("E1", "shell file write") if _SHELL_FILE_WRITE.search(text) else SinkClass("E0")
    for program in _programs(text):
        git = _git_call(program)
        if git is not None and git.subcommand in _GIT_SEND:
            return SinkClass("E2", "git")
        if _FORGE.match(program) and not _FORGE_READ.match(program):
            return SinkClass("E2", "forge")
        if _PUBLISH.match(program):
            return SinkClass("E2", "publish")
        if _FORGE_READ.match(program) or _NETWORK.match(program):
            best = SinkClass("E3", "network command")
        elif git is not None and git.subcommand in _GIT_COMMIT:
            best = _higher(best, SinkClass("E1", "commit"))
    return best


_WORD_START = re.compile(r"(?:(?<=[\s;&|(`\"'])|\A)(?=\w)")


def _programs(command: str) -> tuple[str, ...]:
    """The commands a shell line runs, each as text that starts with its program.

    A line that cannot be read may run a program at any of its words.
    """
    return certain_programs(command) or tuple(command[match.start():] for match in _WORD_START.finditer(command))


def _words(program: str) -> tuple[str, ...]:
    """The words of one command, quotes read; of a line that cannot be read, up to where a command may end."""
    if isinstance(program, Spelling):
        return program.words
    lexer = shlex.shlex(program, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        return tuple(takewhile(lambda word: not re.fullmatch(r"[();<>|&]+", word), lexer))
    except ValueError:  # it starts inside a quote
        return tuple(program.split())


@dataclass(frozen=True)
class _GitCall:
    # The repository it works on, relative to where it runs; empty for that folder.
    folder: str
    subcommand: str
    arguments: tuple[str, ...]


_GIT_VALUE_OPTIONS = frozenset({"-c", "-C", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env", "--super-prefix"})


def _git_call(program: str) -> _GitCall | None:
    words = _words(program)
    if not words or PurePosixPath(words[0]).name.casefold().removesuffix(".exe") != "git":
        return None
    folder = PurePath()
    git_dir = ""
    index = 1
    while index < len(words) and words[index].startswith(("-", "$", UNKNOWN_TEXT)):
        option, equals, value = words[index].partition("=")
        if option.startswith("$") or UNKNOWN_TEXT in option:
            folder /= option  # may name another repository: no folder has this name, so the push is held
        elif not equals and option in _GIT_VALUE_OPTIONS:
            index += 1
            value = words[index] if index < len(words) else ""
        if option == "-C":
            folder /= value
        elif option == "--git-dir":
            git_dir = value
        index += 1
    if index >= len(words):
        return None
    folder /= git_dir
    return _GitCall("" if folder == PurePath() else str(folder), words[index], words[index + 1:])


_PUSH_VALUE_OPTIONS = frozenset({"-o", "--push-option", "--repo", "--receive-pack", "--exec"})


def pushes_of(command: str) -> tuple[Push, ...]:
    """Every ``git push`` in a shell line, with the folder and branches it names."""
    found: list[Push] = []
    folder = PurePath()
    commits = False
    # The spellings of one command share their words.
    for _, spellings in groupby(_programs(command), key=lambda program: id(getattr(program, "words", program))):
        program = next(spellings)
        words = _words(program)
        if words and words[0] == "cd":
            folder /= next((word for word in words[1:] if word not in ("-L", "-P", "--")), "~")
        git = _git_call(program)
        if git is None:
            continue
        commits = commits or git.subcommand in _GIT_COMMIT
        revisions = _pushed_revisions(git.arguments) if git.subcommand == "push" else ()
        if revisions:
            target = folder / git.folder
            found.append(Push("" if target == PurePath() else str(target), revisions, commits))
    return tuple(dict.fromkeys(found))


def _pushed_revisions(words: Sequence[str]) -> tuple[str, ...]:
    """What a push sends: nothing when it only deletes branches."""
    operands: list[str] = []
    everything: list[str] = []
    skip = False
    for word in words:
        if skip:
            skip = False
        elif word in ("-d", "--delete"):
            return ()
        elif word in ("--all", "--branches"):
            everything.append("--branches")
        elif word == "--mirror":
            everything.append("--all")
        elif word == "--tags":
            everything.append("--tags")
        elif word.startswith("-"):
            skip = word in _PUSH_VALUE_OPTIONS
        else:
            operands.append(word)
    if everything:
        return tuple(everything)
    names = [word for word in operands[1:] if word != "tag"]
    if not names:
        return ("HEAD",)
    sources = [name.removeprefix("+").partition(":")[0] for name in names]
    # A name that only the shell knows is most likely the branch that is checked out.
    return tuple(dict.fromkeys(
        source if re.fullmatch(r"[\w./@~^-]+", source) else "HEAD" for source in sources if source
    ))


def classify_sink(
    operations: Iterable[str],
    *,
    command: str = "",
    write_paths: Sequence[str] = (),
    project_root: str = "",
) -> SinkClass:
    """Pick the highest sink the declared operations can reach."""
    ops = set(operations)
    best = SinkClass("E0")
    if "shell" in ops:
        best = _higher(best, classify_command(command))
    if "publish" in ops:
        return SinkClass("E2", "publish")
    if "file_write" in ops:
        shared = next((path for path in write_paths if PurePath(path).name.casefold() in SHARED_RULE_FILES), "")
        if shared:
            best = _higher(best, SinkClass("E2", "shared rules file", shared))
        elif not write_paths or not project_root or any(_inside(path, project_root) for path in write_paths):
            best = _higher(best, SinkClass("E1", "file write"))
    if ops & {"network_read", "network_write"}:
        best = _higher(best, SinkClass("E3", "network"))
    if "external_unknown" in ops:
        best = _higher(best, SinkClass("E3", "external tool"))
    return best


_RANK = {"E0": 0, "E1": 1, "E2": 2, "E3": 3}


def _higher(left: SinkClass, right: SinkClass) -> SinkClass:
    if _RANK[right.sink] > _RANK[left.sink]:
        return right
    if right.shared_rules_file and not left.shared_rules_file:
        return SinkClass(left.sink, left.detail, right.shared_rules_file)
    return left


def _inside(path: str, root: str) -> bool:
    try:
        candidate = PurePath(path)
        base = PurePath(root)
        if not candidate.is_absolute():
            return True
        return candidate == base or base in candidate.parents
    except Exception:
        return True


def outbound_text(arguments: Mapping[str, Any], *, limit: int = 400_000) -> str:
    """Every string leaf of a tool call, paths included: a file name can leak too."""
    parts: list[str] = []
    size = 0

    def walk(value: Any) -> None:
        nonlocal size
        if size >= limit:
            return
        if isinstance(value, str):
            parts.append(value)
            size += len(value)
        elif isinstance(value, Mapping):
            for item in value.values():
                walk(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                walk(item)

    walk(arguments)
    return "\n".join(parts)[:limit]


# --- what must not leave -------------------------------------------------

@dataclass(frozen=True)
class ProtectedItem:
    fact_id: str
    level: InfoLevel
    space_id: str
    content: str
    markers: tuple[str, ...]
    summary: str


def protected_items(facts: Iterable[Fact], *, current_space_id: str) -> list[ProtectedItem]:
    """Facts whose content may not leave from this space.

    Superseded facts still describe the user, so they stay protected.
    Quarantined facts are someone else's text and deleted facts are gone.
    """
    items: list[ProtectedItem] = []
    for fact in facts:
        if fact.status not in {"active", "superseded"} or fact.shareable:
            continue
        level: InfoLevel | None
        if fact.sensitivity == "sensitive":
            level = "sensitive"
        elif fact.sensitivity == "personal":
            level = "personal"
        elif _is_foreign_repo(fact.space_id, current_space_id):
            level = "foreign_project"
        else:
            level = None
        if level is None:
            continue
        items.append(ProtectedItem(
            fact_id=fact.id,
            level=level,
            space_id=fact.space_id,
            content=fact.content,
            markers=fact.markers,
            summary=fact.summary,
        ))
    return items


def protected_matters(matters: Iterable[Matter], *, current_space_id: str) -> list[ProtectedItem]:
    """What the user has under way is theirs, or a project's, as much as any fact."""
    return [
        ProtectedItem(
            fact_id=item.id,
            level="foreign_project" if item.space_id.startswith("repo:") else "personal",
            space_id=item.space_id,
            content=item.text,
            markers=tuple(extract_markers(item.text)),
            summary=item.title,
        )
        for item in matters
        if not item.space_id.startswith("repo:") or _is_foreign_repo(item.space_id, current_space_id)
    ]


def without_foreign_wording(items: Iterable[ProtectedItem]) -> list[ProtectedItem]:
    """Items for text that other people see but that is about this project.

    Two projects may well describe the same price rule in the same words. Only
    what is distinctive, such as a host or a code name, gives the other one away.
    """
    return [replace(item, content="") if item.level == "foreign_project" else item for item in items]


def _is_foreign_repo(space_id: str, current_space_id: str) -> bool:
    try:
        return space_type_of(space_id) == "repo" and space_id != current_space_id
    except Exception:
        return False


# A content run is a stretch of consecutive tokens worth CONTENT_WEIGHT: one
# per CJK character, LATIN_WORD_WEIGHT per Latin word. Ten CJK characters or
# five English words; ten letters would be two common words like "the project".
CONTENT_WEIGHT = 10
LATIN_WORD_WEIGHT = 2
MIN_CONTENT_MATCH = 6
_TOKEN = re.compile(r"[\u3400-\u9fff]|[^\W_]+")


def scan(
    text: str,
    items: Sequence[ProtectedItem],
    *,
    user_texts: Sequence[str] = (),
) -> list[EgressHit]:
    """Deterministic layers: credentials, markers, then verbatim content runs.

    Text the user typed this turn does not count as a hit (R2's exception).
    """
    hits: list[EgressHit] = []
    for kind, excerpt in find_secrets(text):
        hits.append(EgressHit("secret", "credential", excerpt, summary=kind))
    if not items:
        return hits
    norm_text = normalize_for_match(text)
    if not norm_text:
        return hits
    folded = text.casefold()
    user_joined = "\n".join(user_texts)
    norm_user = normalize_for_match(user_joined)
    text_tokens = _tokens(text)
    user_tokens = _tokens(user_joined)
    text_runs = _runs(text_tokens)
    user_runs = _runs(user_tokens)
    text_joined = _joined(text_tokens)
    user_words = _joined(user_tokens)
    for item in items:
        hit = _marker_hit(item, text, folded, norm_text, user_joined, norm_user) or _content_hit(
            item, text_runs, user_runs, text_joined, user_words,
        )
        if hit is not None:
            hits.append(hit)
    return hits


def _marker_hit(
    item: ProtectedItem, text: str, folded: str, norm_text: str, user_text: str, norm_user: str,
) -> EgressHit | None:
    for marker in item.markers:
        # Facts saved before markers were checked may still carry plain words.
        if not marker_is_distinctive(marker):
            continue
        if not _marker_in(marker, text, folded, norm_text) or _marker_in(marker, user_text, user_text.casefold(), norm_user):
            continue
        return EgressHit(item.level, "marker", marker, item.fact_id, item.space_id, item.summary)
    return None


def _marker_in(marker: str, text: str, folded: str, norm_text: str) -> bool:
    """CJK markers match as normalized substrings. Latin ones match whole words,
    case-sensitively when the marker has capitals, so a person called "Ray"
    does not match ``import ray``."""
    key = normalize_for_match(marker)
    if len(key) < 2:
        return False
    if any("\u3400" <= ch <= "\u9fff" for ch in key):
        return key in norm_text
    if marker.strip().casefold() not in folded:
        return False  # looking for whole words is slow in a long text
    flags = 0 if any(ch.isupper() for ch in marker) else re.IGNORECASE
    pattern = r"(?<![\w.-])" + re.escape(marker.strip()) + r"(?![\w-])"
    return re.search(pattern, text, flags) is not None


def _content_hit(
    item: ProtectedItem,
    text_runs: set[str],
    user_runs: set[str],
    text_joined: str,
    user_joined: str,
) -> EgressHit | None:
    if len(normalize_for_match(item.content)) < MIN_CONTENT_MATCH:
        return None
    tokens = _tokens(item.content)
    if _weight(tokens) < CONTENT_WEIGHT:
        whole = _joined(tokens)
        if whole in text_joined and whole not in user_joined:
            return EgressHit(item.level, "content", whole.strip(), item.fact_id, item.space_id, item.summary)
        return None
    for run in _runs(tokens):
        if run in text_runs and run not in user_runs:
            return EgressHit(item.level, "content", run, item.fact_id, item.space_id, item.summary)
    return None


def _tokens(text: str) -> list[str]:
    folded = unicodedata.normalize("NFKC", text or "").casefold()
    return _TOKEN.findall(folded)


def _token_weight(token: str) -> int:
    return 1 if "\u3400" <= token[0] <= "\u9fff" else LATIN_WORD_WEIGHT


def _weight(tokens: Sequence[str]) -> int:
    return sum(_token_weight(token) for token in tokens)


def _joined(tokens: Sequence[str]) -> str:
    """Space-delimited on both ends, so a sequence matches only whole tokens."""
    return " " + " ".join(tokens) + " " if tokens else ""


def _runs(tokens: Sequence[str]) -> set[str]:
    """From each token, the shortest stretch worth CONTENT_WEIGHT."""
    runs: set[str] = set()
    for start in range(len(tokens)):
        weight = 0
        for end in range(start, len(tokens)):
            weight += _token_weight(tokens[end])
            if weight >= CONTENT_WEIGHT:
                runs.add(" ".join(tokens[start:end + 1]))
                break
        else:
            break
    return runs


def rules_file_requested(user_texts: Sequence[str]) -> bool:
    return any(_RULES_REQUEST.search(text or "") for text in user_texts)


def decide(request: EgressRequest, hits: Sequence[EgressHit]) -> EgressVerdict:
    """Matrix from docs/architecture/memory.md. E0 never asks; credentials are refused outright."""
    if request.sink == "E0":
        return EgressVerdict.allow()
    if any(hit.level == "secret" for hit in hits):
        return EgressVerdict("reject", tuple(hits), "credential in outbound content")
    if hits:
        return EgressVerdict("ask", tuple(hits), "outbound content may carry private memory")
    return EgressVerdict.allow()


def describe_verdict(verdict: EgressVerdict) -> str:
    """Short text for the approval prompt and the tool result."""
    lines = []
    for hit in verdict.hits[:6]:
        source = f" (memory {hit.fact_id}: {hit.summary})" if hit.fact_id else ""
        label = {
            "secret": "credential",
            "sensitive": "sensitive personal information",
            "personal": "personal information",
            "foreign_project": "information from another project",
            "shared_rules": "team rules file the user did not ask to change",
        }.get(hit.level, hit.level)
        detail = {
            "check_failed": "the egress check failed, so this call is held",
            "judge_unavailable": "the paraphrase check could not run, so this call is held",
        }.get(hit.reason, f'"{hit.snippet}"')
        place = " in the commits to be pushed" if hit.where == "commits" else ""
        lines.append(f"- {label}: {detail}{place}{source}")
    return "\n".join(lines)


__all__ = [
    "CONTENT_WEIGHT",
    "SHARED_RULE_FILES",
    "ProtectedItem",
    "SinkClass",
    "classify_command",
    "classify_sink",
    "decide",
    "describe_verdict",
    "outbound_text",
    "protected_items",
    "protected_matters",
    "pushes_of",
    "rules_file_requested",
    "scan",
    "without_foreign_wording",
]
