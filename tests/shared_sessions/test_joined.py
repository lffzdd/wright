"""What happens to a joined session when the connection, or the session itself, goes away.

Two session directories stand for two processes here: they meet only through
the lock files and the socket. ``test_processes.py`` has the real ones.
"""

from __future__ import annotations

import argparse
import threading
import time

import pytest

from tests.test_session_switching import Model
from tests.test_session_switching import model as model_fixture
from wright.application.session import sharing
from wright.application.session.attached import Link
from wright.application.session.directory import SessionDirectory, SessionDirectoryError
from wright.application.session_runtime.errors import SessionServiceError
from wright.common.errors import error_display
from wright.domain.gateway.session_links import LinkError, SessionOwner
from wright.interfaces.interaction import InteractionHub
from wright.interfaces.session_operations import session_operations

model = model_fixture


def until(condition, what: str = "it") -> None:
    deadline = time.monotonic() + 15
    while not condition():
        assert time.monotonic() < deadline, f"{what} did not happen"
        time.sleep(0.01)


@pytest.fixture
def processes(model, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    made: list[SessionDirectory] = []

    def make(**options) -> SessionDirectory:
        directory = SessionDirectory(root, base_args=argparse.Namespace(), operations=session_operations, **options)
        made.append(directory)
        return directory

    yield make
    model.release.set()
    for directory in reversed(made):
        directory.shutdown()


@pytest.fixture
def pair(processes):
    """The owner's session, after one turn, and the same one joined from elsewhere."""
    owner, guest = processes(), processes()
    opened = owner.open(environment="local", interaction_broker=InteractionHub())
    say(opened, "hello")
    joined = guest.open(resume=opened.session_id, interaction_broker=InteractionHub())
    assert joined.attached and not opened.attached
    return owner, opened, guest, joined


def say(opened, text: str) -> str:
    accepted = opened.service.submit(text)
    command = accepted["payload"]["command_id"]
    until(lambda: opened.service.command_status(command)["status"] == "completed", f"the turn {text!r}")
    return command


def seen(opened) -> list:
    events: list = []
    opened.publisher.add_listener(events.append)
    return events


def codes(events: list) -> list[str]:
    return [event.payload.get("code") for event in events if event.type == "system.notice"]


def test_a_lost_connection_is_made_again_and_nothing_is_shown_twice(pair, model: Model):
    _owner, opened, guest, joined = pair
    here, there = seen(joined), seen(opened)
    joined.service.submit("slow", "the-command")
    until(lambda: any(event.type == "content.delta" for event in here))
    broken = joined._link
    broken.channel.close()
    until(lambda: joined._link not in (None, broken), "a new connection")
    assert guest.runs_elsewhere(joined.session_id)
    # Sent again after the connection was lost, it is still one message.
    joined.service.submit("slow", "the-command")
    model.release.set()
    until(lambda: any(event.type == "turn.completed" for event in here))
    assert "notice.session_continues_here" not in codes(here)
    assert sum(event.type == "turn.started" for event in there) == 1
    numbers = [event.seq for event in here]
    assert numbers == sorted(set(numbers))
    until(lambda: joined.service.view()["execution"] == "idle")


def test_an_answer_does_not_bring_back_an_older_state(pair, model: Model, monkeypatch):
    """The state after a stop says "cancelling". Read late, it must not hide that the turn has ended since."""
    _owner, _opened, _guest, joined = pair
    here = seen(joined)
    joined.service.submit("slow")
    until(lambda: any(event.type == "content.delta" for event in here))
    call = Link.call

    def slow_reader(link, target, name, args, kwargs):
        answer = call(link, target, name, args, kwargs)
        if name == "stop_current":
            model.release.set()
            until(lambda: joined.view()["execution"] == "idle", "the end of the turn")
        return answer

    monkeypatch.setattr(Link, "call", slow_reader)
    joined.service.stop_current("the-stop")
    assert joined.view()["execution"] == "idle"
    until(joined.agent_idle.is_set)


def test_a_guest_that_does_not_keep_up_is_disconnected_and_nobody_waits_for_it(monkeypatch):
    monkeypatch.setattr(sharing, "_BACKLOG", 3)

    class Stuck:
        closed = False

        def close(self) -> None:
            self.closed = True

    channel = Stuck()
    connection = sharing._Connection(channel, sharing._Shared(None, None, "t"), sharing.SessionOperations)
    for number in range(3):
        connection._send({"event": number})
    assert not channel.closed
    connection._send({"event": 3})
    assert channel.closed


@pytest.mark.parametrize(("end", "code"), [("archive", "notice.session_archived"), ("delete", "notice.session_deleted")])
def test_a_session_archived_or_deleted_elsewhere_is_not_continued(pair, end, code):
    owner, opened, guest, joined = pair
    here = seen(joined)
    getattr(owner, end)(opened.session_id)
    until(lambda: joined.service.closed, "the end here")
    assert codes(here) == [code]
    assert not guest.runs_elsewhere(joined.session_id) and joined.local is None
    with pytest.raises(SessionServiceError):
        joined.service.submit("hello")


def test_a_guest_cannot_archive_or_delete_what_runs_elsewhere(pair):
    _owner, opened, guest, _joined = pair
    for change in (guest.archive, guest.delete):
        with pytest.raises(SessionDirectoryError) as caught:
            change(opened.session_id)
        assert error_display(caught.value)[0].startswith("error.session_")
    assert opened.service.runner.state == "running"


def test_a_rewind_in_one_window_reloads_the_other(pair):
    _owner, opened, _guest, joined = pair
    say(opened, "earlier")
    reloaded = threading.Event()
    joined.publisher.add_listener(lambda _event: None, reload=reloaded.set)
    message = next(
        item["message_id"] for item in opened.service.history() if "earlier" in str(item) and item.get("message_id")
    )
    # The turn is over a moment before the session is idle, and only an idle one can be rewound.
    until(opened.service.is_finished, "the idle session")
    joined.service.rewind(message, "the-rewind", "queued")
    assert reloaded.wait(10)
    until(lambda: "answer to queued" in str(opened.service.history()))
    until(lambda: joined.service.history() == opened.service.history())
    assert "answer to earlier" not in str(joined.service.history())


def test_the_owner_that_leaves_in_a_turn_hands_over_what_was_written(pair, model):
    """Wright going away is an interruption, not somebody's decision to stop."""
    owner, opened, guest, joined = pair
    here = seen(joined)
    running = joined.service.submit("slow")["payload"]["command_id"]
    waiting = joined.service.submit("queued")["payload"]["command_id"]
    until(lambda: any(event.type == "content.delta" for event in here))
    leaving = threading.Thread(target=owner.shutdown)
    leaving.start()
    assert opened.runtime.cancellation_event.wait(10)
    model.release.set()  # the stream moves on and notices the stop
    leaving.join(15)
    until(lambda: not joined.attached, "the move")
    until(lambda: joined.service.command_status(waiting)["status"] == "completed", "the queued message")

    kinds = [event.type for event in here]
    assert "turn.cancelled" not in kinds and kinds.count("turn.failed") == 1
    failed = next(event for event in here if event.type == "turn.failed")
    assert failed.payload["code"] == "error.session_owner_stopped"
    assert joined.service.command_status(running)["status"] in {"failed", "unknown"}
    state = joined.runtime.session_state
    assert [run.status for run in state.runs.values()] == ["completed", "interrupted", "completed"]
    assert [(item["status"], item["assistant"]) for item in joined.service.history()] == [
        ("completed", "answer to hello"), ("interrupted", "half of"), ("completed", "answer to queued"),
    ]
    assert not guest.runs_elsewhere(joined.session_id)


def test_one_of_two_guests_continues_and_the_other_follows_it(pair, processes):
    owner, opened, _guest, joined = pair
    third = processes().open(resume=opened.session_id, interaction_broker=InteractionHub())
    assert third.attached
    owner.shutdown()
    until(lambda: joined.attached != third.attached, "one owner")
    new_owner, follower = (joined, third) if third.attached else (third, joined)
    until(lambda: follower.service.view()["execution"] == "idle", "the connection to the new owner")
    say(follower, "earlier")
    assert "answer to earlier" in str(new_owner.runtime.session_state.turns[-1].parsed)


def test_a_session_whose_owner_takes_no_guests_says_so(processes, pair):
    owner, opened, guest, _joined = pair
    session = opened.session_id
    guest.close(session)
    owner.close(session)
    claim = guest.links.claim(session)
    claim.publish(SessionOwner(
        session_id=session, pid=4321, interface="headless", execution_root="/w", address="", token="",
        version="1", started_at="",
    ))
    with pytest.raises(SessionDirectoryError) as caught:
        guest.open(resume=session)
    code, params = error_display(caught.value)
    assert code == "error.session_not_shared" and params["pid"] == "4321"
    claim.release()


def test_a_closed_connection_answers_every_waiting_call():
    class Silent:
        def send(self, _message) -> None:
            pass

        def close(self) -> None:
            pass

    from wright.application.session.attached import Link

    link = Link(Silent(), None, {})
    failures: list[Exception] = []

    def call() -> None:
        try:
            link.call("service", "summary", (), {})
        except LinkError as exc:
            failures.append(exc)

    threads = [threading.Thread(target=call) for _ in range(3)]
    for thread in threads:
        thread.start()
    until(lambda: len(link._waiting or {}) == 3)
    link.end()
    for thread in threads:
        thread.join(5)
    assert len(failures) == 3
    call()
    assert len(failures) == 4
