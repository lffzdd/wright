"""What the terminals need around their input line."""

from __future__ import annotations

from pathlib import Path

from ...core.paths import prompt_history_path
from ...domain.gateway.prompt_history import PromptHistory
from ...infrastructure.persistence.prompt_history import PromptHistoryFile
from ...infrastructure.runtime.clipboard import copy_text
from ...infrastructure.runtime.editor import edit_text

__all__ = ["copy_text", "edit_text", "prompt_history"]


def prompt_history(project_root: Path) -> PromptHistory:
    return PromptHistoryFile(prompt_history_path(project_root))
