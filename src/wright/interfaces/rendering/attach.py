"""Subscribe a terminal renderer after the application has opened a session.

Application assembly does not import a renderer. CLI and TUI call this.
"""

from __future__ import annotations

from typing import Any

from ...application.session.service import SessionService
from ...application.session_runtime.publisher import EventPublisher
from .contracts import Renderer
from .subscriber import RendererEventSubscriber


def attach_renderer(publisher: EventPublisher, renderer: Renderer, *, session: Any = None) -> str:
    provider = (lambda: session) if session is not None else None
    return publisher.add_listener(RendererEventSubscriber(renderer, session_provider=provider))


def detach_renderer(publisher: EventPublisher, listener_id: str) -> None:
    """Stop drawing a session that stays open. Nothing of it is drawn after this returns."""
    listener = publisher.remove_listener(listener_id)
    if isinstance(listener, RendererEventSubscriber):
        listener.stop()


def rejoin_renderer(service: SessionService, renderer: Renderer) -> tuple[str, dict[str, Any]]:
    """Draw a session that stayed open, then follow it. Returns the listener id and what was drawn."""
    session = service.runtime.session_state
    listener_ids: list[str] = []

    def attach(view: dict[str, Any]) -> None:
        turn = view["active_turn"]
        if turn is not None:
            # Lines for answered approvals are the web console's; a terminal showed the answer when it was given.
            turn["timeline"] = [item for item in turn["timeline"] if item["kind"] != "approval"]
        renderer.on_rejoin(session, view)
        listener_ids.append(attach_renderer(service.publisher, renderer, session=session))

    view = service.rejoin(attach)
    return listener_ids[0], view
