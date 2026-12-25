"""Which process a group belongs to, read right after it was started."""

import subprocess
import sys

import pytest

from wright.infrastructure.runtime import process_group
from wright.infrastructure.runtime.process_group import OwnedProcessGroup


@pytest.fixture
def unreadable(monkeypatch):
    monkeypatch.setattr(process_group, "process_start", lambda _pid: None)


def test_a_command_on_its_way_out_is_no_error(unreadable):
    polls = iter([None, None, 0])
    assert OwnedProcessGroup(4242, reap=lambda: next(polls)).pgid == 4242


def test_a_running_process_without_a_start_time_is_an_error(unreadable, monkeypatch):
    monkeypatch.setattr(process_group, "_EXIT_WAIT", 0.02)
    with pytest.raises(RuntimeError, match="start time"):
        OwnedProcessGroup(4242, reap=lambda: None)


def test_a_start_time_that_can_be_read_a_moment_later_is_kept(monkeypatch):
    times = iter([None, (7, 0), (7, 0), (8, 0)])
    monkeypatch.setattr(process_group, "process_start", lambda _pid: next(times))
    group = OwnedProcessGroup(4242, reap=lambda: None)
    assert not group.leader_reused() and group.leader_reused()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows uses job objects")
def test_a_group_lives_until_its_last_process_and_asking_starts_no_program(monkeypatch):
    child = subprocess.Popen(["sh", "-c", "sleep 30 & exit 0"], start_new_session=True)
    group = OwnedProcessGroup(child.pid, reap=child.poll)
    monkeypatch.setattr(subprocess, "Popen", None)  # a check several times a second must stay cheap
    child.wait(timeout=10)
    assert group.alive()  # the leader is gone, its child is not
    assert group.terminate(5)
    assert not group.alive()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows uses job objects")
def test_a_group_ended_without_grace_is_reported_as_ended():
    process = subprocess.Popen(["sh", "-c", "trap '' TERM; sleep 30 & wait; sleep 30"], start_new_session=True)
    group = OwnedProcessGroup(process.pid, reap=process.poll)
    assert group.terminate(0)
    assert not group.alive()
