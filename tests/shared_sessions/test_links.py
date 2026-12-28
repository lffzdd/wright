"""Ownership records, the connection between processes and the queue of a directory."""

from __future__ import annotations

import json
import os
import stat
import sys
import threading
import time
from pathlib import Path

import pytest

from wright.application.session.wire import (
    SERVICE_OPERATIONS,
    pack,
    pack_error,
    unpack,
    unpack_error,
)
from wright.common.errors import coded, error_display
from wright.core.file_lock import FileLock
from wright.domain.gateway.session_links import (
    LinkError,
    SessionOwnedError,
    SessionOwner,
)
from wright.domain.model.workspace.worktree import WorktreeError
from wright.infrastructure.ipc import windows
from wright.infrastructure.ipc.frames import MAX_FRAME_BYTES, encode
from wright.infrastructure.ipc.links import FileSessionLinks
from wright.infrastructure.persistence import directory_turns
from wright.infrastructure.persistence.directory_turns import FileDirectoryTurns
from wright.interfaces.i18n import queue_text, set_locale


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


@pytest.fixture
def links(home, tmp_path):
    return FileSessionLinks(tmp_path / "project")


def owner_of(session_id: str, **fields) -> SessionOwner:
    values = {"pid": os.getpid(), "interface": "cli", "execution_root": "/w", "address": "", "token": "secret", **fields}
    return SessionOwner(session_id=session_id, version="1", started_at="now", **values)


# --- who has a session


def test_a_session_has_one_owner_until_it_is_released(links):
    claim = links.claim("one")
    claim.publish(owner_of("one"))
    with pytest.raises(SessionOwnedError):
        links.claim("one")
    assert links.owner("one").interface == "cli"
    assert [item.session_id for item in links.owners()] == ["one"]
    links.claim("two").release()

    claim.release()
    claim.release()  # harmless
    assert links.owner("one") is None and links.owners() == []
    links.claim("one").release()


def test_the_record_of_a_crashed_owner_counts_for_nothing(links):
    claim = links.claim("one")
    links.write(owner_of("one", pid=2**22 + 1))
    claim._lock.release()  # what the system does when a process dies
    assert links.owner("one") is None
    assert not (links.directory / "one.json").exists()


@pytest.fixture
def being_read(monkeypatch):
    """Windows refuses to change a file that another process has open; say for how many attempts it does."""

    def for_attempts(count: int) -> None:
        left = {"unlink": count, "replace": count}

        def refusing(name, change):
            def call(*args, **kwargs):
                if str(args[-1] if name == "replace" else args[0]).endswith(".json") and left[name] > 0:
                    left[name] -= 1
                    error = PermissionError(13, "used by another process")
                    error.winerror = 32
                    raise error
                return change(*args, **kwargs)
            return call

        monkeypatch.setattr(Path, "unlink", refusing("unlink", Path.unlink))
        monkeypatch.setattr(os, "replace", refusing("replace", os.replace))

    return for_attempts


def test_a_session_can_be_taken_over_while_a_guest_reads_its_record(links, being_read):
    links.claim("s1")._lock.release()  # its owner crashed
    links.write(owner_of("s1"))
    being_read(3)
    claim = links.claim("s1")
    claim.publish(owner_of("s1", interface="web"))
    assert links.owner("s1").interface == "web"
    claim.release()
    assert links.owner("s1") is None


def test_a_record_that_stays_open_does_not_keep_the_session_closed(links, being_read, monkeypatch):
    monkeypatch.setattr("wright.core.open_files._PATIENCE", 0.05)
    links.claim("s1")._lock.release()
    links.write(owner_of("s1"))
    being_read(10_000)
    links.claim("s1").release()


@pytest.mark.parametrize("name", ["", ".", "..", "../other", "a/b", "a\\b"])
def test_a_session_id_cannot_leave_the_directory(links, name):
    with pytest.raises(LinkError):
        links.claim(name)


def test_an_unreadable_record_does_not_open_the_session(links):
    claim = links.claim("one")
    (links.directory / "one.json").write_text('{"half a rec')
    assert links.owner("one") is None
    with pytest.raises(SessionOwnedError):
        links.claim("one")
    claim.release()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_the_record_with_the_token_is_private(links):
    claim = links.claim("one")
    claim.publish(owner_of("one"))
    assert stat.S_IMODE((links.directory / "one.json").stat().st_mode) == 0o600
    assert stat.S_IMODE(links.directory.stat().st_mode) == 0o700
    claim.release()


# --- the connection


def serve(links, received: list) -> object:
    listener = links.listen()
    threading.Thread(target=listener.serve, args=(received.append,), daemon=True).start()
    return listener


def test_messages_pass_in_both_directions(links):
    """Over what this system really uses: a Unix socket, or a named pipe on Windows."""
    served: list = []
    listener = serve(links, served)
    channel = links.connect(owner_of("one", address=listener.address), timeout=5)
    big = "é" * 3_000_000
    sender = threading.Thread(target=channel.send, args=({"text": big},))
    sender.start()
    deadline = time.monotonic() + 5
    while not served and time.monotonic() < deadline:
        time.sleep(0.01)
    assert served[0].receive(timeout=20)["text"] == big
    sender.join()
    served[0].send({"back": 1})
    assert channel.receive(timeout=5) == {"back": 1}
    served[0].close()
    with pytest.raises(LinkError):
        channel.receive(timeout=5)
    listener.close()
    if sys.platform != "win32":
        assert not Path(listener.address).exists()
    # A pipe may still take the connection for a moment, but nobody serves it any more.
    with pytest.raises(LinkError):
        links.connect(owner_of("one", address=listener.address), timeout=1).receive(timeout=5)
    assert len(served) == 1


@pytest.mark.skipif(sys.platform == "win32", reason="Unix sockets")
class TestUnixSockets:
    def test_another_user_is_refused_on_either_side(self, links, monkeypatch):
        from wright.infrastructure.ipc import unix

        served: list = []
        listener = serve(links, served)
        monkeypatch.setattr(unix, "peer_uid", lambda _connection: os.getuid() + 1)
        with pytest.raises(LinkError, match="different user"):
            links.connect(owner_of("one", address=listener.address), timeout=5)
        caller = threading.current_thread()  # which sees its own user; the server does not
        monkeypatch.setattr(
            unix, "peer_uid", lambda _connection: os.getuid() + (threading.current_thread() is not caller),
        )
        channel = links.connect(owner_of("one", address=listener.address), timeout=5)
        with pytest.raises(LinkError):
            channel.receive(timeout=5)
        assert served == []
        listener.close()

    def test_the_kernel_names_the_user_of_the_other_end(self):
        import socket

        from wright.infrastructure.ipc.unix import peer_uid

        ends = socket.socketpair()
        assert [peer_uid(end) for end in ends] == [os.getuid()] * 2
        for end in ends:
            end.close()

    def test_sockets_of_killed_processes_go_and_others_stay(self, tmp_path):
        import socket

        from wright.infrastructure.ipc.unix import socket_directory

        directory = socket_directory()
        kept = FileSessionLinks(tmp_path).listen()

        def left_behind(name: str) -> Path:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as made:
                made.bind(str(directory / name))
            return directory / name

        old, new = left_behind("old.sock"), left_behind("new.sock")
        for path in (old, Path(kept.address)):
            os.utime(path, (1, 1))
        other = FileSessionLinks(tmp_path).listen()
        assert not old.exists()
        assert new.exists(), "its process may be about to listen"
        assert Path(kept.address).exists()
        kept.close()
        other.close()

    def test_a_long_home_directory_still_gets_a_private_socket(self, tmp_path, monkeypatch):
        from wright.infrastructure.ipc.unix import socket_directory

        monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / ("long" * 40)))
        directory = socket_directory()
        assert str(directory).startswith("/var/tmp/wright-") and len(str(directory)) < 60
        assert stat.S_IMODE(directory.stat().st_mode) == 0o700
        listener, other = FileSessionLinks(tmp_path).listen(), FileSessionLinks(tmp_path).listen()
        assert stat.S_IMODE(os.stat(listener.address).st_mode) == 0o600
        listener.close()
        assert directory.exists()  # the other one still uses it
        other.close()
        assert not directory.exists()

    def test_a_socket_is_made_even_if_the_short_directory_goes_away_meanwhile(self, tmp_path, monkeypatch):
        from wright.infrastructure.ipc import unix

        monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / ("long" * 40)))
        real, removed = unix.socket_directory, []

        def removed_once() -> Path:
            directory = real()
            if not removed:
                removed.append(directory.rmdir())
            return directory

        monkeypatch.setattr(unix, "socket_directory", removed_once)
        listener = unix.UnixListener()
        assert Path(listener.address).exists()
        listener.close()

    def test_a_directory_someone_else_prepared_is_not_used(self, tmp_path):
        from wright.infrastructure.ipc.unix import private_directory

        (tmp_path / "theirs").mkdir()
        (tmp_path / "run").symlink_to(tmp_path / "theirs")
        with pytest.raises(LinkError, match="not a directory of this user"):
            private_directory(tmp_path / "run")
        (tmp_path / "open").mkdir(mode=0o777)
        (tmp_path / "open").chmod(0o777)
        assert stat.S_IMODE(private_directory(tmp_path / "open").stat().st_mode) == 0o700

    def test_an_oversized_or_broken_message_ends_the_connection(self, links):
        import socket

        listener = links.listen()
        served: list = []
        threading.Thread(target=listener.serve, args=(served.append,), daemon=True).start()
        for data in ((MAX_FRAME_BYTES + 1).to_bytes(4, "big"), b"\0\0\0\3nop", b"\0\0\0\2[]"):
            with socket.socket(socket.AF_UNIX) as raw:
                raw.connect(listener.address)
                raw.sendall(data)
                deadline = time.monotonic() + 5
                while not served and time.monotonic() < deadline:
                    time.sleep(0.01)
                with pytest.raises(LinkError):
                    served.pop().receive(timeout=5)
        listener.close()


def test_a_message_too_large_to_read_is_not_sent():
    with pytest.raises(LinkError, match="too large"):
        encode({"text": "x" * MAX_FRAME_BYTES})


class FakePipes:
    """The rules around the Windows calls, on any system. The calls themselves need Windows."""

    def __init__(self, peer: str = "S-me") -> None:
        self.peer = peer
        self.created: list[dict] = []
        self.closed: list[int] = []
        self.clients = threading.Semaphore(0)
        self.streams: dict[int, FakeStream] = {}

    def current_sid(self) -> str:
        return "S-me"

    def process_sid(self, pid: int) -> str:
        return self.peer if pid == 7 else "S-me"

    def peer_pid(self, handle: int, *, server: bool) -> int:
        return 7

    def create(self, address: str, *, first: bool, sddl: str) -> int:
        self.created.append({"address": address, "first": first, "sddl": sddl})
        return len(self.created)

    def wait_for_client(self, handle: int, stopping) -> bool:
        while not self.clients.acquire(timeout=0.01):
            if stopping():
                return False
        return True

    def open(self, address: str, timeout: float) -> int:
        return 100

    def stream(self, handle: int) -> FakeStream:
        return self.streams.setdefault(handle, FakeStream())

    def close(self, handle: int) -> None:
        self.closed.append(handle)


class FakeStream:
    def __init__(self) -> None:
        self.incoming: list[bytes] = []
        self.sent: list[bytes] = []
        self.closed = False

    def poll(self, timeout: float) -> bool:
        if self.closed:
            raise OSError("closed")
        return bool(self.incoming)

    def recv_bytes(self, limit: int) -> bytes:
        return self.incoming.pop(0)

    def send_bytes(self, data: bytes) -> None:
        if self.closed:
            raise OSError("closed")
        self.sent.append(data)

    def close(self) -> None:
        self.closed = True


class TestWindowsPipes:
    def test_only_the_current_user_may_open_the_pipe(self):
        pipes = FakePipes()
        listener = windows.PipeListener(pipes)
        [first] = pipes.created
        assert first["sddl"] == "D:P(A;;GA;;;S-me)"  # protected list, one entry
        assert first["first"] is True  # nobody else can have made this name before
        assert listener.address.startswith("\\\\.\\pipe\\wright-")

    def test_a_client_is_served_while_the_next_can_already_connect(self):
        pipes, served = FakePipes(), []
        listener = windows.PipeListener(pipes)
        thread = threading.Thread(target=listener.serve, args=(served.append,))
        thread.start()
        pipes.clients.release()
        deadline = time.monotonic() + 5
        while not served and time.monotonic() < deadline:
            time.sleep(0.01)
        assert [item["first"] for item in pipes.created] == [True, False]
        served[0].send({"hello": 1})
        assert json.loads(pipes.streams[1].sent[0]) == {"hello": 1}
        pipes.streams[1].incoming.append(b'{"answer": 2}')
        assert served[0].receive(timeout=1) == {"answer": 2}
        listener.close()
        thread.join(5)
        assert not thread.is_alive() and pipes.closed == [2]

    def test_another_user_is_refused_on_either_side(self):
        pipes, served = FakePipes(peer="S-other"), []
        with pytest.raises(LinkError, match="different user"):
            windows.connect("\\\\.\\pipe\\wright-x", timeout=1, system=pipes)
        assert pipes.closed == [100]
        listener = windows.PipeListener(pipes)
        thread = threading.Thread(target=listener.serve, args=(served.append,))
        thread.start()
        pipes.clients.release()
        deadline = time.monotonic() + 5
        while 1 not in pipes.closed and time.monotonic() < deadline:
            time.sleep(0.01)
        listener.close()
        thread.join(5)
        assert served == [] and 1 in pipes.closed

    @pytest.mark.parametrize("address", ["\\\\server\\pipe\\wright-x", "\\\\.\\pipe\\other", "/tmp/x.sock", ""])
    def test_an_address_elsewhere_is_not_opened(self, address):
        with pytest.raises(LinkError):
            windows.connect(address, timeout=1, system=FakePipes())

    def test_a_silent_or_closed_peer_ends_the_wait(self):
        channel = windows.PipeChannel(FakeStream())
        with pytest.raises(LinkError):
            channel.receive(timeout=0.1)
        channel.close()
        with pytest.raises(LinkError):
            channel.receive()
        with pytest.raises(LinkError):
            channel.send({})


# --- calls


def test_values_and_errors_arrive_as_they_were():
    value = {"data": b"\x00\xff", "path": Path("/a/b"), "items": (1, {"two"}), "none": None}
    arrived = unpack(json.loads(json.dumps(pack(value))))
    assert arrived == {"data": b"\x00\xff", "path": str(Path("/a/b")), "items": [1, ["two"]], "none": None}

    error = coded(WorktreeError("dirty"), "error.worktree_used_elsewhere", pid=3)
    error.kind = "busy"
    copy = unpack_error(json.loads(json.dumps(pack_error(error))))
    assert (type(copy), str(copy), copy.kind) == (WorktreeError, "dirty", "busy")
    assert error_display(copy) == ("error.worktree_used_elsewhere", {"pid": "3"})
    assert str(unpack_error({"type": "SystemExit", "message": "no"})) == "no"


def test_a_guest_cannot_close_the_session_or_reach_past_the_listed_operations():
    assert not SERVICE_OPERATIONS & {"close", "start", "persist", "runtime", "publisher", "interactions", "rejoin"}
    assert not any(name.startswith("_") for name in SERVICE_OPERATIONS)


# --- the queue of a directory


def another_process(turns: FileDirectoryTurns, root: str, label: str, token: str = "9-other") -> FileLock:
    """A process that waits in the queue. Its sign of life is held by the returned lock."""
    alive = FileLock(turns.directory / f"{token}.alive", blocking=False)
    turns.directory.mkdir(parents=True, exist_ok=True)
    alive.acquire()
    with turns._queue(root) as queue:
        queue.append({"id": token, "process": token, "pid": 9, "label": label})
    return alive


def test_turns_in_a_directory_are_first_come_first_served_and_outlive_nobody(tmp_path):
    turns = FileDirectoryTurns(tmp_path / "turns")
    alive = another_process(turns, "/w", "session theirs")
    mine = turns.enter("/w", "session mine")
    waiting_for = mine.blocked_by()
    assert (waiting_for.label, waiting_for.pid) == ("session theirs", 9)
    assert turns.used_elsewhere("/w") == waiting_for
    assert turns.used_elsewhere("/elsewhere") is None

    alive.release()  # it died
    assert mine.blocked_by() is None
    assert not (turns.directory / "9-other.alive").exists()
    assert turns.used_elsewhere("/w") is None
    mine.leave()
    mine.leave()
    with turns._queue("/w") as queue:
        assert queue == []


def test_signs_of_life_of_finished_processes_do_not_pile_up(tmp_path):
    directory = tmp_path / "turns"
    directory.mkdir()
    old, new, living = (directory / f"{name}.alive" for name in ("1-old", "2-new", "3-living"))
    for path in (old, new, living):
        path.touch()
    for path in (old, living):
        os.utime(path, (1, 1))
    lock = FileLock(living, blocking=False).acquire()
    directory_turns._remove_signs_of_the_dead(directory)
    assert [path.exists() for path in (old, new, living)] == [False, True, True]
    lock.release()


def test_a_damaged_queue_file_blocks_nobody(tmp_path):
    turns = FileDirectoryTurns(tmp_path / "turns")
    ticket = turns.enter("/w", "session mine")
    turns._path("/w").write_text("not json")
    assert ticket.blocked_by() is None
    ticket.leave()


@pytest.mark.parametrize(("locale", "expected"), [
    ("en", "session abc in another Wright (process 12) is working in this directory"),
    ("zh-CN", "另一个 Wright（进程 12）里的会话 abc 正在这个目录里工作"),
])
def test_whom_a_turn_waits_for_is_said_in_the_language_of_the_interface(locale, expected):
    from wright.application.execution.directory import WaitReason, wait_fields

    set_locale(locale)
    try:
        assert queue_text(wait_fields(WaitReason.for_user("session abc", 12))) == expected
        assert queue_text(wait_fields("something else")) == "something else"
        assert queue_text(wait_fields(None)) == ""
    finally:
        set_locale("en")
