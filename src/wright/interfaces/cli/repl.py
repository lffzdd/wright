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
    ) -> None:
        """``joined`` is the open session when another process runs it. ``first`` is sent at once."""
        self.rt = rt
        self.prompter = prompter
        self.renderer = renderer
        self.service = service or SessionService(rt)
        self.directory = directory
        self.resume_chooser = resume_chooser
        self.listener_id = listener_id
        self.joined = joined
        self.first = first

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
            print(t(
                "cli.resumed",
                session_id=session_state.session_id,
                status=session_state.current_run_status(),
            ))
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
        )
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
            self.service.runner.join()
        finally:
            if not self.service.closed:
                self.service.close(wait_timeout=0)
