"""Hooks that a repository brings along, and the user's answer to them.

They run programs of the repository's choice outside the sandbox, so opening a
project does not run them. One answer covers all of them: they are often
written to work together. It is asked again when the repository changes them.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ...common.errors import error_display
from ...core.paths import hook_trust_path, project_hook_paths
from ...domain.model.claude_hooks import read_claude_hooks
from ...domain.model.lifecycle import LifecycleConfigError
from ...domain.model.mcp import mask_mcp_args
from ...infrastructure.config.project_answers import ProjectAnswers
from .hook_config import HookEntry, claude_entry, read_hook_config

_NAME = "hooks"


class ProjectHooks:
    def __init__(self, workspace: Path, project_root: Path, *, trust_all: bool = False, chosen: Path | None = None) -> None:
        """``chosen`` is the hooks file the user named, which runs without a question."""
        # A worktree has its own copy of the files; the answer is the project's.
        self._answers = ProjectAnswers(hook_trust_path(), project_root)
        self._trust_all = trust_all
        self.entries: list[HookEntry] = []
        # Files that cannot be read and hooks that Wright cannot run. The repository is not the
        # user's to repair, so these are told and the rest runs.
        self.problems: list[dict[str, Any]] = []
        self.files: list[str] = []
        blocks: dict[str, Any] = {}
        off = False
        own, *claude = project_hook_paths(workspace)
        for path in (own, *claude):
            if not path.is_file() or path.resolve() == chosen:
                continue
            name = path.relative_to(workspace.expanduser().resolve()).as_posix()
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if path == own:
                    found = read_hook_config(path)
                else:
                    if not isinstance(raw, dict) or not raw.get("hooks"):
                        off = off or (isinstance(raw, dict) and raw.get("disableAllHooks") is True)
                        continue
                    off = off or raw.get("disableAllHooks") is True
                    hooks, left_out = read_claude_hooks(raw["hooks"])
                    found = [claude_entry(hook, index) for index, hook in enumerate(hooks)]
                    self.problems += [{"file": name, "text": text} for text in left_out]
            except LifecycleConfigError as exc:
                code, params = error_display(exc)
                self.problems.append({"file": name, "text": str(exc), "code": code, "params": params})
                continue
            except (OSError, ValueError) as exc:
                self.problems.append({"file": name, "text": str(exc)})
                continue
            if found:
                self.files.append(name)
                blocks[name] = raw["hooks"]
                self.entries += found
        if off:
            self.entries, self.files, self.problems, blocks = [], [], [], {}
        # What the files say, not how this version reads it, so an update of Wright asks nothing again.
        self._fingerprint = hashlib.sha256(json.dumps(blocks, sort_keys=True).encode()).hexdigest()
        # Set by the session that runs them.
        self.switch: Callable[[bool], None] | None = None

    @property
    def status(self) -> str:
        """``none``, ``approved``, ``rejected`` or ``unasked``."""
        if not self.entries:
            return "none"
        answer = self._answers.answer(_NAME, self._fingerprint)
        if answer is None:
            return "approved" if self._trust_all else "unasked"
        return "approved" if answer else "rejected"

    def decide(self, approved: bool) -> None:
        """Remember the answer for the hooks as they were read here. An open session follows it at once."""
        if not self.entries:
            raise ValueError("This project brings no hooks along")
        self._answers.decide(_NAME, self._fingerprint, approved)
        if self.switch is not None:
            self.switch(approved)

    def view(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "files": list(self.files),
            "hooks": [
                {
                    "event": entry.event, "matcher": entry.matcher,
                    "command": " ".join(mask_mcp_args(entry.command)),
                }
                for entry in self.entries
            ],
            "problems": list(self.problems),
        }


__all__ = ["ProjectHooks"]
