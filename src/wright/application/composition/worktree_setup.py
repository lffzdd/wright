"""What makes a new worktree ready to work in: the files it gets and the commands that run first.

The commands are in ``.wright/worktrees.json``, or in the file of the same
format that Cursor reads. A repository brings them along and they run as the
user, outside the sandbox, so they wait for an answer. It is asked again when
they change.
"""

from __future__ import annotations

import hashlib
import json
import shlex
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ...core.json_file import replace_text
from ...core.paths import worktree_setup_paths, worktree_setup_trust_path
from ...infrastructure.config.project_answers import ProjectAnswers
from ...infrastructure.workspace.worktree_files import (
    include_patterns,
    included_files,
    write_patterns,
)

_NAME = "setup"
_KEY = "setup-worktree"
_FILES_SHOWN = 20


class WorktreeSetup:
    def __init__(self, project_root: Path) -> None:
        self.project_root = project_root.expanduser().resolve()
        self._answers = ProjectAnswers(worktree_setup_trust_path(), self.project_root)
        self.file = ""
        self.commands: list[str] = []
        self.problem = ""
        script = ""
        for path in worktree_setup_paths(self.project_root):
            if not path.is_file():
                continue
            self.file = path.relative_to(self.project_root).as_posix()
            try:
                self.commands, script = _read(path)
            except (OSError, ValueError) as exc:
                self.problem = str(exc)
            break
        self._fingerprint = hashlib.sha256(json.dumps([self.commands, script]).encode()).hexdigest()

    @property
    def status(self) -> str:
        """``none``, ``approved``, ``rejected`` or ``unasked``."""
        if not self.commands:
            return "none"
        answer = self._answers.answer(_NAME, self._fingerprint)
        return "unasked" if answer is None else "approved" if answer else "rejected"

    @property
    def command(self) -> str:
        """All of them as one, which stops at the first that fails."""
        if sys.platform == "win32":
            return "; if (-not $?) { exit 1 }; ".join(self.commands)
        # A comment or a closing "&" would take what follows with it, so such a command gets lines of its own.
        apart = any("#" in line or line.endswith(("&", ";", "\\")) for line in self.commands)
        return " && ".join(f"{{ {line}\n}}" if apart else line for line in self.commands)

    def decide(self, approved: bool) -> None:
        if not self.commands:
            raise ValueError("This project has no commands for new worktrees")
        self._answers.decide(_NAME, self._fingerprint, approved)

    def save(self, commands: Sequence[str], patterns: Sequence[str]) -> WorktreeSetup:
        """Write what the user typed, which is their answer too."""
        wanted = [line.strip() for line in commands if line.strip()]
        if wanted != self.commands or self.problem:
            path = worktree_setup_paths(self.project_root)[0]
            path.parent.mkdir(parents=True, exist_ok=True)
            replace_text(path, json.dumps(_with(path, wanted), ensure_ascii=False, indent=2) + "\n", mode=0o644)
        write_patterns(self.project_root, [line.strip() for line in patterns if line.strip()])
        saved = WorktreeSetup(self.project_root)
        if saved.commands:
            saved.decide(True)
        return saved

    def view(self) -> dict[str, Any]:
        files = included_files(self.project_root)
        return {
            "status": self.status, "file": self.file, "commands": list(self.commands), "problem": self.problem,
            "patterns": include_patterns(self.project_root),
            "files": files[:_FILES_SHOWN], "files_total": len(files),
        }


def _own_key() -> str:
    return f"{_KEY}-windows" if sys.platform == "win32" else f"{_KEY}-unix"


def _with(path: Path, commands: list[str]) -> dict[str, Any]:
    """The file with other commands for this system; what it says about others stays."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    kept = data if isinstance(data, dict) else {}
    return {**kept, _own_key() if _own_key() in kept else _KEY: commands}


def _read(path: Path) -> tuple[list[str], str]:
    """The commands for this system, and the contents of the script they run if the file names one."""
    data = json.loads(path.read_text(encoding="utf-8"))
    value = data.get(_own_key(), data.get(_KEY)) if isinstance(data, dict) else data
    if value is None:
        return [], ""
    if isinstance(value, str) and value.strip():
        script = path.parent / value
        run = f"& '{str(script).replace(chr(39), chr(39) * 2)}'" if sys.platform == "win32" else f"bash {shlex.quote(str(script))}"
        return [run], script.read_text(encoding="utf-8")
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{_KEY} in {path.name} must be a list of commands or the path of a script")
    return [item.strip() for item in value if item.strip()], ""


__all__ = ["WorktreeSetup"]
