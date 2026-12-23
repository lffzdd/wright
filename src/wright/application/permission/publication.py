"""One approved push or pull request, bound to its grant."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from ...domain.gateway.publisher import Publisher
from ...domain.model.publication import PublicationError
from ...domain.policy.permission.scope import AccessScope
from ...domain.policy.permission.types import InvocationGrant


def publication_roots(scope: AccessScope) -> tuple[Path, ...]:
    """Where the repository may be. A worktree session keeps its Git data in the project."""
    roots = (*scope.roots, *((scope.project_root,) if scope.project_root is not None else ()))
    return tuple(Path(root) for root in roots)


class AuthorizedPublication:
    """Sends what the grant names, once."""

    def __init__(self, publisher: Publisher, grant: InvocationGrant, scope: AccessScope,
                 validator: Callable[[], None] | None = None) -> None:
        self._publisher = publisher
        self._grant = grant
        self._scope = scope
        self._validator = validator
        self._used = False

    def publish(self, cancelled: Callable[[], bool]) -> dict[str, Any]:
        publication = self._grant.publication
        if publication is None or "publish" not in self._grant.operations or self._used:
            raise PublicationError("This approval does not cover a push or pull request")
        self._used = True
        if self._validator is not None:
            self._validator()
        return self._publisher.publish(
            publication, cwd=Path(self._grant.cwd.value), roots=publication_roots(self._scope), cancelled=cancelled,
        )


__all__ = ["AuthorizedPublication", "publication_roots"]
