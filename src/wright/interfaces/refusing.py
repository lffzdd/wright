"""Where nobody is there to approve anything or to answer: every question is refused, and told afterwards."""

from __future__ import annotations

from typing import Any

from .interaction import InteractionHub


class RefusingHub(InteractionHub):
    """Answers every question with no, and remembers what was asked."""

    attended = False

    def __init__(self) -> None:
        super().__init__()
        self.refused: list[dict[str, str]] = []
        self._subjects: dict[str, str] = {}

    def request(self, kind, payload, *, validator=None, cancelled=None) -> Any:
        del validator, cancelled
        if kind == "permission":
            allow = {"allow": str(payload["allow_rule"])} if payload.get("allow_rule") else {}
            self._refuse(tool=str(payload.get("tool_name", "")), subject=str(payload.get("subject", "")), **allow)
            return "deny"
        self._refuse(tool="ask_user", subject=str(payload.get("question", "")))
        return None

    def _refuse(self, **item: str) -> None:
        """Once each: a program may try its telemetry host again and again."""
        if item not in self.refused:
            self.refused.append(item)

    def on_event(self, event: Any) -> None:
        """List what the reviewer of ``auto`` stopped, too: nobody was asked about it."""
        payload = event.payload
        if event.type == "tool.planned":
            arguments = payload.get("arguments") or {}
            subject = next((arguments[key] for key in ("command", "file", "url", "task") if arguments.get(key)), "")
            self._subjects[payload["call_id"]] = str(subject)
        elif event.type == "tool.finished":
            subject = self._subjects.pop(payload["call_id"], "")
            audit = payload.get("permission_audit") or {}
            if audit.get("source") == "auto_review" and audit.get("decision") == "deny":
                reason = str((audit.get("review") or {}).get("reason") or payload.get("err") or "")
                self._refuse(tool=str(payload["name"]), subject=subject, reason=reason)


__all__ = ["RefusingHub"]
