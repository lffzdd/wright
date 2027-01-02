"""Single terminal input thread for the CLI host.

The agent thread waits on ``InteractionHub``. This thread is the only one
that reads stdin: main instructions, permission prompts, and ask_user.
It pauses the console display through public renderer methods before a
prompt and resumes it afterwards.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

from prompt_toolkit import prompt
from prompt_toolkit.formatted_text import HTML

from ...application.session.controls import cycle_mode, interpret_control
from ...application.session_runtime.errors import SessionServiceError
from ...domain.gateway.prompt_history import PromptHistory
from ...domain.model.session.errors import CheckpointError
from ...domain.model.workspace.worktree import WorktreeError
from ..background.home import TerminalHome
from ..command_names import terminal_commands, unknown_session_command
from ..commands import control_text, help_text, other_sessions, waiting_text
from ..first_message import FirstMessage
from ..i18n import error_text, t
from ..interaction import PROMPT_INTERRUPTED, InteractionHub, InteractionRequest
from ..pasted_images import PastedImages
from ..pasted_text import PastedTexts
from ..rendering.attach import attach_renderer, detach_renderer, rejoin_renderer
from ..rendering.contracts import own_command_id
from ..rendering.history import show_joined_history
from ..rendering.offers import meant, worded
from ..take_out import take_out, terminal_clipboard
from ..typed_input import send_typed
from .completion import LineCompleter
from .console_renderer import ConsoleRenderer
from .first_model import connect_provider
from .main_prompt import main_prompt, terminal_dictation
from .prompter import ConsolePrompter, is_terminal
from .startup import joined_text

MainInput = Callable[[Any, bool], str | None]


class CliInputController:
    """Coordinate main input, interaction collection, and prompt interruption."""

    def __init__(
        self,
        *,
        service: Any,
        agent_idle: threading.Event,
        renderer: ConsoleRenderer | None = None,
        prompter: ConsolePrompter | None = None,
        hub: InteractionHub | None = None,
        read_main: MainInput | None = None,
        directory: Any = None,
        resume_chooser: Any = None,
        listener_id: str | None = None,
        past_prompts: PromptHistory | None = None,
        first: FirstMessage | None = None,
        home: TerminalHome | None = None,
    ) -> None:
        self._home = home
        # Left with work that goes on: the sessions stay open.
        self.leaving = False
        self._first = first
        self._past_prompts = past_prompts
        self._service = service
        self._idle = agent_idle
        # One thing at a time changes which session is drawn: this thread, or a session that has to be redrawn.
        self._view_lock = threading.RLock()
        self._shown_modes: tuple[Any, ...] | None = None
        self._renderer = renderer
        self._prompter = prompter
        self._hub = hub
        self._read_main = read_main
        self._directory = directory
        self._resume_chooser = resume_chooser
        self._listener_id = listener_id
        self._prompt_session: Any = None
        self._dictation = terminal_dictation(lambda: self._prompt_session, self._place)
        self._voice_next: str | None = None  # what /voice asked for, done in the next line
        self._documents: list[str] = []
        self._images = PastedImages()
        self._texts = PastedTexts()
        # Documents added to sessions that are open but not shown, by session id.
        self._other_documents: dict[str, list[str]] = {}
        # Set when the person leaves; sessions they switched away from may still be open.
        self.finished = threading.Event()
        # What was being typed when a request took over the terminal.
        self._draft = ""
        self._queue_prompt_open = False

    def _place(self) -> tuple[Path | None, Path | None]:
        state = getattr(getattr(self._service, "runtime", None), "session_state", None)
        workspace = getattr(state, "workspace_dir", None)
        return getattr(state, "project_root", None) or workspace, workspace

    @property
    def service(self) -> Any:
        """The session in view."""
        return self._service

    def lose_terminal(self) -> None:
        """Nobody types here any more. What is asked now waits for whoever joins the session."""
        self.leaving = True
        self.finished.set()
        self.interrupt_main_prompt()

    def terminal_lost(self) -> bool:
        """Also just before anybody said so: the input ends first."""
        if self._home is not None and self._home.lost:
            self.leaving = True
        return self.leaving

    def _may_leave(self) -> bool:
        """Asked to end: whether to do so. With work going on the person says what becomes of it."""
        directory = self._directory
        if self._home is None or not self._home.can_leave or self._prompter is None or directory is None or not directory.keeps_working():
            return True
        keep, stop = t("background.ask.keep"), t("background.ask.stop")
        answer = self._prompter.collect_user({"question": t("background.ask"), "options": (keep, stop, t("background.ask.cancel"))})
        self.leaving = answer == keep
        return self.leaving or answer == stop

    def _go_to_background(self) -> bool:
        """Whether the terminal is left now."""
        directory, said = self._directory, ""
        if directory is not None and directory.runs_elsewhere(self._service.session_id):
            self.leaving = bool(directory.working_sessions())
            return True
        if self._home is None or not self._home.can_leave or directory is None:
            said = t("background.unsupported")
        elif not directory.working_sessions():
            said = t("background.nothing")
        else:
            self.leaving = True
            return True
        if self._renderer is not None:
            self._renderer.on_system_notice(said)
        return False

    def join(self, opened: Any) -> None:
        """Draw a session that another process runs, with the turn it is working on, and follow it."""
        self._listener_id, _view = rejoin_renderer(opened.service, self._renderer, reload=self.redraw)
        self._renderer.on_system_notice(joined_text(opened))

    @property
    def _agent_idle(self) -> threading.Event:
        """Read anew each time: a session that moves to this process gets another one."""
        runtime = getattr(self._service, "runtime", None)
        return getattr(runtime, "agent_idle", None) or self._idle

    @property
    def _working(self) -> bool:
        """Also from the moment a message was taken, before its turn has begun."""
        return not self._agent_idle.is_set() or bool(getattr(self._service, "busy", False))

    def redraw(self) -> None:
        """What is on screen no longer continues the session, as after it was rewound in another window."""
        threading.Thread(
            target=self._redraw, args=(self._service, self._listener_id), name="wright-redraw", daemon=True,
        ).start()

    def _redraw(self, service: Any, listener_id: str | None) -> None:
        with self._view_lock:
            # With another listener it was drawn again since, or another session is shown.
            if listener_id == self._listener_id:
                self._draw_again(service)

    def _draw_again(self, service: Any) -> None:
        with self._view_lock:
            if self._service is not service or self._renderer is None or self._listener_id is None:
                return
            detach_renderer(service.publisher, self._listener_id)
            self._renderer.leave_session()
            try:
                self._listener_id, _view = rejoin_renderer(service, self._renderer, reload=self.redraw)
            except SessionServiceError as exc:
                self._listener_id = None
                self._renderer.on_system_notice(error_text(exc))

    def _show_rewound(self, prompt: str) -> None:
        """Draw what is left of the conversation now, so that the answer to the command comes after it."""
        self._draft = prompt
        self._draw_again(self._service)

    def show_changed_modes(self) -> None:
        """Say so when another window changed the model or what Wright may do."""
        view = getattr(self._service, "view", dict)()
        modes = tuple(view.get(key) for key in ("session_id", "model", "interaction_mode", "permission_mode"))
        previous, self._shown_modes = self._shown_modes, modes
        if previous is None or previous == modes or previous[0] != modes[0] or self._renderer is None:
            return
        self._renderer.on_system_notice(
            t("session.modes_changed", model=modes[1], mode=modes[2], permission=modes[3]),
        )

    def settle_queue_prompt(self) -> None:
        """The work is done, perhaps in another window: what is typed from here on does not wait."""
        if self._queue_prompt_open and not self._working:
            self.interrupt_main_prompt()

    def stop_work(self) -> None:
        """As in a shell, Ctrl+C ends the work in progress, not the program."""
        if not self._working:
            return
        try:
            self._service.stop_current(own_command_id())
            if self._renderer is not None:
                self._renderer.show_stopping()
        except SessionServiceError as exc:
            if self._renderer is not None:
                self._renderer.on_system_notice(error_text(exc))

    def interrupt_main_prompt(self) -> None:
        session = self._prompt_session
        app = getattr(session, "app", None)
        if app is None or not getattr(app, "is_running", False):
            return

        def leave() -> None:
            try:
                app.exit(result=PROMPT_INTERRUPTED)
            except Exception:  # ptk 的 exit() 在 race 时抛 Exception
                pass

        # Called from the agent's thread; the prompt's own loop would otherwise
        # notice only at the next key.
        try:
            app.loop.call_soon_threadsafe(leave)
        except (AttributeError, RuntimeError):  # the prompt just ended
            pass

    def fulfill(self, request: InteractionRequest) -> None:
        prompter = self._prompter
        try:
            if prompter is None:
                result: Any = None if request.kind == "ask_user" else "deny"
            elif request.kind == "permission":
                result = prompter.collect_permission(request.payload, request.done.is_set)
            elif request.kind == "ask_user":
                result = meant(request.payload, prompter.collect_user(worded(request.payload), request.done.is_set))
            else:
                result = "deny"
        except Exception:  # 必须结束这次请求，否则 Agent 线程会挂
            result = None if request.kind == "ask_user" else "deny"
        if self.terminal_lost():
            return  # the end of the terminal is no answer
        respond = getattr(self._service, "respond_interaction", None)
        if not callable(respond):
            raise TypeError("interaction answers must go through the session service")
        if request.done.is_set():
            # Cancelled meanwhile, which already refused it, or answered in another window.
            if self._renderer is not None:
                self._renderer.on_system_notice(t("session.request_gone"))
            return
        try:
            respond(uuid4().hex, request.request_id, result)
        except SessionServiceError:
            pass  # closing the session cancels its requests; a late answer changes nothing

    def _dispatch_control(self, value: str) -> bool:
        from ...application.session.controls import apply_control
        from ...application.session.directory import SessionDirectoryError

        action = interpret_control(value)
        renderer = self._renderer
        if renderer is not None and value == "/help":
            renderer.on_system_notice(help_text(terminal_commands()))
            return True
        if value in {"/voice", "/voice retry"}:
            self._voice_next = value.partition(" ")[2]
            return True
        if renderer is not None and value == "/connect":
            if said := connect_provider(str(self._service.summary().get("model") or "")):
                renderer.on_system_notice(said)
            return True
        if renderer is not None and (unknown := unknown_session_command(value, self._service)):
            renderer.on_system_notice(t("cli.command.unknown", command=unknown))
            return True
        if action is None or action.name == "exit":
            return False
        try:
            if action.name in {"new", "resume"}:
                self._switch_session(action.name, action.argument)
                return True
            if action.name == "close":
                self._close_viewed()
                return True
            if action.name in {"copy", "export"}:
                text = take_out(self._service, self._service.runtime.session_state, action, terminal_clipboard)
                if renderer is not None:
                    renderer.on_system_notice(text)
                return True
            with self._own_change():
                result = apply_control(self._service, action, plan_prompt=t("plan.start_message"))
                if result.get("taken"):
                    self._show_rewound(result["taken"]["prompt"])
        except (SessionDirectoryError, SessionServiceError, CheckpointError, WorktreeError, ValueError, OSError) as exc:
            if renderer is not None:
                renderer.on_system_notice(error_text(exc))
            return True
        if action.name == "document":
            self._documents.append(str(result["id"]))
        if renderer is None:
            return True
        if action.name == "document":
            text = t("control.reference", listing=result["filename"])
        elif action.name == "model" and action.argument:
            text = t("control.model.changed", model=action.argument)
        elif action.name == "model":
            choices = "\n".join(f"  {name}" for name in self._service.model_choices())
            text = t("control.model" if choices else "control.model.only", model=result.get("model"), choices=choices)
        else:
            text = control_text(action, result, self._service.summary())
        if text:
            renderer.on_system_notice(text)
        return True

    def _step_mode(self) -> None:
        """Shift+Tab: the next mode, told like the command that sets it."""
        try:
            with self._own_change():
                action, result = cycle_mode(self._service)
        except SessionServiceError as exc:
            text = error_text(exc)
        else:
            text = control_text(action, result, self._service.summary())
        if self._renderer is not None:
            self._renderer.on_system_notice(text)

    @contextmanager
    def _own_change(self) -> Iterator[None]:
        """The change is answered for itself; ``show_changed_modes`` must not announce it as someone else's."""
        with self._view_lock:
            try:
                yield
            finally:
                self._shown_modes = None

    def _close_viewed(self) -> None:
        """Close this session. Another one still open comes into view; without one the program ends."""
        closing = self._service
        directory = self._directory
        other = directory.other_active(closing.session_id) if directory is not None else None
        if other is not None:
            # Switch first: the program ends when the session in view has closed.
            self._show(other, other.interactions, rejoin=True)
            directory.close(closing.session_id)
            self._other_documents.pop(closing.session_id, None)
        else:
            closing.close(wait_timeout=0)
        if self._renderer is not None:
            self._renderer.on_system_notice(t("session.closed_here"))

    def _switch_session(self, kind: str, argument: str) -> None:
        """Show a new or saved session. One still open here is shown as it is, with the work it is doing."""
        directory = getattr(self, "_directory", None)
        if directory is None:
            raise RuntimeError("this process has no session directory")
        if kind == "resume":
            if not argument and self._resume_chooser is not None:
                others = other_sessions(self._service)
                if not others:
                    if self._renderer is not None:
                        self._renderer.on_system_notice(t("tui.no_sessions"))
                    return
                argument = self._resume_chooser(others)
            if argument == getattr(self._service, "session_id", None):
                if self._renderer is not None:
                    self._renderer.on_system_notice(t("session.already_shown", session_id=argument))
                return
            still_open = directory.active(argument)
            if still_open is not None:
                self._show(still_open, still_open.interactions, rejoin=True)
                return
        hub = InteractionHub()
        if kind == "new":
            opened = directory.open(
                environment=argument or "local",
                interaction_broker=hub,
            )
        else:
            opened = directory.open(
                resume=argument,
                interaction_broker=hub,
                resume_chooser=getattr(self, "_resume_chooser", None),
            )
        self._show(opened, hub, rejoin=False)

    def _show(self, opened: Any, hub: InteractionHub, *, rejoin: bool) -> None:
        with self._view_lock:
            self._show_locked(opened, hub, rejoin=rejoin)

    def _show_locked(self, opened: Any, hub: InteractionHub, *, rejoin: bool) -> None:
        joined = getattr(opened, "attached", False)
        rejoin = rejoin or joined
        previous = self._service
        previous_publisher = getattr(previous, "publisher", None)
        previous_hub = self._hub
        self._other_documents[getattr(previous, "session_id", "")] = self._documents
        self._documents = self._other_documents.pop(opened.session_id, [])
        self._service = opened.service
        self._idle = opened.runtime.agent_idle
        self._hub = hub
        if previous_hub is not None and previous_hub is not hub and hasattr(previous_hub, "bind_collector"):
            previous_hub.bind_collector(interrupt=lambda: None)
        hub.bind_collector(interrupt=self.interrupt_main_prompt)
        if previous_publisher is not None and self._listener_id:
            detach_renderer(previous_publisher, self._listener_id)
            self._listener_id = None
        renderer = self._renderer
        if renderer is not None:
            renderer.leave_session()
            if rejoin:
                self._listener_id, _view = rejoin_renderer(opened.service, renderer, reload=self.redraw)
            else:
                self._listener_id = attach_renderer(
                    opened.publisher, renderer, session=opened.runtime.session_state, reload=self.redraw,
                )
                if getattr(opened.runtime, "resumed", False):
                    renderer.render_session_history(opened.runtime.session_state)
            renderer.on_system_notice(
                t("session.viewing", session=opened.session_id)
            )
            if joined:
                renderer.on_system_notice(joined_text(opened))
            self.show_waiting_servers()

    def show_waiting_servers(self) -> None:
        if self._renderer is not None and (waiting := waiting_text(self._service)):
            self._renderer.on_system_notice(waiting)

    def read_main_input(self, *, queueing: bool = False) -> str | None:
        if self._read_main is not None:
            return self._read_main(self._prompt_session, queueing)
        renderer = self._renderer
        if renderer is None:
            return None
        if not queueing:
            label = t("cli.prompt_idle")
            prompt_text = HTML(
                f"\n<b><ansicyan>╭─ {label} </ansicyan></b>\n"
                "<b><ansicyan>╰─❯ </ansicyan></b>"
            )
        else:
            prompt_text = HTML("<b><ansicyan>❯ </ansicyan></b>")

        def _abort_if_interaction_pending() -> None:
            hub = self._hub
            if hub is None or not hub.has_pending():
                return
            try:
                from prompt_toolkit.application import get_app
                get_app().exit(result=PROMPT_INTERRUPTED)
            except Exception:  # ptk 无 running app 时抛 Exception
                pass

        session = self._prompt_session
        try:
            if session is not None:
                draft, self._draft = self._draft, ""
                self._queue_prompt_open = queueing
                try:
                    with renderer.screen.line() as begun:
                        def pre_run() -> None:
                            begun()
                            _abort_if_interaction_pending()
                            asked, self._voice_next = self._voice_next, None
                            if asked is not None:
                                self._dictation.command(asked)

                        val = session.prompt(renderer.screen.above(prompt_text), pre_run=pre_run, default=draft)
                finally:
                    self._queue_prompt_open = False
            else:
                val = prompt(prompt_text, pre_run=_abort_if_interaction_pending)
        except KeyboardInterrupt:
            if self._agent_idle.is_set():
                # The run may have ended while its queue prompt was still open.
                return "" if queueing else None
            self.stop_work()
            return ""
        except EOFError:
            if self._working and not is_terminal():
                # The piped input ended, the work it asked for did not.
                while self._working and not (self._hub is not None and self._hub.has_pending()):
                    time.sleep(0.05)
                return ""
            return None

        if val is PROMPT_INTERRUPTED:
            if session is not None:
                self._draft = session.default_buffer.text
            return PROMPT_INTERRUPTED  # type: ignore[return-value]
        if not isinstance(val, str):
            return None
        val = val.strip()
        if val and val not in {"/exit", "/quit"}:
            renderer.show_submitted_input(val, queued=queueing and interpret_control(val) is None)
        return self._texts.unfold(val)

    def _take_first(self) -> Any:
        """The task Wright was started with, as if it had been typed."""
        first, self._first = self._first, None
        assert first is not None
        try:
            self._documents.extend(first.store_documents(self._service))
        except SessionServiceError as exc:
            self._draft = first.text
            if self._renderer is not None:
                self._renderer.on_system_notice(error_text(exc))
            return PROMPT_INTERRUPTED
        value = " ".join(part for part in (first.text, self._images.add(list(first.images))) if part)
        if self._past_prompts is not None:
            self._past_prompts.add(first.text)
        if self._renderer is not None:
            self._renderer.show_submitted_input(value)
        return value

    def _send(self, value: str) -> None:
        if not hasattr(self._service, "submit"):
            self._agent_idle.clear()
            self._service.put(("USER_INPUT", value))
            return
        if show_joined_history(self._renderer, self._service, value):
            return
        try:
            # Documents were stored by /doc and go out with this message.
            send_typed(
                self._service, value, own_command_id(), self._images.of(value),
                **({"document_ids": self._documents} if self._documents else {}),
            )
        except SessionServiceError as exc:
            self._draft = value  # nothing typed is lost
            if self._renderer is not None:
                self._renderer.on_system_notice(error_text(exc))
            return
        self._documents = []

    def start(self) -> threading.Thread:
        """唯一读 stdin 的线程：主指令、权限/提问收集都走这里。"""
        self.show_waiting_servers()

        def read() -> None:
            self._prompt_session = main_prompt(
                self._past_prompts, self._images, self._texts, self._step_mode,
                LineCompleter(lambda: (self._service, self._directory)), self._dictation,
            ) if self._read_main is None else None
            hub = self._hub
            if hub is not None:
                hub.bind_collector(interrupt=self.interrupt_main_prompt)
            while True:
                # The session in view, and its requests with it, changes with /new and /resume.
                hub = self._hub
                if hub is not None:
                    request = hub.poll()
                    if request is not None:
                        self.fulfill(request)
                        continue
                value = self._take_first() if self._first is not None else self.read_main_input(queueing=self._working)
                if self.terminal_lost():
                    return
                if value is PROMPT_INTERRUPTED:
                    continue
                if value in {"/background", "/bg"}:
                    if self._go_to_background():
                        return
                    continue
                if value is None or value in {"/exit", "/quit"}:
                    if not self._may_leave():
                        continue
                    if self.leaving:
                        return
                    if hasattr(self._service, "close"):
                        self._service.close(wait_timeout=0)
                    else:
                        self._service.put(("EXIT", None))
                    return
                if value and self._dispatch_control(value):
                    continue
                if value:
                    self._send(value)

        def read_until_left() -> None:
            try:
                read()
            finally:
                self.finished.set()

        thread = threading.Thread(target=read_until_left, name="wright-input", daemon=True)
        thread.start()
        return thread


def start_cli_input(
    renderer: ConsoleRenderer,
    service: Any,
    agent_idle: threading.Event,
    *,
    prompter: ConsolePrompter,
    hub: InteractionHub | None,
) -> threading.Thread:
    return CliInputController(
        renderer=renderer,
        prompter=prompter,
        hub=hub,
        service=service,
        agent_idle=agent_idle,
    ).start()
