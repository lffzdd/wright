"""Give a conversation the reviewer that answers for the user in ``auto`` mode."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from ...core.git import remote_addresses
from ...core.logger import get_logger
from ...domain.gateway.llm_gateway import ILLMProvider
from ...domain.model.session import Session
from ...infrastructure.storage.project_instructions import (
    read_repository_instructions,
    read_user_instructions,
)
from ..models.selection import client_for_model
from ..permission.review import AutoReviewer, ReviewContext, ReviewPolicy
from .settings import load_settings, model_directory

logger = get_logger(__name__)


def auto_reviewer(
    session: Callable[[], Session], llm: ILLMProvider, *, project_root: Path, scheduled: bool = False,
    notify: Callable[..., None] | None = None,
) -> AutoReviewer:
    """``llm`` is the model the agent uses; the reviewer follows it when the user picks another."""

    def context() -> ReviewContext:
        owner = session()
        workspace = Path(owner.workspace_dir)
        return ReviewContext(
            owner,
            scheduled=scheduled,
            user_instructions=read_user_instructions(),
            project_rules=read_repository_instructions(workspace),
            remotes=remote_addresses(workspace),
        )

    def policy() -> ReviewPolicy:
        settings = load_settings(project_root).auto_mode
        return ReviewPolicy(settings.environment, settings.allow, settings.block, settings.never, float(settings.timeout))

    return AutoReviewer(context, models=_ReviewModels(llm, project_root), policy=policy, notify=notify)


class _ReviewModels:
    """The review model, then the agent's own, each as a copy that answers quickly."""

    def __init__(self, llm: ILLMProvider, project_root: Path) -> None:
        self._llm = llm
        self._project_root = project_root
        self._key: tuple[str, str] | None = None
        self._clients: tuple[ILLMProvider, ...] = ()

    def __call__(self) -> tuple[ILLMProvider, ...]:
        chosen = load_settings(self._project_root).llm.review_model
        key = (chosen, str(getattr(self._llm, "model", "")))
        if key != self._key:
            self._clients = tuple(self._client(name) for name in self._names(chosen))
            self._key = key
        return self._clients

    def _names(self, chosen: str) -> list[str]:
        """Models that can be reached; "" is the agent's own."""
        route = getattr(self._llm, "route", None)
        if not chosen and route is not None:
            chosen = model_directory().router(load_settings(self._project_root).llm).small_model(route.provider)
        if not chosen or chosen == getattr(self._llm, "model", ""):
            return [""]
        try:
            client_for_model(self._llm, chosen)
        except ValueError as exc:
            logger.warning("the review model %s cannot be used, so the session's model reviews: %s", chosen, exc)
            return [""]
        return [chosen, ""]

    def _client(self, name: str) -> ILLMProvider:
        client: Any = client_for_model(self._llm, name)
        client.reasoning_effort = "low"
        client.max_attempts = 2
        client.max_wait = 2.0
        # A review must come from the model named in its record.
        client.fast_client = client.plan_client = client.compact_client = client.fallback_client = None
        return client


__all__ = ["auto_reviewer"]
