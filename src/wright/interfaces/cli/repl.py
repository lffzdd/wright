"""Event-driven REPL over a constructed WrightRuntime."""

from __future__ import annotations

import signal
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from ...application.composition.runtime import WrightRuntime
from ...application.composition.terminal_input import prompt_history
from ...application.session.service import SessionService
from ..background.home import TerminalHome
from ..first_message import FirstMessage
from ..i18n import t
from .console_renderer import ConsoleRenderer
from .input import CliInputController
from .prompter import ConsolePrompter


@contextmanager
def _interrupts() -> Iterator[threading.Event]:
    """Set by a Ctrl+C that no prompt read as a key, such as one pressed between two prompts.

    Python would raise it in the main thread, which only waits here: the session would
    end instead of its work.
    """
    pressed = threading.Event()
    if threading.current_thread() is not threading.main_thread():
        yield pressed
        return
    previous = signal.signal(signal.SIGINT, lambda *_: pressed.set())
    try:
        yield pressed
    finally:
        signal.signal(signal.SIGINT, previous)


class Repl:
    def __init__(
        self,
        rt: WrightRuntime,
        *,
        prompter: ConsolePrompter,
        renderer: ConsoleRenderer,
        service: SessionService | None = None,
        directory: Any = None,
        resume_chooser: Any = None,
        listener_id: str | None = None,
        joined: Any = None,
        first: FirstMessage | None = None,
        home: TerminalHome | None = None,
    ) -> None:
        """``joined`` is the open session when another process runs it. ``first`` is sent at once.

        With a ``home``, work can go on when the terminal is closed or left.
        """
        self.rt = rt
        self.prompter = prompter
        self.renderer = renderer
        self.service = service or SessionService(rt)
        self.directory = directory
        self.resume_chooser = resume_chooser
        self.listener_id = listener_id
        self.joined = joined
        self.first = first
        self.home = home
        self._controller: CliInputController | None = None

    @property
    def leaves_work(self) -> bool:
        """The person left, or the terminal went, and the work here goes on."""
        return self._controller is not None and self._controller.leaving

    def lose_terminal(self) -> None:
        if self._controller is not None:
            self._controller.lose_terminal()

    def run(self) -> None:
        rt = self.rt
        session_state = rt.session_state
        agent_idle = rt.agent_idle
        joined = getattr(self, "joined", None)
        if joined is None and (rt.services.job_scheduler is None or rt.services.agent_background is None):
            raise RuntimeError("REPL requires autonomy scheduler and background runtime")

        if not isinstance(self.renderer, ConsoleRenderer):
            raise TypeError("CLI host requires ConsoleRenderer")

        # 只有这个循环会改 root Session。durable run 在这里构造独立会话后
        # 丢给后台，完成时只渲染摘要，不再走 run_runtime_event。
        #
        # agent_idle：loop 调度与主输入框的同步信号。
        #   主线程在 agent.run() 前 clear()，结束后 set()；
        #   输入线程空闲才画「你的指令」，忙碌只响应 InteractionHub。
        #   loop 只在 set()（空闲）时投递 LOOP_DUE。
        if joined is None and rt.resumed:
            print(t("history.resumed", session=session_state.session_id))
            self.renderer.render_session_history(session_state)
        self.service.start()
        controller = CliInputController(
            renderer=self.renderer,
            prompter=self.prompter,
            hub=rt.interaction_broker,
            service=self.service,
            agent_idle=agent_idle,
            directory=getattr(self, "directory", None),
            resume_chooser=getattr(self, "resume_chooser", None),
            listener_id=getattr(self, "listener_id", None),
            past_prompts=prompt_history(session_state.project_root or session_state.workspace_dir),
            first=getattr(self, "first", None),
            home=getattr(self, "home", None),
        )
        self._controller = controller
        if joined is not None:
            controller.join(joined)
        controller.start()
        try:
            # Another session may be in view by the time the person leaves, or this one closes.
            with _interrupts() as interrupted:
                while not controller.finished.is_set():
                    viewed = controller.service
                    if interrupted.is_set():
                        interrupted.clear()
                        controller.stop_work()
                    controller.show_changed_modes()
                    controller.settle_queue_prompt()
                    if viewed.runner.join(timeout=0.1) and controller.service is viewed:
                        break
            self.service = controller.service
            # Asked of the terminal itself: reading from a closed one can fail before anybody says it is gone.
            if not controller.terminal_lost():
                self.service.runner.join()
        finally:
            # Also when drawing failed because the window is gone: its work goes on.
            if not controller.terminal_lost() and not self.service.closed:
                self.service.close(wait_timeout=0)
