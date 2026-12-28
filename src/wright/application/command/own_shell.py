"""Run a command as the person: their shell and account, no approval and no sandbox.

Only for what they typed or allowed themselves, never for what a model wrote.
"""

from __future__ import annotations

from typing import Any


class OwnShell:
    """What ``CommandExecution`` needs of an execution, without a grant: the person needs none."""

    grant = None

    def __init__(self, backend: Any, session: Any) -> None:
        self._backend = backend
        self._session = session
        # In a worktree, where the files that Git does not track are. Cursor gives its commands the first name.
        main = str(session.project_root) if session.environment == "worktree" else ""
        self._environment = {"ROOT_WORKTREE_PATH": main, "WRIGHT_PROJECT_ROOT": main} if main else {}

    def cwd(self):
        return self._backend.resolve_path(str(self._session.get_cwd()))

    def display_path(self, path) -> str:
        return self._backend.display_path(path)

    def start_shell(self, command: str, **_options):
        return self._backend.start_own_shell(command, cwd=self.cwd(), environment=self._environment)


__all__ = ["OwnShell"]
