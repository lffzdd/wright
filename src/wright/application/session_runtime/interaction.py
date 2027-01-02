"""User-question contract used by permission checks and ask_user.

Hosts implement ``UserPrompter``. ``RoutedPrompter`` is the one application
router: an agent thread waits on the interaction hub, and the collector
thread asks the fallback prompter directly so it cannot deadlock on itself.
Output events stay on ``SessionEvents`` and are injected separately.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any, Protocol

from ...domain.policy.permission.types import PermissionPrompt, PermissionResponse

# The answers to an offered block.
ADD, SKIP = "add", "skip"


class UserPrompter(Protocol):
    """Collect a permission choice or an ask_user answer."""

    def prompt_permission(
        self, permission_prompt: PermissionPrompt
    ) -> str | PermissionResponse: ...

    def prompt_user(
        self,
        question: str,
        context: str = "",
        options: tuple[str, ...] = (),
    ) -> str | None: ...


class DeniedPrompter:
    """Fail closed when the host cannot collect an answer."""

    attended = False

    def prompt_permission(
        self, permission_prompt: PermissionPrompt
    ) -> str:
        del permission_prompt
        return "deny"

    def prompt_user(
        self,
        question: str,
        context: str = "",
        options: tuple[str, ...] = (),
    ) -> None:
        del question, context, options
        return None


class RoutedPrompter:
    """``UserPrompter`` that waits on a hub unless already on its collector."""

    def __init__(
        self,
        interaction: Any = None,
        *,
        fallback: UserPrompter | None = None,
    ) -> None:
        self._interaction = interaction
        self._fallback: UserPrompter = fallback or DeniedPrompter()
        self._origin: dict[str, Any] = {}
        self._cancelled: Callable[[], bool] | None = None

    @property
    def attended(self) -> bool:
        return getattr(self._interaction if self._interaction is not None else self._fallback, "attended", True) is not False

    def with_origin(self, origin: dict[str, Any], *, cancelled: Callable[[], bool] | None = None) -> RoutedPrompter:
        """The same router, labelling each question with who asks (a child agent).

        ``cancelled`` withdraws a waiting question once that asker is stopped.
        """
        routed = RoutedPrompter(self._interaction, fallback=self._fallback)
        routed._origin = {**self._origin, **origin}
        routed._cancelled = cancelled or self._cancelled
        return routed

    def _wait_kwargs(self, validator=None) -> dict[str, Any]:
        kwargs: dict[str, Any] = {}
        if validator is not None:
            kwargs["validator"] = validator
        if self._cancelled is not None:
            kwargs["cancelled"] = self._cancelled
        return kwargs

    def _on_collector_thread(self) -> bool:
        check = getattr(self._interaction, "is_collector_thread", None)
        return bool(check()) if callable(check) else False

    def prompt_permission(
        self, permission_prompt: PermissionPrompt
    ) -> str | PermissionResponse:
        return self.prompt_permission_guarded(permission_prompt)

    def prompt_permission_guarded(self, permission_prompt: PermissionPrompt, validator=None):
        # The interface gives each question its own request_id; call_id ties it to the call it is about.
        payload = {**permission_prompt.to_dict(), "call_id": permission_prompt.request_id, **self._origin}
        interaction = self._interaction
        if validator is not None:
            validator()
        if interaction is not None and not self._on_collector_thread():
            answer = interaction.request("permission", payload, **self._wait_kwargs(validator))
            return answer if isinstance(answer, PermissionResponse) else str(answer)
        answer = self._fallback.prompt_permission(permission_prompt)
        if validator is not None:
            validator()
        return answer

    def prompt_user(
        self,
        question: str,
        context: str = "",
        options: tuple[str, ...] = (),
    ) -> str | None:
        payload = {"question": question, "context": context, "options": list(options)}
        interaction = self._interaction
        if interaction is not None and not self._on_collector_thread():
            answer = interaction.request("ask_user", payload, **self._wait_kwargs())
            return str(answer) if answer is not None else None
        return self._fallback.prompt_user(question, context, options)

    def offer_blocks(self, blocks: Sequence[str], call_id: str, cancelled: Callable[[], bool]) -> str | None:
        """Ask whether to put these blocks on: ``ADD``, ``SKIP``, what the user typed instead, or None.

        ``cancelled`` takes the question back, as when the user sends a message.
        """
        interaction = self._interaction
        question = f"Add to this conversation: {', '.join(blocks)}?"
        if interaction is None or self._on_collector_thread():
            return self._fallback.prompt_user(question, "", (ADD, SKIP))
        # Interfaces word it themselves by ``blocks``.
        payload = {"question": question, "context": "", "options": [ADD, SKIP], "blocks": list(blocks), "call_id": call_id}
        answer = interaction.request("ask_user", payload, cancelled=cancelled)
        return str(answer) if answer is not None else None
