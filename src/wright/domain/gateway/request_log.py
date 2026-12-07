"""Port for the per-session log of model requests."""

from __future__ import annotations

from typing import Any, Protocol


class RequestLog(Protocol):
    """Keeps what each model request sent and got back, for later inspection.

    Recording is best effort: an implementation may drop a request, and a
    caller must not let a failure here stop the turn.
    """

    def record(self, request: dict[str, Any]) -> str:
        """Store one request as it goes out; returns its id."""
        ...

    def finish(self, request_id: str, response: dict[str, Any]) -> None:
        """Attach what came back to a recorded request."""
        ...

    def read(self, request_id: str) -> dict[str, Any] | None:
        """The request whole, with its response if one was attached."""
        ...


__all__ = ["RequestLog"]
