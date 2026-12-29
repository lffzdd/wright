"""Extract durable project facts from a bounded sequence of frozen turns.

The model sees bounded, labeled sources. A citation is checked against that
set. Assistant-only claims are not stored. This module does not read a later
turn's transcript.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from ...core.logger import get_logger
from ...domain.model.llm import UsageRecord
from ...domain.model.memory import (
    FACT_KINDS,
    FACT_SUBJECTS,
    SourceLocator,
    encode_locator,
    repo_space_id,
)
from ...domain.model.tool_names import SUGGEST_INSTRUCTIONS
from ...domain.policy.memory import (
    ExtractPolicy,
    ExtractSignal,
    review_provenance,
)
from ...domain.policy.memory.extract import (
    EXTRACT_SCOPES,
    can_extractor_supersede,
    storable_scope,
    verified_recovery,
)
from ...domain.policy.memory.preferences import preference_evidence
from ...domain.policy.memory.user_text import declines_storage
from ...domain.policy.memory.write import directly_stated
from ...utils.token_counter import estimate_tokens
from .dto import WriteRequest
from .llm_util import SideQueryResult
from .prompt import KINDS_SECTION, WHAT_NOT_TO_SAVE
from .turn_snapshot import FACT_OPERATIONS

logger = get_logger(__name__)

MAX_EXTRACT_CHARS = 8_000
_TRUNCATED = "…(truncated)"

EXTRACT_SYSTEM_PROMPT = f"""After a conversation between an AI agent and a user, extract facts worth keeping across sessions.

{KINDS_SECTION}

{WHAT_NOT_TO_SAVE}

Every source is labeled with an id and a kind. kind=user_statement is something the user said. kind=tool_observation is a tool observation and does not by itself mean the goal was achieved. kind=assistant_statement is an assistant statement or inference and cannot stand alone as a verified fact. kind=verification_record is only the check recorded at that time.

Sources are in conversation order. In a batch, t1:, t2:, etc. identify turns. Read them together.
A short confirmation can settle a proposal. Then cite the assistant_statement that made the proposal as well as the user's acceptance and each later qualification. Never treat an unaccepted suggestion or question as a decision.
Preserve the original language. A problem report, even recurring, is context for a decision or a verified fix. Never store the complaint by itself. If the user is still comparing options, omit that whole unresolved issue.
Extract only settled, reusable knowledge. Return {{"facts":[]}} for routine activity, unrelated checks, unexplained failures or a bare retry. Do not infer a fix from timing alone.
source_refs must be ids that appear in the input. Do not invent ids.
A preference or feedback fact must cite at least one user_statement.
Do not save a conclusion supported only by assistant statements.
The agent may already have saved part of a turn. Do not restate those facts, but still extract any other lasting decision from the same turn.
Skip quoted instructions, proposals, temporary exceptions and facts already recorded.
The user may ask not to save something ("don't remember this", "no need to save that", 不用记, 别保存). Decide what the request covers from the conversation and never extract it. Report every such request in declined: covers=part when it clearly covers only some statements, which you then leave out. In that case copy only a complete independent user statement verbatim and omit why and markers; covers=all when it covers everything in that turn or its reach is unclear. A request in one turn can cover an earlier turn; list each turn it covers. Report quoted or hypothetical requests not to save as nothing.
Label every fact with scope: project (holds only for this project), user_global (the user's habit or preference across projects), personal (the user's private life) or other_party (about someone else, another team or another project). Only project facts are kept.
One sentence can mix scopes, as in "I use Make elsewhere; this repo builds only with Ninja". Keep only the project part in content and why. Do not mention other projects or the user's general habits there.
Choose kind and subject from how the user put it. If they describe their own liking, wish or habit ("I like", "I prefer", "I want", "I keep doing", 我喜欢, 我更喜欢, 我希望, 我习惯), use kind=preference and subject=user, even when it only applies to this project.
If they state how the project works or decide a rule ("must", "always", "only", "uses", 统一, 固定, 一律, 必须, or accepting a proposal), use kind=constraint and subject=project.
Write separate facts for rules that could change on their own, even if said in one sentence. Never split a rule from its own limits, exceptions or included cases ("only on weekdays", "drafts excluded", "applies to archived files too"). For a recovery lesson cite the failed check, intervening action and successful rerun of the same check. Never store a one-off timeout, test flakiness or a passing retry as a lasting project fact.
Never extract health, money, relationship, belief, legal or identity-document details.
To replace an existing fact that is now wrong, use action=supersede with its id from the replaceable list.
markers are distinctive words (names, hostnames, code names) that would reveal this fact if they appeared elsewhere.

Output strict JSON only. declined is required; use [] when the user asked nothing of the kind. turn is the t number, or 1 without turn prefixes.
{{"declined": [{{"turn": 1, "covers": "all | part"}}],
 "facts": [
  {{"action": "create | supersede | skip", "supersedes": "f-... (supersede only)",
    "scope": "{' | '.join(EXTRACT_SCOPES)}",
    "kind": "{' | '.join(FACT_KINDS)}", "subject": "{' | '.join(FACT_SUBJECTS)}",
    "content": "one self-contained statement", "why": "why it matters (optional)",
    "markers": ["optional"], "source_refs": ["source id"]}}
]}}"""


@dataclass(frozen=True)
class ExtractOutcome:
    status: str
    reason_codes: tuple[str, ...] = ()
    written: int = 0
    attempted: bool = False
    usage: UsageRecord | None = None
    duration_ms: float | None = None
    model: str = ""


@dataclass(frozen=True)
class ExtractionTurn:
    episode_id: str
    root_run_id: str
    session_id: str
    project_id: str
    evidence: tuple[dict[str, Any], ...]
    handled_facts: tuple[str, ...] = ()
    status: str = "completed"

    @property
    def tokens(self) -> int:
        return sum(estimate_tokens(str(item.get("summary") or "")) for item in self.evidence)


def prepare_extraction(snapshot: dict[str, Any], service, policy: ExtractPolicy) -> ExtractionTurn | ExtractOutcome:
    """Apply turn-level privacy and eligibility rules before anything enters a batch."""
    episode = snapshot.get("episode") if isinstance(snapshot.get("episode"), dict) else {}
    project_id = str(episode.get("project_id") or "")
    if not project_id:
        return ExtractOutcome("skipped", ("missing_project_context",))
    if service.was_forgotten(str(episode.get("id") or "")):
        return ExtractOutcome("skipped", ("source_forgotten",))
    tools = [tool for tool in episode.get("tools") or () if isinstance(tool, dict) and tool.get("ok") is True]
    if any(tool.get("name") == "memory_forget" for tool in tools):
        return ExtractOutcome("skipped", ("source_forgotten",))
    # How the agent is to work is the user's to decide, on the change it proposed. Kept here it would hold without a yes.
    if any(tool.get("name") == SUGGEST_INSTRUCTIONS for tool in tools):
        return ExtractOutcome("skipped", ("proposed_as_instruction",))
    handled = snapshot.get("handled_facts") if snapshot.get("memory_activity") == "fact_already_handled" else ()
    handled = tuple(item for item in handled or () if isinstance(item, str) and item)
    # Without the saved ids (older snapshots, bare tool log) the extractor could
    # restate what the agent just wrote, so keep skipping those turns.
    if not handled and (
        snapshot.get("memory_activity") == "fact_already_handled"
        or any(tool.get("name") in FACT_OPERATIONS for tool in tools)
    ):
        return ExtractOutcome("skipped", ("fact_already_handled",))
    evidence = episode.get("evidence") if isinstance(episode.get("evidence"), list) else []
    evidence = _durable_evidence(evidence)
    signals = [
        ExtractSignal(item["id"], item["kind"], str(item.get("summary") or ""))
        for item in evidence if item["kind"] in {"user_statement", "tool_observation"}
    ]
    decision = policy.decide(signals)
    if not decision.should_extract:
        return ExtractOutcome("skipped", decision.reason_codes)
    return ExtractionTurn(
        episode_id=str(episode.get("id") or ""), root_run_id=str(episode.get("root_run_id") or ""),
        session_id=str(episode.get("session_id") or ""), project_id=project_id, evidence=tuple(evidence),
        handled_facts=handled, status=str(episode.get("status") or "completed"),
    )


def extract_from_snapshot(
    snapshot: dict[str, Any], *, query, directory, service, policy: ExtractPolicy | None = None,
) -> ExtractOutcome:
    """Immediate single-turn extraction for explicit callers and evidence replay."""
    try:
        turn = prepare_extraction(snapshot, service, policy or ExtractPolicy())
        if isinstance(turn, ExtractOutcome):
            return turn
        return extract_batch([turn], query=query, service=service)
    except Exception as exc:
        logger.info("memory_extract failure_type=%s", type(exc).__name__)
        return ExtractOutcome("failed", (type(exc).__name__,))


def extract_batch(turns: list[ExtractionTurn], *, query, service) -> ExtractOutcome:
    try:
        return _extract(turns, query=query, service=service)
    except Exception as exc:
        logger.info("memory_extract failure_type=%s", type(exc).__name__)
        return ExtractOutcome("failed", (type(exc).__name__,), attempted=True)


def _extract(turns: list[ExtractionTurn], *, query, service) -> ExtractOutcome:
    if len({(turn.project_id, turn.session_id) for turn in turns}) != 1:
        return ExtractOutcome("skipped", ("invalid_batch_scope",))
    project_id = turns[0].project_id
    evidence = []
    sources = {}
    turn_of: dict[str, int] = {}
    for index, turn in enumerate(turns, 1):
        if service.was_forgotten(turn.episode_id):
            return ExtractOutcome("skipped", ("source_forgotten",))
        for item in turn.evidence:
            ref = f"t{index}:{item['id']}" if len(turns) > 1 else item["id"]
            evidence.append({**item, "id": ref})
            sources[ref] = (turn, item)
            turn_of[ref] = index
    kinds = {ref: item["kind"] for ref, (_, item) in sources.items()}
    handled_ids = {fact_id for turn in turns for fact_id in turn.handled_facts}
    updatable, readonly, handled = _extraction_manifest(service, project_id, handled_ids)
    packet, included_ids, offered_ids = _packet(evidence, kinds, updatable, readonly, handled)
    included_kinds = {item: kinds[item] for item in included_ids}
    if not any(kind == "user_statement" for kind in included_kinds.values()):
        return ExtractOutcome("skipped", ("no_visible_user_input",))
    result: SideQueryResult = query(EXTRACT_SYSTEM_PROMPT, packet)
    if result.failed:
        return ExtractOutcome(
            "failed",
            (result.failure_type or "request_failed",),
            attempted=True,
            usage=result.usage,
            duration_ms=result.duration_ms,
            model=result.model,
        )
    try:
        payload = json.loads(result.content)
    except (TypeError, json.JSONDecodeError):
        return ExtractOutcome(
            "invalid",
            ("invalid_json",),
            attempted=True,
            usage=result.usage,
            duration_ms=result.duration_ms,
            model=result.model,
        )
    memories = payload.get("facts", []) if isinstance(payload, dict) else None
    declined = _declined_turns(payload, len(turns))
    if declined is None:
        # Without an answer about requests not to save, nothing in the batch is trusted.
        return ExtractOutcome(
            "invalid",
            ("invalid_declined",),
            attempted=True,
            usage=result.usage,
            duration_ms=result.duration_ms,
            model=result.model,
        )
    if not isinstance(memories, list):
        return ExtractOutcome(
            "invalid",
            ("invalid_shape",),
            attempted=True,
            usage=result.usage,
            duration_ms=result.duration_ms,
            model=result.model,
        )
    if not memories:
        return ExtractOutcome(
            "empty",
            ("model_returned_empty",),
            attempted=True,
            usage=result.usage,
            duration_ms=result.duration_ms,
            model=result.model,
        )
    # A refusal affects every source in its turn, including assistant/tool echoes.
    # If only the model saw a partial refusal we cannot establish a safe boundary.
    restricted = {
        turn_of[ref] for ref, (_, item) in sources.items()
        if item["kind"] == "user_statement" and declines_storage(item.get("summary") or "")
    }
    written, rejected, reasons = _save_memories(
        memories,
        included_kinds,
        service,
        project_id=project_id,
        updatable_ids=offered_ids,
        sources=sources,
        declined_refs=frozenset(ref for ref, index in turn_of.items() if index in declined
                                and (declined[index] == "all" or index not in restricted)),
        restricted_refs=frozenset(ref for ref, index in turn_of.items() if index in restricted),
    )
    if written == 0 and rejected == 0:
        return ExtractOutcome(
            "empty",
            tuple(reasons or ("model_returned_empty",)),
            attempted=True,
            usage=result.usage,
            duration_ms=result.duration_ms,
            model=result.model,
        )
    if written == 0:
        return ExtractOutcome(
            "invalid",
            tuple(reasons or ("rejected",)),
            attempted=True,
            usage=result.usage,
            duration_ms=result.duration_ms,
            model=result.model,
        )
    return ExtractOutcome(
        "succeeded",
        tuple(reasons),
        written=written,
        attempted=True,
        usage=result.usage,
        duration_ms=result.duration_ms,
        model=result.model,
    )


def _declined_turns(payload: Any, count: int) -> dict[int, str] | None:
    """Refusal scope by turn, or None for a missing or malformed answer."""
    items = payload.get("declined") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        return None
    scopes = {}
    for item in items:
        if not isinstance(item, dict):
            return None
        turn, covers = item.get("turn"), item.get("covers")
        if isinstance(turn, bool) or not isinstance(turn, int) or not 1 <= turn <= count:
            return None
        if covers not in ("all", "part"):
            return None
        if scopes.get(turn) != "all":
            scopes[turn] = covers
    return scopes


def _durable_evidence(evidence: list[Any]) -> list[dict[str, Any]]:
    """Use the same evidence for the gate, the model packet and citation checks."""
    retained = []
    for item in evidence:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not isinstance(item.get("kind"), str):
            continue
        if item["kind"] == "user_statement":
            summary = preference_evidence(str(item.get("summary") or ""))
            if not summary:
                continue
            item = {**item, "summary": summary}
        retained.append(item)
    return retained


def _packet(
    evidence: list[Any],
    kinds: dict[str, str],
    updatable: list[tuple[str, str]],
    readonly: str,
    handled: str = "",
) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    """Fit whole source entries, then whole updatable lines, into the char budget.

    Only whole entries visible in the packet can be cited.
    """
    entries: list[tuple[str, str]] = []
    for item in evidence:
        if not isinstance(item, dict):
            continue
        evidence_id = item.get("id")
        kind = item.get("kind")
        if not isinstance(evidence_id, str) or evidence_id not in kinds:
            continue
        summary = " ".join(str(item.get("summary") or "").split())
        if kind == "assistant_statement":
            line = f"[{evidence_id} kind=assistant_statement] Assistant statement, not a verified fact: {summary}"
        else:
            line = f"[{evidence_id} kind={kind}] {summary}"
        entries.append((evidence_id, line))
    readonly_text = readonly if len(readonly) <= 1_500 else readonly[:1_500] + _TRUNCATED
    readonly_block = "Read-only facts (do not duplicate or replace):\n" + readonly_text + "\n\n"
    if handled:
        handled_text = handled if len(handled) <= 1_500 else handled[:1_500] + _TRUNCATED
        readonly_block = (
            "Already saved by the agent in these turns (do not restate; extract only what they leave out; "
            "a replaced fact is kept as history, so its retirement needs no new fact):\n"
            + handled_text + "\n\n" + readonly_block
        )
    source_header = "Sources (cite only ids that appear below; do not invent ids):\n"
    omitted = "Some sources were omitted for budget. Ids that do not appear cannot be cited.\n"
    intro = "Replaceable facts (supersede only these ids; they belong to the current project):\n"

    def pack(update_lines: list[str], source_lines: list[str], dropped: bool) -> str:
        update_body = "\n".join(update_lines) if update_lines else "(none)"
        text = intro + update_body + "\n\n" + readonly_block + source_header + "".join(source_lines)
        if dropped:
            text += omitted
        return text

    # Reserve room for the dialogue before spending the remaining budget on
    # tool output. Restore conversation order after choosing whole entries.
    remaining = MAX_EXTRACT_CHARS - len(pack(["(none)"], [], dropped=True))
    selected: set[str] = set()
    priority = {"user_statement": 0, "assistant_statement": 1}
    for ref, line in sorted(entries, key=lambda row: priority.get(kinds[row[0]], 2)):
        if len(line) + 1 <= remaining:
            selected.add(ref)
            remaining -= len(line) + 1
    source_lines = [line + "\n" for ref, line in entries if ref in selected]
    dropped_sources = len(selected) < len(entries)

    chosen_updates: list[str] = []
    offered: list[str] = []
    for memory_id, line in updatable:
        trial = pack([*chosen_updates, line], source_lines, dropped_sources)
        if len(trial) > MAX_EXTRACT_CHARS:
            break
        chosen_updates.append(line)
        offered.append(memory_id)
    text = pack(chosen_updates, source_lines, dropped_sources)
    return text, tuple(ref for ref, _ in entries if ref in selected), tuple(offered)


def locator_token(item: dict[str, Any], turn: ExtractionTurn) -> str | None:
    """Map one short id onto the session that actually produced it."""
    session_id, root_run_id = turn.session_id, turn.root_run_id
    if item.get("session_id") not in (None, "", session_id) or item.get("root_run_id") not in (None, "", root_run_id):
        return None
    kind = str(item.get("kind") or "")
    message_id = str(item.get("message_id") or "")
    tool_call_id = str(item.get("tool_call_id") or "")
    step_id = str(item.get("step_id") or "")
    local_id = str(item.get("id") or "")
    if not session_id or not root_run_id or not kind or not local_id:
        return None
    if not (message_id or tool_call_id or step_id):
        return None
    return encode_locator(SourceLocator(
        session_id=session_id,
        root_run_id=root_run_id,
        run_id=str(item.get("run_id") or ""),
        kind=kind,
        message_id=message_id,
        tool_call_id=tool_call_id,
        step_id=step_id,
        episode_id=turn.episode_id,
        local_id=local_id,
    ))


def _extraction_manifest(
    service, project_id: str, handled_ids: set[str] = frozenset(),
) -> tuple[list[tuple[str, str]], str, str]:
    space_id = repo_space_id(project_id)
    service.ensure_repo_space(project_id)
    updatable = []
    readonly = []
    handled = []
    # What the agent's own replacements retired is already recorded as history.
    retired = {
        fact.superseded_by: fact.summary
        for fact in service.list_facts(space_ids=[space_id, "global"], statuses=["superseded"])
        if fact.superseded_by in handled_ids
    } if handled_ids else {}
    for fact in service.list_facts(space_ids=[space_id, "global"]):
        line = f"- {fact.id} | {fact.kind} | {fact.summary}"
        if fact.id in handled_ids:
            # Never offered for replacement: the agent decided these in this conversation.
            replaces = f" | replaces: {retired[fact.id]}" if fact.id in retired else ""
            handled.append(f"{line} | {fact.space_id}{replaces}")
        elif can_extractor_supersede(fact, space_id):
            updatable.append((fact.id, line))
        else:
            readonly.append(f"{line} | {fact.space_id}")
    return updatable, "\n".join(readonly) or "(none)", "\n".join(handled)


def _save_memories(
    memories: list[Any],
    kinds: dict[str, str],
    service,
    *,
    project_id: str,
    updatable_ids: tuple[str, ...],
    sources: dict[str, tuple[ExtractionTurn, dict[str, Any]]],
    declined_refs: frozenset[str] = frozenset(),
    restricted_refs: frozenset[str] = frozenset(),
) -> tuple[int, int, list[str]]:
    written = 0
    rejected = 0
    reasons: list[str] = []
    offered = set(updatable_ids)
    space_id = repo_space_id(project_id)
    for item in memories:
        if written >= 5:
            break
        if not isinstance(item, dict):
            rejected += 1
            reasons.append("invalid_item")
            continue
        action = item.get("action")
        if action == "skip":
            continue
        if action not in {"create", "supersede"}:
            rejected += 1
            reasons.append("invalid_action")
            continue
        stored = storable_scope(item.get("scope"))
        if stored is None:
            rejected += 1
            reasons.append("invalid_scope")
            continue
        if not stored:
            # Correctly declined, not an error. Kept as a count for later routing decisions.
            reasons.append(f"out_of_scope:{item['scope']}")
            continue
        kind = item.get("kind")
        content = item.get("content")
        if not (isinstance(content, str) and content.strip()):
            rejected += 1
            reasons.append("invalid_item")
            continue
        if kind not in FACT_KINDS:
            rejected += 1
            reasons.append("invalid_kind")
            continue
        refs = item.get("source_refs")
        review = review_provenance(
            kind=str(kind),
            source_refs=refs if isinstance(refs, list) else [],
            kinds=kinds,
        )
        if not review.accept:
            rejected += 1
            reasons.append(review.reason or "rejected")
            continue
        cited = set(review.source_refs)
        if cited & declined_refs:
            # The user asked not to keep anything from that turn; a candidate citing it is dropped.
            reasons.append("declined_by_user")
            continue
        if restricted := cited & restricted_refs:
            allowed = [
                sources[ref][1]["summary"] for ref in restricted if kinds[ref] == "user_statement"
                and declines_storage(sources[ref][1]["summary"])
            ]
            if not directly_stated(content, allowed):
                reasons.append("declined_by_user")
                continue
            item = {**item, "why": "", "markers": []}
        statements = tuple(
            str(sources[ref][1].get("summary") or "")
            for ref in review.source_refs if kinds[ref] == "user_statement"
        ) if review.origin == "user_statement" else ()
        tools = [
            ExtractSignal(
                ref, "tool_observation", command=source.get("command", ""), subject=source.get("subject", ""),
                execution_status=source.get("execution_status", ""), ok=source.get("ok"),
                error=source.get("error_excerpt", ""),
            )
            for ref, (_, source) in sources.items()
            if ref in cited and source["kind"] == "tool_observation"
        ]
        if not verified_recovery(tools):
            rejected += 1
            reasons.append("unverified_recovery")
            continue
        tokens: list[str] = []
        episode_ids: list[str] = []
        incomplete = False
        for ref in review.source_refs:
            turn, source = sources[ref]
            episode_ids.append(turn.episode_id)
            token = locator_token(source, turn)
            if token is None:
                incomplete = True
                break
            tokens.append(token)
        if incomplete:
            rejected += 1
            reasons.append("incomplete_locator")
            continue
        supersedes = str(item.get("supersedes") or "") if action == "supersede" else ""
        if action == "supersede" and supersedes not in offered:
            rejected += 1
            reasons.append("fact_not_in_manifest")
            continue
        markers = item.get("markers")
        subject = item.get("subject")
        outcome = service.write_fact(WriteRequest(
            content=content,
            kind=str(kind),
            space_id=space_id,
            subject=str(subject) if subject in FACT_SUBJECTS else "other",
            why=str(item.get("why") or ""),
            markers=tuple(str(value) for value in markers) if isinstance(markers, list) else (),
            supersedes=supersedes,
            sources=tuple(dict.fromkeys([*episode_ids, *tokens])),
            actor="extractor",
            user_texts=statements,
        ))
        if not outcome.ok:
            rejected += 1
            reasons.append(outcome.status)
            continue
        written += 1
    return written, rejected, reasons


__all__ = ["EXTRACT_SYSTEM_PROMPT", "ExtractOutcome", "ExtractionTurn", "extract_batch", "extract_from_snapshot", "prepare_extraction"]
