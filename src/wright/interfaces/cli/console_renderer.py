"""Rich console renderer for the interactive CLI.

The shared Renderer contract does not import this module.
"""

from __future__ import annotations

import io
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import IO, Any, cast

from rich.console import Console, ConsoleOptions, Group, RenderResult
from rich.json import JSON as RichJSON
from rich.markup import escape
from rich.panel import Panel
from rich.rule import Rule
from rich.segment import Segment
from rich.text import Text

from ...application.workspace.references import shown_words
from ...domain.model.session.user_command import is_user_command_id
from ...domain.model.tool import ToolCall
from ..i18n import format_issues, t
from ..rendering.activity import (
    FRAME_SECONDS,
    activity_line,
    spinner,
    started_at,
    usage_line,
    wake_text,
)
from ..rendering.agents import (
    ENDED,
    agent_facts,
    agent_line,
    agent_reason,
    agent_state,
)
from ..rendering.answer_markdown import AnswerMarkdown
from ..rendering.contracts import TURN_FAILED, Renderer
from ..rendering.history import collect_history_entries, shortened
from ..rendering.permission import (
    answer_text,
    arrange_choices,
    choice_detail,
    request_rows,
)
from ..rendering.tool import (
    ICONS,
    call_failure,
    call_name,
    call_subject,
    plan_titles,
    result_outcome,
    result_subject,
    running_steps,
    shorten,
    shown_call,
)
from ..rendering.wrapping import wrap_rich_text
from .screen import Screen


def _tool_error(result: dict) -> str:
    return call_failure(result, str(result.get("err") or t("error.unknown")))


_LIVE_OUTPUT_LINES = 15
_OUTPUT_LINES = 15
_CHANGE_LINES = 80
# More of an unfinished answer than fits on any screen.
_DRAFT_CHARS = 12_000
# What the person ran with ``!`` is what they want to read.
_OWN_OUTPUT_LINES = 500


class _Under:
    """Text that belongs to the line above it. Unlike ``Padding``, it leaves no blanks behind the text to be copied."""

    def __init__(self, text: Text) -> None:
        self._text = text

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        for line in self._text.wrap(console, max(10, options.max_width - 4)):
            line.rstrip()
            yield Text.assemble("    ", line)


class _Answer:
    """Markdown without the blanks Rich fills each line up with: they would be copied along."""

    def __init__(self, text: str) -> None:
        self._markdown = AnswerMarkdown(text)

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        for line in console.render_lines(self._markdown, options, pad=False):
            while line and not line[-1].text.strip() and not (line[-1].style and line[-1].style.bgcolor):
                line.pop()
            if line and not (line[-1].style and line[-1].style.bgcolor):
                line[-1] = Segment(line[-1].text.rstrip(), line[-1].style)
            yield from line
            yield Segment.line()


@dataclass
class _LiveTool:
    call: Any
    result: dict | None = None
    output: str = ""
    phase: str = "planned"
    # The latest report of the agent that this call started.
    agent: dict[str, Any] | None = None

    @property
    def own(self) -> bool:
        """The person ran it with ``!``."""
        return is_user_command_id(str(getattr(self.call, "id", "") or ""))


class ConsoleRenderer(Renderer):
    """主缓冲交互渲染器：正在进行的内容画在输入行上方（``Preview``），定稿后打印进 scrollback。

    不进入备用缓冲区。只有 ``Screen`` 写终端；非 TTY 只打印定稿。
    """

    def __init__(self) -> None:
        wrap_rich_text()
        # highlight=False: 关闭 Rich 对纯文本的自动高亮（数字/URL 等），
        # 避免流式输出时把部分 token 误判为可高亮对象。
        # RichJSON / Markdown 等 Renderable 有自己的高亮逻辑，不受此影响。
        terminal = sys.stdout.isatty()
        self.screen = Screen(self if terminal else None)
        self._console = Console(
            highlight=False,
            file=cast("IO[str]", self.screen) if terminal else None,
            force_terminal=True if terminal else None,
        )
        self._lock = threading.Lock()
        self._version = 0
        self._drawn: tuple[Any, str] = (None, "")
        self._reasoning = ""
        self._content = ""
        self._final_answer: Any = None
        self._tools: list[_LiveTool] = []
        # When the turn in progress started, on the monotonic clock. None between turns.
        self._turn_started: float | None = None
        self._stopping = False
        self._stopped_usage = ""
        # What was printed already in this turn: changes the person was asked about, and the steps of the plan.
        self._asked_changes: list[str] = []
        self._printed_plan: list[str] = []

    @contextmanager
    def _change(self) -> Iterator[None]:
        with self._lock:
            try:
                yield
            finally:
                self._version += 1

    # ----- Preview, called from the thread of the line being typed

    @property
    def moving(self) -> bool:
        return bool(self._turn_started is not None or self._reasoning or self._content or self._tools)

    def draw(self, width: int, height: int) -> str:
        with self._lock:
            now = time.monotonic()
            state = (self._version, int(now / FRAME_SECONDS), width, height)
            if self._drawn[0] != state:  # one drawing of the line asks several times
                self._drawn = (state, self._draw(now, width, height))
            return self._drawn[1]

    def _draw(self, now: float, width: int, height: int) -> str:
        """The end of what is being written, and what Wright is doing."""
        if not self.moving:
            return ""
        # A full last column makes some terminals begin another line.
        console = Console(
            file=io.StringIO(), width=max(20, width - 1), highlight=False, force_terminal=True,
            color_system=self._console.color_system, legacy_windows=False,
        )
        parts: list[Any] = []
        if self._reasoning and not self._content:
            parts.append(Text(self._reasoning[-_DRAFT_CHARS:], style="dim italic"))
        if self._content:
            parts.append(Text(self._content[-_DRAFT_CHARS:].lstrip("\n")))
        parts.extend(self._tool_card(block) for block in self._tools)
        lines: list[str] = []
        if parts:
            console.print(Group(*parts))
            lines = console.file.getvalue().splitlines()[-max(3, height * 2 // 3):]
            lines.insert(0, "")
        if self._turn_started is not None:
            if self._stopping:
                doing = t("activity.stopping")
            elif self._tools:
                doing = t("activity.running")
            else:
                doing = t("activity.writing" if self._content else "activity.thinking")
            lines += ["", f"\x1b[2m{spinner(now)} {activity_line(doing, self._turn_started, now)}\x1b[0m"]
        return "".join(f"{line}\n" for line in lines)

    def _json_body(self, value: Any) -> Any:
        try:
            return RichJSON.from_data(value)
        except (TypeError, ValueError):
            return Text(str(value), style="dim")

    def _tool_card(self, block: _LiveTool) -> Any:
        """One line on what was done and what came of it, and below it what a reader needs at once."""
        name, arguments = shown_call(_tool_call_name(block.call), _tool_call_arguments(block.call))
        done = block.result is not None
        ok = done and bool(block.result.get("ok"))
        phase = block.phase if not done else "done" if ok else "error"
        color = {"done": "green", "error": "red"}.get(phase, "yellow")
        title = Text.assemble((f"{ICONS.get(phase, '○')} ", color), (call_name(name), "bold"))
        # The whole command: nothing here can be opened to read the rest of it.
        room = self._console.width * (3 if name == "shell" else 1) - len(name) - 20
        settled = block.result or {}
        known = result_subject(name, settled.get("data"), settled.get("display"), max(20, room))
        if subject := known or call_subject(name, arguments, max(20, room)):
            title.append(f" · {subject}")
        if name == "shell" and arguments.get("description"):
            title.append(f" · {call_subject(name, {'command': arguments.get('command')}, max(20, room))}", style="dim")

        result = result_outcome(name, block.result)
        if block.agent is not None:
            title.append(f" · {agent_facts(block.agent)}", style="dim")
        elif result.summary and ok:
            title.append(f" · {result.summary}", style="dim")
        parts: list[Any] = [title]
        if not done and block.output:
            parts.append(_Under(shorten(Text(block.output, style="dim"), _LIVE_OUTPUT_LINES, from_end=True)))
        elif result.detail.plain.strip() and not result.quiet:
            changed = isinstance(block.result.get("display"), dict) and "diff" in block.result["display"]
            limit = _OWN_OUTPUT_LINES if block.own else _CHANGE_LINES if changed else _OUTPUT_LINES
            detail = self._not_shown_yet(result.detail) if changed else result.detail
            if plan_titles(block.result) and plan_titles(block.result) == self._printed_plan:
                detail = Text("\n".join(running_steps(block.result)))
            shown = shorten(detail, limit, from_end=result.from_end)
            if not block.own and not changed:
                shown.stylize("dim")
            if shown.plain.strip():
                parts.append(_Under(shown))
        if done and not ok:
            parts.append(_Under(Text(_tool_error(block.result), style="red")))
        return Group(*parts)

    def _not_shown_yet(self, change: Text) -> Text:
        """What the approval of this change did not show. Printed lines stay, so one copy is enough."""
        asked = next((text for text in self._asked_changes if change.plain.startswith(text)), "")
        return change[len(asked):] if asked else change

    def _finished(self, tools: list[_LiveTool]) -> Any:
        parts: list[Any] = []
        if self._reasoning:
            parts.append(Text(t("tool.thinking"), style="bold dim bright_black"))
            parts.append(Text(self._reasoning.strip(), style="dim"))
        answer = self._final_answer if self._final_answer is not None else self._content
        if isinstance(answer, str):
            if answer.strip():
                parts.append(_Answer(answer))
        else:
            parts.append(self._json_body(answer))
        parts.extend(self._tool_card(block) for block in tools)
        return Group(*parts) if parts else None

    def _settle(self) -> None:
        """What was being shown is final now, but for a command of the person's own that still runs."""
        running = [block for block in self._tools if block.result is None and block.own]
        settled = [block for block in self._tools if block not in running]
        renderable = self._finished(settled)
        for block in settled:
            self._printed_plan = plan_titles(block.result) or self._printed_plan
        self._reasoning = ""
        self._content = ""
        self._final_answer = None
        self._tools = running
        if renderable is not None:
            self._console.print()
            self._console.print(renderable)

    def _find_tool(self, tool_call) -> _LiveTool | None:
        if call_id := _tool_call_id(tool_call):
            for block in self._tools:
                if _tool_call_id(block.call) == call_id:
                    return block
        name = _tool_call_name(tool_call)
        running = [
            block for block in self._tools
            if block.result is None and _tool_call_name(block.call) == name
        ]
        return running[-1] if running else None

    def _running_command(self) -> _LiveTool | None:
        running = [
            block for block in self._tools
            if block.result is None and _tool_call_name(block.call) == "shell"
        ]
        return running[-1] if running else None

    def leave_session(self) -> None:
        """Freeze what is on screen; the next events come from another session."""
        with self._change():
            self._settle()
            self._tools = []
            self._asked_changes, self._printed_plan = [], []
            self._turn_started = None
            self._stopping = False

    # ----- Renderer 接口实现 -----

    def on_rejoin(self, session: Any, view: dict[str, Any]) -> None:
        self.render_session_history(session, items=view["history"])
        turn = view["active_turn"]
        if turn is not None:
            with self._change():
                self._turn_started = started_at(str(turn.get("started_at") or ""))
        previous = ""
        for item in turn["timeline"] if turn is not None else ():
            text = str(item.get("text") or "")
            if item.get("role") == "user":
                self._show_question(shown_words(text, item.get("quotes") or ()))
            elif item["kind"] == "tool":
                self._replay_tool(item)
            elif item["kind"] == "wake":
                self.on_system_notice(wake_text(item))
            else:
                if previous == "text":
                    self.on_turn_begin()
                (self.on_reasoning_delta if item["kind"] == "reasoning" else self.on_content_delta)(text)
            previous = item["kind"]
        for item in view["queued"]:
            self.show_submitted_input(shown_words(str(item.get("prompt") or ""), item.get("quotes") or ()), queued=True)

    def _replay_tool(self, item: dict[str, Any]) -> None:
        call = ToolCall(
            name=str(item.get("name") or "tool"), arguments=dict(item.get("arguments") or {}), id=str(item["call_id"]),
        )
        self.on_tool_call(call)
        self.on_tool_phase(call, str(item.get("phase") or "planned"))
        if item.get("output"):
            self.on_command_output(str(item["output"]))
        if item.get("result") is not None:
            self.on_tool_result(call, item["result"])

    def on_turn_begin(self) -> None:
        with self._change():
            self._settle()

    def on_turn_started(self) -> None:
        with self._change():
            self._turn_started = time.monotonic()
            self._asked_changes, self._printed_plan = [], []
            self._stopping = False

    def on_turn_ended(self, outcome: str) -> None:
        with self._change():
            self._settle()
            self._turn_started = None
            self._stopping = False
            usage, self._stopped_usage = self._stopped_usage, ""
            if outcome == "cancelled":
                self._console.print()
                self._console.print(t("turn.stopped"), style="yellow", markup=False)
            if usage:
                self._console.print(usage, style="dim", markup=False)

    def on_waiting(self, reason: str) -> None:
        self.on_system_notice(t("cli.once.waiting", reason=reason))

    def on_reasoning_delta(self, piece: str) -> None:
        if not piece:
            return
        with self._change():
            self._reasoning += piece

    def on_content_delta(self, piece: str) -> None:
        if not piece:
            return
        with self._change():
            self._content += piece

    def on_tool_call(self, tool_call) -> None:
        with self._change():
            if self._reasoning or self._content:
                self._settle()
            self._tools.append(_LiveTool(call=tool_call))

    def on_tool_phase(self, tool_call, phase: str) -> None:
        with self._change():
            block = self._find_tool(tool_call)
            if block is not None:
                block.phase = phase

    def on_command_output(self, line: str) -> None:
        with self._change():
            block = self._running_command()
            if block is None:
                return
            block.output += line

    def on_checkpoint_error(self, error: str) -> None:
        with self._change():
            self._console.print()
            self._console.print(
                Panel(
                    Text(t("notice.checkpoint_failed", detail=error), style="red"),
                    title=f"[bold]{t('checkpoint.failed_title')}[/bold]",
                    border_style="red",
                    padding=(0, 1),
                )
            )

    def on_agent_event(self, event: dict[str, Any]) -> None:
        with self._change():
            call = next((block for block in self._tools if _tool_call_id(block.call) == event.get("tool_call_id")), None)
            if call is not None:
                # Its card follows the agent and ends with what came of it.
                call.agent = event
                return
            if event.get("status") not in ENDED:
                return
            state = agent_state(event)
            line = Text(f"{ICONS[state]} {agent_line(event)}", style={"done": "green"}.get(state, "red"))
            if reason := agent_reason(event):
                line.append(f"\n  {reason}", style="red")
            self._console.print(line)

    def on_tool_result(self, tool_call, tool_result) -> None:
        with self._change():
            if hasattr(tool_result, "to_dict"):
                tool_result = tool_result.to_dict()
            block = self._find_tool(tool_call)
            if block is None:
                block = _LiveTool(call=tool_call)
                self._tools.append(block)
            block.result = tool_result
            if all(block.result is not None for block in self._tools):
                self._settle()

    def on_usage_summary(
        self, prompt_tokens: int, completion_tokens: int, total_tokens: int,
    ) -> None:
        with self._change():
            self._settle()
            started = self._turn_started
            seconds = None if started is None else time.monotonic() - started
            line = usage_line(total_tokens, seconds)
            if not total_tokens:
                return  # nothing came back from the model; the failure that follows says so
            if self._stopping:
                self._stopped_usage = line  # told after the word that the turn stopped
                return
            self._console.print()
            self._console.print(line, style="dim", markup=False)

    def on_context_compact(
        self,
        folded_count: int,
        prompt_tokens: int | None,
        context_limit: int | None,
        context_watermark: float,
    ) -> None:
        with self._change():
            if prompt_tokens is not None and context_limit:
                ctx_usage = f"{prompt_tokens:,} / {context_limit:,}"
                ctx_pct = f" ({prompt_tokens / context_limit:.1%})"
            else:
                ctx_usage = "? / ?"
                ctx_pct = ""
            watermark = f"{context_watermark:.0%}"
            if folded_count > 0:
                msg = t("context.compacted", count=folded_count)
                style = "dark_orange"
            else:
                msg = t("context.no_fold")
                style = "yellow"
            self._console.print()
            self._console.print(
                f"[{style}]"
                + t("context.usage", message=msg, usage=ctx_usage, percent=ctx_pct, watermark=watermark)
                + "[/]"
            )

    def on_completion_rejected(self, issues: Any = ()) -> None:
        detail = format_issues(issues)
        with self._change():
            self._settle()
            self._console.print()
            self._console.print(t("verification.rejected", detail=detail), style="yellow", markup=False)

    def on_final(self, answer) -> None:
        with self._change():
            self._final_answer = answer
            self._settle()

    def on_system_notice(self, text: str | Text, *, code: str = "", params: dict | None = None) -> None:
        del params
        with self._change():
            if code == TURN_FAILED:
                self._console.print()
                self._console.print(f"✗ {text}", style="red", markup=False)
                return
            self._console.print(text, markup=False)

    def show_stopping(self) -> None:
        """The person asked for it; the turn says itself when it has ended."""
        with self._change():
            self._stopping = True

    def show_blank(self) -> None:
        self._console.print()

    def show_line(self, text: str, *, style: str | None = None) -> None:
        if style:
            self._console.print(text, style=style, markup=False)
        else:
            self._console.print(text, markup=False)

    def present_permission(self, payload: dict[str, Any], *, answers: bool = True) -> None:
        """Show an approval request, and its numbered answers unless a menu shows them."""
        with self._change():
            info = Text()
            info.append(f"{t('permission.tool')}  ", style="bold")
            info.append(str(payload.get("tool_name", "")))
            for name, value in request_rows(payload):
                info.append(f"\n{name}  ", style="bold")
                if isinstance(value, Text):
                    info.append("\n")
                    if value.plain.strip():
                        self._asked_changes.append(value.plain.rstrip())
                    value = shorten(value, _CHANGE_LINES)
                info.append(value)
            self._console.print()
            self._console.print(
                Panel(
                    info,
                    title=f"[bold]{t('permission.title')}[/bold]",
                    border_style="yellow",
                    padding=(0, 1),
                )
            )
            if not answers:
                return
            main, more = arrange_choices(payload)
            self._show_answers(main, 1, str(payload.get("cwd") or ""))
            if more:
                self._console.print(f"  {len(main) + 1}. {escape(t('terminal.answer.more'))}")

    def show_more_answers(self, payload: dict[str, Any]) -> None:
        """The answers behind "More options", numbered on from the others."""
        with self._change():
            main, more = arrange_choices(payload)
            self._show_answers(more, len(main) + 1, str(payload.get("cwd") or ""))

    def _show_answers(self, choices: list[dict[str, Any]], start: int, cwd: str) -> None:
        for index, choice in enumerate(choices, start):
            self._console.print(f"  {index}. [bold]{escape(answer_text(choice, cwd))}[/]")
            if detail := choice_detail(choice):
                self._console.print(Text(f"     {detail}", style="dim"))

    def present_question(
        self,
        *,
        question: str,
        context: str = "",
        options: tuple[str, ...] = (),
    ) -> None:
        with self._change():
            body = Text()
            body.append(question, style="cyan")
            if context:
                body.append(f"\n{context}", style="dim")
            if options:
                body.append("\n")
                for idx, opt in enumerate(options, start=1):
                    body.append(f"\n  {idx}. {opt}", style="dim")
            self._console.print()
            self._console.print(
                Panel(
                    body,
                    title=f"[bold]{t('cli.answer_needed')}[/bold]",
                    border_style="cyan",
                    padding=(1, 2),
                )
            )

    def show_submitted_input(self, text: str, *, queued: bool = False) -> None:
        with self._change():
            if queued:
                preview = text.replace("\n", " ")
                if len(preview) > 80:
                    preview = preview[:77] + "..."
                self._console.print(t("cli.queued_preview", preview=preview), style="dim", markup=False)
                return
            self._show_question(text)

    def on_user_message(self, text: str, *, queued: bool = False) -> None:
        if queued:
            self.show_submitted_input(text, queued=True)
            return
        with self._change():
            self._settle()
            self._show_question(text)

    def _show_question(self, text: str) -> None:
        self._console.print()
        first, *rest = text.split("\n")
        self._console.print(Text("\n".join((f"❯ {first}", *(f"  {line}" for line in rest))), style="bold cyan"))

    def render_session_history(
        self,
        session_state: Any,
        max_turns: int = 5,
        pager: bool = False,
        items: list[dict[str, Any]] | None = None,
    ) -> None:
        """Resume 时展示历史对话摘要；/history all 时以 pager 全量展示。

        pager=False（默认）：最近 max_turns 轮，最后一条回答完整，更早的只留开头，直接打终端。
        pager=True：全量不截断，用 Rich pager（less 风格）包住，
                   用户可 j/k 滚动、/ 搜索、q 退出。
        """
        if items is None and hasattr(session_state, "history_items"):
            items = session_state.history_items()
        total_final = (
            len(items) if items is not None else sum(1 for turn in session_state.turns if turn.route == "final")
        )
        entries = collect_history_entries(
            session_state, max_turns=None if pager else max_turns, items=items,
        )
        if not entries:
            return

        shown = len(entries)
        if pager:
            suffix = t("history.full_count", count=shown)
            title_label = t("history.full_title")
        else:
            suffix = (
                t("history.recent", count=shown)
                if total_final > shown
                else t("history.total", count=shown)
            )
            title_label = t("history.summary_title")
        sid = getattr(session_state, "session_id", "?")

        def _render_to(con: Console) -> None:
            con.print()
            con.print(
                Rule(
                    f"[dim]{title_label}  {sid} · {suffix}[/dim]",
                    style="dim",
                )
            )

            for position, (user_text, reply, attachments) in enumerate(entries, 1):
                con.print()
                if user_text:
                    if pager:
                        # 全量模式：完整展示用户输入（可能多行）
                        con.print(Text(f"❯ {user_text}", style="dim cyan"))
                    else:
                        # 摘要模式：单行截断，保持简洁
                        display_user = user_text.replace("\n", " ")
                        if len(display_user) > 120:
                            display_user = display_user[:117] + "..."
                        con.print(Text(f"❯ {display_user}", style="dim cyan"))
                for index, attachment in enumerate(attachments, 1):
                    con.print(Text(
                        f"  🖼 [{index}] {attachment.filename} "
                        f"({attachment.width}×{attachment.height})",
                        style="dim cyan",
                    ))

                # 接着聊要看的是最后一条回答，所以它总是完整的
                display_answer = reply if pager or position == shown else shortened(reply)
                con.print()
                con.print(_Answer(display_answer))
                if display_answer != reply:
                    con.print(t("history.truncated"), style="dim italic")

            con.print()
            if not pager:
                con.print(
                    Rule(f"[dim]{t('history.divider')}[/dim]", style="dim")
                )
                con.print()

        if pager:
            with self._console.pager(styles=True):
                _render_to(self._console)
        else:
            _render_to(self._console)


def _tool_call_arguments(tool_call) -> Any:
    return tool_call.get("arguments") if isinstance(tool_call, dict) else getattr(tool_call, "arguments", None)


def _tool_call_id(tool_call) -> str:
    value = tool_call.get("id") if isinstance(tool_call, dict) else getattr(tool_call, "id", "")
    return str(value or "")


def _tool_call_name(tool_call) -> str:
    name = getattr(tool_call, "name", None)
    if not name and isinstance(tool_call, dict):
        name = tool_call.get("name")
    return str(name or "tool")
