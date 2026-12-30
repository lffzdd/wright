"""Extraction gate and provenance review for automatic fact extraction.

The gate is pure rules and never calls a model. A positive decision only means
"eligible for a batch". The model may still return nothing. Provenance
review accepts an extracted fact only when its citations were actually
supplied and can justify the fact kind.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from ...model.memory import GLOBAL_SPACE_ID, Fact

# These observations alone cannot substantiate a repair between two checks.
_INSPECTIONS = frozenset({"pwd", "ls", "dir", "whoami", "date", "echo", "which", "uname", "hostname", "tree"})

_JUSTIFYING_ORIGINS = frozenset({
    "user_statement",
    "tool_observation",
    "verification_record",
    "mixed",
})


# Where a candidate belongs, as labelled by the extractor. The first is the
# space of the conversation: ``topic`` in a personal topic, else ``project``.
OUTER_SCOPES = ("user_global", "personal", "other_party")


def own_scope(space_id: str) -> str:
    return "topic" if space_id.startswith("personal:") else "project"


def storable_scope(scope: object, own: str = "project") -> bool | None:
    """True to store a fact, False to drop it as out of scope, None for a malformed label.

    ``user_global`` holds everywhere, so it is kept: where, the save path decides from the user's words.
    """
    if scope != own and scope not in OUTER_SCOPES:
        return None
    return scope in (own, "user_global")


def matter_space(scope: object, space_id: str) -> str | None:
    """Where something under way is kept, "" to drop it, None for a malformed label.

    What the user has going on in their own life does not belong to the project
    it came up in, so it goes to the global space, which is where it is looked for.
    What was said in a topic stays in it.
    """
    if scope == own_scope(space_id):
        return space_id
    if scope in ("personal", "user_global"):
        return space_id if space_id.startswith("personal:") else GLOBAL_SPACE_ID
    return "" if scope == "other_party" else None


@dataclass(frozen=True)
class ExtractSignal:
    """One real user statement or tool observation already captured for the turn.

    Assistant text is not a signal. Recall blocks, hooks, and runtime events
    must not be passed in.
    """

    evidence_id: str
    kind: str
    text: str = ""
    command: str = ""
    subject: str = ""
    execution_status: str = ""
    ok: bool | None = None
    error: str = ""


@dataclass(frozen=True)
class ExtractDecision:
    """Whether to include a turn in the next extraction batch."""

    should_extract: bool
    reason_codes: tuple[str, ...] = ()
    source_refs: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProvenanceReview:
    """Result of checking one automatic memory against the supplied sources.

    ``accept`` means the citation is traceable. It does not mean the text is true.
    """

    accept: bool
    reason: str = ""
    origin: str = ""
    source_refs: tuple[str, ...] = ()


def can_extractor_supersede(fact: Fact, space_id: str) -> bool:
    """Automatic corrections are confined to unpinned inferences in the same project or topic."""
    return (
        space_id != GLOBAL_SPACE_ID
        and fact.space_id == space_id
        and fact.is_active
        and fact.origin == "agent_inferred"
        and fact.tier != "pinned"
    )


@dataclass(frozen=True)
class ExtractPolicy:
    """Bound the work per session. Only the extractor assesses lasting value."""

    max_turns: int = 5
    max_tokens: int = 6_000
    idle_seconds: float = 120

    def full(self, turns: int, tokens: int) -> bool:
        return turns >= self.max_turns or tokens >= self.max_tokens

    def decide(
        self,
        signals: Sequence[ExtractSignal],
        *,
        verification: Sequence[Mapping[str, Any]] = (),
    ) -> ExtractDecision:
        # What a request not to save covers is a semantic question: the extractor
        # reports it, and the save path enforces a whole-turn refusal.
        users = [item for item in signals if item.kind == "user_statement" and item.text.strip()]
        if not users:
            return ExtractDecision(False, ("no_user_input",))
        refs = tuple(item.evidence_id for item in signals if item.evidence_id)
        return ExtractDecision(True, ("eligible_turn",), refs)

    should_extract = decide


def verified_recovery(tools: Sequence[ExtractSignal]) -> bool:
    """A cited failure requires a cited intervention and a matching successful check."""
    failures: dict[str, int] = {}
    last_action = -1
    for index, tool in enumerate(tools):
        command = tool.command.strip()
        if tool.error or tool.ok is False or tool.execution_status in {"failed", "timeout"}:
            if not command:
                return False
            failures[command] = index
        elif tool.ok is True:
            if command in failures:
                if last_action <= failures[command]:
                    return False
                del failures[command]
            if command and command.split(maxsplit=1)[0].casefold() in _INSPECTIONS:
                continue
            if command or tool.subject:
                last_action = index
    return not failures


def review_provenance(
    *,
    kind: str,
    source_refs: Sequence[str],
    kinds: Mapping[str, str],
    subject: str = "",
) -> ProvenanceReview:
    """Accept a traceable citation. Reject invented ids and assistant-only claims.

    How the user wants things needs a user statement. Rules of the project and
    references may cite a tool observation. Assistant-only citations are not stored as facts.
    """
    if not isinstance(source_refs, Sequence) or isinstance(source_refs, (str, bytes)):
        return ProvenanceReview(False, "missing_source_refs")
    if not source_refs or not all(isinstance(item, str) and item for item in source_refs):
        return ProvenanceReview(False, "missing_source_refs")
    unknown = [item for item in source_refs if item not in kinds]
    if unknown:
        return ProvenanceReview(False, "unknown_source_ref")
    cited = tuple(dict.fromkeys(source_refs))
    cited_kinds = {kinds[item] for item in cited}
    if cited_kinds <= {"assistant_statement"}:
        return ProvenanceReview(False, "assistant_only")
    has_user = "user_statement" in cited_kinds
    has_tool = "tool_observation" in cited_kinds
    has_verification = "verification_record" in cited_kinds
    if kind == "rule" and subject == "user" and not has_user:
        return ProvenanceReview(False, "preference_without_user_statement")
    if not has_user and not has_tool and not has_verification:
        return ProvenanceReview(False, "unsupported_origin")
    if has_user and (has_tool or has_verification):
        origin = "mixed"
    elif has_user:
        origin = "user_statement"
    elif has_tool and has_verification:
        origin = "mixed"
    elif has_tool:
        origin = "tool_observation"
    else:
        origin = "verification_record"
    if origin not in _JUSTIFYING_ORIGINS:
        return ProvenanceReview(False, "unsupported_origin")
    return ProvenanceReview(True, "", origin, cited)


__all__ = [
    "OUTER_SCOPES",
    "ExtractDecision",
    "ExtractPolicy",
    "ExtractSignal",
    "ProvenanceReview",
    "can_extractor_supersede",
    "matter_space",
    "own_scope",
    "review_provenance",
    "storable_scope",
    "verified_recovery",
]
