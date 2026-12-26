"""Questions asked beside the conversation, answered while its task goes on.

They live as long as the session is open and are never written to it: the main
conversation does not see them, and closing the session forgets them.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from ...common.errors import coded
from ...core.logger import get_logger
from ...domain.model.llm.model_errors import model_error_detail
from ..session_runtime.errors import SessionServiceError

if TYPE_CHECKING:
    from ..composition.runtime import WrightRuntime

logger = get_logger(__name__)

# Older ones are dropped: each is sent along with the next question.
KEPT_ASIDES = 20
# Pieces of an answer are sent together this often, not one event per token.
_FLUSH_SECONDS = 0.05


class _Stream:
    """Publishes an answer's pieces in small batches."""

    def __init__(self, send: Callable[[str], None]) -> None:
        self._send = send
        self._pieces: list[str] = []
        self._sent_at = 0.0

    def add(self, piece: str) -> None:
        self._pieces.append(piece)
        if time.monotonic() - self._sent_at >= _FLUSH_SECONDS:
            self._send("".join(self._pieces))
            self._pieces.clear()
            self._sent_at = time.monotonic()


class Asides:
    """One session's side questions, answered one at a time on a thread of their own."""

    def __init__(self, runtime: WrightRuntime, require_open: Callable[[], None]) -> None:
        self._runtime = runtime
        self._require_open = require_open
        self._lock = threading.Lock()
        self._items: list[dict[str, Any]] = []
        self._stop = threading.Event()

    def ask(self, question: str) -> list[dict[str, Any]]:
        """Start answering ``question``; the answer follows as ``aside.*`` events."""
        self._require_open()
        question = question.strip()
        if not question:
            raise coded(SessionServiceError("a side question cannot be empty"), "error.aside_empty")
        with self._lock:
            if any(item["status"] == "running" for item in self._items):
                raise coded(SessionServiceError("a side question is still being answered"), "error.aside_busy")
            earlier = [(item["question"], item["answer"]) for item in self._items if item["answer"]]
            item = {"id": uuid4().hex, "question": question, "answer": "", "status": "running"}
            self._items = [*self._items, item][-KEPT_ASIDES:]
            self._stop = stop = threading.Event()
            self._publish()
            shown = [dict(entry) for entry in self._items]
        threading.Thread(target=self._answer, args=(item, earlier, stop), name="wright-aside", daemon=True).start()
        return shown

    def stop(self) -> None:
        """Stop the answer in progress; what arrived of it stays."""
        with self._lock:
            self._stop.set()

    def clear(self) -> None:
        with self._lock:
            self._stop.set()
            self._items = []
            self._publish()

    def _answer(self, item: dict[str, Any], earlier: list[tuple[str, str]], stop: threading.Event) -> None:
        received: list[str] = []
        stream = _Stream(lambda text: self._send("aside.delta", {"id": item["id"], "piece": text}))

        def on_piece(piece: str) -> None:
            received.append(piece)
            stream.add(piece)

        try:
            answer = self._runtime.agent.answer_aside(
                item["question"], earlier, running=not self._runtime.agent_idle.is_set(),
                on_piece=on_piece, is_cancelled=stop.is_set,
            )
            outcome = {"answer": answer, "status": "stopped" if stop.is_set() else "done"}
        except Exception as exc:
            logger.warning("side question failed: %s", exc, exc_info=True)
            outcome = {
                "answer": "".join(received), "status": "failed", "error": f"No answer came back: {model_error_detail(exc)}",
                "error_code": "error.aside_failed", "error_params": {"detail": model_error_detail(exc)},
            }
        with self._lock:
            item.update(outcome)
            if any(entry is item for entry in self._items):
                self._publish()

    def _publish(self) -> None:
        self._send("aside.updated", {"asides": [dict(item) for item in self._items]})

    def _send(self, event_type: str, payload: dict[str, Any]) -> None:
        try:
            self._runtime.publisher.publish(event_type, payload)
        except RuntimeError:
            logger.debug("side question not shown: the session closed", exc_info=True)


__all__ = ["KEPT_ASIDES", "Asides"]
