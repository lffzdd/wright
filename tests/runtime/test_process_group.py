"""Which process a group belongs to, read right after it was started."""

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
