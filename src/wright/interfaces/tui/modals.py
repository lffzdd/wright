"""Modal screens for permission, questions, history resume, and model choice."""

from __future__ import annotations

import time
from collections.abc import Sequence
from typing import Any, ClassVar

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.content import Content
from textual.events import DescendantFocus, Event, Key, Resize
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Static

from ..commands import rewind_plan_text, rewind_point_line
from ..i18n import t
from ..rendering.permission import (
    answer_text,
    arrange_choices,
    choice_text,
    request_rows,
)
from .format import key_line, verb_of
from .styles import GRAY, YELLOW

PERMISSION_FIELDS = (
    "tool_name", "subject", "risk_flags", "reason", "targets", "choices", "principal", "operation",
    "grant_summary", "preview", "change", "cwd", "in_project_root", "command", "command_note", "http_method", "http_target",
    "shell_note", "execution_mode", "reason_code", "reason_params", "summary_code", "summary_params", "publication",
    "private_memory",
)
# Enter counts as an answer only after this long without a key: a request may
# appear while the person is typing, and must not be approved by that typing.
_TYPING_PAUSE = 0.5


_MORE = "more-answers"


def _waiting(text: str) -> Content:
    """The heading of a dialog that Wright waits for, marked like the rows of the conversation."""
    return Content.assemble(("◆ ", YELLOW), text)


class DialogBox(Vertical):
    """A dialog at the bottom of the window. The conversation moves up, so that its end stays readable."""

    def on_resize(self, event: Resize) -> None:
        self._make_room(event.size.height + 1)  # the frame, without the edge of the message box

    def on_unmount(self) -> None:
        self._make_room(None)

    def _make_room(self, height: int | None) -> None:
        if self.app.screen_stack:
            for composer in self.app.screen_stack[0].query("#composer-wrap"):
                composer.styles.min_height = height


class ChoiceButton(Button):
    """One answer to an approval request, on one line."""


class PermissionModal(ModalScreen[str]):
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape", "deny", "Deny", show=False),
        Binding("up,shift+tab", "move(-1)", show=False, priority=True),
        Binding("down,tab", "move(1)", show=False, priority=True),
        Binding("pageup", "scroll_details(-1)", show=False, priority=True),
        Binding("pagedown", "scroll_details(1)", show=False, priority=True),
    ]

    def __init__(self, tool_name: str = "tool", choices: Sequence[dict[str, Any]] = (), **request: Any) -> None:
        super().__init__()
        unknown = set(request) - set(PERMISSION_FIELDS)
        if unknown:
            raise TypeError(f"unknown permission fields: {sorted(unknown)}")
        self.tool_name = tool_name
        self.choices = tuple(choices)
        self.request = request
        self._main, self._more = arrange_choices({**request, "choices": self.choices})
        self._last_key = time.monotonic()
        self._seen = False  # moving between the answers shows that the request was noticed

    def compose(self) -> ComposeResult:
        with DialogBox(id="dialog", classes="permission"):
            yield Static(_waiting(t("permission.title")), classes="dialog-kicker")
            yield Static(verb_of(self.tool_name), classes="dialog-title", markup=False)
            with VerticalScroll(classes="dialog-details", can_focus=False):
                for name, value in request_rows(self.request, from_top=True):
                    gap = "\n" if "\n" in value else "  "
                    shown = Content.from_rich_text(value) if isinstance(value, Text) else value
                    yield Static(Content.assemble((name, GRAY), gap, shown))
                for choice in self.choices:
                    if _has_tasks(choice):
                        label, scope, _ = choice_text(choice)
                        yield Static(f"{label}:\n{scope}", markup=False)
            with VerticalScroll(classes="dialog-choices", can_focus=False):
                for number, choice in enumerate(self._main, 1):
                    yield self._answer(number, choice)
                if self._more:
                    number = len(self._main) + 1
                    yield ChoiceButton(Content(f"{number}. {t('terminal.answer.more')}"), id=_MORE, compact=True)
                    for later, choice in enumerate(self._more, number):
                        button = self._answer(later, choice)
                        button.display = False
                        yield button
            yield Static("", classes="dialog-choice-detail", markup=False)
            yield Static(key_line(t("tui.permission.hint")), classes="dialog-hint")

    def _answer(self, number: int, choice: dict[str, Any]) -> ChoiceButton:
        ident = str(choice.get("id") or "deny")
        text = f"{number}. {answer_text(choice, str(self.request.get('cwd') or ''))}"
        return ChoiceButton(Content(text), id=f"choice-{ident}", compact=True, classes="deny" if ident == "deny" else "")

    def on_mount(self) -> None:
        self._last_key = time.monotonic()  # nobody could read it before this
        self._fit(self.app.size.height)

    def _show_more(self) -> None:
        self._seen = True
        for button in self.query(ChoiceButton):
            button.display = button.id != _MORE
        self._fit(self.app.size.height)
        self.query_one(f"#choice-{self._more[0].get('id')}").focus()

    def on_resize(self, event: Resize) -> None:
        self._fit(event.size.height)

    def _fit(self, height: int) -> None:
        """Give the answers their rows first; the details scroll in what is left."""
        fixed = 10  # frame, title, gaps, what the answer covers (3 rows) and the key hint
        choices = min(max(1, sum(button.display for button in self.query(ChoiceButton))), 10, max(2, (height - fixed) // 2 + 1))
        self.query_one(".dialog-choices").styles.max_height = choices
        self.query_one(".dialog-details").styles.max_height = max(2, height - fixed - choices)

    def on_descendant_focus(self, event: DescendantFocus) -> None:
        """Say in full what the highlighted answer covers; its button may be cut off."""
        if event.widget.id == _MORE:
            self.query_one(".dialog-choice-detail", Static).update("")
        for choice in self.choices:
            if event.widget.id == f"choice-{choice.get('id') or 'deny'}":
                _, scope, lifetime = choice_text(choice)
                parts = ("" if _has_tasks(choice) else scope, lifetime)
                self.query_one(".dialog-choice-detail", Static).update(" · ".join(part for part in parts if part))

    async def on_event(self, event: Event) -> None:
        if isinstance(event, Key):
            now = time.monotonic()
            if event.key == "enter" and not self._seen and now - self._last_key < _TYPING_PAUSE:
                self._last_key = now
                return
            elif event.key.isdecimal():
                typing = not self._seen and now - self._last_key < _TYPING_PAUSE
                self._last_key = now
                buttons = [button for button in self.query(ChoiceButton) if button.display]
                if not typing and 1 <= int(event.key) <= len(buttons):
                    buttons[int(event.key) - 1].press()
                return
            self._last_key = now
        await super().on_event(event)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        ident = event.button.id or ""
        if ident == _MORE:
            self._show_more()
        elif ident.startswith("choice-"):
            self.dismiss(ident.removeprefix("choice-") or "deny")

    def action_move(self, step: int) -> None:
        # Priority keys never reach ``on_event``, so the move is noted here.
        self._seen = True
        if step > 0:
            self.focus_next()
        else:
            self.focus_previous()

    def action_scroll_details(self, pages: int) -> None:
        details = self.query_one(".dialog-details")
        details.scroll_relative(y=pages * max(1, details.size.height - 1), animate=False)

    def action_deny(self) -> None:
        self.dismiss("deny")


def _has_tasks(choice: dict[str, Any]) -> bool:
    return bool((choice.get("resource") or {}).get("tasks"))


class AskUserModal(ModalScreen[str | None]):
    """A question of the agent. Its options answer like those of an approval; typing goes to the field below."""

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape", "cancel", "Cancel", show=False),
        Binding("up,shift+tab", "move(-1)", show=False, priority=True),
        Binding("down,tab", "move(1)", show=False, priority=True),
    ]

    def __init__(
        self,
        question: str,
        context: str = "",
        options: tuple[str, ...] = (),
    ) -> None:
        super().__init__()
        self.question = question
        self.context = context
        self.options = options
        self._last_key = time.monotonic()
        self._seen = False  # a key after a pause shows that the question was noticed

    def compose(self) -> ComposeResult:
        with DialogBox(id="dialog"):
            yield Static(_waiting(t("cli.answer_needed")), classes="dialog-kicker")
            yield Static(self.question, classes="dialog-title", markup=False)
            if self.context:
                yield Static(self.context, classes="dialog-reason", markup=False)
            if self.options:
                with VerticalScroll(classes="dialog-options", can_focus=False):
                    for idx, option in enumerate(self.options, start=1):
                        yield ChoiceButton(Content(f"{idx}. {option}"), id=f"opt-{idx}", compact=True)
            yield Input(placeholder=t("tui.ask.other" if self.options else "tui.ask.placeholder"), id="answer", select_on_focus=False)
            yield Static(key_line(t("tui.ask.hint" if self.options else "tui.ask.hint_text")), classes="dialog-hint")

    def on_mount(self) -> None:
        self._last_key = time.monotonic()  # nobody could read it before this
        self.query_one("#opt-1" if self.options else "#answer").focus()

    async def on_event(self, event: Event) -> None:
        if isinstance(event, Key):
            now = time.monotonic()
            self._seen = self._seen or now - self._last_key >= _TYPING_PAUSE
            self._last_key = now
            answer = self.query_one("#answer", Input)
            if event.key == "enter" and not self._seen:
                return
            if self.focused is not answer and event.is_printable and event.character:
                if self._seen and event.character.isdecimal() and 1 <= int(event.character) <= len(self.options):
                    self.dismiss(self.options[int(event.character) - 1])
                else:
                    answer.focus()
                    answer.insert_text_at_cursor(event.character)
                return
        await super().on_event(event)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(self.options[int((event.button.id or "").removeprefix("opt-")) - 1])

    def on_input_submitted(self, event: Input.Submitted) -> None:
        value = event.value.strip()
        if value:
            self.dismiss(value)

    def action_move(self, step: int) -> None:
        # Priority keys never reach ``on_event``, so the move is noted here.
        self._seen = True
        if step > 0:
            self.focus_next()
        else:
            self.focus_previous()

    def action_cancel(self) -> None:
        self.dismiss(None)


class ResumeModal(ModalScreen[str | None]):
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape", "cancel", "Cancel", show=False),
        Binding("up", "app.focus_previous", show=False, priority=True),
        Binding("down", "app.focus_next", show=False, priority=True),
    ]

    def __init__(self, sessions: list[dict[str, Any]]) -> None:
        super().__init__()
        self.sessions = sessions

    def compose(self) -> ComposeResult:
        with DialogBox(id="dialog"):
            yield Static("/resume", classes="dialog-kicker", markup=False)
            yield Static(t("tui.resume.title"), classes="dialog-title")
            with VerticalScroll(classes="dialog-options", can_focus=False):
                for index, session in enumerate(self.sessions):
                    goal = str(session.get("user_goal") or t("cli.no_goal")).replace("\n", " ")
                    label = f"{str(session.get('talked_at') or '')[:16].replace('T', ' ')}  {goal}".strip()
                    yield ChoiceButton(Content(label), id=f"session-{index}", compact=True)
            yield Static(key_line(t("tui.ask.hint")), classes="dialog-hint")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        ident = event.button.id or ""
        if not ident.startswith("session-"):
            return
        try:
            session = self.sessions[int(ident.removeprefix("session-"))]
        except (ValueError, IndexError):
            return
        self.dismiss(str(session["session_id"]))

    def action_cancel(self) -> None:
        self.dismiss(None)


class PickModal(ModalScreen[str | None]):
    """One of a few settings: ``options`` are the value, its name and what it means."""

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape", "cancel", "Cancel", show=False),
        Binding("up", "app.focus_previous", show=False, priority=True),
        Binding("down", "app.focus_next", show=False, priority=True),
    ]

    def __init__(self, command: str, title: str, options: Sequence[tuple[str, str, str]], current: str) -> None:
        super().__init__()
        self.command, self.heading, self.options, self.current = command, title, tuple(options), current

    def compose(self) -> ComposeResult:
        with DialogBox(id="dialog"):
            yield Static(self.command, classes="dialog-kicker", markup=False)
            yield Static(self.heading, classes="dialog-title", markup=False)
            with Vertical(classes="dialog-choices"):
                for number, (value, name, _) in enumerate(self.options, 1):
                    mark = " ✓" if value == self.current else ""
                    yield ChoiceButton(Content(f"{number}. {name}{mark}"), id=f"pick-{number}", compact=True)
            yield Static("", classes="dialog-choice-detail", markup=False)
            yield Static(key_line(t("tui.ask.hint")), classes="dialog-hint")

    def on_mount(self) -> None:
        values = [value for value, _, _ in self.options]
        self.query_one(f"#pick-{values.index(self.current) + 1 if self.current in values else 1}").focus()

    def on_descendant_focus(self, event: DescendantFocus) -> None:
        number = int((event.widget.id or "").removeprefix("pick-"))
        self.query_one(".dialog-choice-detail", Static).update(self.options[number - 1][2])

    def on_key(self, event: Key) -> None:
        if event.key.isdecimal() and 1 <= int(event.key) <= len(self.options):
            self.dismiss(self.options[int(event.key) - 1][0])

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(self.options[int((event.button.id or "").removeprefix("pick-")) - 1][0])

    def action_cancel(self) -> None:
        self.dismiss(None)


class RewindModal(ModalScreen[int | None]):
    """Which message to go back to, newest first. Answers with its number."""

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape", "cancel", "Cancel", show=False),
        Binding("up", "app.focus_previous", show=False, priority=True),
        Binding("down", "app.focus_next", show=False, priority=True),
    ]

    def __init__(self, points: list[dict[str, Any]]) -> None:
        super().__init__()
        self.points = points

    def compose(self) -> ComposeResult:
        with DialogBox(id="dialog"):
            yield Static("/rewind", classes="dialog-kicker", markup=False)
            yield Static(t("tui.rewind.title"), classes="dialog-title")
            with VerticalScroll(classes="dialog-options", can_focus=False):
                for point in reversed(self.points):
                    yield ChoiceButton(Content(rewind_point_line(point)), id=f"point-{point['number']}", compact=True)
            yield Static(key_line(t("tui.ask.hint")), classes="dialog-hint")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(int((event.button.id or "").removeprefix("point-")))

    def action_cancel(self) -> None:
        self.dismiss(None)


class RewindFilesModal(ModalScreen[str | None]):
    """Whether files go back along with the conversation: ``files``, ``chat`` or None."""

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape", "cancel", "Cancel", show=False),
        Binding("up", "app.focus_previous", show=False, priority=True),
        Binding("down", "app.focus_next", show=False, priority=True),
        Binding("pageup", "scroll_details(-1)", show=False, priority=True),
        Binding("pagedown", "scroll_details(1)", show=False, priority=True),
    ]

    def __init__(self, point: dict[str, Any], plan: dict[str, Any]) -> None:
        super().__init__()
        self.point = point
        self.plan = plan

    def compose(self) -> ComposeResult:
        with DialogBox(id="dialog"):
            yield Static(Content(f"/rewind {rewind_point_line(self.point)}"), classes="dialog-kicker")
            yield Static(t("tui.rewind.confirm"), classes="dialog-title")
            with VerticalScroll(classes="dialog-details rewind-files", can_focus=False):
                yield Static(rewind_plan_text(self.plan), markup=False)
            with Vertical(classes="dialog-choices"):
                yield ChoiceButton(t("tui.rewind.both"), id="files", compact=True)
                yield ChoiceButton(t("tui.rewind.chat"), id="chat", compact=True)
                yield ChoiceButton(t("tui.rewind.cancel"), id="cancel", compact=True, classes="deny")
            yield Static(key_line(t("tui.ask.hint")), classes="dialog-hint")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id if event.button.id in {"files", "chat"} else None)

    def action_scroll_details(self, pages: int) -> None:
        details = self.query_one(".dialog-details")
        details.scroll_relative(y=pages * max(1, details.size.height - 1), animate=False)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ModelModal(ModalScreen[str | None]):
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape", "cancel", "Cancel", show=False),
        Binding("up", "app.focus_previous", show=False, priority=True),
        Binding("down", "app.focus_next", show=False, priority=True),
    ]

    def __init__(self, models: tuple[str, ...], current: str) -> None:
        super().__init__()
        self.models = models
        self.current = current

    def compose(self) -> ComposeResult:
        with DialogBox(id="dialog"):
            yield Static("/model", classes="dialog-kicker", markup=False)
            yield Static(t("tui.model.title", model=self.current), classes="dialog-title", markup=False)
            if self.models:
                with VerticalScroll(classes="dialog-options", can_focus=False):
                    for index, model in enumerate(self.models):
                        yield ChoiceButton(Content(f"{model} ✓" if model == self.current else model), id=f"model-{index}", compact=True)
            yield Input(placeholder=t("tui.model.placeholder" if self.models else "tui.model.none"), id="model-input")
            yield Static(key_line(t("tui.ask.hint")), classes="dialog-hint")

    def on_mount(self) -> None:
        # The list is the common way; the field is for a model it does not name.
        current = self.models.index(self.current) if self.current in self.models else 0
        self.query_one(f"#model-{current}" if self.models else "#model-input").focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        ident = event.button.id or ""
        if not ident.startswith("model-"):
            return
        try:
            self.dismiss(self.models[int(ident.removeprefix("model-"))])
        except (ValueError, IndexError):
            return

    def on_input_submitted(self, event: Input.Submitted) -> None:
        value = event.value.strip()
        if value:
            self.dismiss(value)

    def action_cancel(self) -> None:
        self.dismiss(None)
