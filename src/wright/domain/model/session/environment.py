"""Where a session's files are executed, independent of workspace discovery."""

from __future__ import annotations

from typing import Literal

# ``copy`` is a copy of the project that is thrown away with the conversation, for test questions only.
ExecutionEnvironment = Literal["local", "worktree", "copy"]
