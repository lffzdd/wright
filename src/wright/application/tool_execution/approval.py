"""Adapt a permission approval request to the injected user prompter."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ...domain.policy.permission.approval import PermissionRequest
from ...domain.policy.permission.types import PermissionResponse
from ..session_runtime.interaction import UserPrompter

PhaseNotifier = Callable[[Any, str], None]


class InteractiveApprovalHandler:
    """Ask the injected ``UserPrompter`` for a choice ID.

    The resolver commits any resulting authorization. This adapter only
    collects the choice. ``notify_phase`` tells the display that approval is
    pending; it is not how the question is asked. Hub-versus-fallback routing
    belongs to ``RoutedPrompter``, not to this adapter.
    """

    def __init__(
        self,
        prompter: UserPrompter,
        *,
        notify_phase: PhaseNotifier | None = None,
    ):
        self._prompter = prompter
        self._notify_phase = notify_phase

    @property
    def attended(self) -> bool:
        """False when the prompter refuses everything because nobody is there (``wright -p``)."""
        return getattr(self._prompter, "attended", True) is not False

    def scoped(
        self, *, notify_phase: PhaseNotifier | None, origin: dict[str, Any],
        cancelled: Callable[[], bool] | None = None,
    ) -> InteractiveApprovalHandler:
        """The same prompter for a child agent: its phases and questions carry its identity,
        and a question still open when the child is stopped is withdrawn (denied)."""
        with_origin = getattr(self._prompter, "with_origin", None)
        prompter = with_origin(origin, cancelled=cancelled) if callable(with_origin) else self._prompter
        return InteractiveApprovalHandler(prompter, notify_phase=notify_phase)

    def with_validator(self, validator):
        return lambda request: self._approve(request, validator)

    def __call__(self, request: PermissionRequest) -> PermissionResponse:
        return self._approve(request)

    def during_run(self, request: PermissionRequest) -> PermissionResponse:
        """Ask while the tool is already running; it resumes running afterwards."""
        try:
            return self._approve(request)
        finally:
            if self._notify_phase is not None:
                try:
                    self._notify_phase(request.tool_call, "running")
                except Exception:
                    pass

    def _approve(self, request: PermissionRequest, validator=None) -> PermissionResponse:
        try:
            if self._notify_phase is not None:
                self._notify_phase(request.tool_call, "awaiting_approval")
            guarded = getattr(self._prompter, "prompt_permission_guarded", None)
            if validator is not None and callable(guarded):
                response = guarded(request.prompt, validator)
            else:
                response = self._prompter.prompt_permission(request.prompt)
                if validator is not None:
                    validator()
        except Exception:
            return PermissionResponse("deny")
        if isinstance(response, PermissionResponse):
            choice = response.choice
            updated = response.updated_arguments
        else:
            choice = str(response or "")
            updated = None
        valid = {choice_item.id for choice_item in request.prompt.choices}
        if choice not in valid:
            return PermissionResponse("deny")
        return PermissionResponse(choice, updated)
