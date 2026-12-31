"""Build immutable request context from durable conversation records.

Session records are facts. A ``ContextView`` is a disposable, deep-copied
projection of those facts for exactly one model request. Compression therefore
cannot rewrite history, checkpoint data, UI transcript, or verification input.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Collection, Sequence
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from ...domain.model.session import COMPACT_SUMMARY_SOURCE, MessageRecord
from ...domain.model.session.quotes import for_model
from ...domain.model.session.request_places import PlacedReminder, ToolChange
from ...domain.model.tool_names import CALL_TOOL, READ_RESULT, TOOL_SEARCH, called_tool
from ...utils import estimate_message_tokens, estimate_tools_tokens

_CATALOG_END = "</skill-catalog>\n</system-reminder>"


def _is_persisted_memory_recall(message: dict[str, Any]) -> bool:
    """Historical recall stays in the transcript but is not replayed every turn."""
    if message.get("role") != "user":
        return False
    content = message.get("content")
    if not isinstance(content, str) or not _is_reminder(content):
        return False
    return (
        "wright-fact-recall" in content
        or "wright-semantic-recall" in content
        or "wright-episode-recall" in content
    )


def _is_persisted_skill_catalog(message: dict[str, Any]) -> bool:
    """Old transcripts stored a catalog snapshot. The live catalog is ephemeral."""
    if message.get("role") != "user":
        return False
    content = message.get("content")
    return isinstance(content, str) and _is_reminder(content) and content.rstrip().endswith(_CATALOG_END)


def _is_reminder(content: str) -> bool:
    """Nothing but a reminder of Wright's own. People write about these marks too, and summaries tell of them."""
    return content.lstrip().startswith("<system-reminder") and content.rstrip().endswith("</system-reminder>")


def _tool_payload(message: dict[str, Any]) -> dict[str, Any] | None:
    if message.get("role") != "tool" or not isinstance(message.get("content"), str):
        return None
    try:
        raw = json.loads(message["content"])
    except json.JSONDecodeError:
        return None
    if not isinstance(raw, dict):
        return None
    return raw


def instruction_key(message: dict[str, Any]) -> str | None:
    """Retention is a property of the result, not of a tool name."""
    raw = _tool_payload(message)
    if raw is None or raw.get("retention") != "instruction":
        return None
    key = raw.get("retention_key")
    if isinstance(key, str) and key:
        return key
    return ""


class ContextBudgetExceeded(ValueError):
    """The deterministic projection cannot safely fit the request budget."""


@dataclass(frozen=True)
class ContextEntry:
    """One request message and its stable durable-record reference."""

    record_id: str | None
    message: dict[str, Any]
    source: str


@dataclass(frozen=True)
class ContextView:
    """A request-scoped projection with no mutable aliases into Session."""

    entries: tuple[ContextEntry, ...]
    tools: tuple[dict[str, Any], ...]
    estimated_tokens: int
    history_tokens: int
    transient_tokens: int
    tool_schema_tokens: int
    output_reserve_tokens: int
    folded_record_ids: tuple[str, ...] = ()
    # Tokens the folding saved compared with sending every tool result in full.
    folded_tokens: int = 0
    over_budget: bool = False
    budget_reason: str = ""
    omitted_optional_reminders: bool = False
    # Results that came in since the model's last reply, as far as they are in this request.
    unseen_tokens: int = 0

    @property
    def shown_calls(self) -> frozenset[str]:
        """The calls whose results this request holds in full."""
        folded = set(self.folded_record_ids)
        return frozenset(
            str(entry.message.get("tool_call_id") or "") for entry in self.entries
            if entry.message.get("role") == "tool" and entry.record_id not in folded
        )

    @property
    def messages(self) -> list[dict[str, Any]]:
        """Return a fresh copy for adapters which may normalize wire fields."""
        return [deepcopy(entry.message) for entry in self.entries]

    @property
    def cache_breakpoints(self) -> tuple[int, ...]:
        """Message counts after which a provider should keep a cached prefix.

        The end, for the next step of this turn. Also what comes before the latest
        two groups of reminders: the next user turn may take those out again.
        """
        groups = [
            index for index, entry in enumerate(self.entries)
            if index and entry.record_id is None and self.entries[index - 1].record_id is not None
        ]
        return (*groups[-2:], len(self.entries))


ASK_USER = "ask_user"

# The source of an entry that changes the tools partway.
TOOL_CHANGE_SOURCE = "tools"

# Room kept for the reply: an eighth of the window, but no more than a long
# reply needs. Without the cap a 1M window would hold back 125K tokens.
MAX_OUTPUT_RESERVE = 32_000


_VIEW_NUMBERS = (
    "estimated_tokens", "history_tokens", "transient_tokens", "tool_schema_tokens",
    "output_reserve_tokens", "folded_tokens",
)


def since_last_summary(records: Sequence[MessageRecord]) -> list[MessageRecord]:
    """The records a request is built from: the system prompt, then the latest summary onward."""
    last = next(
        (index for index in range(len(records) - 1, -1, -1) if records[index].source == COMPACT_SUMMARY_SOURCE),
        None,
    )
    if last is None:
        return list(records)
    system = [record for record in records[:last] if record.message.get("role") == "system"]
    return [*system, *records[last:]]


def request_numbers(view: ContextView) -> dict[str, Any]:
    """The counts of a view a stored request needs to be shown again."""
    return {
        **{name: getattr(view, name) for name in _VIEW_NUMBERS},
        "folded_record_ids": list(view.folded_record_ids),
    }


def view_from_request(request: dict[str, Any]) -> ContextView:
    """Rebuild the view of a stored request, so it reads like the live one."""
    numbers = request.get("numbers") or {}
    entries = tuple(
        ContextEntry(entry.get("record_id"), dict(entry.get("message") or {}), str(entry.get("source") or ""))
        for entry in request.get("entries") or ()
        if isinstance(entry, dict)
    )
    return ContextView(
        entries=entries,
        tools=tuple(request.get("tools") or ()),
        **{name: int(numbers.get(name) or 0) for name in _VIEW_NUMBERS},
        folded_record_ids=tuple(numbers.get("folded_record_ids") or ()),
    )


def default_output_reserve(context_limit: int | None, output_limit: int | None = None) -> int:
    """Room for the reply. A request that sets its own output limit gets exactly that much
    (up to half the window); otherwise an eighth of the window, capped at a long reply."""
    if context_limit is None:
        return 0
    if output_limit:
        return min(output_limit, context_limit // 2)
    return min(max(256, context_limit // 8), MAX_OUTPUT_RESERVE)


_UNREAD_NOTE = (
    "you have not seen this result: the results of this reply were too large to show together; "
    "if you need it, call again on its own or for a smaller part"
)

# Without the hint, models take the gap for something they have not read and start over.
_SEEN_NOTE = (
    "older tool result folded for this request: you have seen this result, and it was left out to save room. "
    "Call again only if you need its exact content, and write down what you still need before reading more"
)


def _left_out_note(record_id: str, *, unread: bool = False) -> str:
    """For an agent that has the tool to read the result. The same whatever it was left out for."""
    if unread:
        return (
            "you have not seen this result: the results of this reply were too large to show together. "
            f"{READ_RESULT} with id {record_id} gives it; do not call the tool again for it"
        )
    return (
        f"you have seen this result; it was left out to save room. {READ_RESULT} with id {record_id} gives it as "
        "it was; write down what you still need before reading more. Call the tool again only for how things are now"
    )


def _unloaded_content(content: Any) -> str | None:
    """The placeholder for the result of a search for tools that is left out."""
    try:
        raw = json.loads(content)
    except (TypeError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None
    return json.dumps({
        "ok": raw.get("ok", True), "err": raw.get("err", ""), "folded": True,
        "data": f"[the tools found here are no longer loaded; look for them with {TOOL_SEARCH} when you need one]",
    }, ensure_ascii=False)


def left_out_content(message: dict[str, Any], *, note: str = "") -> str | None:
    """What stands for a result that a long pause left behind."""
    if instruction_key(message) is not None:
        return _unloaded_content(message.get("content"))
    return _folded_content(message, message.get("content"), note=note)


def _folded_content(message: dict[str, Any], content: Any, *, unread: bool = False, note: str = "") -> str | None:
    """The placeholder for one tool result, or None when it cannot or need not shrink."""
    if not isinstance(content, str):
        return None
    try:
        raw = json.loads(content)
    except json.JSONDecodeError:
        return None
    if not isinstance(raw, dict) or raw.get("folded"):
        return None
    instruction = instruction_key(message)
    if instruction is not None:
        body = {
            "ok": raw.get("ok", True),
            "err": raw.get("err", ""),
            "data": "[earlier instruction superseded; the latest full text remains in this request]",
            "folded": True,
            "superseded": True,
            "retention": "instruction",
            "retention_key": instruction,
        }
    else:
        data = raw.get("data")
        files = data.get("saved_files") if isinstance(data, dict) else None
        note = note or (_UNREAD_NOTE if unread else _SEEN_NOTE)
        body = {
            "ok": raw.get("ok", True),
            "err": raw.get("err", ""),
            "data": f"[{note}" + (f"; saved in {', '.join(files)}]" if files else "]"),
            "folded": True,
        }
    replacement = json.dumps(body, ensure_ascii=False)
    return replacement if len(replacement) < len(content) else None


def user_questions(entries: Sequence[ContextEntry | MessageRecord]) -> set[str]:
    """The calls that asked the user something."""
    return {
        str(call.get("id") or "") for entry in entries for call in entry.message.get("tool_calls") or ()
        if _asks_user(call.get("function") or {})
    }


def _asks_user(function: dict[str, Any]) -> bool:
    name, given = str(function.get("name") or ""), function.get("arguments")
    if name == CALL_TOOL:
        if isinstance(given, str):
            try:
                given = json.loads(given)
            except json.JSONDecodeError:
                return False
        name, _ = called_tool(name, given if isinstance(given, dict) else {})
    return name == ASK_USER


def _change_entry(change: ToolChange) -> ContextEntry:
    return ContextEntry(None, deepcopy(change.message), TOOL_CHANGE_SOURCE)


def _reminder_entry(note: PlacedReminder) -> ContextEntry:
    return ContextEntry(None, {"role": "user", "content": note.text}, "transient")


class ContextCompactor:
    """Deterministically fold old tool results in a ContextView only.

    Folding goes in batches. Once a request crosses the watermark, the oldest
    tool results are folded until the request is back near :meth:`fold_target`,
    and that set stays folded, unchanged, on later requests. Only when the
    folded request crosses the watermark again is another batch added. Each
    batch changes earlier messages and so costs the provider's prompt cache
    once; a boundary that moved on every request would cost it every time.
    Results the model has not seen yet are folded only when the request would
    not fit at all with them, the largest first, and then their placeholder says so.
    """

    def __init__(
        self,
        context_watermark: float = 0.75,
        keep_recent_tool_results: int = 3,
        *,
        on_compact: Callable[..., None] | None = None,
    ) -> None:
        self.on_compact = on_compact
        self._compact_announced = False
        self._compact_lock = threading.Lock()
        self._conversation_key: str | None = None
        # Record ids folded by the batches so far, for this conversation.
        self._folded: set[str] = set()
        # Those among them that the model never saw.
        self._unread: set[str] = set()
        self.context_watermark = context_watermark
        self.keep_recent_tool_results = keep_recent_tool_results

    def fold_target(self, context_limit: int, fixed_tokens: int = 0) -> float:
        """What a new batch folds down to: two thirds of the watermark, 50% of the window at 75%.

        In a small window most of that is ``fixed_tokens``: instructions, tools and room for the
        reply. The conversation then keeps half of what is left to it below the watermark.
        """
        mark = context_limit * self.context_watermark
        return max(mark * 2 / 3, min(mark, (mark + fixed_tokens) / 2))

    def detached(self) -> ContextCompactor:
        """Same folding, batches included, with no announcement, for side-effect-free previews."""
        copy = ContextCompactor(self.context_watermark, self.keep_recent_tool_results)
        with self._compact_lock:
            copy._conversation_key = self._conversation_key
            copy._folded = set(self._folded)
            copy._unread = set(self._unread)
        return copy

    def project(
        self,
        entries: Sequence[ContextEntry],
        *,
        estimated_tokens: int,
        context_limit: int | None,
        conversation_key: str | None = None,
        fixed_tokens: int = 0,
        unseen: Collection[str] = (),
        readable: bool = False,
    ) -> tuple[tuple[ContextEntry, ...], tuple[str, ...]]:
        """Return copies with this conversation's folded tool results replaced.

        Tool result messages remain in place with the same call id. This keeps
        native function-call/result ordering valid for both provider adapters.
        ``unseen`` is what :meth:`unseen` gave for this conversation before it was opened again.
        ``readable``: the agent has the tool that reads what is folded.
        """
        copied = [
            ContextEntry(entry.record_id, deepcopy(entry.message), entry.source)
            for entry in entries
        ]
        with self._compact_lock:
            if conversation_key != self._conversation_key:
                self._conversation_key = conversation_key
                self._compact_announced = False
                self._folded = set()
                self._unread = set(unseen)
            if context_limit is None or estimated_tokens <= context_limit * self.context_watermark:
                # Nothing needs folding, as after a rewind or a larger window.
                self._compact_announced = False
                self._folded = set()
                self._unread = set()
                return tuple(copied), ()
            waiting = self.waiting(copied)
            replacements = self._replacements(copied, waiting, readable=readable)
            savings = {
                index: estimate_message_tokens(copied[index].message)
                - estimate_message_tokens({**copied[index].message, "content": text})
                for index, text in replacements.items()
            }
            chosen = {index for index in replacements if copied[index].record_id in self._folded}
            projected = estimated_tokens - sum(savings[index] for index in chosen)
            grew = False
            if projected > context_limit * self.context_watermark:
                target = self.fold_target(context_limit, fixed_tokens)
                for index in sorted(
                    replacements, key=lambda index: (index in waiting, -savings[index] if index in waiting else index),
                ):
                    if projected <= (context_limit if index in waiting else target):
                        break
                    if index in chosen:
                        continue
                    chosen.add(index)
                    projected -= savings[index]
                    grew = True
            folded: list[str] = []
            for index in sorted(chosen):
                entry = copied[index]
                entry.message["content"] = replacements[index]
                if entry.record_id is not None:
                    folded.append(entry.record_id)
            self._folded = set(folded)
            self._unread = {
                record_id for index in chosen
                if (record_id := copied[index].record_id) in self._unread or (record_id and index in waiting)
            }
            if grew:
                self._compact_announced = False
            # Say so once per batch. The flag and the callback share one
            # critical section so a concurrent conversation switch cannot
            # clear the flag after this batch has claimed it.
            if self.on_compact is not None and grew and folded and not self._compact_announced:
                self._compact_announced = True
                self.on_compact(len(folded), estimated_tokens, context_limit, self.context_watermark)
        return tuple(copied), tuple(folded)

    def waiting(self, copied: Sequence[ContextEntry]) -> set[int]:
        """Positions of the results that came in since the model's last reply."""
        replies = [index for index, entry in enumerate(copied) if entry.message.get("role") == "assistant"]
        return {
            index for index in range(replies[-1] + 1, len(copied)) if self._is_tool_result_message(copied[index].message)
        } if replies else set()

    def folds(self) -> bool:
        """Whether results of this conversation are folded now."""
        with self._compact_lock:
            return bool(self._folded)

    def unseen(self) -> list[str]:
        """The ids of the results folded before the model saw them."""
        with self._compact_lock:
            return sorted(self._unread)

    def read_results(
        self, entries: Sequence[ContextEntry], *, conversation_key: str, unseen: Collection[str],
    ) -> tuple[dict[int, str], frozenset[str]]:
        """Placeholders for the results the model has read, by position, and the ids of those folded already.

        Without instructions: which copy of one is the latest changes when the conversation goes back.
        """
        with self._compact_lock:
            # Another conversation has results of the same ids.
            folded = frozenset(self._folded if conversation_key == self._conversation_key else ())
        waiting = self.waiting(entries)
        return {
            index: text for index, text in self._replacements(entries, waiting).items()
            if index not in waiting and entries[index].record_id not in unseen
            and instruction_key(entries[index].message) is None
        }, folded

    def _replacements(
        self, copied: Sequence[ContextEntry], waiting: set[int], *, readable: bool = False,
    ) -> dict[int, str]:
        """Placeholder content for every tool result that may be folded, by position.

        The newest ``keep_recent_tool_results`` stay whole once the model has
        read them, and so does the latest copy of each standing instruction.
        What the user answered to a question is their word and always stays.
        """
        candidates = [
            index for index, entry in enumerate(copied) if self._is_tool_result_message(entry.message)
        ]
        latest_instruction: dict[str, int] = {}
        for index, entry in enumerate(copied):
            key = instruction_key(entry.message)
            if key is None:
                continue
            # An instruction without a key is its own protected copy.
            latest_instruction[key or f"\0{index}"] = index
        answers = user_questions(copied)
        protected = {*latest_instruction.values(), *(
            index for index in candidates if copied[index].message["tool_call_id"] in answers
        )}
        keep_recent = max(0, self.keep_recent_tool_results)
        result: dict[int, str] = {}
        recent = set(candidates[-keep_recent:]) - waiting if keep_recent else set()
        for index in candidates:
            if index in protected or index in recent:
                continue
            content = copied[index].message.get("content")
            unread = index in waiting or copied[index].record_id in self._unread
            record_id = copied[index].record_id
            note = _left_out_note(record_id, unread=unread) if readable and record_id else ""
            replacement = _folded_content(copied[index].message, content, unread=unread, note=note)
            if replacement is not None:
                result[index] = replacement
        return result

    @staticmethod
    def _is_tool_result_message(message: dict[str, Any]) -> bool:
        return (
            message.get("role") == "tool"
            and isinstance(message.get("tool_call_id"), str)
            and bool(message["tool_call_id"])
            and isinstance(message.get("content"), str)
        )


class ContextBuilder:
    """Build the one-way durable-record -> request-context projection."""

    def __init__(self, compactor: ContextCompactor) -> None:
        self.compactor = compactor

    def build(
        self,
        records: Sequence[MessageRecord],
        *,
        tools: Sequence[dict[str, Any]],
        reminders: Sequence[PlacedReminder] = (),
        tool_changes: Sequence[ToolChange] = (),
        optional_reminders: Collection[str] = (),
        system_prompt: str | None = None,
        context_limit: int | None = None,
        output_reserve_tokens: int | None = None,
        conversation_key: str | None = None,
        left_out: Collection[str] = (),
        unseen: Collection[str] = (),
        readable: bool = True,
    ) -> ContextView:
        """``left_out`` are the results a long pause left behind; see ``long_pause``. ``unseen``: see ``project``.

        ``readable``: the agent has the tool that reads those left out, and those folded.
        """
        view = self._assemble(
            records,
            tools=tools,
            reminders=reminders,
            tool_changes=tool_changes,
            system_prompt=system_prompt,
            context_limit=context_limit,
            output_reserve_tokens=output_reserve_tokens,
            omitted_optional_reminders=False,
            conversation_key=conversation_key,
            left_out=left_out,
            unseen=unseen,
            readable=readable,
        )
        if view.over_budget and optional_reminders:
            # Episode recall is optional. User text and execution evidence stay.
            view = self._assemble(
                records,
                tools=tools,
                reminders=[note for note in reminders if note.text not in optional_reminders],
                tool_changes=tool_changes,
                system_prompt=system_prompt,
                context_limit=context_limit,
                output_reserve_tokens=output_reserve_tokens,
                omitted_optional_reminders=True,
                conversation_key=conversation_key,
                left_out=left_out,
                unseen=unseen,
                readable=readable,
            )
        return view

    def _assemble(
        self,
        records: Sequence[MessageRecord],
        *,
        tools: Sequence[dict[str, Any]],
        reminders: Sequence[PlacedReminder],
        tool_changes: Sequence[ToolChange],
        system_prompt: str | None,
        context_limit: int | None,
        output_reserve_tokens: int | None,
        omitted_optional_reminders: bool,
        conversation_key: str | None,
        left_out: Collection[str],
        unseen: Collection[str],
        readable: bool,
    ) -> ContextView:
        history: list[ContextEntry] = []
        left: list[str] = []
        saved = 0
        for record in since_last_summary(records):
            if not _is_persisted_memory_recall(record.message) and not _is_persisted_skill_catalog(record.message):
                message = deepcopy(for_model(record.message))
                text = left_out_content(
                    message, note=_left_out_note(record.id) if readable else "",
                ) if record.id in left_out else None
                if text is not None:
                    saved += estimate_message_tokens(message)
                    message["content"] = text
                    saved -= estimate_message_tokens(message)
                    left.append(record.id)
                history.append(ContextEntry(record.id, message, record.source))
            history.extend(_reminder_entry(note) for note in reminders if note.after == record.id)
            history.extend(_change_entry(change) for change in tool_changes if change.after == record.id)
        history.extend(_reminder_entry(note) for note in reminders if not note.after)
        # Apply the current system context before budgeting and compaction.
        # Only this request's copies change; durable records retain history.
        if system_prompt is not None:
            system_entry = next(
                (entry for entry in history
                 if entry.message.get("role") == "system" and entry.source != TOOL_CHANGE_SOURCE),
                None,
            )
            if system_entry is not None:
                system_entry.message["content"] = system_prompt
                if "parts" in system_entry.message:
                    system_entry.message["parts"] = [{"type": "text", "text": system_prompt}]
            else:
                history.insert(0, ContextEntry(
                    None, {"role": "system", "content": system_prompt}, "transient",
                ))
        entries = tuple(history)
        tool_copies = tuple(deepcopy(tool) for tool in tools)
        history_tokens = sum(
            estimate_message_tokens(entry.message)
            for entry in entries
            if entry.record_id is not None
        )
        transient_tokens = sum(
            estimate_message_tokens(entry.message)
            for entry in entries
            if entry.record_id is None
        )
        tool_tokens = estimate_tools_tokens(tool_copies)
        reserve = output_reserve_tokens if output_reserve_tokens is not None else (
            default_output_reserve(context_limit)
        )
        estimated = history_tokens + transient_tokens + tool_tokens + reserve
        projected, folded_ids = self.compactor.project(
            entries,
            estimated_tokens=estimated,
            context_limit=context_limit,
            conversation_key=conversation_key,
            unseen=unseen,
            readable=readable,
            fixed_tokens=tool_tokens + reserve + sum(
                estimate_message_tokens(entry.message) for entry in entries if entry.message.get("role") == "system"
            ),
        )
        projected_history = sum(
            estimate_message_tokens(entry.message)
            for entry in projected
            if entry.record_id is not None
        )
        projected_transient = sum(
            estimate_message_tokens(entry.message)
            for entry in projected
            if entry.record_id is None
        )
        projected_total = projected_history + projected_transient + tool_tokens + reserve
        over_budget = context_limit is not None and projected_total > context_limit
        budget_reason = ""
        if over_budget and any(
            instruction_key(entry.message) is not None
            and not (_tool_payload(entry.message) or {}).get("folded")
            for entry in projected
        ):
            budget_reason = (
                "required instruction content does not fit the request budget "
                "and was not replaced with a placeholder"
            )
        return ContextView(
            entries=projected,
            tools=tool_copies,
            estimated_tokens=projected_total,
            history_tokens=projected_history,
            transient_tokens=projected_transient,
            tool_schema_tokens=tool_tokens,
            output_reserve_tokens=reserve,
            folded_record_ids=(*left, *folded_ids),
            folded_tokens=saved + max(0, estimated - projected_total),
            over_budget=over_budget,
            budget_reason=budget_reason,
            omitted_optional_reminders=omitted_optional_reminders,
            unseen_tokens=sum(
                estimate_message_tokens(projected[index].message) for index in self.compactor.waiting(projected)
            ),
        )
