"""Rich console renderer for the interactive CLI.

The shared Renderer contract does not import this module.
"""

from __future__ import annotations

import sys
import threading
from dataclasses import dataclass
from typing import Any

from rich.console import Console, ConsoleOptions, Group, RenderResult
from rich.json import JSON as RichJSON
from rich.live import Live
from rich.markdown import Markdown
from rich.markup import escape
from rich.panel import Panel
from rich.rule import Rule
from rich.text import Text

from ...domain.model.session.user_command import is_user_command_id
from ...domain.model.tool import ToolCall
from ..i18n import agent_failure_text, format_issues, t, tool_error_text
from ..rendering.contracts import Renderer
from ..rendering.history import collect_history_entries
from ..rendering.permission import (
    answer_text,
    arrange_choices,
    choice_text,
    request_rows,
)
from ..rendering.tool import ICONS, call_subject, result_outcome, shorten, shown_call


def _tool_error(result: dict) -> str:
    return tool_error_text(result, fallback=str(result.get("err") or t("error.unknown")))


_LIVE_OUTPUT_LINES = 15
_OUTPUT_LINES = 15
_CHANGE_LINES = 80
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


@dataclass
class _LiveTool:
    call: Any
    result: dict | None = None
    output: str = ""
    phase: str = "planned"


class ConsoleRenderer(Renderer):
    """主缓冲交互渲染器：当前这一轮在可见尾巴里原地更新，收口后固化进 scrollback。

    不进入备用缓冲区。TTY 上用 Rich Live 刷新预览；非 TTY 只在收口时打印定稿。
    """

    def __init__(self) -> None:
        # highlight=False: 关闭 Rich 对纯文本的自动高亮（数字/URL 等），
        # 避免流式输出时把部分 token 误判为可高亮对象。
        # RichJSON / Markdown 等 Renderable 有自己的高亮逻辑，不受此影响。
        self._console = Console(
            highlight=False,
            force_terminal=True if sys.stdout.isatty() else None,
        )
        # 全局终端写入锁：序列化绘制，不覆盖 stdin 等待。
        # 读键盘只在 REPL 收集线程；Agent 线程通过 InteractionHub 等待回复。
        self._prompt_lock = threading.Lock()
        self._live: Live | None = None
        self._reasoning = ""
        self._content = ""
        self._final_answer: Any = None
        self._usage_line: str | None = None
        self._tools: list[_LiveTool] = []

    def _can_live(self) -> bool:
        # StringIO / piped captures have no isatty; don't start Live there.
        stream = getattr(self._console, "file", None)
        checker = getattr(stream, "isatty", None)
        if checker is None:
            return False
        try:
            if not checker():
                return False
        except (OSError, ValueError):
            return False
        return bool(self._console.is_terminal)

    def _has_stream(self) -> bool:
        return bool(self._reasoning or self._content or self._final_answer is not None)

    def _has_preview(self) -> bool:
        return self._has_stream() or bool(self._tools)

    def _json_body(self, value: Any) -> Any:
        try:
            return RichJSON.from_data(value)
        except (TypeError, ValueError):
            return Text(str(value), style="dim")

    def _answer_panel(self, answer: Any) -> Panel:
        if isinstance(answer, str):
            content: Any = Markdown(answer)
        else:
            content = self._json_body(answer)
        return Panel(
            content,
            title=f"[bold]{t('tool.answer')}[/bold]",
            title_align="left",
            border_style="green",
            padding=(1, 1),
        )

    def _draft_text(self, text: str) -> Text:
        prefixed = "\n".join(
            f"│ {line}" if line else "│" for line in text.split("\n")
        )
        return Text(prefixed, style="dim white")

    def _tool_card(self, block: _LiveTool) -> Any:
        """One line on what was done and what came of it, and below it what a reader needs at once."""
        name, arguments = shown_call(_tool_call_name(block.call), _tool_call_arguments(block.call))
        done = block.result is not None
        ok = done and bool(block.result.get("ok"))
        phase = block.phase if not done else "done" if ok else "error"
        color = {"done": "green", "error": "red"}.get(phase, "yellow")
        title = Text.assemble((f"{ICONS.get(phase, '○')} ", color), (name, "bold"))
        # The whole command: nothing here can be opened to read the rest of it.
        room = self._console.width * (3 if name == "shell" else 1) - len(name) - 20
        if subject := call_subject(name, arguments, max(20, room)):
            title.append(f" · {subject}")

        result = result_outcome(name, block.result)
        if result.summary and ok:
            title.append(f" · {result.summary}", style="dim")
        parts: list[Any] = [title]
        own = is_user_command_id(str(getattr(block.call, "id", "") or ""))
        if not done and block.output:
            parts.append(_Under(shorten(Text(block.output, style="dim"), _LIVE_OUTPUT_LINES, from_end=True)))
        elif result.detail.plain.strip() and not result.quiet:
            changed = isinstance(block.result.get("display"), dict) and "diff" in block.result["display"]
            limit = _OWN_OUTPUT_LINES if own else _CHANGE_LINES if changed else _OUTPUT_LINES
            shown = shorten(result.detail, limit, from_end=result.from_end)
            if not own and not changed:
                shown.stylize("dim")
            parts.append(_Under(shown))
        if done and not ok:
            parts.append(_Under(Text(_tool_error(block.result), style="red")))
        return Group(*parts)

    def _current_renderable(self, *, settled: bool) -> Any:
        parts: list[Any] = []
        if self._reasoning:
            parts.append(Text(t("tool.thinking"), style="bold dim bright_black"))
            parts.append(Text(self._reasoning, style="dim"))
        if self._final_answer is not None and settled:
            parts.append(self._answer_panel(self._final_answer))
        elif self._content:
            parts.append(Text(t("tool.answer"), style="bold dim white"))
            parts.append(self._draft_text(self._content))
        for block in self._tools:
            parts.append(self._tool_card(block))
        if self._usage_line:
            parts.append(Text.from_markup(self._usage_line))
        if not parts:
            return Text("")
        if len(parts) == 1:
            return parts[0]
        return Group(*parts)

    def _suspend_live(self) -> None:
        live = self._live
        if live is None:
            return
        self._live = None
        try:
            live.stop()
        except Exception:  # Live 拆掉时终端可能已不可写
            pass

    def _ensure_live(self) -> None:
        if self._live is not None or not self._can_live() or not self._has_preview():
            return
        # 把当前画面的快照交给 Live，不要传 get_renderable。
        # Live 的 auto-refresh 在后台线程跑；回调里读 _reasoning/_tools 会和
        # 持有 _prompt_lock 的主线程打架。回调里再加锁又会和 live.update()
        # 形成死锁（主线程: prompt_lock→live._lock；刷新线程相反）。
        self._live = Live(
            self._current_renderable(settled=False),
            console=self._console,
            auto_refresh=True,
            refresh_per_second=16,
            transient=True,  # 权限确认要能擦掉预览；收口前改成 False 把最后一帧冻进 scrollback
            redirect_stdout=False,
            redirect_stderr=False,
            vertical_overflow="ellipsis",
            screen=False,
        )
        self._live.start()

    def _refresh_live(self) -> None:
        live = self._live
        if live is None:
            self._ensure_live()
            return
        try:
            live.update(self._current_renderable(settled=False), refresh=False)
        except Exception:  # 刷新失败就丢这一帧
            pass

    def _reset_stream(self) -> None:
        self._reasoning = ""
        self._content = ""
        self._final_answer = None
        self._usage_line = None

    def _reset_all(self) -> None:
        self._reset_stream()
        self._tools = []

    def _print_settled(self, renderable: Any) -> None:
        if isinstance(renderable, Text) and not renderable.plain:
            return
        self._console.print()
        self._console.print(renderable)

    def _freeze(self, renderable: Any) -> None:
        """把当前尾巴定格进主缓冲历史：有 Live 就留最后一帧，否则直接打印。"""
        live = self._live
        if live is not None:
            try:
                live.update(renderable, refresh=True)
                live.transient = False
                self._suspend_live()
                return
            except Exception:  # 定格失败则改走普通 print
                self._suspend_live()
        self._print_settled(renderable)

    def _commit(self, *, settled: bool) -> None:
        if not self._has_preview():
            self._suspend_live()
            return
        self._freeze(self._current_renderable(settled=settled))
        self._reset_all()

    def _commit_stream_if_any(self) -> None:
        if not self._has_stream() or self._tools:
            return
        self._freeze(self._current_renderable(settled=False))
        self._reset_stream()

    def _commit_tools_if_done(self) -> None:
        if not self._tools or any(block.result is None for block in self._tools):
            return
        self._commit(settled=True)

    def _find_tool(self, tool_call) -> _LiveTool | None:
        call_id = getattr(tool_call, "id", None)
        if not call_id and isinstance(tool_call, dict):
            call_id = tool_call.get("id")
        if call_id:
            for block in self._tools:
                block_id = getattr(block.call, "id", None)
                if not block_id and isinstance(block.call, dict):
                    block_id = block.call.get("id")
                if block_id == call_id:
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
        with self._prompt_lock:
            self._commit(settled=False)
            self._reset_all()

    # ----- Renderer 接口实现 -----

    def on_rejoin(self, session: Any, view: dict[str, Any]) -> None:
        self.render_session_history(session, items=view["history"])
        turn = view["active_turn"]
        previous = ""
        for item in turn["timeline"] if turn is not None else ():
            text = str(item.get("text") or "")
            if item.get("role") == "user":
                self._show_question(text)
            elif item["kind"] == "tool":
                self._replay_tool(item)
            else:
                if previous == "text":
                    self.on_turn_begin()
                (self.on_reasoning_delta if item["kind"] == "reasoning" else self.on_content_delta)(text)
            previous = item["kind"]
        for item in view["queued"]:
            self.show_submitted_input(str(item.get("prompt") or ""), queued=True)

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
        with self._prompt_lock:
            self._commit(settled=False)

    def on_waiting(self, reason: str) -> None:
        self.on_system_notice(t("cli.once.waiting", reason=reason))

    def on_reasoning_delta(self, piece: str) -> None:
        if not piece:
            return
        with self._prompt_lock:
            self._reasoning += piece
            self._refresh_live()

    def on_content_delta(self, piece: str) -> None:
        if not piece:
            return
        with self._prompt_lock:
            self._content += piece
            self._refresh_live()

    def on_tool_call(self, tool_call) -> None:
        with self._prompt_lock:
            self._commit_stream_if_any()
            self._tools.append(_LiveTool(call=tool_call))
            self._refresh_live()

    def on_tool_phase(self, tool_call, phase: str) -> None:
        with self._prompt_lock:
            block = self._find_tool(tool_call)
            if block is not None:
                block.phase = phase
                self._refresh_live()

    def on_command_output(self, line: str) -> None:
        with self._prompt_lock:
            block = self._running_command()
            if block is None:
                return
            block.output += line
            self._refresh_live()

    def on_checkpoint_error(self, error: str) -> None:
        with self._prompt_lock:
            self._suspend_live()
            self._console.print()
            self._console.print(
                Panel(
                    Text(t("notice.checkpoint_failed", detail=error), style="red"),
                    title=f"[bold]{t('checkpoint.failed_title')}[/bold]",
                    border_style="red",
                    padding=(0, 1),
                )
            )
            self._ensure_live()

    def on_agent_event(self, event: dict[str, Any]) -> None:
        with self._prompt_lock:
            self._suspend_live()
            status = str(event.get("status", "unknown"))
            task_id = str(event.get("task_id", "?"))
            depth = event.get("depth", "?")
            task = str(event.get("task", ""))
            if len(task) > 100:
                task = task[:97] + "..."
            style = {
                "running": "cyan",
                "completed": "green",
                "failed": "red",
                "cancelled": "yellow",
                "timed_out": "yellow",
            }.get(status, "dim")
            line = Text(f"agent {task_id} · d{depth} · {status}", style=style)
            if task:
                line.append(f" {task}", style="dim")
            if reason := agent_failure_text(event):
                line.append(f"\n  {reason}", style="red")
            self._console.print(line)
            self._ensure_live()

    def on_tool_result(self, tool_call, tool_result) -> None:
        with self._prompt_lock:
            if hasattr(tool_result, "to_dict"):
                tool_result = tool_result.to_dict()
            block = self._find_tool(tool_call)
            if block is None:
                block = _LiveTool(call=tool_call)
                self._tools.append(block)
            block.result = tool_result
            self._refresh_live()
            self._commit_tools_if_done()

    def on_usage(
        self,
        prompt_tokens: int | None,
        completion_tokens: int | None,
        total_tokens: int | None,
        context_limit: int | None,
    ) -> None:
        inp = prompt_tokens if prompt_tokens is not None else "?"
        out = completion_tokens if completion_tokens is not None else "?"
        tot = total_tokens if total_tokens is not None else "?"
        line = "[dark_orange]" + t("usage.request", input=inp, output=out, total=tot) + "[/]"
        with self._prompt_lock:
            attached = self._has_preview()
            self._usage_line = line
            if attached:
                self._refresh_live()
            else:
                self._console.print()
                self._console.print(line)
                self._usage_line = None

    def on_usage_summary(
        self, prompt_tokens: int, completion_tokens: int, total_tokens: int,
    ) -> None:
        with self._prompt_lock:
            self._commit(settled=True)
            self._console.print(
                "[dark_orange]"
                + t(
                    "usage.task",
                    input=f"{prompt_tokens:,}",
                    output=f"{completion_tokens:,}",
                    total=f"{total_tokens:,}",
                )
                + "[/]"
            )

    def on_context_compact(
        self,
        folded_count: int,
        prompt_tokens: int | None,
        context_limit: int | None,
        context_watermark: float,
    ) -> None:
        with self._prompt_lock:
            self._suspend_live()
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
            self._ensure_live()

    def on_completion_rejected(self, issues: Any = ()) -> None:
        detail = format_issues(issues)
        with self._prompt_lock:
            self._commit(settled=False)
            self._console.print()
            self._console.print(t("verification.rejected", detail=detail), style="yellow", markup=False)

    def on_final(self, answer) -> None:
        with self._prompt_lock:
            self._final_answer = answer
            self._commit(settled=True)

    def on_system_notice(self, text: str | Text, *, code: str = "", params: dict | None = None) -> None:
        del code, params
        with self._prompt_lock:
            self._suspend_live()
            self._console.print(text, markup=False)
            self._ensure_live()

    def pause_display(self) -> None:
        """Stop Live so the next prompt owns the terminal."""
        with self._prompt_lock:
            self._suspend_live()

    def resume_display(self) -> None:
        """Restore Live after a prompt returns the terminal."""
        with self._prompt_lock:
            self._ensure_live()

    def settle_for_prompt(self) -> None:
        """Commit the current turn before the main instruction prompt."""
        with self._prompt_lock:
            self._commit(settled=True)
            self._console.print()

    def show_blank(self) -> None:
        self._console.print()

    def show_line(self, text: str, *, style: str | None = None) -> None:
        if style:
            self._console.print(text, style=style, markup=False)
        else:
            self._console.print(text, markup=False)

    def present_permission(self, payload: dict[str, Any]) -> None:
        """Show an approval request and its numbered answers."""
        with self._prompt_lock:
            self._suspend_live()
            info = Text()
            info.append(f"{t('permission.tool')}  ", style="bold")
            info.append(str(payload.get("tool_name", "")))
            for name, value in request_rows(payload):
                info.append(f"\n{name}  ", style="bold")
                if isinstance(value, Text):
                    info.append("\n")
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
            main, more = arrange_choices(payload)
            self._show_answers(main, 1, str(payload.get("cwd") or ""))
            if more:
                self._console.print(f"  {len(main) + 1}. {escape(t('terminal.answer.more'))}")

    def show_more_answers(self, payload: dict[str, Any]) -> None:
        """The answers behind "More options", numbered on from the others."""
        with self._prompt_lock:
            main, more = arrange_choices(payload)
            self._show_answers(more, len(main) + 1, str(payload.get("cwd") or ""))

    def _show_answers(self, choices: list[dict[str, Any]], start: int, cwd: str) -> None:
        for index, choice in enumerate(choices, start):
            _, scope, _ = choice_text(choice)
            self._console.print(f"  {index}. [bold]{escape(answer_text(choice, cwd))}[/]")
            # The exact program or address a rule is bound to; the other sentences already say it all.
            if scope and choice.get("resource_kind") not in {"file", "directory", "sandbox_network", "invocation"}:
                self._console.print(Text(f"     {scope}", style="dim"))

    def present_question(
        self,
        *,
        question: str,
        context: str = "",
        options: tuple[str, ...] = (),
    ) -> None:
        with self._prompt_lock:
            self._suspend_live()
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
        with self._prompt_lock:
            if queued:
                preview = text.replace("\n", " ")
                if len(preview) > 80:
                    preview = preview[:77] + "..."
                self._console.print(t("cli.queued_preview", preview=preview), style="dim", markup=False)
                return
            sys.stdout.write("\033[A\033[2K\033[A\033[2K\r")
            sys.stdout.flush()
            self._show_question(text)

    def on_user_message(self, text: str, *, queued: bool = False) -> None:
        if queued:
            self.show_submitted_input(text, queued=True)
            return
        with self._prompt_lock:
            self._commit(settled=False)
            self._show_question(text)

    def _show_question(self, text: str) -> None:
        self._console.print(
            Panel(
                Markdown(text),
                title=f"[bold]{t('cli.your_question')}[/bold]",
                title_align="left",
                border_style="cyan",
                padding=(1, 2),
            )
        )

    def render_session_history(
        self,
        session_state: Any,
        max_turns: int = 5,
        pager: bool = False,
        items: list[dict[str, Any]] | None = None,
    ) -> None:
        """Resume 时展示历史对话摘要；/history all 时以 pager 全量展示。

        pager=False（默认）：最近 max_turns 轮，回答截 300 字符，直接打终端。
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
                    f"[dim]{title_label}  session {sid} · {suffix}[/dim]",
                    style="dim",
                )
            )

            for user_text, reply, attachments in entries:
                con.print()
                if user_text:
                    if pager:
                        # 全量模式：完整展示用户输入（可能多行）
                        con.print(Text(f"  🧑 {user_text}", style="dim cyan"))
                    else:
                        # 摘要模式：单行截断，保持简洁
                        display_user = user_text.replace("\n", " ")
                        if len(display_user) > 120:
                            display_user = display_user[:117] + "..."
                        con.print(Text(f"  🧑 {display_user}", style="dim cyan"))
                for index, attachment in enumerate(attachments, 1):
                    con.print(Text(
                        f"  🖼 [{index}] {attachment.filename} "
                        f"({attachment.width}×{attachment.height})",
                        style="dim cyan",
                    ))

                # 回答：pager 模式不截断；摘要模式截 300 字符
                display_answer = reply
                truncated = False
                if not pager and len(display_answer) > 300:
                    display_answer = display_answer[:297] + "..."
                    truncated = True
                try:
                    answer_renderable = Markdown(display_answer)
                except Exception:  # Markdown 解析失败则退回纯文本
                    answer_renderable = Text(display_answer, style="dim")

                con.print(
                    Panel(
                        answer_renderable,
                        title=f"[dim]{t('history.answer')}[/dim]",
                        title_align="left",
                        border_style="dim",
                        padding=(0, 1),
                        subtitle=f"[dim italic]{t('history.truncated')}[/dim italic]" if truncated else None,
                    )
                )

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


def _tool_call_name(tool_call) -> str:
    name = getattr(tool_call, "name", None)
    if not name and isinstance(tool_call, dict):
        name = tool_call.get("name")
    return str(name or "tool")
