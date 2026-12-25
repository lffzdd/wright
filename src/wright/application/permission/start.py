"""What the command line allows and refuses in the sessions a process opens."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...domain.model.session.authorization import SessionAuthorization
from ...domain.policy.permission.settings import PermissionRule


@dataclass(frozen=True)
class StartPermissions:
    """A mode, rules and folders for as long as this process runs a session.

    Rules and folders lie over a session without being saved in it, so not even
    a crash leaves them there. The mode of an interactive session becomes the
    session's own, which people can change afterwards; with ``for_run_only`` it
    lies over the session as the rules do.
    """

    mode: str | None = None
    allow: tuple[PermissionRule, ...] = ()
    deny: tuple[PermissionRule, ...] = ()
    # The options as they were written, to name them when they cannot be used.
    options: tuple[str, ...] = ()
    for_run_only: bool = False

    @property
    def own_mode(self) -> str | None:
        """The mode a session is to take as its own."""
        return None if self.for_run_only else self.mode

    def lay_over(self, session: Any) -> None:
        mode = self.mode if self.for_run_only else None
        if not (mode or self.allow or self.deny):
            return
        session.authorization.bind_parent(SessionAuthorization(
            f"{session.session_id}-once", permission_mode=mode, overlay=True, run_allow=self.allow, run_deny=self.deny,
        ))


def folder_rules(folders: Iterable[Path]) -> tuple[PermissionRule, ...]:
    """Folders outside the project that file tools and commands may use like the project."""
    return tuple(
        PermissionRule("*", kind="directory", root=str(folder), operations=("file_read", "file_write"), recursive=True, lifetime="run")
        for folder in folders
    )


__all__ = ["StartPermissions", "folder_rules"]
