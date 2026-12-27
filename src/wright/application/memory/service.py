"""MemoryService: every read and write of long-term memory goes through here.

Tools, the extractor, consolidation, and the web console all call this class.
It owns the write pipeline (docs/architecture/memory.md, "写入流水线"), the change log, and a
generation counter that tells cached recall when memory has changed.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

from ...core.logger import get_logger
from ...domain.gateway.memory import (
    IContextSelector,
    IEpisodeEvidenceSource,
    IMemoryStore,
)
from ...domain.model.memory import (
    FACT_KINDS,
    FACT_SUBJECTS,
    GLOBAL_SPACE_ID,
    MAX_COMMITMENT_CHARS,
    MAX_EPISODE_LESSONS,
    MAX_FACT_CHARS,
    MAX_WHY_CHARS,
    SENSITIVITIES,
    TIERS,
    USER_ORIGINS,
    ChangeRecord,
    Commitment,
    CommitmentError,
    EpisodeRecord,
    Fact,
    Lesson,
    Space,
    SpaceError,
    episode_fact_pieces,
    normalize_due,
    personal_space_id,
    repo_space_id,
    space_type_of,
)
from ...domain.policy.memory import (
    RELATED_SIMILARITY,
    EpisodePolicy,
    bm25_scores,
    classify_sensitivity,
    commitment_lifecycle,
    default_tier,
    due_time,
    episode_should_compact,
    extract_markers,
    fact_lifecycle,
    find_secrets,
    has_remember_intent,
    infer_origin,
    normalize_markers,
    similarity,
    tokenize,
)
from ...domain.policy.memory.duplicates import duplicate_pairs, find_duplicate
from ...domain.policy.memory.extract import can_extractor_supersede
from ...domain.policy.memory.forget import forget_targets, source_id
from ...domain.policy.memory.lifecycle import relative_due, reminder_due
from ...domain.policy.memory.preferences import (
    can_replace_preference,
    complete_preference_group,
    is_global_reply_default,
    is_verbatim_clarification,
    preference_matches_statement,
    preference_sources,
    preference_suffix,
    uses_user_wording,
)
from ...domain.policy.memory.user_text import declines_storage
from ...domain.policy.memory.write import (
    DECISION_SIMILARITY,
    MAX_DECISION_CANDIDATES,
    PendingCorrection,
    adds_scope,
    can_agent_supersede,
    conflicts_with_statement,
    correction_values,
    decision_similarity,
    directly_stated,
    looks_sensitive,
    named_targets,
    removed_values,
    replacement_origin,
    resembles_statement,
    review_sensitive_write,
    states_value,
)
from .dto import SearchHit, WriteOutcome, WriteRequest
from .vectors import MemoryVectors, embedded_texts, fuse

# A one-time reminder at most a year out.
MAX_DUE_MINUTES = 366 * 24 * 60
logger = get_logger(__name__)

# Space names a model tends to write, besides the documented ones.
CURRENT_ALIASES = frozenset({"current", "default", "here", "this space", "current space"})
GLOBAL_ALIASES = frozenset({"global", "everywhere", "all projects"})
REPO_ALIASES = frozenset({
    "repo", "project", "this project", "this repo", "this repository", "current project",
    "current repo", "current repository", "repository", "project space",
    "本项目", "这个项目", "当前项目", "这个仓库", "当前仓库",
})

CONSOLIDATION_INTERVAL_HOURS = 20
REMINDER_LEASE_SECONDS = 60


class MemoryServiceError(ValueError):
    """A request the service refuses. The message is safe to show the model."""


class _AbortPreferenceGroup(Exception):
    """Roll back provisional facts, marker merges and their change log together."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


class MemoryService:
    def __init__(
        self,
        store: IMemoryStore,
        *,
        selector: IContextSelector | None = None,
        evidence_source: IEpisodeEvidenceSource | None = None,
        episode_policy: EpisodePolicy | None = None,
        vectors: MemoryVectors | None = None,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self.store = store
        self.selector = selector
        self.vectors = vectors
        self.evidence_source = evidence_source
        self.episode_policy = episode_policy or EpisodePolicy()
        self.clock = clock
        self._generation = 0
        self._resident_generation = 0
        self._last_forget = self.store.get_meta("last_forget")
        self._lock = threading.Lock()
        self._residue_pending = False
        self.store.upsert_space(Space(GLOBAL_SPACE_ID, "global", "global", self._stamp()))

    # bookkeeping -------------------------------------------------------

    @property
    def generation(self) -> int:
        return self._generation

    @property
    def resident_generation(self) -> int:
        return self._resident_generation

    def _bump(self, *, invalidate_resident: bool = False) -> None:
        if self._residue_pending:
            self._erase_residue()
        with self._lock:
            self._generation += 1
            if invalidate_resident:
                self._resident_generation = self._generation

    def _stamp(self) -> str:
        return _iso(self.clock())

    def _log(
        self,
        actor: str,
        action: str,
        target_id: str,
        before: dict[str, Any] | None,
        after: dict[str, Any] | None,
        note: str = "",
        scope: str = "",
    ) -> ChangeRecord:
        return self.store.append_change(
            at=self._stamp(), actor=actor, action=action, target_id=target_id,
            before=before, after=after, note=note, scope=scope or _scope_of(after) or _scope_of(before),
        )

    # spaces ------------------------------------------------------------

    def ensure_repo_space(self, project_id: str, project_root: str = "") -> Space:
        space_id = repo_space_id(project_id)
        name = project_root.rstrip("/").rsplit("/", 1)[-1] if project_root else project_id
        return self.store.upsert_space(Space(space_id, "repo", name or project_id, self._stamp(), project_root))

    def ensure_personal_space(self, name: str) -> Space:
        space_id = personal_space_id(name)
        return self.store.upsert_space(Space(space_id, "personal", str(name).strip()[:60], self._stamp()))

    def get_space(self, space_id: str) -> Space | None:
        return self.store.get_space(space_id)

    def list_spaces(self) -> list[Space]:
        return self.store.list_spaces()

    @staticmethod
    def space_target(value: str, *, current: str, repo: str = "") -> str:
        """Resolve aliases before checking access, without probing or creating a space."""
        text = str(value or "").strip()
        alias = " ".join(text.lower().replace("_", " ").split())
        if not alias or alias in CURRENT_ALIASES:
            return current
        if alias in GLOBAL_ALIASES:
            return GLOBAL_SPACE_ID
        if alias in REPO_ALIASES:
            repo = repo or (current if current.startswith("repo:") else "")
            if not repo:
                raise MemoryServiceError("no project is bound to this session")
            return repo
        if text.startswith("project-"):
            return f"repo:{text}"
        return text if text.startswith(("repo:", "personal:")) else personal_space_id(text)

    def resolve_space(self, value: str, *, current: str, allow_create: bool = False) -> str:
        space_id = self.space_target(value, current=current)
        if self.store.get_space(space_id) is None:
            if allow_create and space_id.startswith("personal:"):
                return self.ensure_personal_space(value.strip().removeprefix("personal:")).id
            raise MemoryServiceError(f"unknown space: {value}")
        return space_id

    # facts: write pipeline --------------------------------------------

    @staticmethod
    def _check_override(target_id: str, target: Fact | None, fact: Fact) -> str:
        """Only the user's own narrower preference may stand in for a global one of theirs."""
        if not fact.is_user_preference:
            return ("overrides is only for a preference the user stated (kind=preference, subject=user). "
                    "Nothing saved.")
        if fact.space_id == GLOBAL_SPACE_ID:
            return ("overrides is for a project or topic preference that replaces a global one there. "
                    "To change a global preference use supersedes. Nothing saved.")
        if target is None or not is_global_reply_default(target):
            return f"overrides: {target_id} is not an active global preference of the user. Nothing saved."
        return ""

    def write_preferences(self, request: WriteRequest, additional: tuple[str, ...]) -> WriteOutcome:
        parts = (request.content, *additional)
        if (
            request.actor != "agent" or request.kind != "preference" or request.subject != "user"
            or request.create_only or request.supersedes or request.overrides or request.duplicate_of
            or request.markers or request.sensitivity_hint or request.force_new
            or not complete_preference_group(parts, request.user_texts)
        ):
            return WriteOutcome("rejected", message="Nothing saved. Group only independent new preferences "
                                "in the user's exact complete sentences. Keep shared conditions together.")
        saved: list[Fact] = []
        try:
            with self.store.transaction():
                for part in parts:
                    # Each write checks the reason for secrets and sensitivity.
                    # A generated explanation is dropped by the normal wording
                    # check. A real shared qualifier cannot be assigned safely.
                    outcome = self._write_fact(replace(request, content=part), siblings=saved)
                    fact = outcome.fact
                    if (
                        outcome.status != "created" or fact is None or not fact.is_user_preference
                        or fact.why or fact.space_id != request.space_id or fact.sensitivity == "sensitive"
                    ):
                        raise _AbortPreferenceGroup
                    saved.append(fact)
        except _AbortPreferenceGroup:
            return WriteOutcome("rejected", message="Nothing saved. Check each preference separately for "
                                "existing records, scope and confirmation before retrying.")
        self._bump()
        return WriteOutcome("created", fact=saved[0], additional_facts=tuple(saved[1:]),
                            message=f"Saved {len(saved)} independent preferences.")

    def write_fact(
        self, request: WriteRequest, *, review_override: Callable[[Fact, Fact], bool] | None = None,
    ) -> WriteOutcome:
        result = self._write_fact(request, review_override=review_override)
        if result.ok:
            self._bump(invalidate_resident=bool(result.superseded))
        elif result.status == "duplicate" and result.fact is not None and result.merged_markers:
            self._bump()
        return result

    def _write_fact(
        self, request: WriteRequest, *, review_override: Callable[[Fact, Fact], bool] | None = None,
        siblings: Sequence[Fact] = (),
    ) -> WriteOutcome:
        content = " ".join(str(request.content or "").split()) if "\n" not in str(request.content or "") else str(request.content).strip()
        why = str(request.why or "").strip()
        if not content:
            return WriteOutcome("rejected", message="content is empty")
        if len(content) > MAX_FACT_CHARS:
            return WriteOutcome("rejected", message=f"content is longer than {MAX_FACT_CHARS} characters; split it")
        if len(why) > MAX_WHY_CHARS:
            why = why[:MAX_WHY_CHARS]
        if request.kind not in FACT_KINDS:
            return WriteOutcome("rejected", message=f"kind must be one of {', '.join(FACT_KINDS)}")
        subject = request.subject if request.subject in FACT_SUBJECTS else "other"
        if request.sensitivity_hint and request.sensitivity_hint not in SENSITIVITIES:
            return WriteOutcome("rejected", message="invalid sensitivity")

        # 1. credentials never enter memory
        fields = (content, why, *request.markers)
        secrets = find_secrets("\n".join(fields))
        if secrets:
            return WriteOutcome("rejected", message=f"looks like a credential ({secrets[0][0]}); credentials are never stored")

        # 2. where it applies
        space_id = request.space_id or GLOBAL_SPACE_ID
        try:
            space_type = space_type_of(space_id)
        except SpaceError as exc:
            return WriteOutcome("rejected", message=str(exc))
        if self.store.get_space(space_id) is None:
            return WriteOutcome("rejected", message=f"unknown space: {space_id}")

        if request.actor == "extractor" and space_type != "repo":
            return WriteOutcome("rejected", message="automatic extraction requires a project space")
        if request.create_only and request.supersedes:
            return WriteOutcome("rejected", message="Open the topic before replacing an existing fact.")

        # 3. where it came from
        texts = request.user_texts
        # A replacement repeats what it keeps from its target; only the change needs the user's words.
        replaced = self.store.get_fact(request.supersedes) if request.supersedes else None
        if replaced is None or replaced.status != "active" or replaced.space_id != space_id:
            replaced = None
        confirmation = request.confirmation
        confirmed = (
            request.actor == "agent" and replaced is not None and confirmation is not None
            and confirmation.selects(replaced, content, texts)
        )
        clarification = False
        if (
            request.actor == "agent" and request.kind == "preference" and subject == "user"
            and replaced is not None and (suffix := preference_suffix(replaced, content))
            and not uses_user_wording(content, texts)
        ):
            if not is_verbatim_clarification(replaced, suffix, texts):
                return WriteOutcome(
                    "rejected",
                    message="Preference unchanged. A bare yes or no adds nothing. Only for a lasting clarification, "
                    "retry once with supersedes, the entire original preference, a sentence break and the user's "
                    "complete reply verbatim, including any initial agreement. Never save the reply alone.",
                )
            clarification = True
        if request.actor == "user" or confirmed or clarification:
            origin = "user_stated"
        elif request.actor == "extractor":
            origin = "agent_inferred"
        else:
            if texts:
                texts = preference_sources(content, texts)
                if not texts or (texts != request.user_texts and not directly_stated(content, texts)):
                    return WriteOutcome(
                        "rejected",
                        message="Do not save temporary reply instructions. Only save a separate lasting "
                        "statement in the user's original language and exact words, if present. Keep the source language even when asked to reply in another language.",
                    )
            origin = (
                replacement_origin(replaced, content, texts, request.external_texts) if replaced is not None
                else infer_origin(content, user_texts=texts, external_texts=request.external_texts, project=space_type == "repo")
            )

        # 4. how private it is
        sensitivity = classify_sensitivity(
            "\n".join(fields),
            subject=subject,  # type: ignore[arg-type]
            space_type=space_type,
            hint=request.sensitivity_hint or None,  # type: ignore[arg-type]
        )
        omitted_reason = ""
        if sensitivity == "sensitive":
            decision = review_sensitive_write(
                content, why=why, markers=request.markers, origin=origin,
                actor=request.actor, user_texts=request.user_texts,
            )
            if decision == "omit_reason":
                why = ""
                omitted_reason = "omitted the optional sensitive reason because it was not verified against the request"
            if decision == "needs_user":
                message = "This sensitive information was not saved. Ask the user before saving this detail."
                if request.actor == "agent" and has_remember_intent(request.user_texts, sensitive_only=True):
                    message = (
                        "This sensitive information was not saved. If the user explicitly asked to keep this exact detail, "
                        "retry once using only their verbatim statement, without additions, examples, why or markers. "
                        "Keep sensitive=true. Otherwise or if that fails, ask the user."
                    )
                return WriteOutcome("needs_user", message=message)
        if request.actor == "agent" and any(map(declines_storage, request.user_texts)):
            if not directly_stated(content, request.user_texts):
                return WriteOutcome(
                    "rejected", message="Do not save anything the user declined. Only if there is a separate "
                    "allowed statement, retry with that complete sentence verbatim, without why or markers.",
                )
            why = ""
            request = replace(request, markers=())

        moved_to = ""
        if sensitivity == "sensitive" and space_type == "repo":
            space_id, moved_to = GLOBAL_SPACE_ID, GLOBAL_SPACE_ID

        # A local exception must not freeze an inherited global value into
        # either its body or a model-generated explanation.
        stated_preference = (
            request.actor == "agent" and request.kind == "preference" and subject == "user"
            and origin == "user_stated"
        )
        local_default = stated_preference and space_id != GLOBAL_SPACE_ID and not clarification
        if (
            request.actor == "agent" and request.kind == "preference" and request.user_texts
            and (origin == "agent_inferred" or (local_default and not uses_user_wording(content, texts)))
        ):
            return WriteOutcome(
                "rejected",
                message=(
                    "Preference not saved: no matching user statement. For independent preferences, "
                    "put only the first complete sentence in content and the rest in additional_preferences. "
                    "If the user expressed a single preference, "
                    "retry once with just that statement in the original language, preserving scope and conditions. "
                    "Use subject=user for how the user wants replies, even within one project. "
                    "Do not translate it or add details. Otherwise skip the write."
                ),
            )

        if stated_preference and why and not uses_user_wording(why, texts):
            why = ""
            omitted_reason = "omitted a reason outside the user's statement of this preference"

        # 5. lifecycle defaults
        status = "quarantined" if origin == "external" else "active"
        tier = "archived" if origin == "external" else default_tier(origin, pin=request.pin)  # type: ignore[arg-type]
        markers = normalize_markers([*request.markers, *extract_markers(content)])
        if replaced is not None and request.actor == "agent" and origin in USER_ORIGINS:
            # A replacement never has fewer protections, and a pinned fact stays pinned.
            markers = normalize_markers([*replaced.markers, *markers])
            if replaced.tier != "archived" and status == "active":
                tier = replaced.tier

        # 6. duplicates and replacement
        now = self._stamp()
        fact = Fact(
            id=f"f-{uuid.uuid4().hex[:16]}",
            space_id=space_id,
            kind=request.kind,  # type: ignore[arg-type]
            subject=subject,  # type: ignore[arg-type]
            content=content,
            why=why,
            origin=origin,  # type: ignore[arg-type]
            sensitivity=sensitivity,
            tier=tier,  # type: ignore[arg-type]
            status=status,  # type: ignore[arg-type]
            markers=tuple(markers),
            sources=tuple(dict.fromkeys(item for item in request.sources if item)),
            created_at=now,
            updated_at=now,
            valid_from=now,
            # A reworded preference keeps the broader one it replaced.
            overrides=(request.overrides,) if request.overrides else (replaced.overrides if replaced else ()),
        )
        if stated_preference and not preference_matches_statement(fact, texts):
            return WriteOutcome(
                "rejected",
                message="Preference not saved. Retry once in the requested scope using the user's exact words, "
                "including conditions and language. Never replace a broader default with an exception.",
            )

        # Never hold the store lock across a model call. Only a validated,
        # readable pair may be reviewed. Recheck its version before committing.
        reviewed = None
        if request.overrides and review_override:
            reviewed = self.store.get_fact(request.overrides)
            error = self._check_override(request.overrides, reviewed, fact)
            if error or reviewed is None:
                return WriteOutcome("rejected", message=error)
            if (
                GLOBAL_SPACE_ID not in request.readable_space_ids or request.create_only
                or "sensitive" in (fact.sensitivity, reviewed.sensitivity)
                or not review_override(reviewed, fact)
            ):
                fact = fact.evolve(overrides=())

        with self.store.transaction():
            if request.overrides:
                current = self.store.get_fact(request.overrides)
                error = self._check_override(request.overrides, current, fact)
                if error:
                    return WriteOutcome("rejected", message=error)
                if reviewed and (current is None or current.revision != reviewed.revision):
                    return WriteOutcome("rejected", message="The global preference changed. Check it again.")

            superseded: Fact | None = None
            if request.supersedes:
                superseded = self.store.get_fact(request.supersedes)
                # A fact the session cannot read looks exactly like a missing one.
                hidden = superseded is not None and request.actor == "agent" and superseded.space_id not in (
                    *request.readable_space_ids, space_id,
                )
                if superseded is None or hidden or superseded.status != "active":
                    return WriteOutcome("rejected", message="supersedes: no such active fact in this space")
                if request.actor == "extractor" and not can_extractor_supersede(superseded, space_id):
                    return WriteOutcome("rejected", message="automatic extraction cannot replace this fact")
                if request.actor == "agent" and superseded.space_id != space_id:
                    return WriteOutcome(
                        "rejected", message=f"{superseded.id} is in another space. Write the replacement to the same "
                        "space as the fact it replaces.",
                    )
                if replaced is not None and superseded.revision != replaced.revision:
                    return WriteOutcome("rejected", message="The original record changed. Check the current version.")
                if request.actor == "agent" and not can_agent_supersede(superseded, space_id, origin):
                    return WriteOutcome(
                        "rejected", message="Not replaced: the user's words do not support every change. For a narrower rule, "
                        "retry with only its original scoped clause and separate=true. If the user "
                        "clearly corrected the fact, retry once with only the exact new value substituted into the "
                        "old text. Keep all other conditions and omit added explanations. For an exception, a quote, "
                        "a question or a request not to save, do not retry the replacement.",
                    )
                if request.actor == "agent" and not can_replace_preference(superseded, fact):
                    return WriteOutcome(
                        "rejected", message="A user preference can only be replaced by another user preference "
                        "(kind=preference, subject=user).",
                    )
                # A bare value correction may fit more than one fact. Unless the user's
                # own words single out the target, the user has to say which one.
                values = removed_values(superseded.content, content) if request.actor == "agent" else ()
                if values:
                    readable = list(dict.fromkeys([space_id, *request.readable_space_ids]))
                    others = tuple(
                        item for item in self.store.list_facts(space_ids=readable, statuses=["active"])
                        if item.id != superseded.id and states_value(item.content, values)
                    )
                    candidates_for_value = (superseded, *others)
                    if confirmed and confirmation and confirmation != PendingCorrection.capture(
                        (confirmation.old, confirmation.new), candidates_for_value,
                    ):
                        return WriteOutcome("rejected", message="The candidate records changed. Ask again.")
                    if others and named_targets(candidates_for_value, request.user_texts) != {superseded.id}:
                        pair = correction_values(request.user_texts)
                        pending = PendingCorrection.capture(pair, candidates_for_value) if pair else None
                        return WriteOutcome(
                            "needs_decision", related=others[:MAX_DECISION_CANDIDATES], pending=pending,
                            message=f"Nothing saved. Other facts also state {', '.join(values)} and the user's "
                            "words do not say which one is meant. Ask the user which one to correct; do not "
                            "pick one yourself.",
                        )

                if request.actor == "agent" and adds_scope(superseded.content, content, texts):
                    return WriteOutcome(
                        "rejected", message="The proposed rule adds context before the original subject. "
                        "For a narrower exception keep the default and write only the exception with separate=true. "
                        "For a general correction change just the value in the original rule.",
                    )

            candidates = self.store.list_facts(space_ids=[space_id], statuses=["active", "quarantined"])
            # A replacement can be a restatement of its target. A different
            # record must never silently cancel a requested correction.
            matches = (superseded,) if superseded else candidates
            existing = None if request.force_new else find_duplicate(fact, matches)
            if existing is None and request.duplicate_of and request.actor == "agent" and not request.create_only:
                existing = next((item for item in candidates if item.id == request.duplicate_of
                                 and item.status == "active"), None)
                if existing is None:
                    return WriteOutcome("rejected", message=f"duplicate_of: {request.duplicate_of} is not an active "
                                        "fact in this space")
            if existing is not None:
                if request.create_only:
                    return WriteOutcome("duplicate", message="No new record was added to the requested topic.")
                if existing.status == "quarantined":
                    return WriteOutcome(
                        "duplicate", fact=existing,
                        message="The match is still awaiting user confirmation in the memory console. It cannot be recalled.",
                    )
                merged = self._merge_markers(existing, fact.markers, request.actor)
                return WriteOutcome(
                    "duplicate", fact=merged or existing, merged_markers=merged is not None,
                    message=f"{existing.id} already says this; nothing new was saved. If this applies only under "
                    "a condition, put the condition in content.",
                )
            if request.actor == "extractor" and texts and conflicts_with_statement(
                content, texts, (item for item in candidates if item.is_active and item.id != request.supersedes),
            ):
                return WriteOutcome("rejected", message="Unverified change to a cited user statement.")
            if (request.actor == "agent" and replaced is None and origin == "agent_inferred"
                    and (resembles_statement(content, texts) or conflicts_with_statement(content, texts))):
                return WriteOutcome(
                    "rejected", message="Unverified change to the user's statement. Retry only with the exact "
                    "statement in the original language including its conditions, values and units.",
                )

            # Whether a new fact repeats, replaces or sits beside a related one is a
            # judgment about meaning, so the main agent makes it with the facts in view.
            if (
                request.actor == "agent" and not request.supersedes and not request.separate
                and not request.create_only and not request.force_new and status == "active"
            ):
                related = _decision_candidates(fact, [item for item in candidates if item not in siblings])
                if related:
                    return WriteOutcome(
                        "needs_decision", related=related,
                        message="Nothing saved yet. Related facts already exist in this space. Call memory_write "
                        "again with the same content and exactly one of: supersedes=<id> if the new fact makes that "
                        "one no longer true (a change or a correction); duplicate_of=<id> if it already says the "
                        "same; separate=true if both hold, such as a narrower exception next to a default, which "
                        "stays in force.",
                    )
                # A missing relation must not silently mean "keep both". Refer to
                # the standing instructions without exposing records through a write.
                if (
                    fact.is_user_preference and space_id != GLOBAL_SPACE_ID and not request.overrides
                    and GLOBAL_SPACE_ID in request.readable_space_ids
                    and any(is_global_reply_default(item) for item in self.store.list_facts(
                        space_ids=[GLOBAL_SPACE_ID], statuses=["active"],
                    ))
                ):
                    return WriteOutcome(
                        "needs_decision",
                        message="Nothing saved. Retry the same content. For a fully displaced global instruction "
                        "use overrides=<its id>. This hides only that ID here, leaving other IDs alone. "
                        "If no ID is fully displaced, including partial overlap, use separate=true.",
                    )
            if request.actor == "extractor" and any(
                self.was_forgotten(item) for item in {source_id(source) for source in fact.sources} if item
            ):
                return WriteOutcome("rejected", message="The source was forgotten during extraction.")
            self.store.insert_fact(fact)
            self._log(request.actor, "create", fact.id, None, fact.to_dict())
            if superseded is not None:
                old = superseded.evolve(
                    status="superseded", superseded_by=fact.id, valid_to=now,
                    updated_at=now, revision=superseded.revision + 1,
                )
                self.store.replace_fact(old, expected_revision=superseded.revision)
                self._log(request.actor, "supersede", old.id, superseded.to_dict(), old.to_dict(), f"by {fact.id}")
        scored = sorted(
            ((similarity(content, item.content), item) for item in candidates if item.id != request.supersedes),
            key=lambda pair: pair[0],
            reverse=True,
        )
        related = () if request.create_only or request.separate else tuple(
            item for score, item in scored[:3] if score >= RELATED_SIMILARITY
        )

        if status == "quarantined":
            message = (
                f"{fact.id} came from tool output, not from the user, so it is quarantined: it is not recalled until "
                "the user confirms it in the memory console. Unconfirmed items are deleted after 7 days"
            )
            return WriteOutcome("quarantined", fact=fact, message=message, related=related)
        notes = [f"saved {fact.id} ({fact.tier}, {fact.origin}, sensitivity={fact.sensitivity})"]
        if omitted_reason:
            notes.append(omitted_reason)
        if request.pin and tier != "pinned":
            notes.append("not pinned: could not verify the user's wording; do not claim it was pinned or create a duplicate")
        if moved_to:
            notes.append("sensitive personal information is kept in the global space, not in a project")
        if related:
            notes.append("similar facts exist; if one is now wrong, pass its id as supersedes next time")
        return WriteOutcome(
            "created", fact=fact, message="; ".join(notes), related=related,
            superseded=superseded.id if superseded else "", moved_to=moved_to,
        )

    def _merge_markers(self, existing: Fact, markers: Sequence[str], actor: str) -> Fact | None:
        """A repeat may name more things to protect; never fewer."""
        merged = tuple(normalize_markers([*existing.markers, *markers]))
        if merged == existing.markers:
            return None
        updated = existing.evolve(markers=merged, updated_at=self._stamp(), revision=existing.revision + 1)
        self.store.replace_fact(updated, expected_revision=existing.revision)
        self._log(actor, "update", existing.id, existing.to_dict(), updated.to_dict())
        return updated

    def update_fact(
        self,
        fact_id: str,
        *,
        actor: str = "agent",
        expected_revision: int | None = None,
        content: str | None = None,
        why: str | None = None,
        kind: str | None = None,
        tier: str | None = None,
        markers: Sequence[str] | None = None,
        shareable: bool | None = None,
    ) -> Fact:
        if actor == "extractor":
            raise MemoryServiceError("automatic extraction must use write_fact with supersedes")
        current = self.store.get_fact(fact_id)
        if current is None or current.status == "deleted":
            raise MemoryServiceError(f"no such fact: {fact_id}")
        if current.status == "superseded":
            raise MemoryServiceError(f"{fact_id} was superseded by {current.superseded_by}; update that one")
        changes: dict[str, Any] = {}
        if content is not None:
            text = str(content).strip()
            if actor != "user":
                raise MemoryServiceError(f"to change content use memory_write with supersedes={fact_id} in the same space")
            if not text:
                raise MemoryServiceError("content is empty; use memory_forget to remove a fact")
            if len(text) > MAX_FACT_CHARS:
                raise MemoryServiceError(f"content is longer than {MAX_FACT_CHARS} characters")
            if find_secrets(text):
                raise MemoryServiceError("looks like a credential; credentials are never stored")
            changes["content"] = text
            changes["origin"] = "user_stated"
            changes["markers"] = tuple(normalize_markers([*current.markers, *extract_markers(text)]))
        if why is not None:
            changes["why"] = str(why).strip()[:MAX_WHY_CHARS]
        if why is not None or markers is not None:
            metadata = "\n".join([changes.get("why", ""), *(markers or ())])
            if find_secrets(metadata):
                raise MemoryServiceError("looks like a credential; credentials are never stored")
            if actor != "user" and looks_sensitive(metadata):
                raise MemoryServiceError("use memory_write with supersedes for sensitive details")
        if actor == "user" and (content is not None or why is not None or markers is not None):
            changes["sensitivity"] = classify_sensitivity(
                "\n".join([changes.get("content", current.content), changes.get("why", current.why),
                           *(markers if markers is not None else current.markers)]),
                subject=current.subject, space_type=space_type_of(current.space_id), hint=current.sensitivity,
            )
        if kind is not None:
            if kind not in FACT_KINDS:
                raise MemoryServiceError(f"kind must be one of {', '.join(FACT_KINDS)}")
            changes["kind"] = kind
        if tier is not None:
            if tier not in TIERS:
                raise MemoryServiceError("tier must be pinned, indexed or archived")
            if tier == "pinned" and changes.get("origin", current.origin) not in USER_ORIGINS:
                raise MemoryServiceError("only facts the user stated can be pinned")
            changes["tier"] = tier
        if markers is not None:
            changes["markers"] = tuple(normalize_markers([*markers, *extract_markers(changes.get("content", current.content))]))
        if shareable is not None:
            if actor != "user":
                raise MemoryServiceError("only the user can mark a fact shareable")
            changes["shareable"] = bool(shareable)
        if not changes:
            return current
        updated = current.evolve(**changes, updated_at=self._stamp(), revision=current.revision + 1)
        with self.store.transaction():
            self.store.replace_fact(updated, expected_revision=expected_revision if expected_revision is not None else current.revision)
            self._log(actor, "update", fact_id, current.to_dict(), updated.to_dict())
        self._bump(invalidate_resident=current.is_user_preference and updated.tier != current.tier)
        return updated

    def confirm_fact(self, fact_id: str) -> Fact:
        """User action: accept a quarantined or inferred fact as their own."""
        current = self.store.get_fact(fact_id)
        inferred = current is not None and current.status == "active" and current.origin == "agent_inferred"
        if current is None or not (inferred or current.status == "quarantined"):
            raise MemoryServiceError(f"{fact_id} is not waiting for confirmation")
        updated = current.evolve(
            status="active", origin="user_confirmed", tier="indexed",
            updated_at=self._stamp(), revision=current.revision + 1,
        )
        with self.store.transaction():
            self.store.replace_fact(updated, expected_revision=current.revision)
            self._log("user", "confirm", fact_id, current.to_dict(), updated.to_dict())
        self._bump()
        return updated

    def get_fact(self, fact_id: str) -> Fact | None:
        return self.store.get_fact(fact_id)

    def list_facts(self, *, space_ids: Sequence[str] | None = None, statuses: Sequence[str] | None = ("active",)) -> list[Fact]:
        return self.store.list_facts(space_ids=space_ids, statuses=statuses)

    def protected_facts(self) -> list[Fact]:
        """Every fact the egress check guards, across all spaces."""
        return self.store.list_facts(space_ids=None, statuses=["active", "superseded"])

    def touch(self, fact_ids: Sequence[str]) -> None:
        try:
            self.store.touch_facts(list(fact_ids), self._stamp())
        except Exception:
            logger.debug("memory touch failed", exc_info=True)

    # forgetting --------------------------------------------------------

    def forget(self, target_id: str, *, actor: str = "agent", reason: str = "") -> list[str]:
        """Erase the target and its linked history in one transaction."""
        # A caller-supplied reason can repeat precisely what is being erased.
        del reason
        with self.store.transaction():
            if target_id.startswith("f-"):
                fact = self.store.get_fact(target_id)
                if fact is None or fact.status == "deleted":
                    raise MemoryServiceError(f"no such fact: {target_id}")
                scope = fact.space_id
            elif target_id.startswith("ep-"):
                episode = self.store.get_episode(target_id)
                if episode is None:
                    raise MemoryServiceError(f"no such episode: {target_id}")
                scope = episode.space_id
            elif target_id.startswith("c-"):
                commitment = self.store.get_commitment(target_id)
                if commitment is None:
                    raise MemoryServiceError(f"no such commitment: {target_id}")
                scope = commitment.space_id
            else:
                raise MemoryServiceError(f"unknown memory id: {target_id}")

            facts = self.store.list_facts(space_ids=[scope], statuses=["active", "superseded", "quarantined"])
            episodes = (
                self.store.list_episodes(project_ids=[scope.removeprefix("repo:")])
                if scope.startswith("repo:") else []
            )
            removed = forget_targets(target_id, facts, episodes)
            for item in removed:
                if item.startswith("ep-"):
                    if not self.store.delete_episode(item):
                        raise MemoryServiceError(f"no such episode: {item}")
                elif item.startswith("c-"):
                    if not self.store.delete_commitment(item):
                        raise MemoryServiceError(f"no such commitment: {item}")
                else:
                    self.store.purge_fact(item)
                self.store.scrub_changes(item)
                self._log(actor, "forget", item, None, None, scope=scope)
            self._drop_lessons_from(removed, episodes)
            revision = uuid.uuid4().hex
            self.store.set_meta("last_forget", revision)
        self._last_forget = revision
        self._erase_residue()
        self._bump(invalidate_resident=True)
        return removed

    def _erase_residue(self) -> None:
        """Retried after later writes until the files no longer hold erased content."""
        try:
            self._residue_pending = not self.store.erase_residue()
        except Exception as exc:
            self._residue_pending = True
            logger.warning("memory_erase_failed type=%s", type(exc).__name__)
        if self._residue_pending:
            logger.info("memory_erase_deferred")

    def refresh_forgets(self) -> None:
        """A console or another session may use a separate connection to this store."""
        latest = self.store.get_meta("last_forget")
        if latest != self._last_forget:
            self._last_forget = latest
            self._bump(invalidate_resident=True)

    def was_forgotten(self, item_id: str) -> bool:
        if not item_id:
            return False
        changes = self.store.list_changes(target_id=item_id, limit=1)
        return bool(changes and changes[0].action == "forget")

    # episodes ----------------------------------------------------------

    def save_episode(self, episode: EpisodeRecord) -> EpisodeRecord:
        if episode.project_id:
            self.ensure_repo_space(episode.project_id, episode.project_root)
        with self.store.transaction():
            if self.was_forgotten(episode.id) or self.was_forgotten(episode.memory_fact_id):
                raise MemoryServiceError("Cannot restore a forgotten memory from a delayed turn.")
            saved = self.store.save_episode(episode)
        self._bump()
        return saved

    def add_lessons(self, episode_id: str, lessons: Sequence[Lesson]) -> int:
        """Attach lessons to a stored episode. Returns how many were kept."""
        with self.store.transaction():
            episode = self.store.get_episode(episode_id)
            known = {item.lesson for item in episode.lessons} if episode is not None else set()
            fresh = [
                item for item in lessons
                if item.lesson not in known and not any(self.was_forgotten(source_id(ref)) for ref in item.sources)
            ]
            if episode is None or not fresh:
                return 0
            kept = (*episode.lessons, *fresh)[:MAX_EPISODE_LESSONS]
            self.store.replace_episode(replace(episode, lessons=kept))
        self._bump()
        return len(kept) - len(episode.lessons)

    def _drop_lessons_from(self, removed: Sequence[str], episodes: Sequence[EpisodeRecord]) -> None:
        """A lesson goes with any episode it was learned from, wherever it is kept."""
        gone = set(removed)
        for episode in episodes:
            if episode.id in gone:
                continue
            kept = tuple(item for item in episode.lessons if not gone & {source_id(ref) for ref in item.sources})
            if len(kept) != len(episode.lessons):
                self.store.replace_episode(replace(episode, lessons=kept))
                # A compaction logged a full copy that undoing it would bring back.
                self.store.scrub_changes(episode.id)

    def discard_episodes(self, episode_ids: Sequence[str], *, session_id: str) -> list[str]:
        """Delete this session's episodes of turns the user rewound. Facts stay.

        Episodes are not change-logged when saved, so none is logged here. The
        forget marker moves so other sessions drop recall they cached.
        """
        removed: list[str] = []
        projects: set[str] = set()
        with self.store.transaction():
            for episode_id in dict.fromkeys(episode_ids):
                episode = self.store.get_episode(episode_id)
                if episode is not None and episode.session_id == session_id and self.store.delete_episode(episode_id):
                    # Compaction logged a full snapshot that a revert could restore.
                    self.store.scrub_changes(episode_id)
                    removed.append(episode_id)
                    projects.add(episode.project_id)
            if removed:
                self._drop_lessons_from(removed, self.store.list_episodes(project_ids=sorted(projects)))
                revision = uuid.uuid4().hex
                self.store.set_meta("last_forget", revision)
        if removed:
            self._last_forget = revision
            self._erase_residue()
            self._bump(invalidate_resident=True)
        return removed

    def get_episode(self, episode_id: str) -> EpisodeRecord | None:
        return self.store.get_episode(episode_id)

    def list_episodes(self, *, project_ids: Sequence[str] | None = None, limit: int | None = None) -> list[EpisodeRecord]:
        return self.store.list_episodes(project_ids=project_ids, limit=limit)

    def read_evidence(self, episode: EpisodeRecord) -> list[Any]:
        if self.evidence_source is None or not episode.evidence:
            return []
        try:
            return list(self.evidence_source.load(episode.evidence))
        except Exception as exc:
            logger.info("episode_evidence failure_type=%s", type(exc).__name__)
            return []

    # commitments -------------------------------------------------------

    def local_now(self) -> datetime:
        return self.clock().astimezone()

    def due_in(self, minutes: int) -> str:
        """Local due time a given number of whole minutes from now."""
        if isinstance(minutes, bool) or not isinstance(minutes, int) or not 1 <= minutes <= MAX_DUE_MINUTES:
            raise MemoryServiceError(f"in_minutes must be between 1 and {MAX_DUE_MINUTES}")
        return relative_due(self.clock(), minutes)

    def _refuse_past(self, due: str) -> None:
        moment = due_time(due)
        if moment is not None and moment < self.clock():
            now = self.local_now()
            raise MemoryServiceError(
                f"Nothing saved: {due} has already passed (it is now {now:%Y-%m-%dT%H:%M}, {now:%A}, local time). "
                "Ask the user which later time they mean."
            )

    def create_commitment(
        self, content: str, *, space_id: str, due: str = "", actor: str = "agent", source_episode: str = "",
        separate: bool = False, model_checks: bool = False, readable_space_ids: Sequence[str] = (),
    ) -> Commitment:
        text = " ".join(str(content or "").split())
        if not text:
            raise MemoryServiceError("content is empty")
        if len(text) > MAX_COMMITMENT_CHARS:
            raise MemoryServiceError(f"content is longer than {MAX_COMMITMENT_CHARS} characters")
        if find_secrets(text):
            raise MemoryServiceError("looks like a credential; credentials are never stored")
        if self.store.get_space(space_id) is None:
            raise MemoryServiceError(f"unknown space: {space_id}")
        try:
            due_value = normalize_due(due)
        except CommitmentError as exc:
            raise MemoryServiceError(str(exc)) from exc
        # Serialize the check and insert across sessions sharing the store.
        with self.store.transaction():
            if model_checks:
                # A past time would fire at once; the model cannot see the clock.
                self._refuse_past(due_value)
                if not separate:
                    same = next((
                        item for item in self.store.list_commitments(space_ids=[space_id], statuses=["open"])
                        if item.content == text or (due_value and due_time(item.due) == due_time(due_value))
                    ), None)
                    if same is not None:
                        # A one-off save grants no access to reminders already in that topic.
                        if same.space_id not in readable_space_ids:
                            raise MemoryServiceError("Nothing saved. Open the topic to check existing reminders.")
                        raise MemoryServiceError(
                            f"Nothing saved: {same.id} is already open ({same.content!r}, due {same.due or 'none'}). "
                            "If the user means that reminder, do not create another; use commitment_update to change "
                            "it. If it is a different one, call again with separate=true."
                        )
            now = self._stamp()
            item = Commitment(f"c-{uuid.uuid4().hex[:16]}", space_id, text, "open", now, now, due_value, source_episode)
            self.store.save_commitment(item)
            self._log(actor, "create", item.id, None, item.to_dict())
        self._bump()
        return item

    def update_commitment(
        self, commitment_id: str, *, actor: str = "agent", status: str | None = None, due: str | None = None,
        content: str | None = None, model_checks: bool = False,
    ) -> Commitment:
        current = self.store.get_commitment(commitment_id)
        if current is None:
            raise MemoryServiceError(f"no such commitment: {commitment_id}")
        changes: dict[str, Any] = {}
        if status is not None:
            if status not in {"open", "done", "dismissed"}:
                raise MemoryServiceError("status must be open, done or dismissed")
            changes["status"] = status
        if due is not None:
            try:
                target = normalize_due(due)
                # Editors may round-trip 09:15 as 09:15:00. Keep the occurrence key.
                changes["due"] = current.due if target and due_time(target) == due_time(current.due) else target
                if model_checks and changes["due"] != current.due:
                    self._refuse_past(changes["due"])
            except CommitmentError as exc:
                raise MemoryServiceError(str(exc)) from exc
        if content is not None:
            text = " ".join(str(content).split())
            if not text or find_secrets(text):
                raise MemoryServiceError("content is empty or looks like a credential")
            changes["content"] = text[:MAX_COMMITMENT_CHARS]
        if not changes:
            return current
        updated = current.evolve(**changes, updated_at=self._stamp())
        with self.store.transaction():
            self.store.save_commitment(updated)
            self._log(actor, "update", commitment_id, current.to_dict(), updated.to_dict())
        self._bump()
        return updated

    def get_commitment(self, commitment_id: str) -> Commitment | None:
        return self.store.get_commitment(commitment_id)

    def list_commitments(self, *, space_ids: Sequence[str] | None = None, statuses: Sequence[str] | None = None) -> list[Commitment]:
        return self.store.list_commitments(space_ids=space_ids, statuses=statuses)

    def deliver_reminders(self, space_ids: Sequence[str], notify: Callable[[Commitment], bool]) -> None:
        """Claim by deadline, then notify outside the database transaction."""
        now = self.clock()
        for item in self.store.pending_reminders(space_ids, now.timestamp()):
            if not reminder_due(item, now):
                continue
            token = uuid.uuid4().hex
            stamp = self.clock().timestamp()
            if not self.store.claim_reminder(item, token, stamp, stamp + REMINDER_LEASE_SECONDS):
                continue
            delivered = False
            try:
                current = self.store.get_commitment(item.id)
                if (
                    current is not None and current.space_id == item.space_id
                    and current.due == item.due and reminder_due(current, self.clock())
                ):
                    delivered = notify(current)
            finally:
                self.store.finish_reminder(token, delivered=delivered)

    # search and read ---------------------------------------------------

    def search(
        self,
        query: str,
        *,
        space_ids: Sequence[str],
        types: Sequence[str] = ("fact", "episode", "commitment"),
        limit: int = 10,
        include_inactive: bool = False,
    ) -> list[SearchHit]:
        space_set = list(dict.fromkeys(space_ids))
        documents: list[tuple[SearchHit, str]] = []
        texts: dict[str, str] = {}
        if "fact" in types:
            statuses = ["active", "superseded", "quarantined"] if include_inactive else ["active"]
            for fact in self.store.list_facts(space_ids=space_set, statuses=statuses):
                hit = SearchHit(fact.id, "fact", fact.space_id, fact.summary, 0.0, fact.created_at, fact.status)
                documents.append((hit, " ".join([fact.content, fact.why, *fact.markers, fact.kind])))
                texts.update(embedded_texts([fact], ()) if fact.is_active else {})
        if "episode" in types:
            project_ids = [item.split(":", 1)[1] for item in space_set if item.startswith("repo:")]
            for episode in self.store.list_episodes(project_ids=project_ids):
                pieces = episode_fact_pieces(episode)
                summary = f"{episode.created_at[:10]} {episode.status}: {' '.join(episode.goal.split())[:110]}"
                text = " ".join([episode.goal, episode.goal, episode.outcome, pieces["errors"], pieces["objects"], pieces["names"], pieces["lessons"]])
                texts.update(embedded_texts((), [episode]))
                documents.append((SearchHit(episode.id, "episode", episode.space_id, summary, 0.0, episode.created_at, episode.status), text))
        if "commitment" in types:
            statuses = None if include_inactive else ["open"]
            for item in self.store.list_commitments(space_ids=space_set, statuses=statuses):
                due = f" (due {item.due})" if item.due else ""
                documents.append((SearchHit(item.id, "commitment", item.space_id, item.content[:110] + due, 0.0, item.created_at, item.status), item.content))
        if not documents:
            return []
        terms = tokenize(query or "")
        if not terms:
            ranked = sorted(documents, key=lambda pair: pair[0].created_at, reverse=True)
            return [hit for hit, _text in ranked[:limit]]
        scores = bm25_scores([tokenize(text) for _hit, text in documents], terms)
        ranked_scores = sorted(
            ((score, hit) for score, (hit, _text) in zip(scores, documents, strict=True) if score > 0),
            key=lambda pair: (pair[0], pair[1].created_at),
            reverse=True,
        )
        hits = [replace(hit, score=score) for score, hit in ranked_scores]
        near = self.vectors.closest(query, texts)[:(limit + 1) // 2] if self.vectors is not None else []
        if not near:
            return hits[:limit]
        found = {hit.id: hit for hit in hits}
        by_meaning = {hit.id: replace(hit, match="meaning") for hit, _text in documents if hit.id in near}
        return [(found.get(item) or by_meaning[item]) for item in fuse([hit.id for hit in hits], near)[:limit]]

    # change log --------------------------------------------------------

    def changes(
        self, *, limit: int = 100, target_id: str = "", scopes: Sequence[str] | None = None
    ) -> list[ChangeRecord]:
        return self.store.list_changes(limit=limit, target_id=target_id, scopes=scopes)

    def get_change(self, change_id: int) -> ChangeRecord | None:
        return self.store.get_change(change_id)

    def revert(self, change_id: int, *, actor: str = "user") -> ChangeRecord:
        with self.store.transaction():
            change = self.store.get_change(change_id)
            if change is None:
                raise MemoryServiceError(f"no such change: {change_id}")
            if change.reverted:
                raise MemoryServiceError(f"change {change_id} was already reverted")
            if change.action == "forget":
                raise MemoryServiceError("a forget cannot be undone; the content was not kept")
            if change.before is None and change.after is None:
                raise MemoryServiceError("this record was forgotten; its content was not kept")
            target = change.target_id
            if target.startswith("f-"):
                current = self.store.get_fact(target)
                if change.before is None:
                    if current is not None:
                        self.store.purge_fact(target)
                else:
                    restored = Fact.from_dict(change.before)
                    if current is None:
                        self.store.insert_fact(restored.evolve(revision=restored.revision + 1))
                    else:
                        self.store.replace_fact(restored.evolve(revision=current.revision + 1))
            elif target.startswith("ep-") and change.before is not None:
                restored_episode = EpisodeRecord.from_dict(change.before)
                if self.was_forgotten(restored_episode.memory_fact_id):
                    raise MemoryServiceError("this episode belongs to a forgotten fact")
                if self.store.get_episode(target) is None:
                    self.store.save_episode(restored_episode)
                else:
                    self.store.replace_episode(restored_episode)
            elif target.startswith("c-"):
                if change.before is None:
                    self.store.delete_commitment(target)
                else:
                    self.store.save_commitment(Commitment.from_dict(change.before))
            else:
                raise MemoryServiceError("this change cannot be reverted")
            self.store.mark_reverted(change_id)
            record = self._log(actor, "revert", target, change.after, change.before, f"revert #{change_id}")
        self._bump()
        return record

    # consolidation -----------------------------------------------------

    def consolidate_if_due(self) -> list[ChangeRecord]:
        last = self.store.get_meta("last_consolidated_at") or ""
        now = self.clock()
        if last:
            try:
                previous = datetime.fromisoformat(last)
                if (now - previous).total_seconds() < CONSOLIDATION_INTERVAL_HOURS * 3600:
                    return []
            except ValueError:
                pass
        return self.consolidate()

    def consolidate(self) -> list[ChangeRecord]:
        """Tier changes, expiry, duplicate merges, episode compaction, commitment expiry."""
        now = self.clock()
        stamp = _iso(now)
        changes: list[ChangeRecord] = []
        with self.store.transaction():
            facts = self.store.list_facts(statuses=["active", "quarantined"])
            for fact in facts:
                action = fact_lifecycle(fact, now)
                if action is None:
                    continue
                if action.action == "delete":
                    self.store.purge_fact(fact.id)
                    changes.append(self._log("consolidation", "delete", fact.id, fact.to_dict(), None, action.reason))
                    continue
                tier = "indexed" if action.action == "promote" else "archived"
                updated = fact.evolve(tier=tier, updated_at=stamp, revision=fact.revision + 1)
                self.store.replace_fact(updated)
                changes.append(self._log("consolidation", action.action, fact.id, fact.to_dict(), updated.to_dict(), action.reason))
            changes.extend(self._merge_duplicates(stamp))
            for episode in self.store.list_episodes():
                if not episode_should_compact(episode, now):
                    continue
                compacted = replace(
                    episode, tools=(), agents=(), evidence=(), plan={}, verification=(),
                    outcome=episode.outcome[:600], compacted=True,
                )
                self.store.replace_episode(compacted)
                changes.append(self._log("consolidation", "compact", episode.id, episode.to_dict(), compacted.to_dict(), "older than 30 days"))
            for item in self.store.list_commitments():
                step = commitment_lifecycle(item, now)
                if step == "expire":
                    updated_item = item.evolve(status="expired", updated_at=stamp)
                    self.store.save_commitment(updated_item)
                    changes.append(self._log("consolidation", "expire", item.id, item.to_dict(), updated_item.to_dict(), "overdue"))
                elif step == "delete":
                    self.store.delete_commitment(item.id)
                    changes.append(self._log("consolidation", "delete", item.id, item.to_dict(), None, "closed long ago"))
            self.store.set_meta("last_consolidated_at", stamp)
        if changes:
            self._bump(invalidate_resident=any(change.action in {"merge", "demote", "promote"} for change in changes))
        return changes

    def _merge_duplicates(self, stamp: str) -> list[ChangeRecord]:
        changes: list[ChangeRecord] = []
        for keeper, fact in duplicate_pairs(self.store.list_facts(statuses=["active"])):
            merged = fact.evolve(status="superseded", superseded_by=keeper.id, valid_to=stamp, updated_at=stamp, revision=fact.revision + 1)
            self.store.replace_fact(merged)
            changes.append(self._log("consolidation", "merge", fact.id, fact.to_dict(), merged.to_dict(), f"same as {keeper.id}"))
        return changes


def _decision_candidates(proposal: Fact, candidates: Sequence[Fact]) -> tuple[Fact, ...]:
    """Facts to show the model; word overlap picks what to show, not what it means.

    A user's preferences in one space are few and often reworded, so any shared
    word is enough to show one of them.
    """
    def shown(score: float, item: Fact) -> bool:
        return score >= DECISION_SIMILARITY or (score > 0 and proposal.is_user_preference and item.is_user_preference)

    scored = sorted(
        ((decision_similarity(proposal.content, item.content), item) for item in candidates if item.status == "active"),
        key=lambda pair: pair[0], reverse=True,
    )
    return tuple(item for score, item in scored if shown(score, item))[:MAX_DECISION_CANDIDATES]


def _scope_of(snapshot: dict[str, Any] | None) -> str:
    """The space a fact, commitment or episode snapshot belongs to."""
    if not snapshot:
        return ""
    space = snapshot.get("space_id")
    if isinstance(space, str) and space:
        return space
    project = snapshot.get("project_id")
    return repo_space_id(project) if isinstance(project, str) and project else ""


__all__ = ["CONSOLIDATION_INTERVAL_HOURS", "MemoryService", "MemoryServiceError"]

