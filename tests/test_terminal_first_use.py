"""What a person meets when starting and using Wright in a terminal."""

from __future__ import annotations

import argparse
import io
import re
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from rich.console import Console
from textual import events
from textual.app import App

from wright import main as entry
from wright.application.composition import doctor
from wright.application.session.controls import (
    apply_control,
    interpret_control,
    next_mode,
    unknown_command,
)
from wright.application.session.service import plan_brief
from wright.domain.model.settings import SETTING_SPECS
from wright.interfaces.cli.console_renderer import ConsoleRenderer
from wright.interfaces.cli.input import CliInputController
from wright.interfaces.commands import control_text
from wright.interfaces.i18n import catalog, set_locale, t
from wright.interfaces.rendering.activity import plan_progress
from wright.interfaces.rendering.contracts import TURN_FAILED
from wright.interfaces.rendering.permission import request_rows
from wright.interfaces.tui.app import WrightTUI
from wright.interfaces.tui.blocks import (
    AssistantBlock,
    ReasoningBlock,
    SystemBlock,
    ToolBlock,
    UserBlock,
)
from wright.interfaces.tui.composer import MultilineComposer
from wright.interfaces.tui.messages import SystemNotice, ToolUpsert
from wright.interfaces.tui.modals import (
    AskUserModal,
    ModelModal,
    PermissionModal,
    PickModal,
    ResumeModal,
)
from wright.interfaces.tui.renderer import TUIRenderer
from wright.interfaces.tui.slash import SlashCompletion
from wright.interfaces.tui.styles import APP_CSS
from wright.interfaces.tui.view_models import ToolView
from wright.interfaces.tui.welcome import Welcome, WelcomeRow

SOURCE = Path(entry.__file__).parent


@pytest.fixture(autouse=True)
def _english():
    set_locale("en")
    yield
    set_locale("en")


@pytest.fixture
def no_model(tmp_path, monkeypatch):
    for spec in SETTING_SPECS:
        for name in spec.env:
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    monkeypatch.setattr("wright.launch.load_env", lambda *_: None)
    monkeypatch.setattr("wright.application.composition.runtime.load_env", lambda *_: None)
    monkeypatch.setattr("wright.interfaces.cli.startup.model_directory", lambda: SimpleNamespace(choices=lambda _llm: ()))
    project = tmp_path / "project"
    project.mkdir()
    return project


def _screen(app: App) -> str:
    return "\n".join("".join(segment.text for segment in strip) for strip in app.screen._compositor.render_strips())


# --- starting


@pytest.mark.parametrize("arguments", [["--ui", "cli"], ["-p", "hello"]])
def test_without_a_model_the_next_step_is_printed(no_model, monkeypatch, capsys, arguments):
    monkeypatch.setattr(sys, "argv", ["wright", *arguments, "--workspace", str(no_model)])
    with pytest.raises(SystemExit) as caught:
        entry.main()
    said = str(caught.value.code) + capsys.readouterr().err
    assert "--chatgpt-login" in said and "--model PROVIDER/MODEL" in said


def test_without_a_model_the_usable_ones_are_named(no_model, monkeypatch):
    monkeypatch.setattr(
        "wright.interfaces.cli.startup.model_directory", lambda: SimpleNamespace(choices=lambda _llm: ("local/m",)),
    )
    monkeypatch.setattr(sys, "argv", ["wright", "--ui", "cli", "--workspace", str(no_model)])
    with pytest.raises(SystemExit, match="--model local/m"):
        entry.main()


def test_doctor_reports_a_missing_model(no_model):
    found = [check for check in doctor.diagnose(no_model) if check.name == "model"]
    assert [check.status for check in found] == [doctor.ERROR]
    assert "--model" in found[0].detail


def test_a_missing_workspace_is_a_message(monkeypatch, tmp_path):
    monkeypatch.setattr("wright.launch.load_env", lambda *_: None)
    monkeypatch.setattr(sys, "argv", ["wright", "--ui", "cli", "--workspace", str(tmp_path / "gone")])
    with pytest.raises(SystemExit, match="workspace does not exist"):
        entry.main()


def test_leaving_says_how_to_come_back():
    from wright.interfaces.cli.startup import session_saved_text

    text = session_saved_text(argparse.Namespace(workspace="/my project"), "abc", "tui")
    assert "wright --ui tui --resume abc --workspace '/my project'" in text


# --- text from elsewhere is shown as it is


@pytest.mark.anyio
@pytest.mark.parametrize("text", ["close it with [/x] here", "a[int] and [red]"])
async def test_brackets_in_text_are_not_markup(text):
    class Host(App):
        def compose(self):
            yield SystemBlock(text)
            yield AssistantBlock(text, draft=True)
            yield ReasoningBlock(text)
            yield ToolBlock(ToolView(key="1", name="shell", arguments={"command": text}))

    app = Host()
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        assert _screen(app).count(text) == 4
        for modal in (
            AskUserModal(text, text, (text,)),
            ResumeModal([{"session_id": "a", "user_goal": text}]),
            ModelModal((text,), "m"),
        ):
            app.push_screen(modal)
            await pilot.pause()
            assert text in _screen(app)
            app.pop_screen()


def test_brackets_in_console_text_are_not_markup():
    renderer = ConsoleRenderer()
    renderer._console = Console(file=io.StringIO(), width=100)
    renderer.on_system_notice("/compact [instructions] [/x]")
    renderer.show_submitted_input("why [/x]", queued=True)
    said = renderer._console.file.getvalue()
    assert "/compact [instructions] [/x]" in said and "why [/x]" in said


def test_a_failed_turn_stands_out_and_does_not_count_nothing():
    console = ConsoleRenderer()
    console._console = Console(file=io.StringIO(), width=100, force_terminal=True, color_system="standard")
    tui, sent = TUIRenderer(), []
    tui._emit = sent.append
    for renderer in (console, tui):
        renderer.on_usage_summary(0, 0, 0)
        renderer.on_system_notice("it failed", code=TURN_FAILED)
    said = console._console.file.getvalue()
    assert "tokens" not in said and "\x1b[31m✗ it failed" in said
    assert [type(message) for message in sent] == [SystemNotice]
    assert SystemBlock("it failed", code=sent[0].code).has_class("failed")
    assert not SystemBlock("compacted").has_class("failed")


def test_the_header_tells_the_plan_in_the_language_of_the_interface():
    steps = [SimpleNamespace(status="completed", title="Look"), SimpleNamespace(status="in_progress", title="修" * 50)]
    state = SimpleNamespace(plan_manager=SimpleNamespace(steps=steps))
    set_locale("zh-CN")
    assert plan_progress(plan_brief(state)) == "计划 1/2 · " + "修" * 31 + "…"
    steps[1].status = "completed"
    assert plan_progress(plan_brief(state)) == "计划 2/2"
    set_locale("en")
    assert plan_progress(plan_brief(state)) == "Plan 2/2"
    assert plan_progress(plan_brief(SimpleNamespace())) == ""


# --- approvals


CHOICES = [
    {"id": ident, "label": ident, "scope": f"scope of {ident}", "persistence": "", "lifetime": "session"}
    for ident in (
        "allow_once", "allow_session_rule", "allow_project_rule", "allow_user_rule", "allow_once_network",
        "allow_session_sandbox_network", "allow_project_sandbox_network", "allow_user_sandbox_network", "deny",
    )
]


class _Approval(App):
    CSS = APP_CSS

    def __init__(self) -> None:
        super().__init__()
        self.answers: list[str | None] = []

    def ask(self) -> PermissionModal:
        modal = PermissionModal(
            tool_name="write", subject="a.py", reason="reason", reason_code="permission.needs_approval",
            preview="\n".join(f"    line {index}" for index in range(60)), choices=CHOICES, cwd="/project",
        )
        self.push_screen(modal, self.answers.append)
        return modal


async def _until(pilot, reached) -> None:
    for _ in range(50):
        await pilot.pause()
        if reached():
            return
    raise AssertionError("the screen did not get there")


@pytest.mark.anyio
@pytest.mark.parametrize("size", [(100, 32), (80, 24), (60, 20), (40, 14)])
@pytest.mark.parametrize("locale", ["en", "zh-CN"])
async def test_the_answers_to_an_approval_are_always_on_screen(size, locale):
    set_locale(locale)
    app = _Approval()
    async with app.run_test(size=size) as pilot:
        app.ask()
        await pilot.pause()

        def on_screen(ident):
            # The list scrolls to an answer a moment after the answer has the focus.
            focused = app.focused
            if focused is None or focused.id != ident or not focused.region:  # no region: not laid out yet
                return False
            return app.screen.find_widget(focused).visible_region.height == 1

        async def walk(*ids):
            for ident in ids:
                await _until(pilot, lambda ident=ident: on_screen(ident))
                if ident != ids[-1]:
                    await pilot.press("down")

        await walk("choice-allow_once", "choice-allow_session_rule", "choice-allow_project_rule", "choice-deny", "more-answers")
        await pilot.press("enter")
        await walk(
            "choice-allow_user_rule", "choice-allow_once_network", "choice-allow_session_sandbox_network",
            "choice-allow_project_sandbox_network", "choice-allow_user_sandbox_network",
        )
        shown = _screen(app)
        assert t("permission.title") in shown
        if size[1] >= 20:  # a smaller window shows it after scrolling
            assert "    line 0" in shown  # the indentation of code is kept


@pytest.fixture
def long_typing_pause(monkeypatch):
    """However slow the machine, no key counts as pressed after a pause until the test says so."""
    monkeypatch.setattr("wright.interfaces.tui.modals._TYPING_PAUSE", 600)


@pytest.mark.anyio
async def test_typing_into_a_sudden_approval_does_not_approve_it(long_typing_pause):
    app = _Approval()
    async with app.run_test() as pilot:
        modal = app.ask()
        await pilot.pause()
        await pilot.press("o", "k", "enter")
        await pilot.pause()
        assert app.answers == []
        modal._last_key -= 600  # a pause, as in reading the request
        await pilot.press("enter")
        await pilot.pause()
        assert app.answers == ["allow_once"]


@pytest.mark.anyio
@pytest.mark.parametrize("key", ["down", "tab"])
async def test_enter_right_after_moving_to_an_answer_is_an_answer(key, long_typing_pause):
    app = _Approval()
    async with app.run_test() as pilot:
        app.ask()
        await pilot.pause()
        await pilot.press(key, "enter")
        await _until(pilot, lambda: app.answers == ["allow_session_rule"])


@pytest.mark.anyio
async def test_the_typing_pause_starts_when_the_approval_appears(long_typing_pause):
    app = _Approval()
    async with app.run_test() as pilot:
        modal = PermissionModal(tool_name="write", subject="a.py", choices=CHOICES)
        modal._last_key -= 600  # it was made long before it could be drawn
        app.push_screen(modal, app.answers.append)
        await pilot.pause()
        await pilot.press("4", "enter")
        await pilot.pause()
        assert app.answers == []


@pytest.mark.anyio
async def test_a_number_answers_an_approval_that_was_seen(long_typing_pause):
    app = _Approval()
    async with app.run_test() as pilot:
        modal = app.ask()
        await pilot.pause()
        await pilot.press("4")
        await pilot.pause()
        assert app.answers == []  # it may belong to a message being typed
        modal._last_key -= 600
        await pilot.press("5")
        await _until(pilot, lambda: app.focused.id == "choice-allow_user_rule")
        assert app.answers == []
        await pilot.press("5")
        await _until(pilot, lambda: app.answers == ["allow_user_rule"])


def test_the_console_shows_each_answer_once_and_names_its_fields():
    renderer = ConsoleRenderer()
    renderer._console = Console(file=io.StringIO(), width=100)
    renderer.present_permission({"tool_name": "shell", "command": "make", "subject": "make", "choices": CHOICES})
    said = renderer._console.file.getvalue()
    assert said.count("scope of allow_project_rule") == 1
    assert "Command  make" in said and "permission." not in said


def test_every_key_used_for_interface_text_exists():
    used = {
        key for path in SOURCE.rglob("*.py")
        for key in re.findall(r"""\bt\(\s*["']([a-z_]+(?:\.\w+)+)["']""", path.read_text(encoding="utf-8"))
    }
    assert used - set(catalog.EN) == set()
    assert set(catalog.EN) - set(catalog.ZH) == set()


# --- the transcript


@pytest.mark.anyio
async def test_a_finished_tool_stays_closed_unless_it_changed_a_file():
    class Host(App):
        def compose(self):
            yield ToolBlock(ToolView(key="1", name="read", arguments={"file": "a.py"}))
            yield ToolBlock(ToolView(key="2", name="edit", arguments={"file": "b.py"}))

    app = Host()
    async with app.run_test() as pilot:
        read, edit = app.query(ToolBlock)
        read.apply(ToolView(key="1", name="read", status="done", result="contents of a.py"))
        done = ToolView(key="2", name="edit", status="done", display={"diff": "@@ -1 +1 @@\n-old\n+new\n"})
        edit.apply(ToolUpsert(done).tool)
        await pilot.pause()
        shown = _screen(app)
        assert "contents of a.py" not in shown
        assert "+new" in shown


# --- the message box


class _Service:
    def __init__(self) -> None:
        self.submitted: list[str] = []
        self.policy = {"interaction_mode": "agent", "permission_mode": "default"}
        self.stopped = 0
        self.idle = threading.Event()
        self.idle.set()

    def skills(self):
        return [{"id": "review", "description": "Review changes", "enabled": True}]

    def submit(self, value, _command_id="", **_kwargs):
        self.submitted.append(value)

    def summary(self):
        return {"model": "local/m", "execution": "idle", "session_id": "s", **self.policy}

    def view(self):
        return self.summary()

    def set_execution_policy(self, *, interaction_mode=None, permission_mode=None):
        self.policy.update({
            key: value for key, value in
            (("interaction_mode", interaction_mode), ("permission_mode", permission_mode)) if value
        })
        return dict(self.policy)

    def model_choices(self):
        return ("local/m", "local/n")

    def stop_current(self, _command_id=""):
        self.stopped += 1

    def history(self):
        return []

    def start(self):
        self.runner = SimpleNamespace(thread=None)

    def close(self, wait_timeout=None):
        pass


@pytest.fixture
def tui():
    service = _Service()
    session = SimpleNamespace(session_id="s", message_records=[], turns=[])
    rt = SimpleNamespace(renderer=TUIRenderer(), agent_idle=service.idle, session_state=session, resumed=False)
    files = [{"path": "src/calc.py"}, {"path": "app/[id].tsx"}]
    directory = SimpleNamespace(
        search_references=lambda query: [item for item in files if query in item["path"]],
    )
    return WrightTUI(rt, service=service, directory=directory), service


@pytest.mark.anyio
async def test_choosing_a_file_keeps_the_sentence(tui):
    app, service = tui
    async with app.run_test() as pilot:
        await pilot.press(*"see @calc")
        await pilot.pause()
        await pilot.press("tab", *"please", "enter")
        await pilot.pause()
        assert service.submitted == ["see @[src/calc.py] please"]


@pytest.mark.anyio
async def test_enter_in_the_command_menu_uses_the_highlighted_command(tui):
    app, service = tui
    async with app.run_test() as pilot:
        composer = app.query_one(MultilineComposer)
        await pilot.press(*"/perm")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert composer.text == "/permission "  # it needs an argument, typed right behind it
        await pilot.press(*"plan", "enter")
        await pilot.pause()
        assert service.policy["permission_mode"] == "plan"
        assert "only reads" in app.renderer.notices[-1]
        assert str(app.query_one("#composer-box").border_subtitle) == "local/m · Plan"
        assert app.query_one("#composer-box").has_class("plan")
        assert service.submitted == []


@pytest.mark.anyio
async def test_enter_right_after_the_last_key_runs_what_was_typed(tui):
    """Keys that arrive together, before the menu has followed them."""
    app, _service = tui
    async with app.run_test() as pilot:
        await pilot.press("slash")
        await pilot.pause()
        for key in (*"mode", "enter"):
            app.post_message(events.Key(key, key if len(key) == 1 else "\r"))
        await _until(pilot, lambda: not app.query_one(MultilineComposer).text)
        await _until(pilot, lambda: isinstance(app.screen, PickModal))
        assert app.renderer.notices == []  # /help stands first in the menu of "/"


@pytest.mark.anyio
@pytest.mark.parametrize("earlier", [0, 40])
async def test_a_long_answer_is_read_from_its_first_line(tui, earlier):
    app, _service = tui
    async with app.run_test(size=(100, 24)) as pilot:
        for number in range(earlier):
            app.renderer.on_system_notice(f"earlier {number}")
        await pilot.pause()
        await pilot.press(*"/help", "enter")
        transcript = app.query_one("#transcript")

        def first_line_on_top():
            block = app.query(SystemBlock).last()
            return "/ref PATH" in str(block.render()) and block.region.y - transcript.region.y == 2  # its margin and the padding

        await _until(pilot, first_line_on_top)
        for _ in range(5):
            await pilot.pause()
        assert first_line_on_top()  # and it stays there


@pytest.mark.anyio
@pytest.mark.parametrize("ends", ["starts", "/cancel 7", "/stop-all", "ctrl+shift+x"])
async def test_a_message_says_that_it_waits_until_it_starts_or_is_removed(tui, ends):
    app, service = tui
    queued = {}
    service.view = lambda: {**service.summary(), "execution": "running"}
    service.submit = lambda value, command_id="", **_: queued.update({command_id: {"command_id": command_id, "number": 7, "prompt": value}})
    service.queued_messages = lambda: list(queued.values())
    service.cancel_queued = lambda _id, target: queued.pop(target) and {"type": "command.accepted"}
    service.stop_all = lambda *_: queued.clear()
    async with app.run_test(size=(100, 40)) as pilot:
        await pilot.press(*"later", "enter")
        await _until(pilot, lambda: "waiting  ·  /cancel removes it" in _screen(app))
        if ends == "starts":
            queued.clear()
            app._refresh_status()
        elif ends.startswith("/"):
            await pilot.press(*ends, "enter")
        else:
            await pilot.press(ends)
        await _until(pilot, lambda: "waiting  ·" not in _screen(app))
        assert len(app.query(UserBlock)) == (1 if ends == "starts" else 0)


@pytest.mark.anyio
async def test_the_status_line_tells_how_a_goal_stands(tui):
    app, service = tui
    goal = {"status": "active", "code": "", "turns": 3, "judging": False}
    service.view = lambda: {**service.summary(), "goal": goal}
    async with app.run_test(size=(100, 30)) as pilot:
        await _until(pilot, lambda: "3 turns" in _screen(app))
        goal.update(status="blocked", code="blocked")
        app._refresh_status()
        await _until(pilot, lambda: "The goal needs you" in _screen(app))
        goal.update(status="done", code="met")
        app._refresh_status()
        await _until(pilot, lambda: "goal" not in _screen(app).lower())


@pytest.mark.anyio
async def test_an_empty_session_says_what_can_be_asked(tui):
    app, service = tui
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        assert "Say what you want done" in _screen(app)
        await pilot.click(app.query(WelcomeRow).first())
        composer = app.query_one(MultilineComposer)
        await _until(pilot, lambda: composer.text == "Explain what this project does and how to run it")  # still to be sent
        await pilot.press("enter")
        await _until(pilot, lambda: not app.query(Welcome))
        assert service.submitted == ["Explain what this project does and how to run it"]


@pytest.mark.anyio
async def test_a_row_of_the_first_page_runs_its_command(tui):
    app, _service = tui
    async with app.run_test(size=(100, 40)) as pilot:
        await pilot.pause()
        await pilot.click(app.query(WelcomeRow).last())
        await _until(pilot, lambda: "/permission" in "\n".join(map(str, app.renderer.notices)))


@pytest.mark.anyio
async def test_the_time_of_a_thought_stays_when_the_answer_starts(tui):
    app, _service = tui
    async with app.run_test(size=(100, 40)) as pilot:
        app.renderer.on_reasoning_delta("Hm, let me see")
        await _until(pilot, lambda: "Thinking…" in _screen(app) and "let me see" in _screen(app))
        app.renderer.on_content_delta("Done")
        await _until(pilot, lambda: "◆ Thought for 0s" in _screen(app))
        assert "let me see" not in _screen(app)


@pytest.mark.anyio
async def test_the_turn_can_be_stopped_with_the_mouse(tui):
    app, service = tui
    service.view = lambda: {**service.summary(), "execution": "running"}
    app.rt.agent_idle.clear()
    async with app.run_test(size=(100, 40)) as pilot:
        await _until(pilot, lambda: "[stop]" in _screen(app))
        await pilot.click("#stop")
        assert service.stopped == 1


@pytest.mark.anyio
async def test_a_mode_command_without_a_value_offers_the_choices(tui):
    app, service = tui
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press(*"/permission", "enter")
        await pilot.pause()
        assert isinstance(app.screen, PickModal)
        assert app.focused.id == "pick-1"  # the one in force
        await pilot.press("down", "enter")
        await pilot.pause()
        assert service.policy["permission_mode"] == "acceptEdits"
        assert "without asking" in app.renderer.notices[-1]


@pytest.mark.anyio
async def test_a_dialog_leaves_the_end_of_the_conversation_in_sight(tui):
    app, _service = tui
    async with app.run_test(size=(100, 30)) as pilot:
        for number in range(40):
            app._transcript().mount(SystemBlock(f"line {number}"))
        app.push_screen(PermissionModal(tool_name="write", subject="a.py", choices=CHOICES))
        await pilot.pause()
        await pilot.pause()
        assert "line 39" in _screen(app) and "a.py" not in _screen(app).split("line 39")[0]
        app.screen.dismiss("deny")
        await pilot.pause()
        assert app.query_one("#composer-wrap").styles.min_height is None


@pytest.mark.anyio
async def test_a_mistyped_command_is_not_sent_to_the_model(tui):
    app, service = tui
    async with app.run_test() as pilot:
        await pilot.press(*"/modle x", "enter")
        await pilot.pause()
        assert service.submitted == []
        assert "/modle" in app.renderer.notices[-1]
        assert app.query_one(MultilineComposer).text == "/modle x"


@pytest.mark.anyio
async def test_model_without_a_name_opens_the_list(tui):
    app, _service = tui
    async with app.run_test() as pilot:
        await pilot.press(*"/model", "enter")
        await pilot.pause()
        assert isinstance(app.screen, ModelModal)
        assert "local/n" in _screen(app)


@pytest.mark.anyio
async def test_up_and_down_bring_back_earlier_messages_and_the_draft(tui):
    app, _service = tui
    async with app.run_test() as pilot:
        composer = app.query_one(MultilineComposer)
        for text in ("one", "two"):
            await pilot.press(*text, "enter")
        await pilot.press(*"dr", "up")
        assert composer.text == "two"
        await pilot.press("up", "up")
        assert composer.text == "one"
        await pilot.press("down", "down")
        assert composer.text == "dr"


@pytest.mark.anyio
async def test_ctrl_c_clears_then_stops_and_only_twice_quits(tui):
    app, service = tui
    async with app.run_test() as pilot:
        composer = app.query_one(MultilineComposer)
        await pilot.press(*"draft", "ctrl+c")
        assert composer.text == "" and app.is_running
        await pilot.press("up")
        assert composer.text == "draft"  # cleared text can be brought back
        composer.clear()
        app._quit_until = 0
        service.idle.clear()
        await pilot.press("ctrl+c")
        assert service.stopped == 1 and app.is_running
        await pilot.press("ctrl+c")
        await pilot.pause()
        assert app._exit


@pytest.mark.anyio
async def test_escape_stops_the_turn_and_keeps_the_draft(tui):
    app, service = tui
    async with app.run_test() as pilot:
        service.idle.clear()
        await pilot.press(*"draft", "escape")
        await pilot.pause()
        assert service.stopped == 1
        assert app.query_one(MultilineComposer).text == "draft"


@pytest.mark.anyio
async def test_escape_twice_clears_the_message_and_then_goes_back(tui, monkeypatch):
    app, service = tui
    opened = []

    async def rewind(action):
        opened.append(action.name)

    monkeypatch.setattr(app, "_rewind", rewind)
    async with app.run_test() as pilot:
        composer = app.query_one(MultilineComposer)
        await pilot.press(*"draft", "escape")
        await pilot.pause()
        assert composer.text == "draft"
        await pilot.press("escape")
        await pilot.pause()
        assert composer.text == "" and opened == []
        await pilot.press("escape", "escape")
        await pilot.pause()
        assert opened == ["rewind"]
        assert service.stopped == 0


@pytest.mark.anyio
async def test_escape_closes_the_command_menu_without_stopping(tui):
    app, service = tui
    async with app.run_test() as pilot:
        service.idle.clear()
        await pilot.press(*"/perm")
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        assert service.stopped == 0


@pytest.mark.anyio
async def test_shift_tab_steps_through_the_modes(tui):
    app, service = tui
    async with app.run_test() as pilot:
        seen = []
        for _ in range(3):
            await pilot.press("shift+tab")
            await pilot.pause()
            seen.append((service.policy["interaction_mode"], service.policy["permission_mode"]))
            assert not app._notifications  # it would cover the message box
        assert seen == [("agent", "acceptEdits"), ("plan", "acceptEdits"), ("agent", "default")]
        assert "Permission mode: Ask (default)" in str(app.query_one("#composer-hint").render())
        app._show_keys_hint()
        assert "/help" in str(app.query_one("#composer-hint").render())


@pytest.mark.parametrize(("interaction", "permission", "working", "change"), [
    ("agent", "bypass", False, {"interaction_mode": "plan"}),
    ("plan", "bypass", False, {"interaction_mode": "agent", "permission_mode": "bypass"}),
    ("agent", "plan", False, {"interaction_mode": "agent", "permission_mode": "default"}),
    ("ask", "default", False, {"interaction_mode": "agent", "permission_mode": "default"}),
    ("agent", "acceptEdits", True, {"permission_mode": "default"}),
    ("agent", "auto", True, None),
    ("plan", "default", True, None),
])
def test_the_next_mode(interaction, permission, working, change):
    assert next_mode(interaction, permission, working=working) == change


def test_a_command_typed_in_full_is_selected_before_a_longer_one():
    completion = SlashCompletion()
    completion.update("/")
    completion.move(5)
    completion.update("/stop")
    assert completion.accept("/stop") == ("/stop", True)
    completion.move(1)
    assert completion.accept("/stop") == ("/stop-all", True)


def test_a_path_at_the_start_of_a_message_is_not_a_command(tmp_path):
    assert unknown_command("/usr/bin/python fails", ()) == ""
    assert unknown_command("/review now", ("/review",)) == ""
    assert unknown_command("/permission plan", ()) == ""
    assert unknown_command("/nope", ()) == "/nope"


@pytest.mark.parametrize("line", ["/permission", "/mode"])
def test_a_mode_without_a_value_is_shown(line):
    service = _Service()
    action = interpret_control(line)
    assert action is not None
    text = control_text(action, apply_control(service, action), service.summary())
    assert "Change it with" in text


# --- the plain console


def _console_input(service, monkeypatch, *lines):
    notices: list[str] = []
    renderer = SimpleNamespace(
        on_system_notice=notices.append, show_stopping=lambda: None,
        show_submitted_input=lambda *_args, **_kwargs: None,
    )
    pending = iter(lines)

    def read(*_args, **_kwargs):
        line = next(pending)
        if isinstance(line, type):
            raise line
        return line

    monkeypatch.setattr("wright.interfaces.cli.input.prompt", read)
    return CliInputController(service=service, agent_idle=service.idle, renderer=renderer), notices


def test_ctrl_c_during_a_run_stops_the_run_and_not_the_console(monkeypatch):
    service = _Service()
    service.idle.clear()
    controller, _notices = _console_input(service, monkeypatch, *[KeyboardInterrupt] * 3)
    assert controller.read_main_input(queueing=True) == ""
    assert service.stopped == 1
    service.idle.set()
    assert controller.read_main_input(queueing=True) == ""  # the run ended a moment earlier
    assert service.stopped == 1
    assert controller.read_main_input() is None


def test_console_controls_answer(monkeypatch):
    service = _Service()
    controller, notices = _console_input(service, monkeypatch)
    for line, expected in (("/model", "local/n"), ("/permission plan", "only reads"), ("/help", "/model"), ("/modle", "/modle")):
        assert controller._dispatch_control(line) is True
        assert expected in notices[-1]
    assert controller._dispatch_control("explain /modle") is False


@pytest.mark.parametrize("locale", ["en", "zh-CN"])
def test_an_approval_says_each_thing_once_and_nothing_internal(locale):
    set_locale(locale)
    command = "gh pr view 3"
    rows = dict(request_rows({
        "subject": command, "command": command, "cwd": "/project", "targets": [command], "operation": "shell",
        "principal": "31e20c3a70db", "risk_flags": ["executes_shell", "package_manager"], "shell_note": "note",
        "execution_mode": "host", "reason_code": "permission.outside_sandbox", "reason": "Outside",
        "grant_summary": f"This invocation only: {command}", "summary_code": "permission.scope.invocation_only",
        "summary_params": {"targets": command},
    }))
    assert rows == {
        t("permission.command"): command, t("permission.directory"): "/project",
        t("permission.reason"): t("permission.outside_sandbox"), t("permission.risk"): t("terminal.risk.package_manager"),
    }
    plain = dict(request_rows({"subject": "a.py", "cwd": "/project", "reason_code": "permission.needs_approval", "reason": "x"}))
    assert t("permission.reason") not in plain


def test_the_reason_stands_above_a_script_that_fills_the_window():
    def reason_first(command, **options):
        asked = {"subject": "x", "reason_code": "permission.outside_sandbox", "reason": "x", "command": command}
        names = [name for name, _ in request_rows(asked, **options)]
        return names.index(t("permission.reason")) < names.index(t("permission.command"))

    script = "python3 - <<'PY'\n" + "pass\n" * 20 + "PY"
    assert reason_first(script, from_top=True)
    assert not reason_first(script)  # printed, the end is what stays in sight
    assert not reason_first("ls", from_top=True)
