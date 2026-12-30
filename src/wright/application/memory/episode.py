"""Map one finished session turn into an EpisodeRecord. No I/O."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ...core.paths import project_id
from ...domain.model.memory import (
    EPISODE_ID_RE,
    EPISODE_SCHEMA_VERSION,
    FACT_ID_RE,
    MAX_EPISODE_OUTCOME_CHARS,
    EpisodeRecord,
    EpisodeStoreError,
    EvidenceRef,
)
from ...domain.policy.memory.user_text import user_statements
from .turn_snapshot import (
    bounded_outcome,
    current_goal,
    flatten_agents,
    memory_only_writes,
    real_user_texts,
    root_run_identity,
    terminal_status,
    turn_evidence,
    turn_handled_facts,
    turn_links,
    turn_memory_activity,
    turn_pauses_memory,
    turn_tools,
    turn_usage,
    turn_verification,
)


def episode_id_for_root_run(root_run_id: str) -> str:
    """Stable id for one root run. Repeating finalize keeps this id."""
    safe = re.sub(r"[^A-Za-z0-9_-]", "-", root_run_id).strip("-")
    if not safe:
        raise EpisodeStoreError("cannot derive an episode id from root_run_id")
    episode_id = f"ep-{safe}"[:184]
    if EPISODE_ID_RE.fullmatch(episode_id) is None:
        raise EpisodeStoreError("invalid episode id")
    return episode_id


def episode_from_session(
    session_state: Any,
    final_answer: str | None,
    *,
    termination_reason: str | None = None,
    prior_outcome: str = "",
    topic: str = "",
) -> EpisodeRecord:
    """Slice the active user turn. It belongs to ``topic``, else to the project of ``project_root``."""
    root_run_id, _active_run_id = root_run_identity(session_state)
    if not root_run_id:
        raise EpisodeStoreError("cannot record an episode without a root run")
    status, reason = terminal_status(
        session_state, termination_reason=termination_reason
    )
    if status not in {"completed", "failed", "cancelled"}:
        raise EpisodeStoreError(f"cannot record a run that has not finished, status: {status}")
    outcome = bounded_outcome(final_answer)
    if prior_outcome and outcome and prior_outcome not in outcome:
        outcome = f"{prior_outcome}\n{outcome}"[:MAX_EPISODE_OUTCOME_CHARS]
    elif prior_outcome and not outcome:
        outcome = prior_outcome[:MAX_EPISODE_OUTCOME_CHARS]
    project_root = Path(
        getattr(session_state, "project_root", None) or session_state.workspace_dir
    ).expanduser().resolve()
    start = int(getattr(session_state, "active_turn_start_step", 0))
    end = int(getattr(session_state, "step_count", start))
    root_turn_id = str(getattr(session_state, "agent_root_turn_id", "") or "")
    return EpisodeRecord(
        id=episode_id_for_root_run(root_run_id),
        session_id=str(session_state.session_id),
        goal=current_goal(session_state),
        status=status,  # type: ignore[arg-type]
        outcome=outcome,
        started_step=start,
        ended_step=end,
        created_at=datetime.now(timezone.utc).isoformat(),
        plan=session_state.plan_manager.snapshot(),
        tools=turn_tools(session_state),
        agents=flatten_agents(session_state, root_turn_id),
        verification=turn_verification(session_state),
        usage=turn_usage(session_state),
        evidence=tuple(EvidenceRef.from_dict(item) for item in turn_evidence(session_state)),
        version=EPISODE_SCHEMA_VERSION,
        project_id="" if topic else project_id(project_root),
        project_root="" if topic else str(project_root),
        topic=topic,
        root_run_id=root_run_id,
        termination_reason=reason,
        links={key: tuple(value) for key, value in turn_links(session_state).items()},
    )


def _remaining_evidence(
    episode: EpisodeRecord, texts: list[str], targets: tuple[dict, ...],
) -> tuple[EvidenceRef, ...]:
    """No single parent for deletion. Pass only complete unsaved statements to extraction."""
    evidence = tuple(item for item in episode.evidence if item.kind == "user_statement")
    if not targets:
        return evidence
    if [item.summary for item in evidence] != texts:
        return ()
    # Only subtract exact statements, never guess a match to a paraphrase.
    # user_statements consumes the period before a space in English.
    saved = {str(item.get("content") or "").removesuffix(".") for item in targets}
    statements = [tuple(part.strip() for part in user_statements(text)) for text in texts]
    if not all(saved) or not saved.issubset(part.removesuffix(".") for parts in statements for part in parts):
        return ()
    return tuple(
        replace(item, summary=summary)
        for item, parts in zip(evidence, statements, strict=True)
        if (summary := "\n".join(part for part in parts if part.removesuffix(".") not in saved))
    )


def snapshot_from_session(
    session_state: Any,
    final_answer: str | None,
    *,
    termination_reason: str | None = None,
    prior_outcome: str = "",
    topic: str = "",
) -> dict[str, Any] | None:
    """Freeze a turn of one project, or of the personal ``topic``, before deferral, including memory tool outcomes."""
    if turn_pauses_memory(session_state):
        return None
    activity = turn_memory_activity(session_state, topic)
    if activity in ("personal_space", "other_projects", "forgotten"):
        # Both the goal and the answer would be visible to recall in a space they do not belong to.
        return None
    episode = episode_from_session(
        session_state,
        final_answer,
        termination_reason=termination_reason,
        prior_outcome=prior_outcome,
        topic=topic,
    )
    texts = real_user_texts(session_state)
    writes = None if episode.agents else memory_only_writes(session_state)
    if writes is not None:
        if writes.rejected or any(item["space_id"] != episode.space_id for item in writes.targets):
            return None
        ids = {item["id"] for item in writes.targets}
        if len(ids) == 1 and FACT_ID_RE.fullmatch(next(iter(ids))):
            episode = replace(episode, memory_fact_id=ids.pop())
        else:
            remaining = _remaining_evidence(episode, texts, writes.targets)
            if not remaining:
                return None
            texts = [item.summary for item in remaining]
            episode = replace(episode, goal="", outcome="", tools=(), plan={}, links={},
                              verification=(), evidence=remaining)
    return {
        "root_turn_id": str(getattr(session_state, "agent_root_turn_id", "") or ""),
        "user_texts": texts,
        "memory_activity": activity,
        "handled_facts": list(turn_handled_facts(session_state)) if activity == "fact_already_handled" else [],
        "episode": episode.to_dict(),
    }


__all__ = ["episode_from_session", "episode_id_for_root_run", "snapshot_from_session"]
