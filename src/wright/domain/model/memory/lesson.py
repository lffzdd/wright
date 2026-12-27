"""What one piece of past work teaches the next: when it applies, what was tried, what to do."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

LESSON_OUTCOMES = ("success", "partial", "failed", "uncertain")
MAX_EPISODE_LESSONS = 3
LESSON_LIMITS = {"task": 200, "situation": 400, "actions": 600, "lesson": 600, "applies_when": 300}
MAX_LESSON_SOURCES = 12


class LessonError(ValueError):
    pass


@dataclass(frozen=True)
class Lesson:
    """``sources`` are locators of the evidence, each naming the episode it came from.

    ``outcome`` is how the work ended as far as that evidence shows. It is not
    a promise that the same steps work today.
    """

    task: str
    lesson: str
    applies_when: str
    outcome: str
    situation: str = ""
    actions: str = ""
    sources: tuple[str, ...] = ()

    @property
    def text(self) -> str:
        return " ".join(part for part in (self.task, self.situation, self.actions, self.lesson, self.applies_when) if part)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task": self.task, "situation": self.situation, "actions": self.actions, "outcome": self.outcome,
            "lesson": self.lesson, "applies_when": self.applies_when, "sources": list(self.sources),
        }

    @classmethod
    def from_dict(cls, value: Any) -> Lesson:
        if not isinstance(value, dict):
            raise LessonError("a lesson must be an object")
        texts = {}
        for name, limit in LESSON_LIMITS.items():
            text = value.get(name, "")
            if not isinstance(text, str):
                raise LessonError(f"{name} must be text")
            text = " ".join(text.split())
            if len(text) > limit:
                raise LessonError(f"{name} must not exceed {limit} characters")
            if not text and name in ("task", "lesson", "applies_when"):
                raise LessonError(f"{name} is missing")
            texts[name] = text
        outcome = value.get("outcome")
        if outcome not in LESSON_OUTCOMES:
            raise LessonError("invalid lesson outcome")
        sources = value.get("sources", [])
        if not isinstance(sources, (list, tuple)) or not all(isinstance(item, str) and item for item in sources):
            raise LessonError("invalid lesson sources")
        return cls(outcome=outcome, sources=tuple(sources[:MAX_LESSON_SOURCES]), **texts)


__all__ = ["LESSON_LIMITS", "LESSON_OUTCOMES", "MAX_EPISODE_LESSONS", "Lesson", "LessonError"]
