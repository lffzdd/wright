"""``/cancel`` in the terminals: list the waiting messages and remove one by its number."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from tests.test_session_service import _runtime
from wright.application.session.controls import apply_control, interpret_control
from wright.application.session.service import SessionService
from wright.interfaces.cli.input import CliInputController
from wright.interfaces.cli.screen import Screen
from wright.interfaces.commands import control_text
from wright.interfaces.i18n import set_locale
from wright.interfaces.tui.app import WrightTUI
from wright.interfaces.tui.renderer import TUIRenderer


@pytest.fixture
def busy():
    """A session whose first message runs until ``next_turn`` lets it end."""
    set_locale("en")
    seen: list[str] = []
    entered, leave = threading.Semaphore(0), threading.Semaphore(0)

    def consume(_runtime, event_type, payload):
        if event_type != "USER_INPUT":
            return event_type == "EXIT"
        seen.append(payload["prompt"])
        entered.release()
        leave.acquire(timeout=5)
        return False

    service = SessionService(_runtime(), event_processor=consume, shutdown=lambda _runtime: None)
    service.start()
    service.submit("first")
    assert entered.acquire(timeout=2)

    def next_turn():
        leave.release()
        assert entered.acquire(timeout=2)

    yield SimpleNamespace(service=service, seen=seen, next_turn=next_turn)
    for _ in range(20):
        leave.release()
    service.close(wait_timeout=2)


def _say(service, line):
    action = interpret_control(line)
    return control_text(action, apply_control(service, action), {})


def _waiting(service):
    return [item["prompt"] for item in service.queued_messages()]


def test_the_list_shows_a_number_and_the_start_of_each_message(busy):
    assert _say(busy.service, "/cancel") == "No messages are waiting."
    busy.service.submit("run the tests\nand then " + "explain " * 20)
    busy.service.submit("commit it")
    lines = _say(busy.service, "/cancel").splitlines()
    assert lines[0] == "Waiting messages:" and "/cancel NUMBER" in lines[-1]
    assert lines[1].startswith("  2  run the tests and then explain") and lines[1].endswith("…") and len(lines[1]) < 70
    assert lines[2] == "  3  commit it"


def test_a_number_removes_that_message_only(busy):
    for prompt in ("second", "third", "fourth"):
        busy.service.submit(prompt)
    assert _say(busy.service, "/cancel 3") == "Removed from the queue: 3  third"
    assert _waiting(busy.service) == ["second", "fourth"]
    assert _say(busy.service, "/cancel #4") == "Removed from the queue: 4  fourth"


def test_a_number_never_moves_to_another_message(busy):
    for prompt in ("second", "third"):
        busy.service.submit(prompt)
    busy.next_turn()  # "second" was number 2 and is running now
    busy.service.submit("later")
    said = _say(busy.service, "/cancel 2")
    assert "No waiting message has number 2, so nothing was removed" in said
    assert "  3  third" in said and "  4  later" in said
    assert _waiting(busy.service) == ["third", "later"]


def test_an_empty_queue_does_not_start_the_numbers_again(busy):
    busy.service.submit("second")
    busy.next_turn()
    busy.service.submit("third")
    assert "nothing was removed" in _say(busy.service, "/cancel 2")
    assert _waiting(busy.service) == ["third"]


def test_a_message_that_starts_while_it_is_being_removed_is_reported_as_gone(busy, monkeypatch):
    busy.service.submit("second")
    listed = busy.service.queued_messages()
    busy.next_turn()
    answers = iter([listed])
    current = busy.service.queued_messages
    monkeypatch.setattr(busy.service, "queued_messages", lambda: next(answers, None) or current())
    assert "nothing was removed" in _say(busy.service, "/cancel 2")


@pytest.mark.parametrize("wanted", ["0", "9", "second", "-1", "two words"])
def test_anything_else_cancels_nothing(busy, wanted):
    busy.service.submit("second")
    assert "nothing was removed" in _say(busy.service, f"/cancel {wanted}")
    assert _waiting(busy.service) == ["second"]


def test_a_cancelled_message_is_not_run(busy):
    for prompt in ("second", "third"):
        busy.service.submit(prompt)
    _say(busy.service, "/cancel 2")
    assert "nothing was removed" in _say(busy.service, "/cancel 2")
    busy.next_turn()
    assert busy.seen == ["first", "third"]


def test_the_console_answers_in_the_interface_language(busy):
    set_locale("zh-CN")
    notices: list[str] = []
    controller = CliInputController(
        service=busy.service, agent_idle=busy.service.runtime.agent_idle,
        renderer=SimpleNamespace(on_system_notice=notices.append),
    )
    busy.service.submit("第二条")
    assert controller._dispatch_control("/cancel") and "  2  第二条" in notices[-1]
    assert controller._dispatch_control("/cancel 2") and notices[-1] == "已从队列移除：2  第二条"
    assert _waiting(busy.service) == []


def test_the_console_does_not_call_a_control_queued(busy):
    shown: list[tuple[str, bool]] = []
    controller = CliInputController(
        service=busy.service, agent_idle=threading.Event(),
        renderer=SimpleNamespace(
            show_submitted_input=lambda text, queued: shown.append((text, queued)), screen=Screen(),
        ),
    )
    for line in ("/cancel 2", "a message"):
        controller._prompt_session = SimpleNamespace(prompt=lambda *_args, line=line, **_kwargs: line)
        controller.read_main_input(queueing=True)
    assert shown == [("/cancel 2", False), ("a message", True)]


@pytest.mark.anyio
async def test_the_tui_lists_and_removes(busy, monkeypatch):
    service = busy.service
    monkeypatch.setattr(service, "skills", list)
    monkeypatch.setattr(service, "start", lambda: None)
    summary = {"model": "m", "execution": "running", "session_id": "session"}
    monkeypatch.setattr(service, "summary", lambda: summary)
    monkeypatch.setattr(service, "view", lambda: summary)
    session = SimpleNamespace(session_id="session", message_records=[], turns=[])
    rt = SimpleNamespace(
        renderer=TUIRenderer(), agent_idle=service.runtime.agent_idle, session_state=session, resumed=False,
    )
    service.submit("second")
    app = WrightTUI(rt, service=service, directory=SimpleNamespace(search_references=lambda _query: []))
    async with app.run_test() as pilot:
        await pilot.press(*"/cancel", "enter")
        await pilot.pause()
        assert "  2  second" in app.renderer.notices[-1]
        await pilot.press(*"/cancel 2", "enter")
        await pilot.pause()
        assert app.renderer.notices[-1] == "Removed from the queue: 2  second"
    assert _waiting(service) == []
