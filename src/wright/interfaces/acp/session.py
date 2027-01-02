"""One ACP session: Wright's events become session updates, the client's messages become commands.

Events arrive on several agent threads and requests on the reader thread. No
session command is called while ``_lock`` is held, because commands publish
events, and events take the lock.
"""

from __future__ import annotations

import base64
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

from ...application.session.controls import interpret_control
from ...application.session.service import SessionServiceError
from ...application.session_runtime.events import (
    model_turn_started,
    notice_display,
    notice_text,
)
from ...application.workspace.references import shown_words
from ...core.logger import get_logger
from ...domain.model.session.user_text import user_words
from ..cli.startup import joined_text
from ..command_names import mcp_prompt_commands, skill_commands
from ..i18n import effort_options, error_text, failure_text, present, t
from ..rendering.offers import meant, worded
from ..session_handle import RuntimeManagerError, session_handle
from ..session_operations import AttachedHandle, run_on_session
from .commands import answer_to, editor_commands, refusal
from .connection import INTERNAL_ERROR, INVALID_REQUEST, Connection, RpcError
from .requests import chosen_option, form_answer, invalid, question_form
from .updates import (
    changed_places,
    clip,
    fenced,
    history_updates,
    permission_options,
    permission_text,
    plan_entries,
    proposed_diffs,
    result_content,
    shown_call,
    text_block,
    text_content,
    tool_call,
    user_message,
)

logger = get_logger(__name__)

_POLL_SECONDS = 0.05
_OUTPUT_SECONDS = 0.5
_OUTPUT_TAIL = 8_000
# The title is written by a model after the first turn has ended.
_TITLE_SECONDS = 30.0
# How often to look whether anyone who can answer a question is still there.
_DEFERRED_SECONDS = 1.0
_ENDED = frozenset({"completed", "failed", "cancelled", "unknown"})  # unknown: its process stopped
_MODES = ("agent", "plan", "ask")
_PERMISSION_MODES = ("default", "acceptEdits", "auto", "bypass")

Json = dict[str, Any]


@dataclass(frozen=True)
class ClientFeatures:
    """The optional client capabilities Wright uses."""

    forms: bool = False
    notices: bool = False
    terminal_login: bool = False

    @classmethod
    def read(cls, capabilities: Any) -> ClientFeatures:
        def has(*path: str) -> bool:
            value = capabilities
            for name in path:
                value = value.get(name) if isinstance(value, dict) else None
            return value is not None and value is not False

        return cls(
            forms=has("elicitation", "form"),
            notices=has("session", "notices"),
            terminal_login=has("auth", "terminal"),
        )


@dataclass
class _Prompt:
    request_id: Any
    command_id: str
    cancelled: bool = False
    turn_started: bool = False
    interjected: bool = False
    plan_ready: bool = False
    error: str = ""
    # ``error`` in the interface language, with the next step when the failure is a common one.
    explained: str = ""


@dataclass
class _Call:
    name: str
    arguments: Json
    child: bool
    announced: bool = False
    output: str = ""
    shown_at: float = field(default_factory=time.monotonic)
    unshown: bool = False


class AcpSession:
    def __init__(
        self, connection: Connection, opened: Any, features: ClientFeatures, *, own_servers: tuple[str, ...] = (),
    ) -> None:
        """``own_servers`` names the MCP servers this client supplied."""
        self.opened = opened
        self.service = opened.service
        self.session_id: str = opened.session_id
        self._connection = connection
        self._features = features
        self._lock = threading.RLock()
        self._prompt: _Prompt | None = None
        self._calls: dict[str, _Call] = {}
        self._asked: dict[str, int] = {}
        self._output_timer: threading.Timer | None = None
        self._message = 0
        self._streamed = False
        self._plan: list[Json] = []
        self._title = ""
        self._options: list[Json] = []
        self._following = threading.Event()
        # Events that arrive while the conversation so far is being shown; None once they pass straight through.
        self._held: list[Any] | None = None
        self._joined = False
        self._own_servers = own_servers
        self._reported_servers: set[str] = set()
        # Modes chosen while a turn runs that would change what the turn is about; the next one has them.
        self._wanted: dict[str, str] = {}
        self._options = self.config_options()

    @property
    def _state(self) -> Any:
        """Read anew each time: a session that moves to this process gets another one."""
        return self.opened.runtime.session_state

    @property
    def _shared(self) -> bool:
        """Whether someone else uses the session too, here or where it runs."""
        return self.opened.attached or bool(self.service.callers())

    # Opening

    def describe(self) -> Json:
        """The state every response that opens a session carries."""
        return {"modes": self._modes(), "configOptions": self.config_options()}

    def replay(self) -> None:
        """Show the conversation so far and follow it from there. Comes before the response, as the protocol wants."""
        self._join(history=True)

    def announce(self) -> None:
        """Start following the session. Comes after the response that names it."""
        if not self._joined:
            self._join(history=False)
        self._following.set()
        if self.opened.attached:
            self._notice(joined_text(self.opened))
            if self._own_servers:
                self._notice(t("acp.mcp_not_joined", names=", ".join(self._own_servers)))
        self._ask_pending()
        own = editor_commands()
        commands = [
            {
                "name": command.name[1:], "description": command.description,
                **({"input": {"hint": command.usage.partition(" ")[2]}} if " " in command.usage else {}),
            }
            for command in (
                *own, *skill_commands(self.service.skills(), own), *mcp_prompt_commands(self.service.mcp_servers()),
            )
        ]
        self._send({"sessionUpdate": "available_commands_update", "availableCommands": commands})
        self._show_plan(self._state.plan_manager.snapshot())
        self._show_title()
        self._report_servers()
        if self.service.project_hooks()["status"] == "unasked":
            self._notice(t("acp.hooks_waiting"))

    def _report_servers(self) -> None:
        """Say once which of the editor's own MCP servers failed. They start in the background."""
        if self.opened.attached:
            return
        for server in self.service.mcp_servers():
            name = server["name"]
            if name in self._own_servers and name not in self._reported_servers and server["status"] in {"failed", "auth_required"}:
                self._reported_servers.add(name)
                self._notice(t("acp.mcp_failed", name=name, error=server.get("error") or server["status"]))

    def _join(self, *, history: bool) -> None:
        """Follow the session from the turn it is working on, with everything of that turn."""
        self._joined = True
        self._held = []

        def attach(_view: Json) -> None:
            self.opened.publisher.add_listener(self._on_event, reload=self._on_reload)

        running = self.service.rejoin(attach)["active_turn"]
        try:
            if history:
                self._show_history(running)
            if running is not None:
                self._show_running(running["timeline"])
        finally:
            self._release()

    def _show_history(self, running: Json | None) -> None:
        """The turns before the running one, which is shown by itself: its records lag behind what it already said."""
        activity = self.service.activity()
        starts = [running.get("message_index")] if running is not None else []
        with self._lock:  # a turn may have begun since
            starts += [event.payload.get("message_index") for event in self._held or () if event.type == "turn.started"][:1]
        items = activity["timeline"]
        if starts and isinstance(starts[0], int):
            start = max(starts[0], activity.get("active_turn_start") or 0)
            items = [item for item in items if item.get("order", 0) < start]
        for update in history_updates(items, self._cwd(), self._pictures):
            self._send(update)

    def _show_running(self, timeline: list[Json]) -> None:
        after_tool = False
        for item in timeline:
            text = str(item.get("text") or "")
            if item.get("call_id"):
                call = {name: item.get(name) for name in ("call_id", "name", "arguments")}
                self._on_tool("tool.running" if item.get("phase") == "running" else "tool.planned", call, False)
                if item.get("output"):
                    self._on_tool("tool.output", {**call, "output": item["output"]}, False)
                if item.get("result") is not None:
                    self._on_tool("tool.finished", {**item["result"], **call, "ok": item.get("phase") == "succeeded"}, False)
            elif item["kind"] == "text" and item.get("role") == "user":
                self._show_message(str(item["id"]), text, item)
            elif item["kind"] in {"text", "reasoning"}:
                if after_tool:
                    self._begin_message()
                self._say(item["kind"] == "reasoning", text)
            after_tool = bool(item.get("call_id")) or (after_tool and item["kind"] not in {"text", "reasoning"})

    def _show_message(self, message_id: str, text: str, item: Json) -> None:
        for update in user_message(message_id, shown_words(user_words(text)[0], item.get("quotes") or ()), self._pictures(item)):
            self._send(update)

    def _pictures(self, item: Json) -> list[Json]:
        """The images of a message of the person. One that cannot be read is named instead."""
        blocks: list[Json] = []
        for image in item.get("attachments") or ():
            try:
                handle = AttachedHandle(self.opened) if self.opened.attached else session_handle(self.opened)
                file = run_on_session(handle, "attachment_file", image["id"])
                data = base64.b64encode(Path(file["path"]).read_bytes()).decode("ascii")
            except (RuntimeManagerError, SessionServiceError, OSError) as exc:
                logger.warning("could not show an image of session %s: %s", self.session_id, exc)
                blocks.append(text_block(f"🖼 {image.get('filename') or 'image'}"))
            else:
                blocks.append({"type": "image", "mimeType": file["media_type"], "data": data})
        return blocks

    def _release(self) -> None:
        """Pass on what arrived meanwhile, in order, then everything as it comes."""
        while True:
            with self._lock:
                events, self._held = self._held, []
                if not events:
                    self._held = None
                    return
            for event in events:
                self._pass_on(event)

    # Client requests

    @property
    def busy(self) -> bool:
        with self._lock:
            if self._prompt is not None:
                return True
        if self.opened.attached:
            return False  # leaving it does not disturb what it does
        return not self.service.is_evictable()

    def prompt(self, request_id: Any, text: str, images: list[tuple[str, bytes]]) -> None:
        """Submit a prompt. A thread of its own answers the request when the turn has ended."""
        self._following.wait(10)  # a quick client prompts while ``announce`` is starting
        if refused := refusal(text, self.service):
            raise invalid(refused)
        prompt = _Prompt(request_id, uuid4().hex)
        with self._lock:
            if self._prompt is not None:
                raise RpcError(INVALID_REQUEST, "a prompt is already running in this session")
            self._prompt = prompt
        if answer := answer_to(text, self.service):
            threading.Thread(
                target=self._answer_command, args=(prompt, answer), name=f"acp-command-{self.session_id}", daemon=True,
            ).start()
            return
        self._apply_wanted()
        try:
            attachments = [
                self.service.add_attachment(self.session_id, name, data)["id"] for name, data in images
            ]
            action = interpret_control(text)
            if action is not None and action.name == "start_plan":
                self.service.start_plan(
                    t("plan.start_message"), prompt.command_id, permission_mode=action.argument or None)
            else:
                self.service.submit(text, prompt.command_id, attachments, references=[])
        except (SessionServiceError, ValueError) as exc:
            self._prompt = None
            raise invalid(error_text(exc)) from exc
        except BaseException:
            self._prompt = None
            raise
        threading.Thread(target=self._finish, args=(prompt,), name=f"acp-prompt-{self.session_id}", daemon=True).start()

    def _answer_command(self, prompt: _Prompt, answer: Callable[[], str]) -> None:
        """A command that needs no turn. It may take a while, as connecting an MCP server does."""
        result: Any = {"stopReason": "end_turn"}
        try:
            self._send_text(answer())
        except (SessionServiceError, RuntimeManagerError, ValueError, OSError) as exc:
            result = invalid(error_text(exc))
        except Exception as exc:
            logger.exception("a command of session %s failed", self.session_id)
            result = RpcError(INTERNAL_ERROR, error_text(exc))
        self._show_title()
        with self._lock:
            self._prompt = None
        if prompt.cancelled:
            result = {"stopReason": "cancelled"}
        if isinstance(result, RpcError):
            self._connection.respond_error(prompt.request_id, result)
        else:
            self._connection.respond(prompt.request_id, result)

    def cancel(self, request_id: Any = None) -> bool:
        """Stop the turn, and whatever was queued. With ``request_id``, only if that prompt is running."""
        with self._lock:
            prompt = self._prompt
            if request_id is not None and (prompt is None or prompt.request_id != request_id):
                return False
            if prompt is not None:
                prompt.cancelled = True
        try:
            self._stop(prompt)
        except SessionServiceError as exc:
            logger.info("nothing to cancel in session %s: %s", self.session_id, exc)
        return True

    def leave(self) -> None:
        """The client closes the session: whatever its prompt was doing ends as cancelled."""
        with self._lock:
            if self._prompt is not None:
                self._prompt.cancelled = True

    def _stop(self, prompt: _Prompt | None) -> None:
        """What someone else queued in a shared session stays; the client's own prompt goes."""
        if not self._shared:
            self.service.stop_all()
        elif prompt is None or prompt.turn_started or prompt.interjected:
            self.service.stop_current()
        else:
            self.service.cancel_queued(uuid4().hex, prompt.command_id)

    def set_mode(self, mode: str) -> None:
        if mode not in _MODES:
            raise invalid(f"unknown mode: {mode}")
        self._apply(interaction_mode=mode)

    def set_option(self, option: str, value: Any) -> None:
        current = next((item for item in self.config_options() if item["id"] == option), None)
        if current is None:
            raise invalid(f"unknown option: {option}")
        if value not in [item["value"] for item in current["options"]]:
            raise invalid(f"unknown value for {option}")
        if value == current["currentValue"]:
            return
        if option == "mode":
            self._apply(interaction_mode=value)
        elif option == "permission":
            self._apply(permission_mode=value)
        elif option == "effort":
            self._change(self.service.set_effort, value)
        else:
            self._change(self.service.set_model, value)

    def _change(self, change: Callable[[str], Any], value: str) -> None:
        try:
            change(value)
        except Exception as exc:  # a route, key or checkpoint problem; the message says which
            raise RpcError(INVALID_REQUEST, error_text(exc)) from exc
        self._show_options()

    def _apply(self, **modes: str) -> None:
        try:
            self.service.set_execution_policy(**modes)
        except SessionServiceError as exc:
            if getattr(exc, "display_code", "") != "error.mode_busy":
                raise RpcError(INVALID_REQUEST, error_text(exc)) from exc
            # The protocol lets a client change the mode at any time.
            with self._lock:
                self._wanted.update(modes)
            self._notice(t("acp.mode_later"))
        else:
            with self._lock:
                for name in modes:
                    self._wanted.pop(name, None)
        self._show_options()

    def _apply_wanted(self) -> None:
        with self._lock:
            wanted = dict(self._wanted)
        if not wanted:
            return
        try:
            self.service.set_execution_policy(**wanted)
        except SessionServiceError as exc:
            if getattr(exc, "display_code", "") == "error.mode_busy":
                return  # still working; the next turn asks again
            logger.warning("could not change the mode of session %s: %s", self.session_id, exc)
        with self._lock:
            self._wanted = {name: mode for name, mode in self._wanted.items() if wanted.get(name) != mode}
        self._show_options()

    # Modes and options

    def _modes(self) -> Json:
        return {
            "currentModeId": self._wanted.get("interaction_mode", self._state.authorization.interaction_mode),
            "availableModes": [
                {"id": mode, "name": t(f"acp.mode.{mode}"), "description": t(f"acp.mode.{mode}.hint")}
                for mode in _MODES
            ],
        }

    def config_options(self) -> list[Json]:
        authorization = self._state.authorization
        permission = self._wanted.get("permission_mode", authorization.permission_mode)
        model = self._state.model_name
        permissions = [
            {"value": mode, "name": t(f"acp.permission.{mode}"), "description": t(f"acp.permission.{mode}.hint")}
            for mode in _PERMISSION_MODES
        ]
        if permission not in _PERMISSION_MODES:
            permissions.append({"value": permission, "name": permission})
        models = list(dict.fromkeys([*self.service.model_choices(), model]))
        summary = self.service.summary()
        options = [
            {
                "id": "mode", "name": t("acp.mode"), "category": "mode", "type": "select",
                "currentValue": self._modes()["currentModeId"],
                "options": [
                    {"value": mode["id"], "name": mode["name"], "description": mode["description"]}
                    for mode in self._modes()["availableModes"]
                ],
            },
            {
                "id": "permission", "name": t("acp.permission"), "type": "select",
                "currentValue": permission, "options": permissions,
            },
            {
                "id": "model", "name": t("acp.model"), "category": "model", "type": "select",
                "currentValue": model, "options": [{"value": name, "name": name} for name in models],
            },
        ]
        if summary["takes_effort"]:
            effort = summary["reasoning_effort"]
            options.append({
                "id": "effort", "name": t("acp.effort"), "category": "thought_level", "type": "select",
                "currentValue": effort,
                "options": [
                    {"value": value, "name": name, "description": hint}
                    for value, name, hint in effort_options(summary)
                ],
            })
        return options

    def _show_options(self) -> None:
        options = self.config_options()
        with self._lock:
            before, self._options = self._options, options
        if options == before:
            return
        self._send({"sessionUpdate": "config_option_update", "configOptions": options})
        if options[0]["currentValue"] != before[0]["currentValue"]:
            self._send({"sessionUpdate": "current_mode_update", "currentModeId": options[0]["currentValue"]})

    # The end of a prompt

    def _finish(self, prompt: _Prompt) -> None:
        """Answer the prompt once its turn and every update of it are out."""
        try:
            result: Any = self._outcome(prompt)
        except RpcError as exc:
            result = exc
        except Exception as exc:
            logger.exception("prompt of session %s failed", self.session_id)
            result = RpcError(INTERNAL_ERROR, error_text(exc))
        cut_off: list[str] = []
        with self._lock:
            if not self._running():  # otherwise the calls belong to a turn that background work started
                cut_off = [call_id for call_id, call in self._calls.items() if call.announced]
                self._calls.clear()
            self._prompt = None
        for call_id in cut_off:
            self._send({"sessionUpdate": "tool_call_update", "toolCallId": call_id, "status": "failed"})
        if prompt.plan_ready:
            self._notice(t("plan.ready"), in_answer=True)
        self._show_title()
        self._report_servers()
        if isinstance(result, RpcError):
            self._connection.respond_error(prompt.request_id, result)
        else:
            self._connection.respond(prompt.request_id, result)
        deadline = time.monotonic() + _TITLE_SECONDS
        while time.monotonic() < deadline and self._prompt is None and not self.service.closed:
            time.sleep(_OUTPUT_SECONDS)
            if self._show_title():
                return

    def _outcome(self, prompt: _Prompt) -> Json:
        while True:
            if self.service.closed:
                return {"stopReason": "cancelled"}
            record = self.service.command_status(prompt.command_id)
            if record["status"] in _ENDED and not (prompt.interjected and self._running()):
                break
            self._show_output()
            time.sleep(_POLL_SECONDS)
        if prompt.cancelled or record["status"] == "cancelled":
            return {"stopReason": "cancelled"}
        error = prompt.error
        if not error and record["status"] == "failed":
            details = record.get("result")
            error = str((details.get("error") if isinstance(details, dict) else "") or "the turn failed")
        if error == "max steps reached":
            return {"stopReason": "max_turn_requests"}
        if error:
            raise RpcError(INTERNAL_ERROR, prompt.explained or error)
        return {"stopReason": "end_turn"}

    def _running(self) -> bool:
        return not self.service.runtime.agent_idle.is_set()

    # Wright events

    def _on_event(self, event: Any) -> None:
        with self._lock:
            if self._held is not None:
                self._held.append(event)
                return
        self._pass_on(event)

    def _pass_on(self, event: Any) -> None:
        # Raising here would fail the agent thread that published the event.
        try:
            self._translate(event.type, event.payload)
        except Exception:
            logger.exception("could not translate %s for the ACP client", event.type)

    def _translate(self, kind: str, payload: Json) -> None:
        child = bool(payload.get("agent_task_id") or payload.get("agent_depth"))
        if kind.startswith("tool."):
            self._on_tool(kind, payload, child)
        elif kind == "interaction.requested":
            self._on_question(payload)
        elif kind == "interaction.resolved":
            with self._lock:
                asked = self._asked.pop(str(payload.get("request_id")), None)
                told = self._prompt is not None and self._prompt.cancelled
            if asked is not None:
                self._connection.withdraw(asked, tell=not told)
        elif kind == "command.accepted":
            self._on_command(payload)
        elif child:
            return  # a subagent reports through the call that started it
        elif kind in {"content.delta", "reasoning.delta"}:
            self._say(kind == "reasoning.delta", str(payload.get("piece") or ""))
        elif kind == "content.final":
            if not self._streamed and isinstance(payload.get("content"), str):
                self._say(False, payload["content"])
        elif kind == "session.status_changed":
            if model_turn_started(payload):
                self._begin_message()
            elif "model" in payload or "reasoning_effort" in payload:
                self._show_options()
        elif kind == "session.policy_updated":
            self._show_options()
        elif kind == "plan.updated":
            self._show_plan(payload.get("plan"))
        elif kind == "usage.request":
            used = payload.get("context_tokens") or payload.get("prompt_tokens")
            if used and payload.get("context_limit"):
                self._send({"sessionUpdate": "usage_update", "used": used, "size": payload["context_limit"]})
        elif kind.startswith("turn."):
            self._on_turn(kind, payload)
        elif kind in {"system.notice", "system.checkpoint_error"}:
            self._on_notice(kind, payload)

    def _on_turn(self, kind: str, payload: Json) -> None:
        stop = False
        with self._lock:
            prompt = self._prompt
            if prompt is None:
                return
            mine = payload.get("command_id") == prompt.command_id
            if kind == "turn.interjected":
                prompt.interjected = prompt.interjected or mine
            elif kind == "turn.started" and mine:
                prompt.turn_started = True
                stop = prompt.cancelled  # a new turn clears a stop that came before it
            elif kind == "turn.completed" and (mine or prompt.interjected):
                prompt.plan_ready = bool(payload.get("plan_ready"))
            elif kind == "turn.failed" and (mine or prompt.interjected):
                prompt.error = str(payload.get("error") or payload.get("status") or "the turn failed")
                prompt.explained = failure_text(
                    str(payload.get("code") or ""), payload.get("params") or {}, fallback=prompt.error,
                )
        if stop:
            self._stop(prompt)

    def _on_command(self, payload: Json) -> None:
        """Show what someone else said in the session."""
        with self._lock:
            mine = self._prompt is not None and payload.get("command_id") == self._prompt.command_id
        if payload.get("command") != "turn.submit" or mine or payload.get("duplicate"):
            return
        self._show_message(str(payload.get("command_id")), str(payload.get("prompt") or ""), payload)

    def _on_reload(self) -> None:
        """The view was replaced as a whole. An editor cannot take messages back, but open questions must be asked."""
        self._show_options()
        self._ask_pending()

    def _begin_message(self) -> None:
        self._message += 1
        self._streamed = False

    def _say(self, thought: bool, text: str) -> None:
        if not text:
            return
        if not thought:
            self._streamed = True
        self._send({
            "sessionUpdate": "agent_thought_chunk" if thought else "agent_message_chunk",
            "messageId": f"{self.opened.publisher.stream_id}:{self._message}:{'thought' if thought else 'text'}",
            "content": text_block(text),
        })

    def _on_notice(self, kind: str, payload: Json) -> None:
        with self._lock:
            command_output = self._prompt is not None and not self._prompt.turn_started and not self._prompt.interjected
        code, params = notice_display(kind, payload)
        text = present(code, params, fallback=notice_text(kind, payload))
        if payload.get("kind") and not self._features.notices:
            return  # housekeeping of the turn, not something to put into the answer
        self._notice(text, error=kind == "system.checkpoint_error", in_answer=command_output)

    def _notice(self, text: str, *, error: bool = False, in_answer: bool = False) -> None:
        if self._features.notices and not in_answer:
            self._send({"sessionUpdate": "notice", "severity": "error" if error else "info", "title": text})
            return
        self._send_text(fenced(text) if "\n" in text else text)

    def _send_text(self, text: str) -> None:
        """A message that is not the model's."""
        self._send({
            "sessionUpdate": "agent_message_chunk", "messageId": uuid4().hex, "content": text_block(f"{text}\n\n"),
        })

    # Tool calls

    def _on_tool(self, kind: str, payload: Json, child: bool) -> None:
        call_id = str(payload.get("call_id") or "")
        if kind == "tool.output":
            with self._lock:
                call = self._calls.get(call_id)
                if call is not None:
                    call.output = (call.output + str(payload.get("output") or ""))[-_OUTPUT_TAIL:]
                    call.unshown = True
            self._show_output()
            return
        name, arguments = shown_call(str(payload.get("name") or "tool"), payload.get("arguments"))
        if kind == "tool.finished":
            self._show_output(discard=call_id)
            with self._lock:
                call = self._calls.pop(call_id, None)
            if call is not None and call.announced:
                places = changed_places(call.arguments, payload, self._cwd())
                self._send({
                    "sessionUpdate": "tool_call_update", "toolCallId": call_id,
                    "status": "completed" if payload.get("ok") else "failed",
                    "content": result_content(call.name, call.arguments, payload, self._cwd(), streamed=call.output, live=True),
                    **({"locations": places} if places else {}),
                })
            return
        with self._lock:
            call = self._calls.get(call_id)
            if call is None:
                call = self._calls[call_id] = _Call(name, arguments, child)
        if not child and name != "update_plan":
            self._announce_call(call_id, call)
        if kind == "tool.running" and call.announced:
            self._send({"sessionUpdate": "tool_call_update", "toolCallId": call_id, "status": "in_progress"})

    def _announce_call(self, call_id: str, call: _Call) -> None:
        with self._lock:
            if call.announced:
                return
            call.announced = True
        self._send({
            "sessionUpdate": "tool_call", "status": "pending",
            **tool_call(call_id, call.name, call.arguments, self._cwd()),
        })

    def _show_output(self, discard: str = "") -> None:
        """Send command output at a bounded rate: each update carries the whole tail again."""
        now = time.monotonic()
        shown = []
        with self._lock:
            for call_id, call in self._calls.items():
                if call_id == discard:
                    call.unshown = False
                elif call.announced and call.unshown and now - call.shown_at >= _OUTPUT_SECONDS:
                    call.unshown, call.shown_at = False, now
                    shown.append((call_id, call.output))
            for call_id, output in shown:
                self._send({
                    "sessionUpdate": "tool_call_update", "toolCallId": call_id,
                    "content": [text_content(fenced(output))],
                })
            if self._output_timer is None and any(call.announced and call.unshown for call in self._calls.values()):
                # The command may say nothing more for a long time, as a server after its first line.
                self._output_timer = threading.Timer(_OUTPUT_SECONDS, self._show_late_output)
                self._output_timer.daemon = True
                self._output_timer.start()

    def _show_late_output(self) -> None:
        with self._lock:
            self._output_timer = None
        self._show_output()

    # Questions

    def _ask_pending(self) -> None:
        """Ask what was already waiting when the client joined."""
        for payload in self.opened.interactions.snapshot():
            with self._lock:
                asked = str(payload["request_id"]) in self._asked
            if not asked:
                self._on_question(payload)

    def _on_question(self, payload: Json) -> None:
        request_id = str(payload["request_id"])
        if payload.get("kind") != "permission":
            if not self._features.forms:
                self._leave_to_others(request_id)
                return
            shown = worded(payload)
            message = "\n\n".join(filter(None, (str(shown.get("question") or ""), str(shown.get("context") or ""))))
            self._ask(
                request_id, "elicitation/create",
                {"mode": "form", "message": message, "requestedSchema": question_form(list(shown.get("options") or ()))},
                lambda result, error: meant(payload, form_answer(result, error)),
            )
            return
        options = permission_options(payload)
        offered = [option["optionId"] for option in options]
        if not any(option["kind"].startswith("allow") for option in options):
            if not self.opened.attached:
                self._answer(request_id, "deny")
            return
        call_id = str(payload.get("call_id") or request_id).partition(":egress:")[0]
        with self._lock:
            call = self._calls.get(call_id)
            if call is None:
                call = self._calls[call_id] = _Call(
                    str(payload.get("tool_name") or "tool"), {"command": payload["command"]} if payload.get("command") else {}, True,
                )
        self._announce_call(call_id, call)
        self._ask(
            request_id, "session/request_permission",
            {
                "toolCall": {
                    **tool_call(call_id, call.name, call.arguments, self._cwd()),
                    "status": "pending",
                    "content": [
                        text_content(clip(permission_text(payload))),
                        *proposed_diffs(call.name, call.arguments, self._cwd(), payload.get("change")),
                    ],
                },
                "options": options,
            },
            lambda result, error: chosen_option(result, error, offered),
        )

    def _leave_to_others(self, request_id: str) -> None:
        """The client cannot show this question. Someone else in the session may answer; without them nobody will."""
        if self.opened.attached:
            return  # the process that runs the session decides that
        if not any(caller.answers for caller in self.service.callers()):
            self._answer(request_id, None)  # the agent then asks in its reply
            return

        def watch() -> None:
            while any(item["request_id"] == request_id for item in self.opened.interactions.snapshot()):
                if not any(caller.answers for caller in self.service.callers()):
                    self._answer(request_id, None)
                    return
                time.sleep(_DEFERRED_SECONDS)

        threading.Thread(target=watch, name=f"acp-question-{self.session_id}", daemon=True).start()

    def _ask(self, request_id: str, method: str, params: Json, read: Any) -> None:
        def on_reply(result: Any, error: Any) -> None:
            with self._lock:
                self._asked.pop(request_id, None)
            if error is not None and self.opened.attached:
                return  # the client failed to ask, which is no answer; the others can still give one
            self._answer(request_id, read(result, error))

        # The lock keeps a quick reply from arriving before the request is recorded.
        with self._lock:
            self._asked[request_id] = self._connection.request(
                method, {"sessionId": self.session_id, **params}, on_reply,
            )

    def _answer(self, request_id: str, answer: str | None) -> None:
        try:
            self.service.respond_interaction(uuid4().hex, request_id, answer)
        except Exception as exc:
            logger.warning("could not record the answer in session %s: %s", self.session_id, exc)
        # An answer that was not recorded must not leave the agent waiting, nor let it go ahead.
        if not self.opened.attached and any(item["request_id"] == request_id for item in self.opened.interactions.snapshot()):
            self.opened.interactions.cancel_pending()

    # Small updates

    def _show_plan(self, plan: Any) -> None:
        entries = plan_entries(plan)
        with self._lock:
            if entries == self._plan:
                return
            self._plan = entries
        self._send({"sessionUpdate": "plan", "entries": entries})

    def _show_title(self) -> bool:
        title = self._state.display_title()
        with self._lock:
            if not title or title == self._title:
                return False
            self._title = title
        self._send({"sessionUpdate": "session_info_update", "title": title})
        return True

    def _cwd(self) -> Path:
        return Path(self._state.get_cwd())

    def _send(self, update: Json) -> None:
        self._connection.notify("session/update", {"sessionId": self.session_id, "update": update})


__all__ = ["AcpSession", "ClientFeatures"]
