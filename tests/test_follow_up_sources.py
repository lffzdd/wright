"""What may start a turn after the session looks finished."""

from types import SimpleNamespace

import pytest

from wright.application.session.service import SessionService


@pytest.mark.parametrize(("commands", "agents", "hooks", "expected"), [
    ([], [], (), False), (["c"], [], (), True), ([], ["a"], (), True), ([], [], ("h",), True),
])
def test_background_work_and_hooks_can_wake_a_session(commands, agents, hooks, expected):
    runtime = SimpleNamespace(
        session_state=SimpleNamespace(list_commands=lambda: commands, control_plane=SimpleNamespace(tree=lambda: agents)),
        lifecycle=SimpleNamespace(loaded_hooks=hooks),
    )
    assert SessionService.may_be_woken(SimpleNamespace(runtime=runtime)) is expected


def test_a_real_session_has_these_places(tmp_path):
    from wright.application.composition.runtime import WrightRuntime
    from wright.domain.model.session import Session

    assert {"lifecycle", "session_state"} <= set(WrightRuntime.__dataclass_fields__)
    assert Session.create("goal", tmp_path).list_commands() == []
