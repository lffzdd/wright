"""Extract what lasts from a bounded sequence of frozen turns of one project or topic.

One question to the model gives facts, how far the user's matters are, and which
plain conversations are worth keeping as episodes.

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
    GLOBAL_SPACE_ID,
    EpisodeRecord,
    EpisodeStoreError,
    Matter,
    SourceLocator,
    encode_locator,
    fact_kind,
    repo_space_id,
)
from ...domain.model.tool_names import SUGGEST_INSTRUCTIONS
from ...domain.policy.memory import (
    ExtractPolicy,
    ExtractSignal,
    review_provenance,
)
from ...domain.policy.memory.extract import (
    OUTER_SCOPES,
    can_extractor_supersede,
    matter_space,
    own_scope,
    storable_scope,
    verified_recovery,
)
from ...domain.policy.memory.matter import same_matter
from ...domain.policy.memory.preferences import preference_evidence, preference_sources
from ...domain.policy.memory.user_text import declines_storage
from ...domain.policy.memory.write import directly_stated
from ...utils.token_counter import estimate_tokens
from .dto import WriteRequest
from .llm_util import SideQueryResult
from .prompt import KINDS_SECTION, WHAT_NOT_TO_SAVE
from .service import MemoryServiceError
from .turn_snapshot import FACT_OPERATIONS

logger = get_logger(__name__)

MAX_EXTRACT_CHARS = 8_000
MAX_MATTERS_SHOWN = 20
MAX_MATTER_CHARS = 2_000
MAX_MATTERS_SAVED = 5
_TRUNCATED = "…(truncated)"

_PROJECT_SCOPES = """Label every fact with scope: project (holds only for this project), user_global (the user's habit or preference across projects), personal (the user's private life) or other_party (about someone else, another team or another project). Project and user_global facts are kept.
One sentence can mix scopes, as in "I use Make elsewhere; this repo builds only with Ninja". Put only the project part in the project fact. Do not mention other projects or the user's general habits there."""

_EVERYWHERE = """Use user_global only for a rule about how the user wants things done wherever they work, such as how to reply. For one they stated as lasting, even in passing, copy their complete sentence exactly. A habit you only work out from what they did or repeatedly asked for needs at least two turns that show it. Where they are now, what they ask for this once, and their opinions are none."""

_TOPIC_SCOPES = """This conversation belongs to a topic of the user's own, such as a trip, a renovation or a course. Label every fact with scope: topic (about this topic, including the user's own wishes, choices and circumstances in it, also those that always hold: how they like to travel belongs to a trip), user_global (a habit or preference that has nothing to do with the topic, such as how to reply), personal (their private life outside this topic) or other_party (about someone else and not needed here). Topic and user_global facts are kept. subject is user or other, never project."""


def extract_system_prompt(own: str) -> str:
    """The instructions for a project, or for a personal topic."""
    scopes = " | ".join((own, *OUTER_SCOPES))
    return f"""After a conversation between an AI agent and a user, extract what is worth keeping across sessions: facts, how far the user's matters are, and which talk to keep.

{KINDS_SECTION}

{WHAT_NOT_TO_SAVE}

Every source is labeled with an id and a kind. kind=user_statement is something the user said. kind=tool_observation is a tool observation and does not by itself mean the goal was achieved. kind=assistant_statement is an assistant statement or inference and cannot stand alone as a verified fact. kind=verification_record is only the check recorded at that time.

Sources are in conversation order. In a batch, t1:, t2:, etc. identify turns. Read them together.
A short confirmation can settle a proposal. Then cite the assistant_statement that made the proposal as well as the user's acceptance and each later qualification. Never treat an unaccepted suggestion or question as a decision.
Preserve the original language. A problem report, even recurring, is context for a decision or a verified fix. Never store the complaint by itself. If the user is still comparing options, omit that whole unresolved issue.
Extract only settled, reusable knowledge. Leave facts empty for routine activity, unrelated checks, unexplained failures or a bare retry. Do not infer a fix from timing alone.
source_refs must be ids that appear in the input. Do not invent ids.
A rule with subject=user must cite at least one user_statement.
Do not save a conclusion supported only by assistant statements.
The agent may already have saved part of a turn. Do not restate those facts, but still extract any other lasting decision from the same turn.
Skip quoted instructions, proposals, temporary exceptions and facts already recorded.
The user may ask not to save something ("don't remember this", "no need to save that", 不用记, 别保存). Decide what the request covers from the conversation and never extract it. Report every such request in declined: covers=part when it clearly covers only some statements, which you then leave out. In that case copy only a complete independent user statement verbatim and omit why and markers; covers=all when it covers everything in that turn or its reach is unclear. A request in one turn can cover an earlier turn; list each turn it covers. Report quoted or hypothetical requests not to save as nothing.
{_TOPIC_SCOPES if own == "topic" else _PROJECT_SCOPES}
{_EVERYWHERE}
Choose kind and subject from how the user put it. If they describe their own liking, wish or habit ("I like", "I prefer", "I want", "I keep doing", 我喜欢, 我更喜欢, 我希望, 我习惯), use kind=rule and subject=user, even when it only applies to this project.
If they state how the project works or decide a rule ("must", "always", "only", "uses", 统一, 固定, 一律, 必须, or accepting a proposal), use kind=rule and subject=project.
What is only good to know, with nothing to follow, is kind=reference.
Write separate facts for rules that could change on their own, even if said in one sentence. Never split a rule from its own limits, exceptions or included cases ("only on weekdays", "drafts excluded", "applies to archived files too"). For a recovery lesson cite the failed check, intervening action and successful rerun of the same check. Never store a one-off timeout, test flakiness or a passing retry as a lasting project fact.
Never extract health, money, relationship, belief, legal or identity-document details.
To replace an existing fact that is now wrong, use action=supersede with its id from the replaceable list.
markers are distinctive words (names, hostnames, code names) that would reveal this fact if they appeared elsewhere.

## Matters

A matter is something the user has under way: they have started it, or clearly said they will do it, and it is not finished when these turns end. Keep it only if it would help to know on another day how far it is. The rules about progress above are for facts: progress goes here.
- Not a matter: an idea or a wish ("maybe Japan some day"), a question, what these turns finished, a step of work the agent simply goes on with, something that a reminder or schedule was set for, or a suggestion the user did not take up.
- One matter per undertaking, not per step: a trip with its hotel and flights is one. If a listed matter is about it, even in other words, use action=update with its id. Use open only when none is.
- progress is how far it is now, as a whole, in one or two sentences: what is done and decided, including what still holds of the old text. next is what the user has left to do, only as far as they said or clearly implied. Never invent steps.
- Use action=close when the user says it is done or given up; say how it ended in progress.
- Write dates as calendar dates. Use the user's language and exact names and values.
- Of work on code, keep only what the files and git do not show: what was tried and dropped, what was chosen but not begun, what waits on someone.
- scope works as for facts, but a matter of the user's own life (scope=personal) is kept too, outside this space.
- Cite the sources that show it, including at least one user_statement or tool_observation. What the user declined to save is never a matter.

## Talk to keep

keep lists the t numbers of turns without any tool_observation that the user may want to look back at: something was worked out, compared, planned or explained at length for them. Not greetings, short questions with a known answer, or text to be used once.{"" if own == "topic" else " Not talk about the user's private life."}

Output strict JSON only. declined is required; use [] when the user asked nothing of the kind. turn is the t number, or 1 without turn prefixes.
{{"declined": [{{"turn": 1, "covers": "all | part"}}],
 "facts": [
  {{"action": "create | supersede | skip", "supersedes": "f-... (supersede only)",
    "scope": "{scopes}",
    "kind": "{' | '.join(FACT_KINDS)}", "subject": "{' | '.join(FACT_SUBJECTS)}",
    "content": "one self-contained statement", "why": "why it matters (optional)",
    "markers": ["optional"], "source_refs": ["source id"]}}
 ],
 "matters": [
  {{"action": "open | update | close", "id": "m-... (update and close only)", "scope": "{scopes}",
    "title": "what it is, in a few words", "progress": "how far it is now", "next": "what is left (optional)",
    "source_refs": ["source id"]}}
 ],
 "keep": []}}"""


EXTRACT_SYSTEM_PROMPT = extract_system_prompt("project")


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
    space_id: str
    evidence: tuple[dict[str, Any], ...]
    handled_facts: tuple[str, ...] = ()
    status: str = "completed"
    # A plain conversation, stored only if the extractor finds it worth keeping.
    unsaved: dict[str, Any] | None = None

    @property
    def tokens(self) -> int:
        return sum(estimate_tokens(str(item.get("summary") or "")) for item in self.evidence)


def prepare_extraction(snapshot: dict[str, Any], service, policy: ExtractPolicy) -> ExtractionTurn | ExtractOutcome:
    """Apply turn-level privacy and eligibility rules before anything enters a batch."""
    episode = snapshot.get("episode") if isinstance(snapshot.get("episode"), dict) else {}
    project_id = str(episode.get("project_id") or "")
    space_id = str(episode.get("topic") or "") or (repo_space_id(project_id) if project_id else "")
    if not space_id:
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
        session_id=str(episode.get("session_id") or ""), space_id=space_id, evidence=tuple(evidence),
        handled_facts=handled, status=str(episode.get("status") or "completed"),
        unsaved=episode if snapshot.get("unsaved") else None,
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
    if len({(turn.space_id, turn.session_id) for turn in turns}) != 1:
        return ExtractOutcome("skipped", ("invalid_batch_scope",))
    space_id = turns[0].space_id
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
    updatable, readonly, handled = _extraction_manifest(service, space_id, handled_ids)
    matters = _known_matters(service, space_id)
    packet, included_ids, offered_ids = _packet(
        evidence, kinds, updatable, readonly, handled, matters=_matters_block(service, matters),
    )
    included_kinds = {item: kinds[item] for item in included_ids}
    if not any(kind == "user_statement" for kind in included_kinds.values()):
        return ExtractOutcome("skipped", ("no_visible_user_input",))
    result: SideQueryResult = query(extract_system_prompt(own_scope(space_id)), packet)

    def outcome(status: str, *reasons: str, written: int = 0) -> ExtractOutcome:
        return ExtractOutcome(
            status, reasons, written=written, attempted=True,
            usage=result.usage, duration_ms=result.duration_ms, model=result.model,
        )

    if result.failed:
        return outcome("failed", result.failure_type or "request_failed")
    try:
        payload = json.loads(result.content)
    except (TypeError, json.JSONDecodeError):
        return outcome("invalid", "invalid_json")
    if isinstance(payload, dict):
        for name in ("facts", "matters"):
            _name_turns(payload.get(name), list(sources))
    memories = payload.get("facts", []) if isinstance(payload, dict) else None
    declined = _declined_turns(payload, len(turns))
    if declined is None:
        # Without an answer about requests not to save, nothing in the batch is trusted.
        return outcome("invalid", "invalid_declined")
    if not isinstance(memories, list):
        return outcome("invalid", "invalid_shape")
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
        space_id=space_id,
        updatable_ids=offered_ids,
        sources=sources,
        declined_refs=frozenset(ref for ref, index in turn_of.items() if index in declined
                                and (declined[index] == "all" or index not in restricted)),
        restricted_refs=frozenset(ref for ref, index in turn_of.items() if index in restricted),
    )
    # What is left of a turn after a partial refusal cannot be told apart in a summary of how things stand.
    silent = restricted | set(declined)
    moved, refused, why = _save_matters(
        payload.get("matters"), included_kinds, service, space_id=space_id, known={item.id: item for item in matters},
        sources=sources, silent_refs=frozenset(ref for ref, index in turn_of.items() if index in silent),
    )
    written, rejected, reasons = written + moved, rejected + refused, [*reasons, *why]
    written += _keep_talk(payload.get("keep"), turns, silent, service)
    if written:
        return outcome("succeeded", *reasons, written=written)
    if rejected:
        return outcome("invalid", *(reasons or ["rejected"]))
    return outcome("empty", *(reasons or ["model_returned_empty"]))


def _name_turns(items: Any, refs: list[str]) -> None:
    """Put back the turn a model leaves out of a source id, as long as only one turn has that id."""
    turns: dict[str, list[str]] = {}
    for ref in refs:
        turns.setdefault(ref.split(":", 1)[-1], []).append(ref)
    for item in items if isinstance(items, list) else ():
        if isinstance(item, dict) and isinstance(item.get("source_refs"), list):
            item["source_refs"] = [
                turns[ref][0] if isinstance(ref, str) and ref not in refs and len(turns.get(ref, ())) == 1 else ref
                for ref in item["source_refs"]
            ]


def _known_matters(service, space_id: str) -> list[Matter]:
    """Open ones first. One that was put away can open again instead of being noted twice."""
    spaces = [space_id, GLOBAL_SPACE_ID]
    found = [
        *service.list_matters(space_ids=spaces),
        *service.list_matters(space_ids=spaces, statuses=["put_away"]),
    ]
    return found[:MAX_MATTERS_SHOWN]


def _matters_block(service, matters: list[Matter]) -> str:
    lines = []
    room = MAX_MATTER_CHARS
    for item in matters:
        line = f"- {item.id} | {item.status} | {item.updated_at[:10]} | {item.title}"
        line += f" | so far: {item.progress}" if item.progress else ""
        line += f" | next: {item.next_step}" if item.next_step else ""
        if len(line) > room:
            break
        lines.append(line)
        room -= len(line)
    today = service.clock().astimezone().date().isoformat()
    return f"Today is {today}.\nMatters already noted (update or close only these ids):\n" + ("\n".join(lines) or "(none)") + "\n\n"


def _save_matters(
    items: Any, kinds: dict[str, str], service, *, space_id: str, known: dict[str, Matter],
    sources: dict[str, tuple[ExtractionTurn, dict[str, Any]]], silent_refs: frozenset[str],
) -> tuple[int, int, list[str]]:
    """Each proposal on its own: one bad matter does not cost the others."""
    written = rejected = 0
    reasons: list[str] = []
    for item in items[:MAX_MATTERS_SAVED] if isinstance(items, list) else ():
        reason = _save_matter(item, kinds, service, space_id, known, sources, silent_refs)
        if not reason:
            written += 1
            continue
        rejected += 0 if reason in _LEFT_OUT else 1
        reasons.append(f"matter:{reason}")
    return written, rejected, reasons


# Rightly not kept, as opposed to an answer that could not be used.
_LEFT_OUT = frozenset({"declined_by_user", "out_of_scope", "unchanged"})


def _save_matter(
    item: Any, kinds: dict[str, str], service, space_id: str, known: dict[str, Matter],
    sources: dict[str, tuple[ExtractionTurn, dict[str, Any]]], silent_refs: frozenset[str],
) -> str:
    """Save one proposal; what kept it from being saved, or nothing."""
    if not isinstance(item, dict) or item.get("action") not in ("open", "update", "close"):
        return "invalid_item"
    refs = item.get("source_refs")
    review = review_provenance(kind="reference", source_refs=refs if isinstance(refs, list) else [], kinds=kinds)
    if not review.accept:
        return review.reason
    if set(review.source_refs) & silent_refs:
        return "declined_by_user"
    texts = {name: item.get(key) for name, key in (("title", "title"), ("progress", "progress"), ("next_step", "next"))}
    if any(value is not None and not isinstance(value, str) for value in texts.values()):
        return "invalid_item"
    cited = [sources[ref] for ref in review.source_refs]
    tokens = [locator_token(source, turn) for turn, source in cited]
    if None in tokens:
        return "incomplete_locator"
    learned = tuple(dict.fromkeys([*(turn.episode_id for turn, _source in cited), *tokens]))
    try:
        if item["action"] == "open":
            target = matter_space(item.get("scope"), space_id)
            if not target:
                return "invalid_scope" if target is None else "out_of_scope"
            again = same_matter(texts["title"] or "", [one for one in known.values() if one.space_id == target])
            if again is not None:
                service.change_matter(
                    again.id, actor="extractor", sources=learned, status="open",
                    progress=texts["progress"] or None, next_step=texts["next_step"] or "",
                )
                return ""
            service.open_matter(
                space_id=target, actor="extractor", sources=learned,
                **{name: value or "" for name, value in texts.items()},
            )
            return ""
        before = known.get(str(item.get("id") or ""))
        if before is None:
            return "matter_not_in_manifest"
        closing = item["action"] == "close"
        after = service.change_matter(
            before.id, actor="extractor", sources=learned, status="done" if closing else "open",
            title=texts["title"] or None, progress=texts["progress"] or None,
            # Left out on an update, there is nothing left that the user spoke of.
            next_step="" if closing else texts["next_step"] or "",
        )
        return "unchanged" if after.revision == before.revision else ""
    except MemoryServiceError as exc:
        logger.info("memory_matter refused reason=%s", type(exc).__name__)
        return "rejected"


def _keep_talk(numbers: Any, turns: list[ExtractionTurn], silent: set[int], service) -> int:
    """Store the conversations worth looking back at. A turn that did work is stored already."""
    kept = 0
    for index, turn in enumerate(turns, 1):
        if turn.unsaved is None or index in silent or not isinstance(numbers, list) or index not in numbers:
            continue
        try:
            service.save_episode(EpisodeRecord.from_dict(turn.unsaved))
            kept += 1
        except (EpisodeStoreError, MemoryServiceError) as exc:
            logger.info("memory_keep refused reason=%s", type(exc).__name__)
    return kept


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
    *,
    matters: str = "",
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
    readonly_block += matters
    source_header = "Sources (cite only ids that appear below; do not invent ids):\n"
    omitted = "Some sources were omitted for budget. Ids that do not appear cannot be cited.\n"
    intro = "Replaceable facts (supersede only these ids; they belong to this project or topic):\n"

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
    service, space_id: str, handled_ids: set[str] = frozenset(),
) -> tuple[list[tuple[str, str]], str, str]:
    if space_id.startswith("repo:"):
        service.ensure_repo_space(space_id.removeprefix("repo:"))
    updatable = []
    readonly = []
    handled = []
    # What the agent's own replacements retired is already recorded as history.
    retired = {
        fact.superseded_by: fact.summary
        for fact in service.list_facts(space_ids=[space_id, GLOBAL_SPACE_ID], statuses=["superseded"])
        if fact.superseded_by in handled_ids
    } if handled_ids else {}
    for fact in service.list_facts(space_ids=[space_id, GLOBAL_SPACE_ID]):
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
    space_id: str,
    updatable_ids: tuple[str, ...],
    sources: dict[str, tuple[ExtractionTurn, dict[str, Any]]],
    declined_refs: frozenset[str] = frozenset(),
    restricted_refs: frozenset[str] = frozenset(),
) -> tuple[int, int, list[str]]:
    written = 0
    rejected = 0
    reasons: list[str] = []
    offered = set(updatable_ids)
    own = own_scope(space_id)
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
        stored = storable_scope(item.get("scope"), own)
        if stored is None:
            rejected += 1
            reasons.append("invalid_scope")
            continue
        if not stored:
            # Correctly declined, not an error. Kept as a count for later routing decisions.
            reasons.append(f"out_of_scope:{item['scope']}")
            continue
        kind = fact_kind(item.get("kind"))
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
            subject=str(item.get("subject")),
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
        # What the user said for everywhere goes there. A habit that was only worked out stays
        # where it was seen, to be used when it bears on something, until they confirm it.
        habit = item["scope"] == "user_global"
        if habit and not (kind == "rule" and subject == "user"):
            reasons.append("out_of_scope:user_global")
            continue
        lasting = preference_sources(content, statements) if habit else ()
        if habit and statements and not lasting:
            reasons.append("one_time_request")
            continue
        everywhere = habit and action == "create" and directly_stated(content, lasting)
        outcome = service.write_fact(WriteRequest(
            content=content,
            kind=str(kind),
            space_id=GLOBAL_SPACE_ID if everywhere else space_id,
            set_by_user=bool(statements) and (everywhere or not habit),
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


__all__ = [
    "EXTRACT_SYSTEM_PROMPT", "ExtractOutcome", "ExtractionTurn", "extract_batch", "extract_from_snapshot",
    "extract_system_prompt", "prepare_extraction",
]
