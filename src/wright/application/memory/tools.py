"""Model-facing memory tools.

They parse arguments, call MemoryService through the session's MemoryManager,
and return a ToolResult. Rules live in the service and the domain policy, not
here. The model never chooses origin; the manager supplies this turn's user
text and tool output so the service can tell them apart.
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

from ...domain.model.memory import (
    FACT_KINDS,
    FACT_SUBJECTS,
    MATTER_STATUSES,
    EpisodeRecord,
    Fact,
    Matter,
)
from ...domain.model.tool import ToolAccess, ToolResult
from ...domain.model.tool_definition import Tool
from ...domain.policy.memory.matter import asks_to_note
from .dto import WriteOutcome, WriteRequest
from .manager import MemoryManager
from .prompt import FORGET_MANUAL, LANGUAGE_DEFAULT, WRITE_MANUAL
from .service import MemoryServiceError

_LANGUAGE = re.compile(
    r"[中英日法德韩俄]文|[中英日法德韩俄]语|汉语|西班牙语|普通话|什么语言|"
    r"\b(?:language|english|chinese|mandarin|japanese|french|german|korean|russian|spanish)\b",
    re.IGNORECASE,
)

_REPLYING = re.compile(r"回答|回复|作答|\b(?:reply|replies|respond|answer)\b", re.IGNORECASE)

_SEARCH_TYPES = ("fact", "matter", "episode")
# Kept as its own record, but saved with the same tool: the model has one place to put what the user asks to note.
MATTER_KIND = "matter"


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


def _destination(space: str) -> str:
    if space.startswith("personal:"):
        return f"personal topic {space.removeprefix('personal:')}"
    return "this project" if space.startswith("repo:") else "global memory"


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
    destination = _destination(fact.space_id if fact else requested_space)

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
        if outcome.status == "created" and fact.is_user_preference and _LANGUAGE.search(fact.content):
            data["next"] = LANGUAGE_DEFAULT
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

    # The turn that has the manual already. Not None, which is the turn before a session is there.
    manual_given: Any = False

    def write(args: dict[str, Any], runtime: Any = None) -> ToolResult:
        """Save, and hand over the manual with the first save of a turn that did not go through."""
        del runtime
        nonlocal manual_given
        result = save(args)
        if result.ok or "user_said" in (result.data or {}) or manual_given == manager.current_turn:
            return result
        manual_given = manager.current_turn
        return replace(result, data={**(result.data or {}), "manual": WRITE_MANUAL})

    def save(args: dict[str, Any]) -> ToolResult:
        try:
            space_id = manager.tool_write_space(str(args.get("space") or "").strip())
        except (MemoryServiceError, ValueError) as exc:
            return _write_result(WriteOutcome("rejected", message=str(exc)), "")
        user_texts, tool_texts = manager.turn_sources()
        if args.get("kind") == MATTER_KIND:
            if not asks_to_note(user_texts):
                # One writer: two would each keep their own version of how far it is.
                return ToolResult.success(
                    {"status": "later"}, summary="Nothing to do now: what is under way and how far it is gets noted "
                    "by itself after the conversation.",
                )
            if args.get("supersedes"):
                return _fail("To say how far a matter is or that it is done, use memory_update with its id.")
            closed = space_id not in manager.readable_space_ids
            try:
                matter = manager.service.open_matter(
                    space_id=space_id, title=str(args.get("content") or ""), user_texts=user_texts,
                    external_texts=tool_texts,
                    # What a topic that is not open holds is not for telling.
                    separate=closed or bool(args.get("separate", False)),
                )
            except MemoryServiceError as exc:
                return _fail(str(exc))
            # As a fact's result does, for whoever reads what the turn saved.
            record = {"id": matter.id, "space_id": matter.space_id, "content": matter.title}
            return ToolResult.success(
                {"status": "created", "matter": record}, summary=f"Noted in {_destination(matter.space_id)}. Nothing will remind the user.",
            )
        markers = args.get("markers")
        subject = str(args.get("subject") or "other")
        text = str(args.get("content") or "")
        if args.get("kind") == "rule" and _REPLYING.search(text) and _LANGUAGE.search(text):
            # Which language to reply in is the user's own rule, also where it holds for one project.
            subject = "user"
        request = WriteRequest(
            content=str(args.get("content") or ""),
            kind=str(args.get("kind") or ""),
            space_id=space_id,
            create_only=space_id not in manager.readable_space_ids,
            readable_space_ids=manager.readable_space_ids,
            subject=subject,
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
        markers = args.get("markers")
        try:
            item = manager.tool_item(fact_id, write=True)
            if isinstance(item, Matter):
                texts = {name: args[name] for name in ("title", "progress", "next_step", "status") if args.get(name) is not None}
                if not texts:
                    return _fail("For a matter give title, progress, next_step or status.")
                matter = manager.service.change_matter(fact_id, expected_revision=args.get("expected_revision"), **texts)
                return ToolResult.success({"matter": {**matter.to_dict(), "content": matter.title}})
            if isinstance(item, EpisodeRecord):
                return _fail("An episode cannot be changed.")
            tier = None if pin is None else "pinned" if pin else "archived" if item.kind == "rule" else "indexed"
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
        elif isinstance(item, Matter):
            payload = {"matter": item.to_dict()}
            if args.get("include_changes"):
                payload["changes"] = [change.to_dict() for change in service.changes(target_id=item_id, limit=20)]
        else:
            payload = {"episode": item.to_dict()}
            if args.get("include_evidence"):
                payload["evidence"] = [read.to_dict() for read in service.read_evidence(item)]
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

    tools = [
        Tool(
            name="memory_write",
            # On every request, so in short, but not looked up like its neighbours: the model then forgets more
            # often to save what the user only mentions (tests/memory/passing_cases.json). The rest of what there
            # is to know comes with the result of a save, when it is needed.
            description=(
                "Save one self-contained fact to long-term memory, in the user's own words. Skip what the memory in "
                "your context already says. How to reply is kind=rule, subject=user. "
                "Tell the user only what the result says was saved, without ids or other memories. "
                "This sets no reminder: use create_schedule."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "content": {
                        "type": "string",
                        "description": "The user's whole sentence copied exactly, from its first word: language, conditions, "
                        "scope and values. Leave out unrelated sentences.",
                    },
                    "additional_preferences": {
                        "type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 3,
                        "description": "Further independent preferences from the same message, one exact sentence each.",
                    },
                    "kind": {
                        "type": "string", "enum": [*FACT_KINDS, MATTER_KIND],
                        "description": "rule: something to follow from now on, such as how the user likes things done, a correction "
                        "of your behavior or a rule of the project. reference: something to know. matter: only when they "
                        "ask you to note something still to be done, at no set time.",
                    },
                    "subject": {
                        "type": "string", "enum": list(FACT_SUBJECTS),
                        "description": "user: how they want things, and what is true of them. project: this repository or team. "
                        "other: anything else, and things in personal topics.",
                    },
                    "why": {"type": "string"},
                    "space": {
                        "type": "string",
                        "description": '"global": holds for the user everywhere, such as how to reply. "repo": this project. '
                        'A personal topic: its name. "current": the entered personal topic, else this project.',
                    },
                    "markers": {
                        "type": "array", "items": {"type": "string"},
                        "description": "Distinctive names, hosts or code names in the fact.",
                    },
                    "pin": {"type": "boolean", "description": "Only when they ask that a reference is always at hand; rules are."},
                    "supersedes": {
                        "type": "string",
                        "description": "Id of the fact this makes untrue, in the same space. For a changed value, content is the "
                        "whole old sentence with only that value replaced. If more than one fact fits, ask the user first. Not for an exception or a special case: the old one "
                        "still holds elsewhere, so use separate.",
                    },
                    "overrides": {
                        "type": "string",
                        "description": "Id of the global preference that this project or topic preference fully replaces here.",
                    },
                    "duplicate_of": {"type": "string", "description": "Id of the fact that already says this."},
                    "separate": {
                        "type": "boolean",
                        "description": "It holds beside the related facts, such as an exception: only the new clause in content.",
                    },
                    "sensitive": {"type": "boolean"},
                },
                # Left out, a preference for everywhere ended up in the project.
                "required": ["content", "kind", "subject", "space"],
                "additionalProperties": False,
            },
            call=write,
            access_descriptor=_write_access,
        ),
        Tool(
            name="memory_update",
            description=(
                "Change metadata or pin an existing fact; to change its content use memory_write with supersedes. "
                "For a matter (m-), say how far it is or that it is done. How far matters are is noted by itself after "
                "a conversation, so this is only for when the user asks."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "why": {"type": "string"},
                    "kind": {"type": "string", "enum": list(FACT_KINDS)},
                    "markers": {"type": "array", "items": {"type": "string"}},
                    "title": {"type": "string", "description": "Matters only."},
                    "progress": {"type": "string", "description": "Matters only: how far it is now, as a whole."},
                    "next_step": {"type": "string", "description": "Matters only: what is left to do."},
                    "status": {"type": "string", "enum": list(MATTER_STATUSES), "description": "Matters only."},
                    "pin": {"type": "boolean", "description": "true: in every request. false: only when relevant."},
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
                "Permanently remove a fact (f-), matter (m-) or episode (ep-) and dependent inferences. "
                "For a fact this includes its earlier versions and linked memory-only episodes. "
                "Independent work episodes and chat history remain. Pass only the target ID.\n\n" + FORGET_MANUAL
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
            description="Search facts, past episodes and matters (what the user has under way or finished). Defaults to the readable spaces of this session. A result marked match=meaning shares no words with the query and may be unrelated.",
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
            description="Read one fact, matter or episode in full.",
            parameters={
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "include_evidence": {"type": "boolean", "default": False, "description": "Episodes: load the recorded sources."},
                    "include_changes": {"type": "boolean", "default": False, "description": "Facts and matters: show the change history."},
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
    ]
    for tool in tools:
        tool.call = guarded(tool.call)
    return tools


MEMORY_READ_TOOLS = frozenset({"memory_search", "memory_read", "memory_space"})
MEMORY_WRITE_TOOLS = frozenset({"memory_write", "memory_update", "memory_forget"})

__all__ = ["MEMORY_READ_TOOLS", "MEMORY_WRITE_TOOLS", "build_memory_tools"]
