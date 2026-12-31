"""One model request: project the context, stream the reply, report usage."""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any

from ...core.logger import get_logger
from ...domain.gateway.llm_gateway import ILLMProvider
from ...domain.gateway.request_log import RequestLog
from ...domain.model.llm import ModelRequest, UsageRecord
from ...domain.model.llm.events import (
    ContentDelta,
    ContentDone,
    ModelRetry,
    ModelWaiting,
    ReasoningDelta,
    UsageEvent,
)
from ...domain.model.llm.model_errors import (
    ReplyInterrupted,
    describe_model_error,
    is_context_full,
    model_error_detail,
    reported_context_limit,
)
from ...domain.model.llm.provider_usage import usage_from_provider
from ...domain.model.llm.tool_lookup import CLIENT, REFERENCE, is_held_back
from ...domain.model.session import MessageRecord, Session
from ...domain.model.session.quotes import for_model
from ...domain.model.session.request_places import ConversationTools, PlacedReminder
from ...domain.model.session.side import main_session_id
from ...domain.model.tool_names import READ_RESULT
from ...domain.model.tool_runtime import LastRequest
from ...domain.protocol import encode_tools
from ...utils.token_counter import estimate_message_tokens
from ..memory import MemoryManager
from ..session_runtime.events import SessionEvents
from ..workspace.sent_request import SentRequest
from .compaction import CompactionBrake, CompactionError, append_summary, summarize
from .context import (
    ContextBudgetExceeded,
    ContextBuilder,
    default_output_reserve,
    request_numbers,
    since_last_summary,
)
from .goal_reminder import goal_reminder
from .kept_requests import recorded_request
from .long_pause import long_pause_seconds, results_to_leave_out
from .parse import reply_was_cut, unwrap_calls
from .prompt import AgentPromptManager
from .reminders import place_reminders
from .reply_draft import ReplyDraft
from .tool_changes import follow_tools

logger = get_logger(__name__)

# When a silent model is mentioned, so that nobody wonders whether Wright hangs.
SILENCE_NOTICE_SECONDS = 60.0
# How often one request is sent when the provider refuses it as too long: whole, folded, summarized.
OVERFLOW_ATTEMPTS = 3
# How full the window may get where no mark is set, and what a result may take however full it is.
MOST_OF_WINDOW = 0.9
LEAST_RESULT_TOKENS = 2_000


class ModelTurnRunner:
    def __init__(
        self,
        llm: ILLMProvider,
        session_state: Session,
        ui: SessionEvents,
        *,
        memory: MemoryManager | None,
        context_builder: ContextBuilder,
        prompt_manager: AgentPromptManager,
        tool_schemas: list[dict],
        tool_names: dict[str, str],
        emit_lifecycle: Callable,
        is_cancelled: Callable[[], bool],
        record_auxiliary_usage: Callable[[UsageRecord], None],
        render_system_prompt: Callable[[], str] | None = None,
        request_log: RequestLog | None = None,
        summary_at: float | None = None,
        save_partial_reply: Callable[[str], None] | None = None,
    ) -> None:
        self.llm = llm
        self.session_state = session_state
        self.ui = ui
        self.memory = memory
        self.context_builder = context_builder
        self.compactor = context_builder.compactor
        self._prompt_manager = prompt_manager
        self.tool_schemas = tool_schemas
        self._tool_names = tool_names
        self._emit_lifecycle = emit_lifecycle
        self._is_cancelled = is_cancelled
        self.record_auxiliary_usage = record_auxiliary_usage
        self._render_system_prompt = render_system_prompt
        # Keep the prefix stable on additions, but drop superseded or forgotten items promptly.
        self._resident: tuple[object, str] | None = None
        self._in_flight_view = None
        self.last_request: LastRequest | None = None
        # The way of ``tool_lookup`` the schemas were made for.
        self._schemas_for = ""
        self._partial_content: list[str] = []
        self._partial_reasoning: list[str] = []
        self.request_log = request_log
        # What the client said about the last request when it sent it.
        self._sent: dict = {}
        # Share of the context limit past which the conversation is summarized; None never.
        self.summary_at = summary_at
        self._brake = CompactionBrake()
        self._draft = ReplyDraft(save_partial_reply)

    @property
    def context_limit(self) -> int | None:
        return self.llm.context_limit

    @property
    def tool_lookup(self) -> str:
        """How the model's provider loads rarely used tools that were found, empty when it cannot."""
        way = getattr(self.llm, "tool_lookup", "")
        return way if way in {CLIENT, REFERENCE} else ""

    def take_schemas(self) -> None:
        self.tool_schemas, self._tool_names = self._encoded_tools(folded=self.compactor.folds())
        self._schemas_for = self.tool_lookup

    def _encoded_tools(self, *, folded: bool):
        return encode_tools(self._prompt_manager.visible_schema_tools(folded=folded), lookup=self.tool_lookup)

    def run(
        self,
        reminders: Sequence[dict] = (),
    ) -> tuple[ContentDone, UsageRecord | None]:
        """渲染事件流，返回包含正文和工具调用的完整响应。

        ``reminders`` 不写入 transcript；放在请求的哪个位置见 ``place_reminders``。
        """

        # Schema exposure is snapshotted for this request. Deferred tools are
        # stubs, and neither the interaction mode nor the MCP switches filter
        # it, so the list stays byte-identical for the whole session.
        self.take_schemas()
        self.ui.on_turn_begin()

        built = self._build_turn_view(reminders)
        if self._summary_due(built[0]) and self._compact_quietly():
            built = self._build_turn_view(reminders)
        attempt = 1
        while not self._is_cancelled():
            try:
                return self._send(*built, resent=attempt > 1)
            except Exception as exc:
                shorter = self._shorten_after_overflow(exc, built[0], reminders, attempt)
                if shorter is None:
                    raise
                built = shorter
                attempt += 1
        # Stopped while a summary was written. The loop closes the turn as for any stop.
        return ContentDone("", finish_reason="cancelled"), None

    def _send(self, view, recall, reminders, *, resent: bool) -> tuple[ContentDone, UsageRecord | None]:
        """Send one assembled request and report on it."""
        if view.omitted_optional_reminders:
            logger.info("episode_recall omitted reason=context_budget")
        self.session_state.request_context_tokens = view.estimated_tokens
        from ..workspace.context_usage import (
            HISTORY_LIMIT,
            classify_context,
            context_used,
            history_entry,
        )

        breakdown = classify_context(
            view, watermark=self.compactor.context_watermark, limit=self.context_limit,
        )
        self.session_state.request_context_breakdown = breakdown
        self._emit_compaction_lifecycle(view)
        if view.over_budget:
            raise ContextBudgetExceeded(
                view.budget_reason
                or "context exceeds the request budget after deterministic compression"
            )
        note_injection = (
            getattr(self.memory, "note_injection", None)
            if self.memory is not None
            else None
        )
        if callable(note_injection) and not resent:
            try:
                note_injection(recall, omitted=bool(view.omitted_optional_reminders))
            except Exception:
                logger.info("memory_meter failure_type=exception")
        wire_messages = view.messages
        self._brake.sent()

        self._emit_lifecycle("llm_start", {
            "model": str(getattr(self.llm, "model", "")),
            "message_count": len(wire_messages),
            "context_tokens": view.estimated_tokens,
            "has_plan_reminder": any(
                entry.record_id is None and "<plan-state>" in str(entry.message.get("content", ""))
                for entry in view.entries
            ),
        })
        started = time.monotonic()
        self._sent = {}
        request_id = self._log_request(view)
        # While the request is out, the Context details show this request, not a rebuilt next one.
        self._in_flight_view = view
        try:
            response, usage_record = self._stream_model_response(view, wire_messages, started)
        finally:
            self._in_flight_view = None
        if request_id:
            response = replace(response, request_id=request_id)
            self._log_response(request_id, response, usage_record, started, self._sent)
        response = unwrap_calls(response, self._tool_names)
        self.last_request = LastRequest(view.shown_calls, self._result_room(view, len(response.tool_calls)))
        point = history_entry(breakdown, usage_record.prompt_tokens if usage_record else None)
        if point is not None:
            history = self.session_state.context_history
            history.append(point)
            del history[:-HISTORY_LIMIT]

        self.ui.on_usage(
            usage_record.prompt_tokens if usage_record else None,
            usage_record.completion_tokens if usage_record else None,
            usage_record.total_tokens if usage_record else None,
            self.context_limit,
            context_tokens=context_used(self.session_state),
        )

        self._emit_lifecycle("llm_end", {
            "duration_ms": round((time.monotonic() - started) * 1_000, 3),
            "output_chars": len(response.content),
            "tool_call_count": len(response.tool_calls),
            "usage": (
                {
                    "prompt_tokens": usage_record.prompt_tokens,
                    "completion_tokens": usage_record.completion_tokens,
                    "total_tokens": usage_record.total_tokens,
                }
                if usage_record is not None else None
            ),
        })

        return response, usage_record

    def _result_room(self, view, calls: int) -> int | None:
        """About how many tokens each of ``calls`` results may take.

        Together they get what is free up to where folding starts. Folding makes
        room for more, so at least a quarter of what the conversation can use.
        """
        limit = self.context_limit
        if limit is None:
            return None
        mark = min(self.compactor.context_watermark, self.summary_at or MOST_OF_WINDOW)
        room = max(limit * mark - view.estimated_tokens, (limit - _fixed_tokens(view)) / 4)
        return max(LEAST_RESULT_TOKENS, int(room) // max(1, calls))

    def lighten_after_pause(self, talked_at: float | None) -> None:
        """Tidy up at once when the pause since ``talked_at`` was long: the provider reads all of it anew anyway.

        Old tool results are left out, tools that came later go to the start, and memory is read again.
        """
        if self.summary_at is None or talked_at is None:  # automatic compaction is off, or nothing was said yet
            return
        pause = time.time() - talked_at
        if pause < long_pause_seconds(str(getattr(self.llm, "base_url", "") or "")):
            return
        session = self.session_state
        ids, saved = results_to_leave_out(session, self.compactor)
        if not ids:
            return
        session.left_out_results.extend(ids)
        session.request_tools, session.placed_reminders = {}, ()
        self._resident = None
        hours = round(pause / 3600)
        self.ui.on_system_notice(
            f"Back after {hours} hours: {len(ids)} older tool results (about {round(saved / 1000)}k tokens) "
            "are no longer sent. What was said is all kept.",
            code="notice.long_pause", params={"hours": hours, "count": len(ids), "tokens": f"{round(saved / 1000)}k"},
        )

    def compact(self, instructions: str = "", *, trigger: str = "auto") -> dict:
        """Summarize the conversation so far; later requests start from the summary.

        Raises ``CompactionError`` when there is nothing to summarize or the
        model gives no summary; the conversation is then left as it was.
        """
        records = since_last_summary(self.session_state.message_records)
        messages = [for_model(record.message) for record in records if record.message.get("role") != "system"]
        if len(messages) < 2:
            raise CompactionError("there is nothing to compact yet")
        before = self.session_state.request_context_tokens
        self._emit_lifecycle("pre_compact", {
            "kind": "summary", "context_tokens": before, "context_limit": self.context_limit,
            "instructions": instructions, "trigger": trigger,
        })
        llm = getattr(self.llm, "compact_client", None) or self.llm
        summary = summarize(
            llm, messages, instructions=instructions, record_usage=self.record_auxiliary_usage,
            is_cancelled=self._is_cancelled,
        )
        record_id = append_summary(
            self.session_state, summary, self.context_limit, reads_results=self._prompt_manager.reads_results())
        self._emit_lifecycle("post_compact", {
            "kind": "summary", "trigger": trigger, "summarized_messages": len(messages), "summary_record_id": record_id,
            "summary_chars": len(summary),
        })
        self._report_shorter_context()
        return {
            "record_id": record_id,
            "summarized_messages": len(messages),
            "context_tokens_before": before,
            "summary": summary,
        }

    def _report_shorter_context(self) -> None:
        """The interfaces show the size of the last request, which a summary has made wrong."""
        from ..workspace.context_usage import classify_context, context_used

        view = self._preview_view()
        self.session_state.request_context_tokens = view.estimated_tokens
        self.session_state.request_context_breakdown = classify_context(
            view, watermark=self.compactor.context_watermark, limit=self.context_limit,
        )
        self.ui.on_usage(None, None, None, self.context_limit, context_tokens=context_used(self.session_state))

    def _summary_due(self, view) -> bool:
        limit = self.context_limit
        if limit and view.estimated_tokens <= limit:
            # What the model has not read yet is shown first: a summary would keep little of it.
            older = view.estimated_tokens - view.unseen_tokens
        else:
            older = view.estimated_tokens
        return bool(
            self.summary_at and limit and older > limit * self.summary_at
            # No summary helps a window that the instructions and tools fill on their own.
            and _fixed_tokens(view) < limit
        )

    def _shorten_after_overflow(self, exc: Exception, refused, reminders: Sequence[dict], attempt: int):
        """A shorter request after the provider found ``refused`` too long, or None to give up.

        Wright's figure for the window was wrong, or its token estimate was. When the
        provider names the limit, the request is built again as if that had been known;
        otherwise, or if that changes nothing, the conversation is summarized.
        """
        if (
            self.summary_at is None  # automatic compaction is off
            or attempt >= OVERFLOW_ATTEMPTS
            or self._partial_content or self._partial_reasoning
            or not is_context_full(exc)
            or sum(entry.record_id is not None and entry.message.get("role") != "system" for entry in refused.entries) < 2
        ):
            return None
        limit = reported_context_limit(exc)
        learned = limit is not None and self._learn_context_limit(limit)
        built = self._build_turn_view(reminders) if learned else None
        if built is not None and _fixed_tokens(built[0]) >= limit:
            return None
        logger.warning("request refused as too long (attempt %d): %s", attempt, describe_model_error(exc))
        self.ui.on_system_notice(
            "The conversation is longer than the model accepts. Shortening earlier messages and going on.",
            code="notice.context_overflow",
        )
        if built is not None and not self._summary_due(built[0]) and _input_tokens(built[0]) < _input_tokens(refused):
            return built
        return self._build_turn_view(reminders) if self._compact_quietly() or self._is_cancelled() else None

    def _learn_context_limit(self, limit: int) -> bool:
        """Use the provider's own figure from now on, for as long as this model stays selected."""
        current = self.context_limit
        if current is not None and limit >= current:
            return False
        if self.session_state.authorization.interaction_mode == "plan" and getattr(self.llm, "plan_client", None):
            return False  # another model answered; the figure is not about this one
        # A misread number must not shrink the window below what the model has already taken.
        if any((point.get("actual") or 0) > limit for point in self.session_state.context_history):
            return False
        logger.warning("context limit of %s lowered from %s to %d", getattr(self.llm, "model", ""), current, limit)
        self.llm.context_limit = limit
        return True

    def _compact_quietly(self) -> bool:
        """Summarize before a request that would not fit well; on failure send it as it is."""
        run = self.session_state.active_run()
        self._brake.enter(run.run_id if run is not None else "")
        if self._brake.on:
            return False
        self.ui.on_system_notice("Compacting the conversation…", code="notice.compacting")
        try:
            self.compact()
        except CompactionError as exc:
            logger.warning("automatic compaction skipped: %s", exc)
            if not self._is_cancelled():
                self._brake.failed()
                if self._brake.on:
                    self.ui.on_system_notice(
                        "The conversation could not be summarized, so this turn goes on with all of it.",
                        code="notice.compaction_failing",
                    )
            return False
        self._brake.summarized()
        if self._brake.on:
            self.ui.on_system_notice(
                "The context is full again right after each summary. This turn goes on without more of them. "
                "Ask for large files or output in parts.",
                code="notice.compaction_thrashing",
            )
        return True

    def _log_request(self, view) -> str:
        """Keep this request for the timeline's request view; never fails the turn."""
        if self.request_log is None:
            return ""
        run = self.session_state.active_run()
        model_config = run.model_config if run is not None else {}
        try:
            return self.request_log.record({
                "model": model_config.get("model") or str(getattr(self.llm, "model", "")),
                "transport": model_config.get("transport") or "",
                "sent": self._describe(view),
                "context_limit": self.context_limit,
                "watermark": self.compactor.context_watermark,
                # A subagent's requests keep their own baseline in the shared log.
                "agent_task_id": getattr(self.session_state, "agent_task_id", None) or "",
                "entries": [
                    {"record_id": entry.record_id, "source": entry.source, "message": entry.message}
                    for entry in view.entries
                ],
                "tools": list(view.tools),
                "numbers": request_numbers(view),
            })
        except Exception as exc:
            # A full disk fails every request: one line, not a traceback each time.
            logger.warning("request_log record failed: %s", exc, exc_info=not isinstance(exc, OSError))
            return ""

    def _note_sent(self, sent: dict) -> None:
        self._sent = sent

    def _log_response(
        self, request_id: str, response: ContentDone, usage: UsageRecord | None, started: float, sent: dict,
    ) -> None:
        try:
            self.request_log.finish(request_id, {
                "content": response.content,
                "reasoning": response.reasoning,
                "tool_calls": list(response.tool_calls),
                "finish_reason": response.finish_reason,
                "duration_ms": round((time.monotonic() - started) * 1_000),
                "usage": vars(usage) if usage is not None else None,
                "sent": sent,
            })
        except Exception:
            logger.warning("request_log finish failed", exc_info=True)

    def preview_context(self, *, detail: bool = False) -> dict:
        """Side-effect-free estimate of the next request, for the Context tab.

        It assembles the request the way ``run`` does, folding included, but
        skips memory recall, which may record what it injected. ``detail``
        lists every item with its content, for the detail view.
        """
        from ..workspace.context_usage import classify_context

        view, preview = self._context_view()
        return classify_context(
            view, preview=preview, watermark=self.compactor.context_watermark,
            limit=self.context_limit, detail=detail, sent=SentRequest(self._describe(view)) if detail else None,
        )

    def request_context(self) -> dict:
        """The next request whole, every item with its content, plus what goes on the wire."""
        from ..workspace.context_usage import classify_context

        view, preview = self._context_view()
        sent = SentRequest(self._describe(view))
        report = classify_context(
            view, preview=preview, watermark=self.compactor.context_watermark,
            limit=self.context_limit, detail=True, sent=sent,
        )
        return {"report": report, "messages": list(view.messages), "tools": list(view.tools), "sent": sent}

    def _describe(self, view) -> dict:
        """How the model client sends ``view``: its transport and parameters. Empty when it does not say."""
        describe = getattr(self.llm, "describe_request", None)
        if not callable(describe):
            return {}
        try:
            return describe(self._request_of(view, view.messages))
        except Exception:
            logger.warning("the model request could not be described", exc_info=True)
            return {}

    def _request_of(self, view, messages: Sequence[dict]) -> ModelRequest:
        return self.model_request(messages, view, breakpoints=getattr(view, "cache_breakpoints", None))

    def recorded_request(self, request_id: str) -> dict | None:
        """A logged request whole, laid out like ``request_context``, plus its reply."""
        return recorded_request(self.request_log, request_id)

    def _context_view(self):
        """The request in flight while one is out, else the next one; and whether it is that preview."""
        in_flight = self._in_flight_view
        return (in_flight, False) if in_flight is not None else (self._preview_view(), True)

    def _preview_view(self):
        # A copy: the detail view may be asked for while a turn appends records.
        records = list(self.session_state.message_records)
        reminders = self._prompt_manager.ephemeral_reminders()
        schemas, _ = self._settled_tools(self._encoded_tools(folded=self.compactor.folds()), records, reminders)
        return self._project(ContextBuilder(self.compactor.detached()), schemas, records, reminders)[0]

    def _output_reserve(self) -> int:
        return default_output_reserve(self.context_limit, getattr(self.llm, "output_limit", None))

    def _follow_tools(self, records: Sequence[MessageRecord], schemas: list[dict]) -> ConversationTools:
        """What this request says at its start and later about the tools the agent has now."""
        shown = [schema for schema in schemas if not is_held_back(schema)]
        return follow_tools(
            self.session_state.request_tools.get(self.tool_lookup), since_last_summary(records), shown,
            self._instructions(records), way=self.tool_lookup, midway=self._takes_tool_changes(),
        )

    def _takes_tool_changes(self) -> bool:
        return bool(getattr(self.llm, "takes_tool_changes", False))

    def _instructions(self, records: Sequence[MessageRecord]) -> str | None:
        """The system prompt without resident memory; None keeps the stored one unchanged.

        It is rendered from the current tools, so a resumed session is not
        told about tools it no longer has.
        """
        if self._render_system_prompt is not None:
            return self._render_system_prompt()
        if self.memory is None:
            return None
        return next(
            (record.message["content"] for record in records if record.message.get("role") == "system"),
            "",
        )

    def _with_memory(self, base_prompt: str | None) -> str | None:
        """The system prompt with resident memory, which goes last."""
        if base_prompt is None or self.memory is None:
            return base_prompt
        if not callable(getattr(self.memory, "resident_block", None)):
            # A memory without its own block decides on its own.
            return self.memory.project_system_prompt(base_prompt)
        return self.memory.project_system_prompt(base_prompt, self._resident_block())

    def _resident_block(self) -> str:
        memory = self.memory
        key = (
            tuple(getattr(memory, "readable_space_ids", ()) or ()),
            getattr(memory, "current_space_id", ""),
            getattr(memory, "resident_generation", 0),
        )
        if self._resident is None or self._resident[0] != key:
            self._resident = (key, memory.resident_block())
        return self._resident[1]

    def _build_turn_view(self, reminders: Sequence[dict]):
        """Project the transcript and this turn's reminders into one request view."""
        optional: list[str] = []
        recall = None
        recall_for_turn = getattr(self.memory, "recall_for_turn", None) if self.memory is not None else None
        if callable(recall_for_turn):
            recall = recall_for_turn(self.session_state)
            reminders = list(reminders)
            if recall.fact_text:
                reminders.append({"role": "user", "content": recall.fact_text})
            if recall.matter_text:
                reminders.append({"role": "user", "content": recall.matter_text})
            if recall.episode_text:
                optional.append(recall.episode_text)
        if goal := goal_reminder(self.session_state):
            reminders = [*reminders, {"role": "user", "content": goal}]
        reply_instructions = getattr(self.memory, "reply_instructions", None) if self.memory is not None else None
        if callable(reply_instructions):
            # Last, right after the user's message, where it outweighs the question's language.
            text = reply_instructions()
            if text:
                reminders = [*reminders, {"role": "user", "content": text}]
        records = self.session_state.message_records
        if self._schemas_for != self.tool_lookup:
            # Another model, or the provider turned the last request down.
            self.take_schemas()
        self.tool_schemas, self._tool_names = self._settled_tools(
            (self.tool_schemas, self._tool_names), records, reminders, optional)
        session = self.session_state
        view, followed, session.placed_reminders = self._project(
            self.context_builder, self.tool_schemas, records, reminders, optional)
        if self._takes_tool_changes():
            # A model that cannot leaves alone what the others had: with one of them it goes on from there.
            session.request_tools = {**session.request_tools, self.tool_lookup: followed}
        self.session_state.unseen_results = self.compactor.unseen()
        return view, recall, reminders

    def _settled_tools(self, encoded, records, reminders, optional=()):
        """The tools for the next request, with the one that reads old results when this request folds some.

        A request that folds for the first time names that tool in its placeholders, and one that has
        everything again does without it. So folding is tried on a copy, before the request is built.
        """
        if not self._prompt_manager.reads_results():
            return encoded
        schemas, names = encoded
        # A summary written on the way to this request names some, whatever is folded.
        needed = self._prompt_manager.names_results()
        if not needed:
            trial = self.compactor.detached()
            self._project(ContextBuilder(trial), schemas, records, reminders, optional)
            needed = trial.folds()
        return encoded if needed == (READ_RESULT in names) else self._encoded_tools(folded=needed)

    def _project(
        self, builder: ContextBuilder, schemas: list[dict], records: Sequence[MessageRecord],
        reminders: Sequence[dict], optional: Sequence[str] = (),
    ) -> tuple[Any, ConversationTools, tuple[PlacedReminder, ...]]:
        """The request view, with the tools and the reminders where it has them."""
        followed = self._follow_tools(records, schemas)
        placed = self._place_reminders(records, reminders, optional)
        view = builder.build(
            records,
            tools=[*followed.tools, *filter(is_held_back, schemas)],
            tool_changes=followed.changes,
            reminders=placed,
            optional_reminders=optional,
            system_prompt=self._with_memory(followed.prompt),
            context_limit=self.context_limit,
            conversation_key=self.session_state.session_id,
            output_reserve_tokens=self._output_reserve(),
            left_out=self.session_state.left_out_results,
            unseen=self.session_state.unseen_results,
            readable=self._prompt_manager.reads_results(),
        )
        return view, followed, placed

    def _place_reminders(
        self, records: Sequence[MessageRecord], reminders: Sequence[dict], optional: Sequence[str] = (),
    ) -> tuple[PlacedReminder, ...]:
        plan, carried = self._prompt_manager.plan_reminder()
        return place_reminders(
            self.session_state.placed_reminders, since_last_summary(records), [*(message["content"] for message in reminders), *optional],
            plan=plan, plan_carried=carried,
        )

    def _emit_compaction_lifecycle(self, view) -> None:
        if view.folded_record_ids:
            # The projection folded older tool results. Activated tool schemas
            # belong to the session and stay available on later requests.
            self._emit_lifecycle("pre_compact", {
                "context_tokens": view.estimated_tokens,
                "context_limit": self.context_limit,
                "watermark": self.compactor.context_watermark,
            })
            self._emit_lifecycle("post_compact", {
                "folded_count": len(view.folded_record_ids),
                "token_savings": 0,
                "context_tokens": view.estimated_tokens,
                "deactivated_tools": 0,
                "folded_record_ids": list(view.folded_record_ids),
                "over_budget": view.over_budget,
            })

    def _notice_retry(self, event: ModelRetry) -> None:
        detail = model_error_detail(event.error)
        seconds = max(1, round(event.wait_seconds))
        logger.info("model request retry %d/%d in %.1fs: %s", event.attempt, event.attempts, event.wait_seconds, detail)
        self.ui.on_system_notice(
            f"The model request failed: {detail}. Trying again in {seconds} s ({event.attempt}/{event.attempts}).",
            code="notice.model_retry",
            params={"detail": detail, "seconds": seconds, "attempt": event.attempt, "attempts": event.attempts},
        )

    def _notice_silence(self) -> None:
        seconds = round(SILENCE_NOTICE_SECONDS)
        self.ui.on_system_notice(
            f"The model has sent nothing for {seconds} s. Still waiting; stop the turn if you do not want to.",
            code="notice.model_silent", params={"seconds": seconds},
        )

    def model_request(
        self, messages: Sequence[dict], view, *, breakpoints: tuple[int, ...] | None,
    ) -> ModelRequest:
        """``messages`` with the tools of ``view``, for the model this run uses."""
        run = self.session_state.active_run()
        run_config = run.model_config if run is not None else {}
        return ModelRequest(
            messages=tuple(messages),
            tools=tuple(view.tools),
            context_token_estimate=view.estimated_tokens,
            cache_breakpoints=breakpoints,
            model=run_config.get("model") or None,
            transport=run_config.get("transport") or None,
            metadata={
                "interaction_mode": self.session_state.authorization.interaction_mode,
                # One key per session (a subagent has its own) keeps its requests on its cached prefix.
                # A side conversation begins like the main one, and shares its key.
                "cache_key": main_session_id(self.session_state.session_id) or self.session_state.session_id,
            },
        )

    def _stream_model_response(
        self,
        view,
        wire_messages,
        started: float,
    ) -> tuple[ContentDone, UsageRecord | None]:
        """Read one model stream, stopping early when the run is cancelled."""
        response = ContentDone("", finish_reason="incomplete")
        usage_record: UsageRecord | None = None
        self._partial_content = []
        self._partial_reasoning = []
        self._draft.begin()
        # Thinking runs from its first piece to the first piece of anything else.
        reasoning_started: float | None = None
        reasoning_ended: float | None = None
        quiet_since: float | None = None
        silence_noticed = False
        try:
            request = self._request_of(view, wire_messages)
            # Another client may answer in the end, or the pictures may be left out.
            request.metadata["on_sent"] = self._note_sent
            stream = self.llm(request, tools=list(request.tools))
            for event in stream:
                # A complete response that already arrived is kept: the normal
                # cancellation path records it and closes its tool calls.
                if self._is_cancelled() and not isinstance(event, (ContentDone, UsageEvent)):
                    # Stop reading as soon as the person presses Stop. Closing
                    # the generator closes the provider stream underneath.
                    close = getattr(stream, "close", None)
                    if callable(close):
                        close()
                    response = ContentDone(
                        "".join(self._partial_content),
                        reasoning="".join(self._partial_reasoning),
                        finish_reason="cancelled",
                    )
                    break
                if isinstance(event, ModelWaiting):
                    self._draft.keep(self._partial_content)
                    if quiet_since is None:
                        quiet_since = time.monotonic()
                    elif not silence_noticed and time.monotonic() - quiet_since >= SILENCE_NOTICE_SECONDS:
                        silence_noticed = True  # once per silence
                        self._notice_silence()
                    continue
                quiet_since, silence_noticed = None, False
                if isinstance(event, ModelRetry):
                    self._notice_retry(event)
                elif isinstance(event, ReasoningDelta):
                    if reasoning_started is None:
                        reasoning_started = time.monotonic()
                    self._partial_reasoning.append(event.piece)
                    self.ui.on_reasoning_delta(event.piece)
                elif isinstance(event, ContentDelta):
                    if reasoning_started is not None and reasoning_ended is None:
                        reasoning_ended = time.monotonic()
                    self._partial_content.append(event.piece)
                    self._draft.keep(self._partial_content)
                    self.ui.on_content_delta(event.piece)
                elif isinstance(event, ContentDone):
                    if reasoning_started is not None and reasoning_ended is None:
                        reasoning_ended = time.monotonic()
                    response = event
                elif isinstance(event, UsageEvent):
                    usage_record = usage_from_provider(event.usage, cost_usd=event.cost_usd)

        except ReplyInterrupted as exc:
            # Keep what arrived. The loop asks again, as for any reply that is not whole.
            logger.warning("model reply interrupted: %s", describe_model_error(exc.__cause__ or exc))
            response = ContentDone(
                "".join(self._partial_content), reasoning="".join(self._partial_reasoning),
                finish_reason="incomplete",
            )
        except Exception as exc:
            if usage_record is not None:
                self.record_auxiliary_usage(usage_record)
            self._emit_lifecycle("llm_error", {
                "error": f"{type(exc).__name__}: {exc}",
                "duration_ms": round((time.monotonic() - started) * 1_000, 3),
            })
            raise
        if reply_was_cut(response.finish_reason):
            self.ui.on_system_notice(
                "The connection broke during the model's reply; nothing in it was run.", code="notice.model_reply_cut",
            )
        if reasoning_started is not None and response.reasoning:
            ended = reasoning_ended if reasoning_ended is not None else time.monotonic()
            response = replace(response, reasoning_ms=round((ended - reasoning_started) * 1_000))
        return response, usage_record


def _input_tokens(view) -> int:
    return view.estimated_tokens - view.output_reserve_tokens


def _fixed_tokens(view) -> int:
    """What every request carries however short the conversation: instructions, tools, room for the reply."""
    system = sum(estimate_message_tokens(entry.message) for entry in view.entries if entry.message.get("role") == "system")
    return system + view.tool_schema_tokens + view.output_reserve_tokens
