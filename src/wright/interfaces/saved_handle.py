"""What an interface can look at in a session that does not run: ``SessionHandle`` without anything that acts."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from ..application.agent.kept_requests import recorded_request, saved_context
from ..application.composition.saved_session import SavedRuntime
from ..application.workspace.context_usage import context_detail
from ..application.workspace.timeline import turn_request_ids
from .session_handle import recorded_view, request_view


class SavedHandle:
    """The reading operations of ``run_on_session`` work on it as on an open session."""

    def __init__(self, runtime: SavedRuntime) -> None:
        self.runtime = runtime
        self.service = SimpleNamespace(runtime=runtime)

    def context_detail(self, *, category: str | None = None, turn: int | None = None) -> dict[str, Any]:
        return context_detail(self._context()["report"], category=category, turn=turn)

    def context_request(self, *, raw: bool = False) -> dict[str, Any]:
        """The context it was left with. ``saved`` is "conversation" when no request of it is kept any more."""
        context = self._context()
        view = request_view(context, self.runtime.session_state, raw=raw)
        return {**view, "saved": "request" if context["kept"] else "conversation"}

    def turn_requests(self, ordinal: int) -> dict[str, Any]:
        return {"requests": turn_request_ids(self.runtime.session_state, ordinal)}

    def recorded_request(self, request_id: str) -> dict[str, Any]:
        return recorded_view(recorded_request(self.runtime.request_log, request_id))

    def skills(self) -> list[dict[str, Any]]:
        return self.runtime.skills.rows()

    def _context(self) -> dict[str, Any]:
        return saved_context(self.runtime.session_state, self.runtime.request_log)


__all__ = ["SavedHandle"]
