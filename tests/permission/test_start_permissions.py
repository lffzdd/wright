"""``--permission-mode``, ``--allow``, ``--deny`` and ``--add-dir`` in sessions that stay open."""

from __future__ import annotations

import sys
import threading
from uuid import uuid4

import pytest

from tests.model_helpers import use_local_provider
from tests.responses import response
from wright.application.composition import runtime as assembly
from wright.application.session.controls import apply_control, interpret_control
from wright.application.session.directory import SessionDirectory, SessionDirectoryError
from wright.application.session_runtime.errors import SessionServiceError
from wright.core.true_paths import resolved
from wright.domain.model.settings import SETTING_SPECS
from wright.interfaces.cli.args import parse_cli_args
from wright.interfaces.i18n import error_text, set_locale
from wright.interfaces.interaction import InteractionHub
from wright.interfaces.start_permissions import start_permissions

_ENDS = {"turn.completed", "turn.failed", "turn.cancelled"}


class Model:
    model = "m"
    transport_name = "chat"
    context_limit = 128_000
    fast_client = None

    def __init__(self) -> None:
        self.replies: list = []
        self.system = ""

    def __call__(self, messages, **kwargs):
        if kwargs.get("response_format") == {"type": "json_object"}:
            yield response(content='{"declined":[],"facts":[]}')
            return
        self.system = messages[0]["content"]
        yield self.replies.pop(0) if self.replies else response(content="done")


@pytest.fixture
def start(tmp_path, monkeypatch):
    """Open Wright's sessions with a command line; the project and the model are attributes."""
    for spec in SETTING_SPECS:
        for name in spec.env:
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("WRIGHT_AUTO_TITLE", "0")
    use_local_provider(monkeypatch, models=("m",))
    set_locale("en")
    model = Model()
    monkeypatch.setattr(assembly, "_create_llm_clients", lambda *_args, **_kwargs: (model, model))
    project = tmp_path / "project"
    project.mkdir()
    opened = []

    def run(*argv: str) -> SessionDirectory:
        monkeypatch.setattr(sys, "argv", ["wright", "--workspace", str(project), "--model", "local/m", *argv])
        args = parse_cli_args()
        args.start_permissions = start_permissions(args)
        opened.append(SessionDirectory(project, base_args=args))
        return opened[-1]

    run.project, run.model = project, model
    yield run
    for directory in opened:
        directory.shutdown()


def _open(directory, **options):
    return directory.open(environment="local", interaction_broker=InteractionHub(), **options)


def _mode(session) -> str:
    return session.service.summary()["permission_mode"]


def _call(start, session, name, **arguments) -> None:
    start.model.replies = [response(calls=[{"name": name, "arguments": arguments}]), response(content="done")]
    ended = threading.Event()
    listener = session.publisher.add_listener(lambda event: ended.set() if event.type in _ENDS else None)
    session.service.submit("go", uuid4().hex)
    assert ended.wait(10) and session.runtime.agent_idle.wait(10)
    session.publisher.remove_listener(listener)


def test_the_mode_is_the_sessions_own_and_can_be_changed(start):
    directory = start("--permission-mode", "acceptEdits")
    assert directory.project()["default_permission_mode"] == "acceptEdits"
    session = _open(directory)
    assert _mode(session) == "acceptEdits"
    session.service.set_execution_policy(permission_mode="default")
    assert _mode(session) == "default"


def test_only_the_session_named_on_the_command_line_changes_its_saved_mode(start):
    before = start()
    ids = []
    for _ in range(2):
        session = _open(before)
        session.service.set_execution_policy(permission_mode="default")
        _call(start, session, "ls", path=".")
        ids.append(session.session_id)
    before.shutdown()

    named = start("--permission-mode", "acceptEdits", "--resume", ids[0])
    assert _mode(_open(named, resume=ids[0])) == "acceptEdits"
    assert _mode(_open(named, resume=ids[1])) == "default"
    named.shutdown()
    # Nobody named one here: opening an old session from the list keeps what was chosen for it.
    assert _mode(_open(start("--permission-mode", "bypass"), resume=ids[1])) == "default"


def test_an_added_folder_is_used_like_the_project_until_wright_exits(start, tmp_path):
    other = tmp_path / "library"
    other.mkdir()
    directory = start("--permission-mode", "acceptEdits", "--add-dir", str(other))
    session = _open(directory)
    _call(start, session, "write", file=str(other / "a.txt"), content="hi\n")
    assert (other / "a.txt").read_text() == "hi\n"
    assert f"Also open to you: {resolved(other)} (read and write" in start.model.system
    [row] = session.service.opened_paths()
    assert (row["path"], row["write"], row["lifetime"]) == (str(resolved(other)), True, "run")
    with pytest.raises(SessionServiceError) as caught:
        apply_control(session.service, interpret_control(f"/allow remove {other}"))
    assert "--add-dir" in error_text(caught.value)

    saved = session.session_id
    directory.shutdown()
    assert _open(start(), resume=saved).service.opened_paths() == []


def test_rules_hold_in_every_session_and_are_not_saved(start):
    directory = start("--allow", "write", "--deny", "read")
    (start.project / "a.txt").write_text("secret\n")
    for name in ("b.txt", "c.txt"):
        session = _open(directory)
        session.service.set_execution_policy(permission_mode="default")
        _call(start, session, "write", file=name, content="hi\n")
        assert (start.project / name).exists()
        _call(start, session, "read", file="a.txt")
        assert "secret" not in str(session.runtime.session_state.message_records)
        assert session.runtime.session_state.authorization.rules == ()


def test_a_session_that_runs_elsewhere_keeps_its_own_settings(start, monkeypatch):
    running = start()
    session = _open(running)
    _call(start, session, "ls", path=".")
    options = ("--permission-mode", "bypass", "--resume", session.session_id)
    with pytest.raises(SessionDirectoryError) as caught:
        _open(start(*options), resume=session.session_id)
    assert "--permission-mode" in error_text(caught.value) and "--fork-session" in error_text(caught.value)
    copy = _open(start(*options, "--fork-session", "--ui", "cli"), resume=session.session_id, fork=True)
    assert _mode(copy) == "bypass" and _mode(session) != "bypass"


def test_a_folder_that_does_not_exist_stops_the_start(start, tmp_path):
    with pytest.raises(SystemExit) as caught:
        start("--add-dir", str(tmp_path / "typo"))
    assert "typo" in str(caught.value)


def test_a_background_host_takes_none_of_these(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["wright", "--ui", "headless", "--allow", "write"])
    with pytest.raises(SystemExit) as caught:
        parse_cli_args()
    assert caught.value.code == 2
