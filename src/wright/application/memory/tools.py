"""Model-facing memory tools.

They parse arguments, call MemoryService through the session's MemoryManager,
and return a ToolResult. Rules live in the service and the domain policy, not
here. The model never chooses origin; the manager supplies this turn's user
text and tool output so the service can tell them apart.
"""

from __future__ import annotations

from typing import Any

from ...domain.model.memory import (
    FACT_KINDS,
    FACT_SUBJECTS,
    Commitment,
    EpisodeRecord,
    Fact,
)
from ...domain.model.tool import ToolAccess, ToolResult
from ...domain.model.tool_definition import Tool
from ...domain.policy.memory import due_time
from .dto import WriteOutcome, WriteRequest
from .manager import MemoryManager
from .service import MemoryServiceError

_KIND_HELP = (
    "feedback: a correction to your behavior, even when phrased as a future rule. Preserve the reason. "
    "preference: how the user likes things done. constraint: a binding project or process rule. "
    "fact: a personal attribute (including a health detail with explicit consent), object or project detail. "
    "reference: where an external resource lives and what it is for."
)

_SEARCH_TYPES = ("fact", "episode", "commitment")


def _read_access(arguments: dict[str, Any]) -> ToolAccess:
    return ToolAccess(
        frozenset({"internal_read"}),
        subject=str(arguments.get("id") or arguments.get("query") or ""),
        reason="read long-term memory",
    )


def _write_access(arguments: dict[str, Any]) -> ToolAccess:
    subject = str(arguments.get("id") or arguments.get("content") or arguments.get("name") or "")
    parts = arguments.get("additional_preferences")
    if isinstance(parts, list) and parts:
        subject = f"[{1 + len(parts)} preferences] " + " ".join([subject, *map(str, parts)])
    return ToolAccess(
        frozenset({"persistent_write"}),
        subject=subject[:200],
        risk_flags=("persistent_state",),
        reason="change cross-session memory",
    )


def _fail(message: str) -> ToolResult:
    return ToolResult.fail(message)


def _write_result(outcome: WriteOutcome, requested_space: str, *, proposed_why: str = "") -> ToolResult:
    """Report the actual change without turning a write into a read of older facts."""
    if outcome.status in {"rejected", "needs_user"}:
        return ToolResult.fail(outcome.message, outcome.to_dict(), summary="Not saved.")
    if outcome.status == "needs_decision":
        # Same readable space as the write; sensitive text stays out of the result.
        related = [
            {"id": item.id, "kind": item.kind, "subject": item.subject,
             **({"content": item.content} if item.sensitivity != "sensitive" else {})}
            for item in outcome.related
        ]
        return ToolResult.fail(outcome.message, {"status": outcome.status, "related": related},
                               summary="Not saved yet: decide how it relates to existing facts.")

    fact = outcome.fact
    # The service can merge protection markers on a duplicate, but it never
    # stores a new reason. Don't acknowledge a rule added only in that field.
    if (outcome.status == "duplicate" and fact is not None and fact.is_active
            and proposed_why and proposed_why != fact.why):
        return ToolResult.fail(
            "No new rule was saved. The content repeats an existing fact and the new why was discarded. "
            "For an exception, retry with separate=true and only the user's exact scoped rule in content. "
            "Otherwise skip the restatement.",
            {"status": "duplicate"}, summary="Duplicate. The new reason was not saved.",
        )
    # A duplicate in a closed topic deliberately carries no prior record.
    space = fact.space_id if fact else requested_space
    if space.startswith("personal:"):
        destination = f"personal topic {space.removeprefix('personal:')}"
    elif space.startswith("repo:"):
        destination = "this project"
    else:
        destination = "global memory"

    data: dict[str, Any] = {"status": outcome.status, "message": outcome.message}
    if fact is not None:
        record = {
            "id": fact.id, "space_id": fact.space_id, "kind": fact.kind, "subject": fact.subject,
            "tier": fact.tier, "status": fact.status, "origin": fact.origin,
            "sensitivity": fact.sensitivity, "revision": fact.revision,
        }
        if outcome.status == "created" and fact.sensitivity != "sensitive":
            record["content"] = fact.content
        data["fact"] = record
    if outcome.additional_facts:
        data["facts"] = [data["fact"], *(
            {"id": item.id, "space_id": item.space_id, "content": item.content}
            for item in outcome.additional_facts
        )]
    if outcome.related:
        data["related_ids"] = [item.id for item in outcome.related]
    if outcome.superseded:
        data["superseded"] = outcome.superseded
    if outcome.moved_to:
        data["moved_to"] = outcome.moved_to

    if fact is not None and fact.status == "quarantined":
        summary = f"Awaiting user confirmation in {destination}. Not available for recall."
    elif outcome.status == "duplicate":
        summary = f"Duplicate in {destination}. Existing record unchanged."
    elif outcome.superseded:
        summary = f"Replaced the previous entry in {destination}. The old version is inactive and kept in history."
    else:
        summary = f"Saved in {destination}."
    return ToolResult.success(data, summary=summary)


def build_memory_tools(manager: MemoryManager) -> list[Tool]:
    def guarded(call):
        def invoke(args: dict[str, Any], runtime: Any = None) -> ToolResult:
            if manager.memory_paused:
                return _fail("Long-term memory is paused for this turn. Do not retry.")
            return call(args, runtime)

        return invoke

    def read_result(data: dict[str, Any], space_ids: list[str]) -> ToolResult:
        bound = manager.repo_space_id
        other = {sid for sid in space_ids if sid.startswith("repo:") and sid != bound}
        if other:
            data["other_projects"] = {s.id: s.name for s in manager.service.list_spaces() if s.id in other}
        return ToolResult.success(data)

    def write(args: dict[str, Any], runtime: Any = None) -> ToolResult:
        del runtime
        try:
            space_id = manager.tool_write_space(str(args.get("space") or "").strip())
        except (MemoryServiceError, ValueError) as exc:
            return _write_result(WriteOutcome("rejected", message=str(exc)), "")
        user_texts, tool_texts = manager.turn_sources()
        markers = args.get("markers")
        request = WriteRequest(
            content=str(args.get("content") or ""),
            kind=str(args.get("kind") or ""),
            space_id=space_id,
            create_only=space_id not in manager.readable_space_ids,
            readable_space_ids=manager.readable_space_ids,
            subject=str(args.get("subject") or "other"),
            why=str(args.get("why") or ""),
            markers=tuple(str(item) for item in markers) if isinstance(markers, list) else (),
            pin=bool(args.get("pin", False)),
            sensitivity_hint="sensitive" if args.get("sensitive") else "",
            supersedes=str(args.get("supersedes") or ""),
            overrides=str(args.get("overrides") or ""),
            duplicate_of=str(args.get("duplicate_of") or ""),
            separate=bool(args.get("separate", False)),
            actor="agent",
            user_texts=user_texts,
            external_texts=tool_texts,
        )
        if "additional_preferences" in args:
            parts = args["additional_preferences"]
            if not isinstance(parts, list) or not parts or not all(isinstance(part, str) for part in parts):
                return _fail("additional_preferences requires a nonempty array of complete sentences.")
            return _write_result(manager.service.write_preferences(request, tuple(parts)), space_id)
        return _write_result(
            manager.write_agent_fact(request), space_id,
            proposed_why="" if request.duplicate_of else request.why.strip(),
        )

    def update(args: dict[str, Any], runtime: Any = None) -> ToolResult:
        del runtime
        fact_id = str(args.get("id") or "")
        pin = args.get("pin")
        tier = None if pin is None else ("pinned" if pin else "indexed")
        markers = args.get("markers")
        try:
            manager.tool_item(fact_id, write=True)
            fact = manager.service.update_fact(
                fact_id,
                actor="agent",
                expected_revision=args.get("expected_revision"),
                content=args.get("content"),
                why=args.get("why"),
                kind=args.get("kind"),
                tier=tier,
                markers=[str(item) for item in markers] if isinstance(markers, list) else None,
            )
        except (MemoryServiceError, ValueError) as exc:
            return _fail(str(exc))
        except Exception as exc:
            return _fail(f"update failed: {exc}")
        return ToolResult.success({"fact": fact.to_dict()})

    def forget(args: dict[str, Any], runtime: Any = None) -> ToolResult:
        del runtime
        try:
            item = manager.tool_item(str(args.get("id") or ""), write=True)
            removed = manager.service.forget(item.id, actor="agent")
        except MemoryServiceError as exc:
            return _fail(str(exc))
        return ToolResult.success({"removed": removed})

    def search(args: dict[str, Any], runtime: Any = None) -> ToolResult:
        del runtime
        try:
            spaces = manager.search_spaces(args.get("spaces"))
        except (MemoryServiceError, ValueError) as exc:
            return _fail(str(exc))
        types = args.get("types")
        chosen = tuple(item for item in (types if isinstance(types, list) else _SEARCH_TYPES) if item in _SEARCH_TYPES)
        limit = max(1, min(int(args.get("limit") or 10), 30))
        hits = manager.service.search(
            str(args.get("query") or ""),
            space_ids=spaces,
            types=chosen or _SEARCH_TYPES,
            limit=limit,
            include_inactive=bool(args.get("include_inactive", False)),
        )
        return read_result({"spaces": spaces, "results": [hit.to_dict() for hit in hits]}, spaces)

    def read(args: dict[str, Any], runtime: Any = None) -> ToolResult:
        del runtime
        item_id = str(args.get("id") or "")
        service = manager.service
        try:
            item = manager.tool_item(item_id, write=False)
        except MemoryServiceError as exc:
            return _fail(str(exc))
        if isinstance(item, Fact):
            service.touch([item_id])
            payload: dict[str, Any] = {"fact": item.to_dict()}
            if args.get("include_changes"):
                payload["changes"] = [change.to_dict() for change in service.changes(target_id=item_id, limit=20)]
        elif isinstance(item, EpisodeRecord):
            payload = {"episode": item.to_dict()}
            if args.get("include_evidence"):
                payload["evidence"] = [read.to_dict() for read in service.read_evidence(item)]
        else:
            payload = {"commitment": item.to_dict()}
        return read_result(payload, [item.space_id])

    def space(args: dict[str, Any], runtime: Any = None) -> ToolResult:
        del runtime
        action = str(args.get("action") or "list")
        if action in ("enter", "leave"):
            try:
                changed = manager.tool_switch(action, str(args.get("name") or "").strip())
            except (MemoryServiceError, ValueError) as exc:
                return _fail(str(exc))
            key = "entered" if action == "enter" else "left"
            return ToolResult.success({key: changed, "readable": list(manager.readable_space_ids)})
        spaces = manager.tool_spaces()
        return read_result({
            "current": manager.current_space_id,
            "readable": list(manager.readable_space_ids),
            "spaces": [item.to_dict() for item in spaces],
        }, [item.id for item in spaces])

    def _requested_due(args: dict[str, Any]) -> str:
        if args.get("in_minutes") is None:
            return str(args.get("due") or "")
        if args.get("due"):
            raise ValueError("Pass due or in_minutes, not both")
        minutes = args["in_minutes"]
        if isinstance(minutes, str) and minutes.strip().isdecimal():
            minutes = int(minutes)
        return manager.service.due_in(minutes)

    def _commitment_result(item: Commitment) -> ToolResult:
        # Keep UTC audit timestamps out of the local-time confirmation.
        now = manager.service.local_now()
        precision = "seconds" if now.second or now.microsecond else "minutes"
        local_now = now.replace(tzinfo=None).isoformat(timespec=precision)
        data: dict[str, Any] = {
            "commitment": {
                "id": item.id, "space_id": item.space_id, "content": item.content,
                "status": item.status, "due": item.due,
            },
            "now": f"{local_now} {now:%A}",
        }
        moment = due_time(item.due)
        if item.status == "open" and moment is not None:
            local = moment.astimezone()
            data["due_weekday"] = f"{local:%A}"
            summary = f"Reminder saved for {local.isoformat(timespec='seconds')} local time."
        else:
            summary = f"Commitment saved ({item.status}). No reminder scheduled."
        return ToolResult.success(data, summary=summary)

    def commitment_create(args: dict[str, Any], runtime: Any = None) -> ToolResult:
        del runtime
        try:
            space_id = manager.tool_write_space(str(args.get("space") or "").strip())
            item = manager.service.create_commitment(
                str(args.get("content") or ""), space_id=space_id, due=_requested_due(args),
                separate=bool(args.get("separate", False)), model_checks=True,
                readable_space_ids=manager.readable_space_ids,
            )
        except (MemoryServiceError, ValueError) as exc:
            return _fail(str(exc))
        return _commitment_result(item)

    def commitment_update(args: dict[str, Any], runtime: Any = None) -> ToolResult:
        del runtime
        try:
            current = manager.tool_item(str(args.get("id") or ""), write=True)
            item = manager.service.update_commitment(
                current.id,
                status=args.get("status"),
                due=_requested_due(args) if "in_minutes" in args else args.get("due"),
                content=args.get("content"),
                model_checks=True,
            )
        except (MemoryServiceError, ValueError) as exc:
            return _fail(str(exc))
        return _commitment_result(item)

    space_help = (
        'Where it applies: "current" (default: the entered personal space, else this project), '
        '"global" (about the user, everywhere), "repo" (this project), or the personal topic explicitly named for this save.'
    )
    tools = [
        Tool(
            name="memory_write",
            description=(
                "Save a self-contained fact to long-term memory. For multiple independent user preferences "
                "in one message put the first sentence in content and the others in additional_preferences. First check the memory already in your context: "
                "if a fact there says the same, do not write; if the new fact makes one no longer true, pass its id "
                "as supersedes. A project or topic preference replacing a global one here needs overrides. "
                "Use separate for an exception within one space. When related facts "
                "exist and you did not say how they relate, nothing is saved and they are shown to you. "
                "Origin and sensitivity are decided by the system: text copied from tool output is quarantined until "
                "the user confirms it, and sensitive personal details are refused unless the user asked you to "
                "remember them. Credentials are refused."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "content": {"type": "string", "description": "Keep related details of one decision together. Use original wording even if replying in another language. No extra rules."},
                    "additional_preferences": {
                        "type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 3,
                        "description": "Only for new independent user preferences in one space. Copy all sentences "
                        "verbatim in order, including punctuation. No shared scope, condition or negation. "
                        "No replacements, why or markers. All are saved together or none are.",
                    },
                    "kind": {"type": "string", "enum": list(FACT_KINDS), "description": _KIND_HELP},
                    "subject": {
                        "type": "string", "enum": list(FACT_SUBJECTS),
                        "description": (
                            "user for the user's attributes, preferences or feedback, even in one repo. "
                            "project for properties of the bound repository or team, including its contacts and names. "
                            "In personal spaces choose other for objects, places and plans, even if considered a project."
                        ),
                    },
                    "why": {"type": "string", "description": "Why it matters or when it applies."},
                    "space": {"type": "string", "description": space_help},
                    "markers": {
                        "type": "array", "items": {"type": "string"},
                        "description": "Distinctive names, hostnames or code names in the fact. They keep it from leaking.",
                    },
                    "pin": {"type": "boolean", "default": False, "description": "Only when asked to pin or preserving a pin. Check the returned tier."},
                    "supersedes": {
                        "type": "string",
                        "description": "Id of an older fact in the same space being corrected or clarified. "
                        "For a preference clarification, keep the original and append the exact new sentence. "
                        "Not for an exception or special case: when the user says the rest stays as before, the old "
                        "fact still holds everywhere else, so use separate and keep it.",
                    },
                    "overrides": {
                        "type": "string",
                        "description": "Id of the user's global preference that this project or topic preference "
                        "replaces there, such as a different reply language. Only when it replaces everything the "
                        "global one says; the global one still applies elsewhere.",
                    },
                    "duplicate_of": {"type": "string", "description": "Id of an existing fact that already says this. Nothing is saved."},
                    "separate": {
                        "type": "boolean", "default": False,
                        "description": "Both still apply here. For a local preference displacing a global one, use overrides instead.",
                    },
                    "sensitive": {"type": "boolean", "default": False, "description": "Mark as sensitive even if the rules would not."},
                },
                "required": ["content", "kind", "subject"],
                "additionalProperties": False,
            },
            call=write,
            access_descriptor=_write_access,

        ),
        Tool(
            name="memory_update",
            description="Change metadata or pin an existing fact. To change its content use memory_write with supersedes.",
            parameters={
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "why": {"type": "string"},
                    "kind": {"type": "string", "enum": list(FACT_KINDS)},
                    "markers": {"type": "array", "items": {"type": "string"}},
                    "pin": {"type": "boolean", "description": "true pins it, false moves it back to the index."},
                    "expected_revision": {"type": "integer", "description": "Revision you read; stale writes are refused."},
                },
                "required": ["id"],
                "additionalProperties": False,
            },
            call=update,
            access_descriptor=_write_access,
            defer_to_model=True,
        ),
        Tool(
            name="memory_forget",
            description=(
                "Permanently remove a fact (f-), episode (ep-) or commitment (c-) and dependent inferences. "
                "For a fact this includes its earlier versions and linked memory-only episodes. "
                "Independent work episodes and chat history remain. Pass only the target ID."
            ),
            parameters={
                "type": "object",
                "properties": {"id": {"type": "string"}},
                "required": ["id"],
                "additionalProperties": False,
            },
            call=forget,
            access_descriptor=_write_access,
            defer_to_model=True,
        ),
        Tool(
            name="memory_search",
            description="Search facts, past episodes and commitments. Defaults to the readable spaces of this session. A result marked match=meaning shares no words with the query and may be unrelated.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Words to look for; empty lists the newest."},
                    "spaces": {
                        "description": (
                            'Omit for the current scope. An empty result means unknown. Use "all" only for an '
                            'explicit cross-project memory lookup. It includes only projects requested by the '
                            'user this turn. Attribute other_projects results to their source, never to this repo. '
                            'Use a list for specific space IDs or personal topics the user asked about.'
                        ),
                        "anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}],
                    },
                    "types": {"type": "array", "items": {"type": "string", "enum": list(_SEARCH_TYPES)}},
                    "limit": {"type": "integer", "default": 10},
                    "include_inactive": {"type": "boolean", "default": False},
                },
                "required": [],
                "additionalProperties": False,
            },
            call=search,
            access_descriptor=_read_access,
            is_concurrency_safe=lambda args: True,
        ),
        Tool(
            name="memory_read",
            description="Read one fact, episode or commitment in full.",
            parameters={
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "include_evidence": {"type": "boolean", "default": False, "description": "Episodes: load the recorded sources."},
                    "include_changes": {"type": "boolean", "default": False, "description": "Facts: show the change history."},
                },
                "required": ["id"],
                "additionalProperties": False,
            },
            call=read,
            access_descriptor=_read_access,
            is_concurrency_safe=lambda args: True,
        ),
        Tool(
            name="memory_space",
            description="List visible spaces or confirm a topic switch explicitly requested by the user this turn.",
            parameters={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["list", "enter", "leave"], "default": "list"},
                    "name": {"type": "string", "description": "Personal space name for enter."},
                },
                "required": [],
                "additionalProperties": False,
            },
            call=space,
            access_descriptor=_read_access,
            defer_to_model=True,
        ),
        Tool(
            name="commitment_create",
            description="Create a commitment or one-time in-app reminder. A due time triggers a notice in an open matching session.",
            parameters={
                "type": "object",
                "properties": {
                    "content": {"type": "string"},
                    "due": {"type": "string", "description": "Local YYYY-MM-DDTHH:MM, or YYYY-MM-DD for end of day. Omit for no alert."},
                    "in_minutes": {
                        "type": "integer",
                        "description": "Instead of due, only for a duration counted from now, such as \"in two hours\" "
                        "(120) or \"in 30 minutes\" (30). You cannot see the clock, so use it for those. A clock time "
                        "on a day, such as \"tomorrow at 3pm\", goes in due. Check the returned due before confirming.",
                    },
                    "separate": {
                        "type": "boolean", "default": False,
                        "description": "Only after a refusal naming an open reminder, when this one is different.",
                    },
                    "space": {"type": "string", "description": space_help},
                },
                "required": ["content"],
                "additionalProperties": False,
            },
            call=commitment_create,
            access_descriptor=_write_access,
            defer_to_model=True,
        ),
        Tool(
            name="commitment_update",
            description="Reschedule an existing reminder, dismiss it to cancel, mark it done or edit the text.",
            parameters={
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "status": {"type": "string", "enum": ["open", "done", "dismissed"]},
                    "due": {"type": "string", "description": "Local date or datetime. Empty clears the alert."},
                    "in_minutes": {"type": "integer", "description": "Instead of due: reschedule to this many minutes from now."},
                    "content": {"type": "string"},
                },
                "required": ["id"],
                "additionalProperties": False,
            },
            call=commitment_update,
            access_descriptor=_write_access,
            defer_to_model=True,
        ),
    ]
    for tool in tools:
        tool.call = guarded(tool.call)
    return tools


MEMORY_READ_TOOLS = frozenset({"memory_search", "memory_read", "memory_space"})
MEMORY_WRITE_TOOLS = frozenset({"memory_write", "memory_update", "memory_forget", "commitment_create", "commitment_update"})

__all__ = ["MEMORY_READ_TOOLS", "MEMORY_WRITE_TOOLS", "build_memory_tools"]
